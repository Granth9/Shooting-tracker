// "What to work on": turn the biggest differences from the reference into named, explained focus areas,
// in the spirit of golf analyzers' swing-flaw lists. Every item shows its evidence, so it can be checked
// on the video, and it is an observation against one reference, not a verdict.

import { measureFor } from "./pose-angles.js?v=3";

/**
 * Each check reads one value (or a derived one) at a key position. `more`/`less` describe what it means
 * when you are above or below the reference. `at` is the moment to show side by side.
 */
export const CHECKS = [
  {
    key: "headStill1", position: "shot1", measure: "headStill", label: "Head movement just before", at: "shot1",
    more: {
      title: "Head still rising at Shot 1",
      why: "Your head was moving up against the stock in the moment before Shot 1. If the eye moves relative to the rib as you fire, the gun shoots where the head went.",
      try: "Keep the cheek pressed to the comb through the shot (\"wood to wood\"). Say \"cheek\" in your head as you pull the trigger.",
    },
    less: {
      title: "Head still settling onto the stock at Shot 1",
      why: "Your head was still dropping onto the stock in the moment before Shot 1. The stock should meet the cheek before the shot, so the eye is set over the rib while you track the target.",
      try: "Bring the stock up to your face instead of dropping your face to the stock, and finish the mount earlier in the target's flight. At home, do 20 slow dry mounts in front of a mirror (unloaded gun, safe direction): the eye should land on the rib with no head movement after the comb touches.",
    },
  },
  {
    key: "headStill2", position: "shot2", measure: "headStill", label: "Head movement just before", at: "shot2",
    more: {
      title: "Head coming up before Shot 2",
      why: "Your head was rising in the moment before Shot 2. Lifting to look at the second target before firing is a common cause of shooting over it.",
      try: "Keep the head down until the second target breaks. Drill: on doubles, hold your cheek on the stock for a full second after Shot 2.",
    },
    less: {
      title: "Head still moving down before Shot 2",
      why: "Your head was still settling onto the stock just before Shot 2, so the mount from Shot 1 was not holding.",
      try: "Keep the gun in the shoulder pocket after Shot 1 and turn the body to the second target, rather than re-mounting.",
    },
  },
  {
    key: "headBetween", position: "swing", measure: "headLift", label: "Head height change", at: "shot2",
    more: {
      title: "Head lifts between shots",
      why: "Your nose rose relative to your hips between Shot 1 and Shot 2. Coaches call this coming off the gun; it makes the second shot go high.",
      try: "Practise \"wood to wood\": cheek on the stock from mount through both shots and the follow-through.",
    },
    less: {
      title: "Head drops further between shots",
      why: "Your head pushed further down onto the stock between shots than Christian Elliott's did, so your sight picture changed from Shot 1 to Shot 2.",
      try: "Set the head once at the mount and let the body turn carry it to the second target.",
    },
  },
  {
    key: "mountTime", position: "swing", measure: "mountTime", at: "mount",
    more: {
      title: "Mount starts early",
      why: "You started the mount longer before Shot 1 than Christian Elliott, so the gun was on the shoulder for longer before the shot. In the international low-gun start, a late, smooth mount that finishes as you reach the target is the usual model.",
      try: "Move with the target first and let the mount finish as the muzzle reaches the target line.",
    },
    less: {
      title: "Mount is rushed",
      why: "The time from starting the mount to Shot 1 was shorter than Christian Elliott's, so the gun had little time to settle on the line before the shot.",
      try: "See the target, start moving with it, and mount so the stock meets your cheek a beat before you fire.",
    },
  },
  {
    key: "split", position: "swing", measure: "split", at: "shot2",
    more: {
      title: "Slower to the second target",
      why: "Your time between shots is longer than Christian Elliott's. Extra time between doubles usually comes from a late turn or re-checking the first break.",
      try: "Drive the turn to the second target from the hips as soon as Shot 1 is fired.",
    },
    less: {
      title: "Faster to the second target",
      why: "You fired Shot 2 sooner after Shot 1 than Christian Elliott did. Rushing the second target is a common doubles miss.",
      try: "See the second target clearly before moving to it, then match its speed.",
    },
  },
  {
    key: "rockBack", position: "derived", derive: (keys) => diff(keys.shot1?.spine, keys.setup?.spine), measure: "spine", label: "Spine bend change, setup to Shot 1", at: "shot1",
    more: {
      title: "Folding forward into the shot",
      why: "Your forward bend increased more from setup to Shot 1 than Christian Elliott's did, so the head and gun dropped toward the target as you mounted.",
      try: "Set your forward lean in the ready position and keep it; let the arms and turn bring the gun up.",
    },
    less: {
      title: "Rocking back as you mount",
      why: "You straightened or leaned back from setup to Shot 1 more than Christian Elliott did. A seesaw mount is one of the most common causes of inconsistent shooting.",
      try: "Keep the weight slightly forward (nose over the front toes) from the ready position through the mount.",
    },
  },
  {
    key: "hipTurn", position: "swing", measure: "hipTurn", magnitude: true, at: "shot2",
    more: {
      title: "Hips over-turn to the second target",
      why: "Your hips turned further between shots than Christian Elliott's, which can swing the gun past the second target.",
      try: "Set up your stance facing nearer the second target's break point so less turn is needed.",
    },
    less: {
      title: "Hips not turning to the second target",
      why: "Your hips turned less between shots than Christian Elliott's. Skeet rotation should come from the hips and torso; if the hips stay put, the arms do the swinging.",
      try: "Turn the belt buckle to the second target. Dry drill: mount, then turn from the hips between two marks on a wall without the arms moving relative to the chest.",
    },
  },
  {
    key: "shoulderTurn", position: "swing", measure: "shoulderTurn", magnitude: true, at: "shot2",
    more: {
      title: "Upper body over-swings between shots",
      why: "Your shoulders turned further between shots than Christian Elliott's.",
      try: "Let the hips lead the turn so the shoulders and gun follow them.",
    },
    less: {
      title: "Upper body turns too little between shots",
      why: "Your shoulders turned less between shots than Christian Elliott's, so the gun move to the second target may come from the arms rather than the body.",
      try: "Keep the gun locked to the chest and turn the whole upper body to the second target.",
    },
  },
  {
    key: "sway", position: "swing", measure: "weight", magnitude: true, at: "shot2",
    more: {
      title: "Swaying instead of turning",
      why: "Your hips slid along the stance line between shots more than Christian Elliott's. ISSF coaching keeps the knees and ankles quiet and controls the swing from the hips.",
      try: "Turn around a fixed spine: imagine a pole through your head and spine while turning between shots.",
    },
    less: null,
  },
  {
    key: "side1", position: "shot1", measure: "sideBend", at: "shot1",
    more: {
      title: "Leaning toward the front foot at Shot 1",
      why: "Your torso tipped further toward your front foot than Christian Elliott's at Shot 1, which tilts the gun and drops the front shoulder.",
      try: "Keep the shoulders level with the target's flight line by turning, not tipping.",
    },
    less: {
      title: "Leaning toward the back foot at Shot 1",
      why: "Your torso tipped further toward your back foot than Christian Elliott's at Shot 1. Weight on the back foot makes the swing stall.",
      try: "Keep the weight on the front foot and the nose over the front toes.",
    },
  },
  {
    key: "spine1", position: "shot1", measure: "spine", at: "shot1",
    more: {
      title: "More forward lean than Christian Elliott at Shot 1",
      why: "You were bent further forward than Christian Elliott at Shot 1.",
      try: "Check your ready position: weight forward, but the back long rather than folded.",
    },
    less: {
      title: "More upright than Christian Elliott at Shot 1",
      why: "You stood more upright than Christian Elliott at Shot 1. A slightly forward posture keeps the weight forward and the gun in the shoulder through the shot.",
      try: "Settle into a slightly forward ready position (knees soft, nose over the front toes) and keep it.",
    },
  },
  {
    key: "weightSetup", position: "setup", measure: "weight", at: "setup",
    more: {
      title: "Weight too far forward at setup",
      why: "Your hips sat further over your front foot than Christian Elliott's in the ready position, which can tip you onto your toes as you swing.",
      try: "Settle into the ready position with your weight just ahead of center, not all on the front foot.",
    },
    less: {
      title: "Weight sitting back at setup",
      why: "Your hips sat further back toward your back foot than Christian Elliott's in the ready position. Weight on the back foot makes the gun rise and stop as you swing; good shooters set the weight forward before calling for the target.",
      try: "In the ready position, bend slightly from the hips and feel the weight on the ball of your front foot before you call.",
    },
  },
  {
    key: "feetMove", position: "derived", measure: "stance", at: "shot1",
    derive: (keys) => { const d = diff(keys.shot1?.stance, keys.setup?.stance); return d == null ? null : Math.abs(d); },
    label: "Feet width change, setup to Shot 1",
    more: {
      title: "Feet move between setup and the shot",
      why: "The distance between your heels changed from setup to Shot 1 while Christian Elliott's stayed the same. Moving the feet during the swing shifts your balance and the gun's line. (Check the video: if your feet did not really move, a heel was mis-tracked.)",
      try: "Set your feet before you call for the target and keep them planted; turn from the hips instead of stepping.",
    },
  },
  {
    key: "stance", position: "setup", measure: "stance", at: "setup",
    more: {
      title: "Wider stance than Christian Elliott",
      why: "Your heels were further apart than Christian Elliott's at setup. A wide stance limits how far the hips can turn.",
      try: "Narrow the stance to about shoulder width and check you can turn freely to both targets.",
    },
    less: {
      title: "Narrower stance than Christian Elliott",
      why: "Your heels were closer together than Christian Elliott's at setup, which can make the swing less stable.",
      try: "Widen to about shoulder width.",
    },
  },
];

/** One short, plain instruction per finding: what to do next time. */
const DO = {
  "headStill1.more": "Keep your cheek down on the stock through the first shot.",
  "headStill1.less": "Get the gun all the way to your face earlier, so your head is still when you fire.",
  "headStill2.more": "Keep your cheek on the stock until the second target breaks.",
  "headStill2.less": "Set your cheek once and leave it there for both shots.",
  "headBetween.more": "Stay down on the gun between shots; don't lift to look.",
  "headBetween.less": "Keep the same cheek pressure for both shots; don't push your head down.",
  "mountTime.more": "Start the mount a little later, as the target appears.",
  "mountTime.less": "Start the mount a touch earlier so the gun is settled before you fire.",
  "split.more": "Turn to the second target right after the first break.",
  "split.less": "Take a fraction more time on the second target; see it, then shoot.",
  "rockBack.more": "Set your forward lean at the start and keep it the same through the shot.",
  "rockBack.less": "Keep your weight forward (nose over toes) while you mount.",
  "hipTurn.more": "Face your stance more toward the second target so you turn less.",
  "hipTurn.less": "Turn your belt buckle to the second target.",
  "shoulderTurn.more": "Turn your hips and chest together; don't swing with the arms.",
  "shoulderTurn.less": "Let your upper body turn with the gun to the second target.",
  "sway.more": "Turn in place; don't slide your hips sideways.",
  "side1.more": "Stand tall through the shot; don't dip toward the front foot.",
  "side1.less": "Lean a little onto your front foot.",
  "spine1.more": "Stand a little taller at the shot.",
  "spine1.less": "Lean slightly forward from the hips.",
  "weightSetup.more": "Ease your weight back a little toward center before you call.",
  "weightSetup.less": "Lean forward a bit so your weight is on your front foot before you call for the target.",
  "feetMove.more": "Plant your feet before you call for the target and don't move them.",
  "stance.more": "Bring your feet a little closer, about shoulder width.",
  "stance.less": "Widen your feet to about shoulder width.",
};

function diff(a, b) {
  return a == null || b == null ? null : a - b;
}

function readValue(check, keys) {
  if (!keys) return null;
  if (check.position === "derived") return check.derive(keys);
  const value = keys[check.position]?.[check.measure];
  return value == null ? null : check.magnitude ? Math.abs(value) : value;
}

function readRange(check, ranges, takes) {
  if (check.position === "derived") {
    const values = (takes || []).map((keys) => check.derive(keys)).filter((value) => value != null);
    return values.length > 1 ? [Math.min(...values), Math.max(...values)] : null;
  }
  const range = ranges?.[check.position]?.[check.measure];
  if (!range) return null;
  if (!check.magnitude) return range;
  const [low, high] = range.map(Math.abs);
  // A range that straddles zero becomes [0, largest] in magnitude.
  return range[0] < 0 && range[1] > 0 ? [0, Math.max(low, high)] : [Math.min(low, high), Math.max(low, high)];
}

/**
 * Focus areas, worst first. mine/reference: key positions; ranges: per-take ranges; takes: per-take keys.
 * An item is raised when you are more than one tolerance outside the reference's own range.
 * Returns {issues, minor (outside his range by less than one tolerance), strengths}.
 */
export function focusAreas({ mine, reference, ranges, takes }) {
  const issues = [];
  const strengths = [];
  const minor = [];
  for (const check of CHECKS) {
    const value = readValue(check, mine);
    const ref = readValue(check, reference);
    if (value == null || ref == null) continue;
    const measure = measureFor(check.measure);
    const range = readRange(check, ranges, takes) || [ref, ref];
    const low = Math.min(range[0], ref);
    const high = Math.max(range[1], ref);
    const outside = value > high ? value - high : value < low ? value - low : 0;
    const gap = outside / measure.tolerance;
    const entry = { check, measure, value, reference: ref, range: [low, high], gap };
    const text = outside > 0 ? check.more : outside < 0 ? check.less : null;
    const finding = text && { ...entry, ...text, do: DO[`${check.key}.${outside > 0 ? "more" : "less"}`] || text.try };
    if (Math.abs(gap) >= 1 && finding) issues.push(finding);
    else if (outside !== 0 && finding) minor.push(finding);
    else if (outside === 0) strengths.push(entry);
  }
  issues.sort((a, b) => Math.abs(b.gap) - Math.abs(a.gap));
  minor.sort((a, b) => Math.abs(b.gap) - Math.abs(a.gap));
  return { issues, minor, strengths };
}
