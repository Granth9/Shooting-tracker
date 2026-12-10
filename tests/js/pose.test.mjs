import assert from "node:assert/strict";
import test from "node:test";

import { J, bodyTrack, frameAt, prepareTrack } from "../../src/skeet_tracker/static/pose-data.js";
import { metricsAt } from "../../src/skeet_tracker/static/pose-metrics.js";
import { buildComposite, compositeAt, matchView, project, warpTime } from "../../src/skeet_tracker/static/pose-match.js";

// A standing shooter in the body frame (meters, y up, hip line along +x, facing +z).
function standing({ lean = 0, crouch = 0 } = {}) {
  const pose = Array.from({ length: 33 }, () => ({ x: 0, y: 1.0, z: 0 }));
  const set = (joint, x, y, z) => { pose[joint] = { x, y, z }; };
  const hipY = 0.95 - crouch;
  const lean_ = (y) => Math.sin(lean) * (y - hipY);
  set(J.lHip, 0.12, hipY, 0);
  set(J.rHip, -0.12, hipY, 0);
  set(J.lShoulder, 0.2, hipY + 0.5, lean_(hipY + 0.5));
  set(J.rShoulder, -0.2, hipY + 0.5, lean_(hipY + 0.5));
  set(J.nose, 0, hipY + 0.72, lean_(hipY + 0.72) + 0.1);
  set(J.lElbow, 0.3, hipY + 0.3, 0.2);
  set(J.rElbow, -0.3, hipY + 0.3, 0.2);
  set(J.lWrist, 0.25, hipY + 0.45, 0.45);
  set(J.rWrist, -0.1, hipY + 0.45, 0.25);
  set(J.lKnee, 0.14, 0.5 - crouch / 2, 0.05);
  set(J.rKnee, -0.14, 0.5 - crouch / 2, 0.05);
  set(J.lAnkle, 0.16, 0.08, 0);
  set(J.rAnkle, -0.16, 0.08, 0);
  set(J.lHeel, 0.16, 0.03, -0.05);
  set(J.rHeel, -0.16, 0.03, -0.05);
  set(J.lToe, 0.18, 0.0, 0.15);
  set(J.rToe, -0.18, 0.0, 0.15);
  for (const joint of [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]) pose[joint] = { ...pose[J.nose] };
  for (const joint of [17, 18, 19, 20, 21, 22]) pose[joint] = { ...pose[joint % 2 ? J.lWrist : J.rWrist] };
  return pose;
}

/** Film a body-frame pose from a camera, returning one stored analysis frame (MediaPipe conventions). */
function film(pose, camera, t, { hidden = [], shiftX = 0 } = {}) {
  const screen = project(pose, camera);
  const hips = { x: (pose[J.lHip].x + pose[J.rHip].x) / 2, y: pose[J.lHip].y, z: 0 };
  const aspect = 9 / 16;
  const scale = 0.45;
  const p = screen.map((point, joint) => [
    (0.5 * aspect + shiftX + point.x * scale) / aspect, 0.15 + (point.y + 1.75) * scale, 0,
    hidden.includes(joint) ? 0.1 : 0.95,
  ]);
  // MediaPipe world landmarks: camera-aligned, hips at the origin, y down, z away from the camera.
  const view = project(pose.map((point) => ({ x: point.x - hips.x, y: point.y - hips.y, z: point.z })), camera);
  const w = view.map((point) => [point.x, point.y, -point.depth]);
  return { t: Math.round(t * 1e6), n: 1, p, w };
}

const analysis = (frames) => ({ width: 1080, height: 1920, frames });

test("camera matching recovers the filming angle from the clip's own 3D pose", () => {
  for (const azimuth of [135, -135, 60, 0]) {
    const frames = Array.from({ length: 30 }, (_, i) =>
      film(standing({ lean: 0.15 * Math.sin(i / 5), crouch: 0.02 * i / 30 }), { azimuth, tilt: 0 }, i / 30));
    const track = prepareTrack(analysis(frames));
    const body = bodyTrack(track, 0);
    const match = matchView(track, body);
    assert.ok(Math.abs(((match.azimuth - azimuth + 540) % 360) - 180) <= 3, `expected ${azimuth}, got ${match.azimuth}`);
    assert.equal(match.quality, "matched");
  }
});

test("readouts use height-relative units, sign conventions, and suppress hidden joints", () => {
  const camera = { azimuth: 90, tilt: 0 };
  // Steady stretches so smoothing (which averages neighbours) does not blur the frames under test.
  const frames = [];
  for (let i = 0; i < 4; i += 1) frames.push(film(standing(), camera, i / 30));
  for (let i = 4; i < 10; i += 1) frames.push(film(standing({ lean: 0.2, crouch: 0.0904 }), camera, i / 30, { shiftX: 0.05 }));
  for (let i = 10; i < 15; i += 1) frames.push(film(standing(), camera, i / 30, { hidden: [J.lHeel] }));
  const track = prepareTrack(analysis(frames));
  const leaning = metricsAt(track, 7, 0);
  // atan(sin(0.2) * 0.5 / 0.5) = 11.3 degrees, seen fully from the side.
  assert.ok(Math.abs(Math.abs(leaning.lean.value) - 11.3) < 1, `lean ${leaning.lean.value}`);
  // Crouch of 0.0904 m on a 1.69 m nose-to-heel body is about -5.3 % height.
  assert.ok(Math.abs(leaning.dip.value + 5.3) < 1, `dip ${leaning.dip.value}`);
  assert.ok(leaning.shift.value > 0);
  assert.ok(leaning.shift.note, "moving feet are reported as a step");
  const hidden = metricsAt(track, 12, 0);
  assert.equal(hidden.base.value, null);
  assert.match(hidden.base.reason, /hidden/);
  assert.equal(hidden.shoulderTilt.value, null, "the shoulders overlap in a side view");
});

test("smoothing never bridges a gap or a camera cut", () => {
  const camera = { azimuth: 30, tilt: 0 };
  const frames = Array.from({ length: 12 }, (_, i) => film(standing(), camera, i / 30, { shiftX: i >= 6 ? 0.3 : 0 }));
  frames[3] = { t: frames[3].t, n: 0 };
  const track = prepareTrack(analysis(frames));
  assert.equal(track.image[3], null);
  assert.notEqual(track.segment[2], track.segment[4]);
  assert.notEqual(track.segment[5], track.segment[6], "a sudden whole-body jump starts a new view");
  const before = track.image[5][J.lHip].x;
  const raw = frames[5].p[J.lHip][0] * track.aspect;
  assert.ok(Math.abs(before - raw) < 1e-9, "the frame before a cut is not pulled toward the next view");
  assert.equal(frameAt(track, 3 / 30), 3);
  assert.equal(metricsAt(track, 8, 0).dip.value, null);
});

test("phase marks warp time piecewise and fall back to real time outside them", () => {
  const mine = { mount: 1.0, shot1: 2.0, shot2: 2.6 };
  const theirs = { mount: 3.0, shot1: 3.5, shot2: 4.0 };
  assert.equal(warpTime(1.5, mine, theirs), 3.25);
  assert.ok(Math.abs(warpTime(2.3, mine, theirs) - 3.75) < 1e-9);
  assert.equal(warpTime(0.5, mine, theirs), 2.5);
  assert.ok(Math.abs(warpTime(3.0, mine, theirs) - 4.4) < 1e-9);
  assert.equal(warpTime(1, {}, theirs), null);
  assert.equal(warpTime(1, { shot1: 2 }, { shot1: 5 }), 4);
});

test("the composite of differently paced takes reproduces the shared motion", () => {
  const motion = (u) => standing({ lean: 0.3 * Math.min(1, Math.max(0, u)) });
  const takes = [
    { mount: 1.0, shot1: 2.0, offset: 0, rate: 30 },
    { mount: 1.4, shot1: 2.2, offset: 0.3, rate: 29.97 },
    { mount: 0.8, shot1: 2.1, offset: 0.1, rate: 30 },
  ].map(({ mount, shot1, rate }, index) => {
    const frames = [];
    for (let i = 0; i < Math.round(3.5 * rate); i += 1) {
      const t = i / rate;
      const u = (t - mount) / (shot1 - mount);
      frames.push(film(motion(u), { azimuth: [135, 90, -40][index], tilt: 0 }, t, { hidden: index === 1 ? [J.lHeel] : [] }));
    }
    const track = prepareTrack(analysis(frames));
    return { track, body: bodyTrack(track, 0), marks: { mount, shot1 } };
  });
  const composite = buildComposite(takes);
  assert.ok(Math.abs(composite.anchors.mount + 1.0) < 1e-9);
  const atMount = compositeAt(composite, -1.0);
  const atShot = compositeAt(composite, 0);
  const tilt = (sample) => sample.pose[J.lShoulder].z - sample.pose[J.lHip].z;
  assert.ok(Math.abs(tilt(atMount)) < 0.01, `still upright at mount: ${tilt(atMount)}`);
  assert.ok(tilt(atShot) > 0.08, `leaning by shot 1: ${tilt(atShot)}`);
  assert.equal(atShot.count[J.lHeel], 2, "a hidden heel is left out of that take's vote");
  assert.equal(atShot.count[J.lHip], 3);
  assert.ok(atShot.spread[J.lHip] < 0.01);
});
