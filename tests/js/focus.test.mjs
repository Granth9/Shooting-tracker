import assert from "node:assert/strict";
import test from "node:test";

import { focusAreas } from "../../src/skeet_tracker/static/review-focus.js";

const reference = {
  setup: { spine: 8, stance: 30 },
  shot1: { spine: 8, sideBend: 0, headStill: 0.5 },
  shot2: { headStill: 0 },
  swing: { mountTime: 0.4, split: 0.65, hipTurn: -10, shoulderTurn: -15, headLift: -1, weight: 5 },
};

test("raises only differences beyond the reference's range plus one tolerance, worst first", () => {
  const mine = structuredClone(reference);
  mine.shot1.headStill = -3.2;
  mine.swing.mountTime = 0.28;
  const ranges = { shot1: { headStill: [-1.5, 0.9] }, swing: { mountTime: [0.4, 0.42] } };
  const { issues, strengths } = focusAreas({ mine, reference, ranges });
  assert.deepEqual(issues.map((issue) => issue.check.key), ["headStill1", "mountTime"]);
  assert.match(issues[0].title, /settling/);
  assert.match(issues[1].title, /rushed/);
  assert.ok(strengths.some((entry) => entry.check.key === "split"));
});

test("magnitude checks ignore the turn direction and sway only flags the larger side", () => {
  const mine = structuredClone(reference);
  mine.swing.hipTurn = 1;
  mine.swing.weight = -30;
  const turning = structuredClone(reference);
  turning.swing.hipTurn = -25;
  const { issues } = focusAreas({ mine, reference: turning, ranges: {} });
  const keys = issues.map((issue) => issue.check.key);
  assert.ok(keys.includes("sway"));
  assert.ok(keys.includes("hipTurn"));
  assert.match(issues.find((issue) => issue.check.key === "hipTurn").title, /not turning/);
});

test("nothing is raised without a reference value", () => {
  const { issues } = focusAreas({ mine: reference, reference: { swing: {} }, ranges: {} });
  assert.equal(issues.length, 0);
});
