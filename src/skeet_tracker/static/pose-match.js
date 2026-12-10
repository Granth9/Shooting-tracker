// Phase time-warp, camera matching, projection, and the composite reference motion.

import { J, TRACKED, VISIBLE, frameAt } from "./pose-data.js?v=2";

export const PHASES = [
  { key: "ready", label: "Ready" },
  { key: "mount", label: "Mount" },
  { key: "shot1", label: "Shot 1" },
  { key: "shot2", label: "Shot 2" },
  { key: "finish", label: "Finish" },
];
const DEG = Math.PI / 180;

/** Anchor pairs [timeInA, timeInB] for phases marked in both clips, increasing in both. */
export function phaseAnchors(from, to) {
  const pairs = PHASES.map(({ key }) => [from?.[key], to?.[key]])
    .filter(([a, b]) => Number.isFinite(a) && Number.isFinite(b))
    .sort((p, q) => p[0] - q[0]);
  const kept = [];
  for (const pair of pairs) {
    const last = kept.at(-1);
    if (!last || (pair[0] > last[0] && pair[1] > last[1])) kept.push(pair);
  }
  return kept;
}

/**
 * Map a time in clip A to clip B by its marked phases: piecewise linear between shared phases,
 * real time (slope 1) outside them. Null when the clips share no phase.
 */
export function warpTime(t, from, to) {
  const anchors = phaseAnchors(from, to);
  if (!anchors.length) return null;
  if (t <= anchors[0][0]) return anchors[0][1] + (t - anchors[0][0]);
  for (let index = 1; index < anchors.length; index += 1) {
    const [a0, b0] = anchors[index - 1];
    const [a1, b1] = anchors[index];
    if (t <= a1) return b0 + ((t - a0) / (a1 - a0)) * (b1 - b0);
  }
  const [a, b] = anchors.at(-1);
  return b + (t - a);
}

/**
 * Orthographic view of a body-frame pose from a camera at `azimuth` degrees around the body
 * (0 = in front, 90 = the shooter's left side) and `tilt` degrees above. Screen y points down.
 */
export function project(pose, { azimuth = 0, tilt = 0 } = {}) {
  const theta = azimuth * DEG;
  const phi = tilt * DEG;
  const cos = Math.cos(theta);
  const sin = Math.sin(theta);
  return pose.map((point) => {
    const x = point.x * cos - point.z * sin;
    const depth = point.x * sin + point.z * cos;
    const up = point.y * Math.cos(phi) - depth * Math.sin(phi);
    return { x, y: -up, depth };
  });
}

/** Best scale and offset (no rotation) placing `model` points onto `observed` points. */
export function fitPlacement(model, observed, joints) {
  const pairs = joints.filter((joint) => observed[joint]?.ok && model[joint]);
  if (pairs.length < 3) return null;
  const mean = (list, axis) => list.reduce((sum, point) => sum + point[axis], 0) / list.length;
  const m = pairs.map((joint) => model[joint]);
  const o = pairs.map((joint) => observed[joint]);
  const mx = mean(m, "x");
  const my = mean(m, "y");
  const ox = mean(o, "x");
  const oy = mean(o, "y");
  let cross = 0;
  let norm = 0;
  m.forEach((point, index) => {
    cross += (point.x - mx) * (o[index].x - ox) + (point.y - my) * (o[index].y - oy);
    norm += (point.x - mx) ** 2 + (point.y - my) ** 2;
  });
  if (norm <= 0 || cross <= 0) return null;
  const scale = cross / norm;
  const dx = ox - scale * mx;
  const dy = oy - scale * my;
  const squared = m.reduce((sum, point, index) =>
    sum + (scale * point.x + dx - o[index].x) ** 2 + (scale * point.y + dy - o[index].y) ** 2, 0);
  return { scale, dx, dy, rms: Math.sqrt(squared / pairs.length), joints: pairs.length };
}

// Arms move with the gun and are often hidden; the match uses the head, torso, and legs.
const MATCH_JOINTS = [J.nose, J.lShoulder, J.rShoulder, J.lHip, J.rHip, J.lKnee, J.rKnee, J.lAnkle, J.rAnkle, J.lHeel, J.rHeel];

function sampleFrames(track, body, count) {
  const usable = [];
  track.image.forEach((pose, index) => {
    if (!pose || !body.poses[index]) return;
    if (MATCH_JOINTS.filter((joint) => pose[joint].ok).length >= 6) usable.push(index);
  });
  if (usable.length <= count) return usable;
  return Array.from({ length: count }, (_, k) => usable[Math.round((k * (usable.length - 1)) / (count - 1))]);
}

function viewError(track, body, frames, camera) {
  const errors = [];
  for (const index of frames) {
    const fit = fitPlacement(project(body.poses[index], camera), track.image[index], MATCH_JOINTS);
    if (fit) errors.push(fit.rms / track.bodyHeight);
  }
  if (!errors.length) return { error: Infinity, errors };
  return { error: errors.reduce((a, b) => a + b, 0) / errors.length, errors };
}

/**
 * Suggest the camera view of a clip from its own 3D poses: the view under which the 3D pose
 * best reproduces the 2D landmarks seen in the video, checked across several frames.
 */
export function matchView(track, body) {
  if (!body || !track.bodyHeight) return null;
  const frames = sampleFrames(track, body, 10);
  if (frames.length < 3) return null;
  let best = { error: Infinity };
  for (let azimuth = -180; azimuth < 180; azimuth += 6) {
    for (let tilt = -20; tilt <= 20; tilt += 10) {
      const result = viewError(track, body, frames, { azimuth, tilt });
      if (result.error < best.error) best = { ...result, azimuth, tilt };
    }
  }
  for (let azimuth = best.azimuth - 5; azimuth <= best.azimuth + 5; azimuth += 1) {
    for (let tilt = Math.max(-30, best.tilt - 8); tilt <= Math.min(30, best.tilt + 8); tilt += 2) {
      const result = viewError(track, body, frames, { azimuth, tilt });
      if (result.error < best.error) best = { ...result, azimuth, tilt };
    }
  }
  const worst = Math.max(...best.errors);
  const quality = best.error < 0.04 && worst < 0.07 ? "matched" : best.error < 0.08 ? "approximate" : "poor";
  return {
    azimuth: ((best.azimuth + 540) % 360) - 180, tilt: best.tilt,
    error: best.error, worst, frames: frames.length, quality,
  };
}

function median(values) {
  const sorted = [...values].sort((a, b) => a - b);
  const middle = sorted.length >> 1;
  return sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2;
}

function quartiles(values) {
  const sorted = [...values].sort((a, b) => a - b);
  const at = (q) => {
    const position = (sorted.length - 1) * q;
    const low = Math.floor(position);
    return sorted[low] + (sorted[Math.min(low + 1, sorted.length - 1)] - sorted[low]) * (position - low);
  };
  return at(0.75) - at(0.25);
}

/**
 * Combine takes into one motion on a shared phase timeline (seconds from shot 1).
 * takes: [{track, body, marks}] where body is a bodyTrack and marks include shot1.
 * Per sample and joint: the median over takes in which that joint is visible, and its spread
 * (mean interquartile range over x, y, z). With no visible vote, the median of the model's
 * estimates is used and the joint is marked inferred.
 */
export function buildComposite(takes, { rate = 30 } = {}) {
  const usable = takes.filter((take) => take.body && Number.isFinite(take.marks?.shot1));
  if (!usable.length) throw new Error("Each take needs a 3D pose and a Shot 1 mark.");
  const relative = (marks) => Object.fromEntries(Object.entries(marks)
    .filter(([, value]) => Number.isFinite(value)).map(([key, value]) => [key, value - marks.shot1]));
  const anchors = {};
  for (const { key } of PHASES) {
    const values = usable.map((take) => take.marks[key] - take.marks.shot1).filter(Number.isFinite);
    if (values.length) anchors[key] = median(values);
  }
  // Each take's own time for a composite time.
  const mappers = usable.map((take) => (tau) => warpTime(tau, anchors, take.marks));
  const inverse = usable.map((take) => (t) => warpTime(t, take.marks, anchors));
  const start = Math.min(...usable.map((take, index) => inverse[index](take.track.times[0])));
  const end = Math.max(...usable.map((take, index) => inverse[index](take.track.times.at(-1))));
  const frames = [];
  for (let k = 0; start + k / rate <= end + 1e-9; k += 1) {
    const tau = start + k / rate;
    const votes = usable.map((take, index) => {
      const t = mappers[index](tau);
      const i = frameAt(take.track, t);
      return i >= 0 && take.body.poses[i] ? { pose: take.body.poses[i], image: take.track.image[i] } : null;
    }).filter(Boolean);
    if (!votes.length) continue;
    const w = [];
    const spread = [];
    const count = [];
    for (let joint = 0; joint < 33; joint += 1) {
      let voters = votes.filter((vote) => (vote.image?.[joint]?.v ?? 0) >= VISIBLE);
      const inferred = !voters.length;
      if (inferred) voters = votes;
      const axis = (name) => voters.map((vote) => vote.pose[joint][name]);
      w.push(["x", "y", "z"].map((name) => Math.round(median(axis(name)) * 10000) / 10000));
      spread.push(voters.length > 1
        ? Math.round(((quartiles(axis("x")) + quartiles(axis("y")) + quartiles(axis("z"))) / 3) * 10000) / 10000
        : 0);
      count.push(inferred ? 0 : voters.length);
    }
    frames.push({ t: Math.round(tau * 1e4) / 1e4, w, s: spread, n: count });
  }
  return { rate, anchors, start: frames[0]?.t ?? 0, frames, takes: usable.length, relative: usable.map((take) => relative(take.marks)) };
}

/** The composite pose at a composite time, as body-frame points, or null outside it. */
export function compositeAt(reference, tau) {
  const { frames, rate } = reference;
  if (!frames.length) return null;
  const position = (tau - frames[0].t) * rate;
  if (position < -0.5 || position > frames.length - 0.5) return null;
  const frame = frames[Math.min(frames.length - 1, Math.max(0, Math.round(position)))];
  return {
    pose: frame.w.map(([x, y, z]) => ({ x, y, z })),
    spread: frame.s,
    count: frame.n,
  };
}

export { TRACKED };
