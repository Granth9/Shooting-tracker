// Movement readouts from image landmarks. Every value names the landmarks it uses and says why it is missing.

import { J, midpoint, visible } from "./pose-data.js?v=2";

const DEG = 180 / Math.PI;
const HEIGHT_UNIT = "% height";
// Distances are relative to the shooter's nose-to-heel height in the image, so a taller shooter does not read as moving more.

export const METRICS = [
  {
    key: "lean", label: "Torso lean", unit: "°", digits: 1,
    joints: [J.lShoulder, J.rShoulder, J.lHip, J.rHip],
    about: "Hip midpoint to shoulder midpoint, from image vertical. Image plane; + leans toward frame right.",
  },
  {
    key: "dip", label: "Dip / rise", unit: HEIGHT_UNIT, digits: 1,
    joints: [J.lHip, J.rHip],
    about: "Vertical change of the hip midpoint from the setup frame. + is a rise. Fixed camera assumed.",
  },
  {
    key: "shift", label: "Lateral shift", unit: HEIGHT_UNIT, digits: 1,
    joints: [J.lHip, J.rHip],
    about: "Sideways change of the hip midpoint from the setup frame, + toward frame right. Foot trace shown beside it.",
  },
  {
    key: "footShift", label: "Foot trace", unit: HEIGHT_UNIT, digits: 1,
    joints: [J.lHeel, J.rHeel],
    about: "Sideways change of the visible heels from the setup frame. A large value means a step.",
  },
  {
    key: "base", label: "Heel spacing", unit: HEIGHT_UNIT, digits: 1,
    joints: [J.lHeel, J.rHeel],
    about: "Heel-to-heel distance in the image. Image plane, so it shrinks when the feet line up with the camera.",
  },
  {
    key: "shoulderTilt", label: "Shoulder line tilt", unit: "°", digits: 1,
    joints: [J.lShoulder, J.rShoulder],
    about: "2D tilt of the shoulder line from horizontal. + means the frame-right shoulder is higher. Not a 3D rotation.",
  },
  {
    key: "hipTilt", label: "Hip line tilt", unit: "°", digits: 1,
    joints: [J.lHip, J.rHip],
    about: "2D tilt of the hip line from horizontal. + means the frame-right hip is higher. Not a 3D rotation.",
  },
];
export const METRIC = Object.fromEntries(METRICS.map((metric) => [metric.key, metric]));

const missing = (reason) => ({ value: null, reason });

function lineTilt(a, b, height) {
  const [left, right] = a.x <= b.x ? [a, b] : [b, a];
  if (right.x - left.x < 0.04 * height) return missing("The two sides overlap in this view.");
  return { value: Math.atan2(left.y - right.y, right.x - left.x) * DEG };
}

function heelPoint(pose, joints) {
  const seen = joints.filter((joint) => pose[joint].ok);
  if (!seen.length) return null;
  return { x: seen.reduce((sum, joint) => sum + pose[joint].x, 0) / seen.length };
}

const hiddenReason = (pose, joints) => {
  if (!pose) return "No pose at this moment.";
  const names = joints.filter((joint) => !pose[joint]?.ok).length;
  return names ? "A needed landmark is hidden or uncertain." : "";
};

/**
 * All readouts for one frame. `setup` is the frame index used as zero for displacements.
 * Returns {key: {value, reason?, flag?}}.
 */
export function metricsAt(track, index, setup) {
  const pose = track.image[index];
  const base = track.image[setup];
  const height = track.bodyHeight;
  const out = {};
  if (!pose) {
    for (const metric of METRICS) out[metric.key] = missing("No pose at this moment.");
    return out;
  }
  if (!height) {
    for (const metric of METRICS) out[metric.key] = missing("The shooter's height in the image is unknown: the nose or heels are never visible.");
  }
  const percent = (value) => (value / height) * 100;
  const sameView = track.segment[index] === track.segment[setup];

  if (visible(pose, J.lShoulder, J.rShoulder, J.lHip, J.rHip)) {
    const hips = midpoint(pose[J.lHip], pose[J.rHip]);
    const shoulders = midpoint(pose[J.lShoulder], pose[J.rShoulder]);
    out.lean = { value: Math.atan2(shoulders.x - hips.x, hips.y - shoulders.y) * DEG };
  } else out.lean = missing(hiddenReason(pose, METRIC.lean.joints));

  out.shoulderTilt = visible(pose, J.lShoulder, J.rShoulder)
    ? lineTilt(pose[J.lShoulder], pose[J.rShoulder], height || 1)
    : missing(hiddenReason(pose, METRIC.shoulderTilt.joints));
  out.hipTilt = visible(pose, J.lHip, J.rHip)
    ? lineTilt(pose[J.lHip], pose[J.rHip], height || 1)
    : missing(hiddenReason(pose, METRIC.hipTilt.joints));

  if (!height) return out;

  out.base = visible(pose, J.lHeel, J.rHeel)
    ? { value: percent(Math.hypot(pose[J.lHeel].x - pose[J.rHeel].x, pose[J.lHeel].y - pose[J.rHeel].y)) }
    : missing(hiddenReason(pose, METRIC.base.joints));

  if (!base || !sameView) {
    const reason = !base ? "The setup frame has no pose." : "The camera cut since the setup frame.";
    out.dip = missing(reason);
    out.shift = missing(reason);
    out.footShift = missing(reason);
    return out;
  }
  if (visible(pose, J.lHip, J.rHip) && visible(base, J.lHip, J.rHip)) {
    const hips = midpoint(pose[J.lHip], pose[J.rHip]);
    const start = midpoint(base[J.lHip], base[J.rHip]);
    out.dip = { value: percent(start.y - hips.y) };
    out.shift = { value: percent(hips.x - start.x) };
  } else {
    out.dip = missing(hiddenReason(pose, METRIC.dip.joints) || "The hips are hidden in the setup frame.");
    out.shift = { ...out.dip };
  }
  const both = [J.lHeel, J.rHeel].filter((joint) => pose[joint].ok && base[joint].ok);
  if (both.length) {
    const now = heelPoint(pose, both);
    const then = heelPoint(base, both);
    out.footShift = { value: percent(now.x - then.x) };
  } else out.footShift = missing("The same heel is not visible now and in the setup frame.");

  // Apparent size change without a step suggests zoom or camera movement, which also fakes a shift or dip.
  if (visible(pose, J.nose) && visible(base, J.nose) && both.length) {
    const size = (p) => heelY(p, both) - p[J.nose].y;
    const ratio = size(pose) / size(base);
    if (Math.abs(ratio - 1) > 0.1 && Math.abs(out.footShift.value) < 3) {
      const flag = `The shooter looks ${Math.round(Math.abs(ratio - 1) * 100)}% ${ratio > 1 ? "larger" : "smaller"} than at setup: camera zoom or movement could explain this.`;
      for (const key of ["dip", "shift"]) if (out[key].value != null) out[key].flag = flag;
    }
  }
  if (out.shift.value != null && out.footShift.value != null && Math.abs(out.footShift.value) >= 3) {
    out.shift.note = "The feet moved too: this includes a step.";
  }
  return out;
}

function heelY(pose, joints) {
  return joints.reduce((sum, joint) => sum + pose[joint].y, 0) / joints.length;
}

/** One readout over the whole track: [{t, value}] with value null where unavailable. */
export function metricSeries(track, key, setup) {
  return track.times.map((t, index) => ({ t, value: metricsAt(track, index, setup)[key]?.value ?? null }));
}
