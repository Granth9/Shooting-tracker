// Timing for synchronized comparison. Frame indexes are presentation times in microseconds.

const EDGE_US = 20;

/** Index of the frame shown at `seconds`, or -1 before the first frame. */
export function frameIndex(frames, seconds) {
  const position = seconds * 1_000_000 + EDGE_US;
  let low = 0;
  let high = frames.length;
  while (low < high) {
    const middle = (low + high) >> 1;
    if (frames[middle] <= position) low = middle + 1;
    else high = middle;
  }
  return low - 1;
}

/**
 * A seek target inside frame `index`. Browsers show the frame whose span contains currentTime,
 * so aim slightly past its start instead of exactly on a boundary.
 */
export function frameSeekTime(frames, index) {
  const time = frames[index];
  const next = frames[index + 1] ?? time + 2000;
  return (time + Math.min(1000, (next - time) / 2)) / 1_000_000;
}

/** Seek target for the frame that is on screen at `seconds`. */
export function snapTime(frames, seconds) {
  if (!frames.length) return seconds;
  return frameSeekTime(frames, Math.max(0, frameIndex(frames, seconds)));
}

/** Seek target one frame before (-1) or after (+1) the frame at `seconds`. */
export function stepTime(frames, seconds, direction, fallbackRate = 30) {
  if (!frames.length) return Math.max(0, seconds + direction / fallbackRate);
  const index = Math.min(Math.max(Math.max(0, frameIndex(frames, seconds)) + direction, 0), frames.length - 1);
  return frameSeekTime(frames, index);
}

/** Time in the other clip that lines up with `time` in this clip, keeping elapsed time from the pair. */
export function pairedTime(time, origin, anchor) {
  return anchor + (time - origin);
}

/** Where `desired` falls in a clip of `duration` seconds. */
export function rangeState(desired, duration) {
  if (!Number.isFinite(duration)) return { inside: true, target: Math.max(0, desired) };
  if (desired < 0) return { inside: false, edge: "before", by: -desired, target: 0 };
  if (desired >= duration) return { inside: false, edge: "after", by: desired - duration, target: duration };
  return { inside: true, target: desired };
}
