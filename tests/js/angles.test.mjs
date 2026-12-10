import assert from "node:assert/strict";
import test from "node:test";

import { J } from "../../src/skeet_tracker/static/pose-data.js";
import { anglesAt, detectMount, keyPositions, score, scorecard, takeRanges } from "../../src/skeet_tracker/static/pose-angles.js";
import { suggestShots, setupTime } from "../../src/skeet_tracker/static/review-motion.js";

const DEG = Math.PI / 180;

// A body-frame pose (y up, hip line along +x so the shooter's left is +x, facing +z).
function pose({ bend = 0, side = 0, hipTurn = 0, shoulderTurn = 0, hipShift = 0, nose = 0, kneeBend = 0 } = {}) {
  const points = Array.from({ length: 33 }, () => ({ x: 0, y: 0.5, z: 0 }));
  const at = (joint, x, y, z) => { points[joint] = { x, y, z }; };
  const turn = (x, z, angle) => ({ x: x * Math.cos(angle) + z * Math.sin(angle), z: -x * Math.sin(angle) + z * Math.cos(angle) });
  const hipY = 0.5;
  // A turn toward the shooter's left moves the left hip back (−z) and the right hip forward.
  const lHip = turn(0.08, 0, hipTurn * DEG);
  const rHip = turn(-0.08, 0, hipTurn * DEG);
  at(J.lHip, lHip.x + hipShift, hipY, lHip.z);
  at(J.rHip, rHip.x + hipShift, hipY, rHip.z);
  const torso = 0.3;
  const up = torso * Math.cos(bend * DEG) * Math.cos(side * DEG);
  const forward = torso * Math.sin(bend * DEG);
  const lateral = torso * Math.sin(side * DEG);
  const lSh = turn(0.12, 0, (hipTurn + shoulderTurn) * DEG);
  const rSh = turn(-0.12, 0, (hipTurn + shoulderTurn) * DEG);
  // Bend and side lean follow the hips' heading.
  const fwd = turn(0, forward, hipTurn * DEG);
  const lat = turn(lateral, 0, hipTurn * DEG);
  const cx = hipShift + fwd.x + lat.x;
  const cz = fwd.z + lat.z;
  at(J.lShoulder, cx + lSh.x, hipY + up, cz + lSh.z);
  at(J.rShoulder, cx + rSh.x, hipY + up, cz + rSh.z);
  at(J.nose, cx, hipY + up + 0.15 + nose, cz + 0.08);
  const kneeForward = Math.sin(kneeBend * DEG) * 0.22;
  for (const [kneeJoint, ankle, heel, sign] of [[J.lKnee, J.lAnkle, J.lHeel, 1], [J.rKnee, J.rAnkle, J.rHeel, -1]]) {
    at(kneeJoint, sign * 0.08, 0.28, kneeForward);
    at(ankle, sign * 0.08, 0.06, 0);
    at(heel, sign * 0.08, 0.0, -0.02);
  }
  return points;
}

const close = (actual, expected, tolerance = 0.6) => assert.ok(Math.abs(actual - expected) <= tolerance, `${actual} is not about ${expected}`);

test("upright pose reads zero bend, side bend, and knee flex", () => {
  const upright = pose();
  const values = anglesAt(upright, { setup: upright, base: upright });
  close(values.spine.value, 0);
  close(values.sideBend.value, 0);
  close(values.hipTurn.value, 0);
  close(values.frontKnee.value, 0);
  close(values.headLift.value, 0);
  close(values.weight.value, 0);
  close(values.stance.value, 16);
});

test("forward bend, side bend, and turns are measured in 3D", () => {
  const setup = pose();
  const bent = pose({ bend: 30, side: 8, hipTurn: 20, shoulderTurn: 15 });
  const right = anglesAt(bent, { setup, base: setup, handedness: "right" });
  close(right.spine.value, 30, 1);
  // The pose leans 8° sideways on a torso already bent 30° forward: atan(sin 8° / (cos 30° cos 8°)).
  const expectedSide = Math.atan(Math.sin(8 * DEG) / (Math.cos(30 * DEG) * Math.cos(8 * DEG))) / DEG;
  close(right.sideBend.value, expectedSide, 0.3);
  close(right.hipTurn.value, 20);
  close(right.shoulderTurn.value, 35);
  close(right.separation.value, 15);
  // A left-handed shooter's front side is the right, so the same motion reads with the opposite sign.
  const left = anglesAt(bent, { setup, base: setup, handedness: "left" });
  close(left.hipTurn.value, -20);
  close(left.sideBend.value, -expectedSide, 0.3);
});

test("weight over the front foot, head lift, and knee flex", () => {
  const setup = pose();
  const shifted = anglesAt(pose({ hipShift: 0.08, nose: 0.02 }), { setup, base: setup });
  close(shifted.weight.value, 50, 1);
  close(shifted.headLift.value, 2, 0.1);
  const flexed = anglesAt(pose({ kneeBend: 40 }), { setup, base: setup });
  assert.ok(flexed.frontKnee.value > 10, `knee flex ${flexed.frontKnee.value}`);
});

test("hidden joints suppress the measures that need them", () => {
  const upright = pose();
  const values = anglesAt(upright, { setup: upright, base: upright, seen: (joint) => joint !== J.lKnee });
  assert.equal(values.frontKnee.value, null);
  assert.match(values.frontKnee.reason, /hidden/);
  assert.notEqual(values.backKnee.value, null);
});

test("key positions, take ranges, and scores", () => {
  const frames = { 0: pose(), 1: pose({ bend: 20, hipTurn: 10 }), 2: pose({ bend: 24, hipTurn: 40 }) };
  const sample = (t) => (frames[Math.round(t)] ? { pose: frames[Math.round(t)], seen: () => true } : null);
  const keys = keyPositions({ sample, marks: { shot1: 1, shot2: 2 }, setupAt: 0, baseAt: 0, handedness: "right" });
  close(keys.shot1.spine, 20, 1);
  close(keys.swing.hipTurn, 30, 1);
  close(keys.swing.split, 1, 1e-9);
  const ranges = takeRanges([{ shot1: { spine: 18 } }, { shot1: { spine: 26 } }]);
  assert.deepEqual(ranges.shot1.spine, [18, 26]);
  assert.equal(score(20, 22, 5, [18, 26]), 100);
  assert.equal(score(27, 22, 5), 75);
  assert.equal(score(null, 22, 5), null);
  const card = scorecard(keys, keys, ranges);
  assert.equal(card.overall, 100);
});

test("audio shots: doubles pair and setup time", () => {
  assert.deepEqual(suggestShots([2.32, 5.73, 6.35]), [5.73, 6.35]);
  assert.equal(suggestShots([4.12, 7.61, 10.78]), null);
  assert.equal(setupTime({ shot1: 3 }), 1.5);
  assert.equal(setupTime({ mount: 2, shot1: 3 }), 1.8);
  assert.equal(setupTime({ ready: 0.5, mount: 2 }), 0.5);
  assert.equal(setupTime({}), null);
});

test("mount is found where the head starts dropping onto the stock", () => {
  // Head steady until 4.6 s, then drops 5% of height by 5.0 s; Shot 1 at 5.0 s.
  const sample = (t) => {
    const drop = t < 4.6 ? 0 : Math.min(1, (t - 4.6) / 0.3) * 0.05;
    return { pose: pose({ nose: -drop }), seen: () => true };
  };
  const mount = detectMount(sample, 5.0);
  assert.ok(Math.abs(mount - 4.6) < 0.08, `mount at ${mount}`);
  // No drop: no mount suggested.
  assert.equal(detectMount(() => ({ pose: pose(), seen: () => true }), 5.0), null);
});

test("implausible values are dropped instead of scored", () => {
  const setup = pose();
  const values = anglesAt(pose({ hipShift: 0.3 }), { setup, base: setup });
  assert.equal(values.weight.value, null);
  assert.match(values.weight.reason, /mistracked/);
});
