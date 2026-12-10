// Landmark tracks: lookup by clip time, gap-aware smoothing, camera-cut detection, and body-frame 3D.

export const J = {
  nose: 0, lShoulder: 11, rShoulder: 12, lElbow: 13, rElbow: 14, lWrist: 15, rWrist: 16,
  lHip: 23, rHip: 24, lKnee: 25, rKnee: 26, lAnkle: 27, rAnkle: 28, lHeel: 29, rHeel: 30, lToe: 31, rToe: 32,
};
export const VISIBLE = 0.5;
export const JOINT_NAMES = {
  0: "Nose", 11: "Left shoulder", 12: "Right shoulder", 13: "Left elbow", 14: "Right elbow",
  15: "Left wrist", 16: "Right wrist", 23: "Left hip", 24: "Right hip", 25: "Left knee", 26: "Right knee",
  27: "Left ankle", 28: "Right ankle", 29: "Left heel", 30: "Right heel", 31: "Left toe", 32: "Right toe",
};
export const SEGMENTS = [
  [11, 12, "torso"], [11, 23, "torso"], [12, 24, "torso"], [23, 24, "torso"],
  [11, 13, "arms"], [13, 15, "arms"], [12, 14, "arms"], [14, 16, "arms"],
  [23, 25, "legs"], [25, 27, "legs"], [24, 26, "legs"], [26, 28, "legs"],
  [27, 29, "feet"], [29, 31, "feet"], [27, 31, "feet"], [28, 30, "feet"], [30, 32, "feet"], [28, 32, "feet"],
];
export const TRACKED = [0, 11, 12, 13, 14, 15, 16, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32];
// Nose-to-heel distance is about 92% of standing height.
export const NOSE_TO_HEEL = 0.92;
const SMOOTH_RADIUS = 2;
const CUT_JUMP = 0.2;

const mid = (a, b) => ({ x: (a.x + b.x) / 2, y: (a.y + b.y) / 2, z: ((a.z ?? 0) + (b.z ?? 0)) / 2 });

/** Index of the analyzed frame shown at `seconds` (the last one at or before it), or -1. */
export function frameAt(track, seconds) {
  const { times } = track;
  if (!times.length) return -1;
  const target = seconds + 0.00002;
  let low = 0;
  let high = times.length;
  while (low < high) {
    const middle = (low + high) >> 1;
    if (times[middle] <= target) low = middle + 1;
    else high = middle;
  }
  const index = low - 1;
  if (index < 0) return -1;
  // With a stride, a frame stands for the gap up to the next analyzed frame (or one typical gap at the end).
  const gap = (times[index + 1] ?? times[index] + track.interval) - times[index];
  return seconds - times[index] <= gap + 0.0005 ? index : -1;
}

function median(values) {
  if (!values.length) return null;
  const sorted = [...values].sort((a, b) => a - b);
  const middle = sorted.length >> 1;
  return sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2;
}

/**
 * Turn a stored analysis into a track. Image points are {x, y, v} in units of image height
 * (x is scaled by the aspect ratio so distances are isotropic). Hidden or missing joints stay null.
 */
export function prepareTrack(analysis, corrections = []) {
  const aspect = analysis.width / analysis.height;
  const frames = analysis.frames;
  const times = frames.map((frame) => frame.t / 1e6);
  const raw = frames.map((frame) => frame.p?.map(([x, y, z, v]) => ({ x: x * aspect, y, z, v })) ?? null);
  const world = frames.map((frame) => frame.w?.map(([x, y, z]) => ({ x, y: -y, z: -z })) ?? null);

  for (const correction of corrections) {
    const index = frameAt({ times, interval: 1 / 30 }, correction.t_us / 1e6);
    if (index < 0 || !raw[index] || correction.joint == null) continue;
    const point = raw[index][correction.joint];
    if (correction.kind === "hidden") point.v = 0;
    if (correction.kind === "joint") Object.assign(point, { x: correction.x * aspect, y: correction.y, v: 1, corrected: true });
  }

  // A camera cut or a switch to another person moves the whole body at once.
  const segment = new Int32Array(frames.length);
  let current = 0;
  let previous = null;
  for (let index = 0; index < frames.length; index += 1) {
    const pose = raw[index];
    if (!pose) {
      current += 1;
      previous = null;
      segment[index] = -1;
      continue;
    }
    const hips = mid(pose[J.lHip], pose[J.rHip]);
    const shoulders = mid(pose[J.lShoulder], pose[J.rShoulder]);
    const size = Math.hypot(shoulders.x - hips.x, shoulders.y - hips.y);
    if (previous) {
      const jump = Math.hypot(hips.x - previous.hips.x, hips.y - previous.hips.y);
      const resized = Math.abs(size - previous.size) / Math.max(previous.size, 1e-6);
      if (jump > CUT_JUMP || resized > 0.35) current += 1;
    }
    previous = { hips, size };
    segment[index] = current;
  }

  // Centered moving average over visible samples in the same segment. Gaps are never bridged.
  const image = raw.map((pose, index) => {
    if (!pose) return null;
    return pose.map((point, joint) => {
      if (point.v < VISIBLE) return { x: point.x, y: point.y, v: point.v, ok: false };
      if (point.corrected) return { ...point, ok: true };
      let sx = 0;
      let sy = 0;
      let count = 0;
      for (let other = index - SMOOTH_RADIUS; other <= index + SMOOTH_RADIUS; other += 1) {
        if (other < 0 || other >= raw.length || segment[other] !== segment[index]) continue;
        const sample = raw[other]?.[joint];
        if (!sample || sample.v < VISIBLE) continue;
        sx += sample.x;
        sy += sample.y;
        count += 1;
      }
      return { x: sx / count, y: sy / count, v: point.v, ok: true };
    });
  });

  const gaps = times.slice(1).map((time, index) => time - times[index]);
  const track = { times, image, world, segment, aspect, interval: median(gaps) ?? 1 / 30, width: analysis.width, height: analysis.height };
  track.bodyHeight = imageBodyHeight(track);
  return track;
}

export const visible = (pose, ...joints) => Boolean(pose) && joints.every((joint) => pose[joint]?.ok);
export const midpoint = mid;

/** Nose-to-heel height in image units, median over frames where it can be seen. */
export function imageBodyHeight(track) {
  const heights = [];
  for (const pose of track.image) {
    if (!visible(pose, J.nose)) continue;
    const heels = [J.lHeel, J.rHeel].filter((joint) => pose[joint].ok);
    if (!heels.length) continue;
    const heelY = heels.reduce((sum, joint) => sum + pose[joint].y, 0) / heels.length;
    heights.push(heelY - pose[J.nose].y);
  }
  return median(heights.filter((value) => value > 0.05));
}

/** Rotate a y-up point about the vertical axis. */
export const rotateY = (point, angle) => ({
  x: point.x * Math.cos(angle) + point.z * Math.sin(angle),
  y: point.y,
  z: -point.x * Math.sin(angle) + point.z * Math.cos(angle),
});

/**
 * Body frame for 3D poses: hips centered, hip line along +x, facing +z, floor at y = 0,
 * lengths as fractions of nose-to-heel height. The rotation comes from one setup frame so the
 * whole take shares a single frame and turning during the shot stays visible.
 */
export function bodyFrame(track, setupIndex) {
  const usable = (index) => track.world[index] && track.image[index];
  let index = setupIndex;
  if (!usable(index)) index = track.world.findIndex((pose, i) => usable(i));
  if (index < 0) return null;
  const pose = track.world[index];
  const hipVector = { x: pose[J.lHip].x - pose[J.rHip].x, z: pose[J.lHip].z - pose[J.rHip].z };
  let angle = Math.atan2(hipVector.z, hipVector.x);
  // After aligning the hips, the nose should be in front (+z). If not, the person faces the other way.
  const turned = rotateY(pose[J.nose], angle);
  const hipCenter = rotateY(mid(pose[J.lHip], pose[J.rHip]), angle);
  if (turned.z < hipCenter.z) angle += Math.PI;

  const heights = [];
  for (const sample of track.world) {
    if (!sample) continue;
    const heel = (sample[J.lHeel].y + sample[J.rHeel].y) / 2;
    heights.push(sample[J.nose].y - heel);
  }
  const height = median(heights.filter((value) => value > 0.5)) ?? 1.6;
  const floorPose = pose.map((point) => rotateY(point, angle));
  const floor = Math.min(...[J.lHeel, J.rHeel, J.lToe, J.rToe].map((joint) => floorPose[joint].y));
  return { angle, height, floor, setup: index };
}

/** A world pose in the body frame (see bodyFrame). */
export function toBodyFrame(pose, frame) {
  if (!pose || !frame) return null;
  return pose.map((point) => {
    const turned = rotateY(point, frame.angle);
    return { x: turned.x / frame.height, y: (turned.y - frame.floor) / frame.height, z: turned.z / frame.height };
  });
}

/** Smoothed body-frame poses for every frame of a track (gaps stay null). */
export function bodyTrack(track, setupIndex = 0) {
  const frame = bodyFrame(track, setupIndex);
  if (!frame) return null;
  const poses = track.world.map((pose) => toBodyFrame(pose, frame));
  const smoothed = poses.map((pose, index) => {
    if (!pose) return null;
    return pose.map((point, joint) => {
      const sum = { x: 0, y: 0, z: 0 };
      let count = 0;
      for (let other = index - SMOOTH_RADIUS; other <= index + SMOOTH_RADIUS; other += 1) {
        if (other < 0 || other >= poses.length || track.segment[other] !== track.segment[index] || !poses[other]) continue;
        const sample = poses[other][joint];
        sum.x += sample.x;
        sum.y += sample.y;
        sum.z += sample.z;
        count += 1;
      }
      return { x: sum.x / count, y: sum.y / count, z: sum.z / count };
    });
  });
  // Bones do not change length. A torso or hip line that suddenly shrinks or stretches is a
  // distorted 3D estimate (recoil, motion blur, or the gun covering the body), so that frame is dropped.
  const length = (pose, a, b) => {
    const p = pose[a] && pose[b];
    return p ? Math.hypot(pose[a].x - pose[b].x, pose[a].y - pose[b].y, pose[a].z - pose[b].z) : null;
  };
  const torso = (pose) => {
    const hips = mid(pose[J.lHip], pose[J.rHip]);
    const shoulders = mid(pose[J.lShoulder], pose[J.rShoulder]);
    return Math.hypot(hips.x - shoulders.x, hips.y - shoulders.y, hips.z - shoulders.z);
  };
  const present = smoothed.filter(Boolean);
  const typicalTorso = median(present.map(torso));
  const typicalHips = median(present.map((pose) => length(pose, J.lHip, J.rHip)));
  const distorted = smoothed.map((pose) => {
    if (!pose || !typicalTorso || !typicalHips) return false;
    const torsoRatio = torso(pose) / typicalTorso;
    const hipRatio = length(pose, J.lHip, J.rHip) / typicalHips;
    return torsoRatio < 0.8 || torsoRatio > 1.25 || hipRatio < 0.65 || hipRatio > 1.5;
  });
  return { frame, poses: smoothed.map((pose, index) => (distorted[index] ? null : pose)), distorted };
}
