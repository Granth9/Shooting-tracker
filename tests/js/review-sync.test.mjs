import assert from "node:assert/strict";
import test from "node:test";

import {
  frameIndex, pairedTime, rangeState, snapTime, stepTime,
} from "../../src/skeet_tracker/static/review-sync.js";

const index = (fps, seconds, offset = 0) =>
  Array.from({ length: Math.round(fps * seconds) }, (_, i) => Math.round((offset + i / fps) * 1_000_000));

// 29.97 fps (phone clip) and 30 fps (another phone), different lengths.
const elliott = index(30000 / 1001, 8.2);
const mine = index(30, 25.5);
// Variable frame rate: frames 1 and 5 dropped from a 10 fps clip.
const vfr = [0, 200000, 300000, 400000, 600000, 700000, 800000, 900000];

const shown = (frames, seconds) => frames[frameIndex(frames, seconds)];

test("a seek lands within one frame interval of the requested time on each clip", () => {
  for (const frames of [elliott, mine, vfr]) {
    for (let requested = 0; requested < frames.at(-1) / 1e6; requested += 0.0137) {
      const target = snapTime(frames, requested);
      const frame = shown(frames, target);
      const i = frames.indexOf(frame);
      const interval = (frames[i + 1] ?? frame + 33367) - frame;
      assert.ok(Math.abs(frame - requested * 1e6) <= interval + 20, `${requested}s showed ${frame}µs`);
      assert.equal(frame, shown(frames, requested), "snapping never changes the frame on screen");
    }
  }
});

test("frame steps move exactly one indexed frame, including across variable gaps", () => {
  let time = snapTime(vfr, 0);
  const seen = [shown(vfr, time)];
  for (let n = 0; n < 9; n += 1) {
    time = stepTime(vfr, time, 1);
    seen.push(shown(vfr, time));
  }
  assert.deepEqual(seen, [...vfr, 900000, 900000]);
  assert.equal(shown(vfr, stepTime(vfr, snapTime(vfr, 0.6), -1)), 400000);
});

test("play together keeps the offset from the alignment pair through seeks and slow motion", () => {
  const origin = 8.25;
  const anchor = 1.5;
  for (const time of [0, 8.25, 9.0, 12.4, 25]) {
    assert.equal(pairedTime(time, origin, anchor) - anchor, time - origin);
  }
  // Frame stepping my clip moves the comparison by the same elapsed time.
  const before = snapTime(mine, 10);
  const after = stepTime(mine, before, 1);
  const moved = pairedTime(after, origin, anchor) - pairedTime(before, origin, anchor);
  assert.ok(Math.abs(moved - 1 / 30) < 0.002);
});

test("times outside the other clip are reported as out of range", () => {
  assert.deepEqual(rangeState(-2.25, 8.2), { inside: false, edge: "before", by: 2.25, target: 0 });
  const after = rangeState(9, 8.2);
  assert.equal(after.edge, "after");
  assert.ok(Math.abs(after.by - 0.8) < 1e-9);
  assert.deepEqual(rangeState(4, 8.2), { inside: true, target: 4 });
});
