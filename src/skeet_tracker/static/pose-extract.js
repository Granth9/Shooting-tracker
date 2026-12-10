// In-browser pose extraction with the vendored MediaPipe Pose Landmarker (heavy model).
// Each indexed frame is decoded once by seeking, so variable-frame-rate clips keep their real timestamps.

import { frameSeekTime } from "./review-sync.js?v=1";

const VENDOR = "/static/vendor/mediapipe";
export const MODEL = "mediapipe-pose-landmarker-heavy";
export const MODEL_VERSION = "tasks-vision 1.3.0 · pose_landmarker_heavy float16";
const MAX_SIDE = 960;

let landmarkerPromise = null;
// The landmarker is shared, and MediaPipe requires increasing timestamps across every call it receives.
let lastTimestamp = 0;

async function createLandmarker(delegate) {
  const { FilesetResolver, PoseLandmarker } = await import(`${VENDOR}/vision_bundle.mjs`);
  const fileset = await FilesetResolver.forVisionTasks(`${VENDOR}/wasm`);
  return PoseLandmarker.createFromOptions(fileset, {
    baseOptions: { modelAssetPath: `${VENDOR}/pose_landmarker_heavy.task`, delegate },
    runningMode: "VIDEO",
    numPoses: 3,
    minPoseDetectionConfidence: 0.4,
    minPosePresenceConfidence: 0.4,
    minTrackingConfidence: 0.4,
  });
}

export function loadLandmarker() {
  landmarkerPromise ??= createLandmarker("GPU").catch(() => createLandmarker("CPU"));
  return landmarkerPromise;
}

const round = (value, places = 4) => Math.round(value * 10 ** places) / 10 ** places;

/** Hip midpoint and body height in normalized image units, for choosing and following one person. */
export function poseCenter(pose) {
  const hips = [pose[23], pose[24]];
  const x = (hips[0].x + hips[1].x) / 2;
  const y = (hips[0].y + hips[1].y) / 2;
  const ys = pose.map((point) => point.y);
  return { x, y, size: Math.max(...ys) - Math.min(...ys) };
}

function pickSubject(poses, previous, hint) {
  if (!poses.length) return -1;
  const target = previous || hint;
  if (target) {
    let best = -1;
    let bestDistance = Infinity;
    poses.forEach((pose, index) => {
      const center = poseCenter(pose);
      const distance = Math.hypot(center.x - target.x, center.y - target.y);
      if (distance < bestDistance) {
        bestDistance = distance;
        best = index;
      }
    });
    // A jump of more than half the frame is another person or a camera cut, not the same shooter.
    return previous && bestDistance > 0.5 ? -1 : best;
  }
  let largest = 0;
  poses.forEach((pose, index) => {
    if (poseCenter(pose).size > poseCenter(poses[largest]).size) largest = index;
  });
  return largest;
}

function waitFor(target, event, signal) {
  return new Promise((resolve, reject) => {
    const done = () => {
      target.removeEventListener(event, done);
      signal?.removeEventListener("abort", stop);
      resolve();
    };
    const stop = () => {
      target.removeEventListener(event, done);
      reject(new DOMException("Analysis cancelled.", "AbortError"));
    };
    target.addEventListener(event, done, { once: true });
    signal?.addEventListener("abort", stop, { once: true });
  });
}

/**
 * Run the pose model on every `stride`th indexed frame.
 * `subject` is an optional {t, x, y} click (seconds, normalized image coordinates) naming the shooter.
 */
export async function extractPoses({ url, frames, stride = 1, subject = null, onProgress, signal }) {
  if (!frames.length) throw new Error("This clip needs a frame index before it can be analyzed.");
  const landmarker = await loadLandmarker();
  const video = document.createElement("video");
  video.muted = true;
  video.playsInline = true;
  video.preload = "auto";
  video.src = url;
  await waitFor(video, "loadeddata", signal);
  const scale = Math.min(1, MAX_SIDE / Math.max(video.videoWidth, video.videoHeight));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(video.videoWidth * scale);
  canvas.height = Math.round(video.videoHeight * scale);
  const context = canvas.getContext("2d", { willReadFrequently: false });

  const indexes = [];
  for (let index = 0; index < frames.length; index += stride) indexes.push(index);
  // Start tracking from the frame the user clicked, if any, then fill in earlier frames backwards.
  const startAt = subject
    ? Math.max(0, indexes.findIndex((index) => frames[index] >= subject.t * 1_000_000))
    : 0;
  const order = [indexes.slice(startAt), indexes.slice(0, startAt).reverse()];
  const output = new Map();
  let done = 0;
  let multiple = 0;
  for (const run of order) {
    let previous = null;
    // A gap of a few seconds makes the model start fresh instead of smoothing across runs.
    const base = lastTimestamp + 5000 - Math.round(frames[run[0] ?? 0] / 1000);
    for (const index of run) {
      if (signal?.aborted) throw new DOMException("Analysis cancelled.", "AbortError");
      video.currentTime = frameSeekTime(frames, index);
      await waitFor(video, "seeked", signal);
      context.drawImage(video, 0, 0, canvas.width, canvas.height);
      // Backward runs go down in clip time, so keep stepping forward in model time.
      lastTimestamp = Math.max(lastTimestamp + 1, base + Math.round(frames[index] / 1000));
      const result = landmarker.detectForVideo(canvas, lastTimestamp);
      const poses = result.landmarks || [];
      if (poses.length > 1) multiple += 1;
      const chosen = pickSubject(poses, previous, previous ? null : subject);
      const entry = { t: frames[index], n: poses.length };
      if (chosen >= 0) {
        const pose = poses[chosen];
        const world = result.worldLandmarks?.[chosen] || [];
        entry.p = pose.map((point) => [round(point.x), round(point.y), round(point.z), round(point.visibility ?? 0, 3)]);
        entry.w = world.map((point) => [round(point.x), round(point.y), round(point.z)]);
        previous = poseCenter(pose);
      } else {
        previous = null;
      }
      output.set(index, entry);
      done += 1;
      onProgress?.(done / indexes.length);
    }
  }
  const { videoWidth: width, videoHeight: height } = video;
  video.removeAttribute("src");
  video.load();
  return { frames: indexes.map((index) => output.get(index)), width, height, multiple };
}
