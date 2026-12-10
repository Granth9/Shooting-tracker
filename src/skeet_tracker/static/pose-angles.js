// 3D movement measures from body-frame poses. They do not depend on where the camera stood, so a
// rear-oblique clip can be compared with a side-on reference. Single-view 3D is an estimate.

import { J } from "./pose-data.js?v=2";

const DEG = 180 / Math.PI;

/**
 * tolerance: a difference this size from the reference still counts as close (score 75).
 * The reference's own take-to-take spread widens it.
 */
export const ANGLES = [
  {
    key: "spine", label: "Spine bend", unit: "°", digits: 0, tolerance: 5,
    joints: [J.lShoulder, J.rShoulder, J.lHip, J.rHip],
    about: "Forward bend of the hip-to-shoulder line from vertical, toward where the hips face.",
  },
  {
    key: "sideBend", label: "Side bend", unit: "°", digits: 0, tolerance: 5,
    joints: [J.lShoulder, J.rShoulder, J.lHip, J.rHip],
    about: "Lean of the hip-to-shoulder line sideways. + leans toward the front foot.",
  },
  {
    key: "hipTurn", label: "Hip turn", unit: "°", digits: 0, tolerance: 10,
    joints: [J.lHip, J.rHip],
    about: "Rotation of the hip line since setup. + turns toward the front-hand side.",
  },
  {
    key: "shoulderTurn", label: "Shoulder turn", unit: "°", digits: 0, tolerance: 10,
    joints: [J.lShoulder, J.rShoulder],
    about: "Rotation of the shoulder line since setup. + turns toward the front-hand side.",
  },
  {
    key: "separation", label: "Shoulder–hip separation", unit: "°", digits: 0, tolerance: 8,
    joints: [J.lShoulder, J.rShoulder, J.lHip, J.rHip],
    about: "How much further the shoulders have turned than the hips since setup, seen from above. + means the shoulders lead toward the front-hand side.",
  },
  {
    key: "frontKnee", label: "Front knee flex", unit: "°", digits: 0, tolerance: 8,
    joints: "front-leg",
    about: "180° minus the hip–knee–ankle angle of the front leg. 0 is a straight leg.",
  },
  {
    key: "backKnee", label: "Back knee flex", unit: "°", digits: 0, tolerance: 8,
    joints: "back-leg",
    about: "180° minus the hip–knee–ankle angle of the back leg. 0 is a straight leg.",
  },
  {
    key: "headLift", label: "Head lift", unit: "% height", digits: 1, tolerance: 1.5,
    joints: [J.nose, J.lHip, J.rHip],
    about: "Nose height above the hips compared with Mount (or with Shot 1 when Mount is not marked). + means the head came up, as when it lifts off the stock.",
  },
  {
    key: "headStill", label: "Head still at the shot", unit: "% height", digits: 1, tolerance: 0.8,
    joints: [J.nose, J.lShoulder, J.rShoulder],
    about: "How far the nose moved up or down against the shoulders in the 0.15 s before the shot. Near 0 means the head had settled on the stock; − means it was still dropping.",
  },
  {
    key: "stance", label: "Stance width", unit: "% height", digits: 0, tolerance: 4,
    joints: [J.lHeel, J.rHeel],
    about: "Heel-to-heel distance in 3D.",
  },
  {
    key: "weight", label: "Hips over front foot", unit: "%", digits: 0, tolerance: 10,
    joints: [J.lHip, J.rHip, J.lAnkle, J.rAnkle],
    about: "Where the hip center sits along the line between the ankles: 0 is midway, +50 over the front ankle, −50 over the back ankle.",
  },
];
export const ANGLE = Object.fromEntries(ANGLES.map((measure) => [measure.key, measure]));
// Values outside these limits are not body positions a standing shooter reaches: they come from a
// mistracked frame, so they are dropped rather than scored.
const PLAUSIBLE = {
  spine: [-15, 60], sideBend: [-25, 25], hipTurn: [-120, 120], shoulderTurn: [-140, 140], separation: [-60, 60],
  frontKnee: [0, 80], backKnee: [0, 80], headLift: [-12, 12], headStill: [-6, 6], stance: [5, 80], weight: [-85, 85],
};

function plausible(values) {
  for (const [key, [low, high]] of Object.entries(PLAUSIBLE)) {
    const value = values[key]?.value;
    if (value != null && (value < low || value > high || !Number.isFinite(value))) {
      values[key] = missing("Implausible here, so this frame is probably mistracked.");
    }
  }
  return values;
}

/** Which measures each key position reports. Between shots reports the change from Shot 1 to Shot 2. */
export const POSITIONS = [
  { key: "setup", label: "Setup", measures: ["spine", "sideBend", "frontKnee", "backKnee", "stance", "weight"] },
  { key: "shot1", label: "Shot 1", measures: ["spine", "sideBend", "hipTurn", "shoulderTurn", "separation", "frontKnee", "headLift", "headStill", "weight", "stance"] },
  { key: "shot2", label: "Shot 2", measures: ["spine", "sideBend", "hipTurn", "shoulderTurn", "separation", "frontKnee", "headLift", "headStill", "weight"] },
  { key: "swing", label: "Between shots", measures: ["mountTime", "split", "hipTurn", "shoulderTurn", "headLift", "weight"] },
];
export const TIMINGS = {
  split: { key: "split", label: "Time between shots", unit: "s", digits: 2, tolerance: 0.08, about: "Shot 1 to Shot 2, from the phase marks." },
  mountTime: { key: "mountTime", label: "Mount to Shot 1", unit: "s", digits: 2, tolerance: 0.08, about: "From the start of the mount (the head starting to drop onto the stock) to Shot 1." },
};
export const SPLIT = TIMINGS.split;
export const measureFor = (key) => TIMINGS[key] || ANGLE[key];

/** Sides for a shooter: the front (lead) side is the left for a right-handed shooter. */
export function sides(handedness) {
  const left = handedness !== "left";
  return {
    sign: left ? 1 : -1,
    frontHip: left ? J.lHip : J.rHip, backHip: left ? J.rHip : J.lHip,
    frontKnee: left ? J.lKnee : J.rKnee, backKnee: left ? J.rKnee : J.lKnee,
    frontAnkle: left ? J.lAnkle : J.rAnkle, backAnkle: left ? J.rAnkle : J.lAnkle,
  };
}

export function measureJoints(measure, handedness) {
  const side = sides(handedness);
  if (measure.joints === "front-leg") return [side.frontHip, side.frontKnee, side.frontAnkle];
  if (measure.joints === "back-leg") return [side.backHip, side.backKnee, side.backAnkle];
  return measure.joints;
}

const sub = (a, b) => ({ x: a.x - b.x, y: a.y - b.y, z: a.z - b.z });
const mid = (a, b) => ({ x: (a.x + b.x) / 2, y: (a.y + b.y) / 2, z: (a.z + b.z) / 2 });
const dot = (a, b) => a.x * b.x + a.y * b.y + a.z * b.z;
const norm = (a) => Math.hypot(a.x, a.y, a.z);
const wrap = (degrees) => ((degrees + 540) % 360) - 180;

/** Heading of a left-to-right body line seen from above: 0 at setup, + toward the shooter's left. */
function heading(left, right) {
  return Math.atan2(-(left.z - right.z), left.x - right.x) * DEG;
}

function flex(hip, knee, ankle) {
  const a = sub(hip, knee);
  const b = sub(ankle, knee);
  const cosine = dot(a, b) / Math.max(norm(a) * norm(b), 1e-9);
  return 180 - Math.acos(Math.max(-1, Math.min(1, cosine))) * DEG;
}

const missing = (reason) => ({ value: null, reason });

/**
 * All measures for one body-frame pose.
 * seen(joint) says whether a joint was actually seen (not inferred by the model).
 * setup: body pose at setup (zero for turns). base: body pose that Head lift is measured from.
 */
export function anglesAt(pose, { seen = () => true, setup = null, base = null, handedness = "right" } = {}) {
  const out = {};
  if (!pose) {
    for (const measure of ANGLES) out[measure.key] = missing("No pose at this moment.");
    return out;
  }
  const side = sides(handedness);
  const all = (joints) => joints.every((joint) => seen(joint));
  const hidden = "A needed joint is hidden here, so this would be the model's guess.";
  const hips = mid(pose[J.lHip], pose[J.rHip]);
  const shoulders = mid(pose[J.lShoulder], pose[J.rShoulder]);
  const torso = sub(shoulders, hips);
  const hipLine = sub(pose[J.lHip], pose[J.rHip]);
  const across = { x: hipLine.x, y: 0, z: hipLine.z };
  const width = Math.hypot(across.x, across.z) || 1e-9;
  const lateral = { x: across.x / width, y: 0, z: across.z / width };
  const forward = { x: -lateral.z, y: 0, z: lateral.x };

  if (all([J.lShoulder, J.rShoulder, J.lHip, J.rHip])) {
    out.spine = { value: Math.atan2(dot(torso, forward), torso.y) * DEG };
    out.sideBend = { value: side.sign * Math.atan2(dot(torso, lateral), torso.y) * DEG };
    const gap = (p) => wrap(heading(p[J.lShoulder], p[J.rShoulder]) - heading(p[J.lHip], p[J.rHip]));
    out.separation = setup ? { value: side.sign * wrap(gap(pose) - gap(setup)) } : missing("No setup pose to measure from.");
  } else {
    out.spine = missing(hidden);
    out.sideBend = missing(hidden);
    out.separation = missing(hidden);
  }
  const turn = (left, right) => {
    if (!setup) return missing("No setup pose to measure from.");
    if (!seen(left) || !seen(right)) return missing(hidden);
    return { value: side.sign * wrap(heading(pose[left], pose[right]) - heading(setup[left], setup[right])) };
  };
  out.hipTurn = turn(J.lHip, J.rHip);
  out.shoulderTurn = turn(J.lShoulder, J.rShoulder);

  const leg = (hip, knee, ankle) => (all([hip, knee, ankle]) ? { value: flex(pose[hip], pose[knee], pose[ankle]) } : missing(hidden));
  out.frontKnee = leg(side.frontHip, side.frontKnee, side.frontAnkle);
  out.backKnee = leg(side.backHip, side.backKnee, side.backAnkle);

  if (!base) out.headLift = missing("Mark Mount (or Shot 1) to measure head lift from.");
  else if (!all([J.nose, J.lHip, J.rHip])) out.headLift = missing(hidden);
  else {
    const height = (p) => p[J.nose].y - (p[J.lHip].y + p[J.rHip].y) / 2;
    out.headLift = { value: (height(pose) - height(base)) * 100 };
  }

  out.stance = all([J.lHeel, J.rHeel])
    ? { value: Math.hypot(pose[J.lHeel].x - pose[J.rHeel].x, pose[J.lHeel].z - pose[J.rHeel].z) * 100 }
    : missing(hidden);

  if (all([J.lHip, J.rHip, J.lAnkle, J.rAnkle])) {
    const front = pose[side.frontAnkle];
    const back = pose[side.backAnkle];
    const line = { x: front.x - back.x, y: 0, z: front.z - back.z };
    const length = line.x ** 2 + line.z ** 2;
    if (length < 0.0025) out.weight = missing("The feet are too close together to tell.");
    else {
      const center = mid(front, back);
      out.weight = { value: (dot(sub(hips, center), line) / length) * 100 };
    }
  } else out.weight = missing(hidden);
  return plausible(out);
}

/**
 * Values at the key positions. sample(t) returns {pose, seen} for a time, or null.
 * marks: phase times; setupAt: setup time; baseAt: time Head lift is measured from.
 */
export function keyPositions({ sample, marks, setupAt, baseAt, handedness }) {
  // The exact shot frame is often blurred or distorted by recoil: use the nearest good frame within 0.1 s, earlier first.
  const near = (t) => {
    if (t == null || !Number.isFinite(t)) return null;
    for (const offset of [0, -1, 1, -2, 2, -3, 3]) {
      const point = sample(t + offset / 30);
      if (point) return point;
    }
    return null;
  };
  const setup = near(setupAt);
  const base = near(baseAt);
  const at = (t) => {
    const point = near(t);
    if (!point) return null;
    const values = anglesAt(point.pose, { seen: point.seen, setup: setup?.pose, base: base?.pose, handedness });
    if (baseAt === t) values.headLift = missing("Mark Mount to measure head lift at Shot 1.");
    values.headStill = headStill(point, near(t - 0.15));
    return plausible(values);
  };
  const out = {};
  const values = (result, keys) => Object.fromEntries(keys.map((key) => [key, result?.[key]?.value ?? null]));
  const times = { setup: setupAt, shot1: marks.shot1, shot2: marks.shot2 };
  const full = {};
  for (const position of POSITIONS) {
    if (position.key === "swing") continue;
    full[position.key] = at(times[position.key]);
    out[position.key] = values(full[position.key], position.measures);
  }
  const swing = {};
  for (const key of ["hipTurn", "shoulderTurn", "headLift", "weight"]) {
    const a = out.shot1[key] ?? full.shot1?.[key]?.value;
    const b = out.shot2[key] ?? full.shot2?.[key]?.value;
    swing[key] = a != null && b != null ? b - a : null;
  }
  swing.split = Number.isFinite(marks.shot1) && Number.isFinite(marks.shot2) ? marks.shot2 - marks.shot1 : null;
  swing.mountTime = Number.isFinite(marks.mount) && Number.isFinite(marks.shot1) ? marks.shot1 - marks.mount : null;
  out.swing = swing;
  return out;
}

const headHeight = (pose) => pose[J.nose].y - (pose[J.lShoulder].y + pose[J.rShoulder].y) / 2;

function headStill(now, before) {
  if (!now || !before) return missing("No pose just before this moment.");
  const joints = [J.nose, J.lShoulder, J.rShoulder];
  if (!joints.every((joint) => now.seen(joint) && before.seen(joint))) return missing("The head or shoulders are hidden.");
  return { value: (headHeight(now.pose) - headHeight(before.pose)) * 100 };
}

/**
 * Start of the mount: the head drops onto the stock just before Shot 1. Returns the time the drop
 * begins, or null when no clear drop (at least 2% of height) is found in the 3 s before the shot.
 */
export function detectMount(sample, shot1, step = 1 / 30) {
  if (!Number.isFinite(shot1)) return null;
  const series = [];
  for (let t = shot1 - 3; t <= shot1 + 1e-9; t += step) {
    const point = sample(t);
    if (point && [J.nose, J.lShoulder, J.rShoulder].every((joint) => point.seen(joint))) series.push({ t, h: headHeight(point.pose) });
  }
  const before = series.filter((point) => point.t <= shot1 - 0.8 && point.t >= shot1 - 2.2).map((point) => point.h).sort((a, b) => a - b);
  const end = series.filter((point) => point.t >= shot1 - 0.1).map((point) => point.h);
  if (before.length < 5 || !end.length) return null;
  const plateau = before[before.length >> 1];
  const low = Math.min(...end);
  const drop = plateau - low;
  if (drop < 0.02) return null;
  // Walk back from the shot to the last moment the head was still near its plateau.
  for (let index = series.length - 1; index >= 0; index -= 1) {
    if (series[index].t > shot1 - 0.05) continue;
    if (series[index].h >= plateau - drop * 0.15) return Math.round(series[index].t * 1000) / 1000;
  }
  return null;
}

/** Score 0–100 for one value against a reference, allowing for the reference's own spread. */
export function score(value, reference, tolerance, range = null) {
  if (value == null || reference == null) return null;
  const spread = range ? (range[1] - range[0]) / 2 : 0;
  const allowed = Math.max(tolerance, spread);
  // Inside the reference's own range counts as a full match.
  if (range && value >= range[0] && value <= range[1]) return 100;
  return Math.max(0, Math.round(100 - (25 * Math.abs(value - reference)) / allowed));
}

/** Min and max over takes for each position and measure: {setup: {spine: [lo, hi]}}. */
export function takeRanges(keys) {
  const out = {};
  for (const take of keys || []) {
    for (const [position, values] of Object.entries(take || {})) {
      out[position] ??= {};
      for (const [key, value] of Object.entries(values || {})) {
        if (value == null) continue;
        const range = out[position][key];
        out[position][key] = range ? [Math.min(range[0], value), Math.max(range[1], value)] : [value, value];
      }
    }
  }
  return out;
}

/** Rows for the scorecard and an overall score (mean over Setup, Shot 1, Shot 2, and Between shots). */
export function scorecard(mine, reference, ranges = {}) {
  const rows = {};
  const scores = [];
  for (const position of POSITIONS) {
    rows[position.key] = position.measures.map((key) => {
      const measure = measureFor(key);
      const value = mine?.[position.key]?.[key] ?? null;
      const ref = reference?.[position.key]?.[key] ?? null;
      const range = ranges[position.key]?.[key] ?? null;
      const points = score(value, ref, measure.tolerance, range && range[1] > range[0] ? range : null);
      if (points != null) scores.push(points);
      return { key, measure, value, reference: ref, range, score: points };
    });
  }
  const overall = scores.length ? Math.round(scores.reduce((a, b) => a + b, 0) / scores.length) : null;
  return { rows, overall, count: scores.length };
}
