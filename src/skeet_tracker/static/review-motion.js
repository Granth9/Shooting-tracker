// Movement analysis for one review: landmarks, phases, readouts, reference motion, overlay, and avatar.

import { J, JOINT_NAMES, NOSE_TO_HEEL, TRACKED, bodyTrack, frameAt, prepareTrack, visible } from "./pose-data.js?v=2";
import { METRICS, METRIC, metricsAt } from "./pose-metrics.js?v=1";
import { PHASES, buildComposite, compositeAt, fitPlacement, matchView, project, warpTime } from "./pose-match.js?v=1";
import { COLORS, drawOverlay, drawPosture, drawSeries, eventToImage } from "./pose-overlay.js?v=5";
import { pairedTime } from "./review-sync.js?v=1";
import { focusAreas } from "./review-focus.js?v=7";
import { ANGLE, POSITIONS, anglesAt, detectMount, keyPositions, measureFor, measureJoints, scorecard, takeRanges } from "./pose-angles.js?v=3";

const ENDPOINT = "/api/video-reviews";
const PLACE_JOINTS = [J.nose, J.lShoulder, J.rShoulder, J.lHip, J.rHip, J.lKnee, J.rKnee, J.lHeel, J.rHeel];

const clock = (seconds) => {
  const sign = seconds < 0 ? "−" : "";
  const value = Math.abs(seconds);
  return `${sign}${Math.floor(value / 60)}:${(value % 60).toFixed(2).padStart(5, "0")}`;
};
/** Stance is stored as % of nose-to-heel height; turn it into centimeters for a person of this height. */
export const stanceCm = (percent, heightCm) => (percent == null || !heightCm ? null : (percent / 100) * heightCm * NOSE_TO_HEEL);
const fmt = (value, digits = 1) => (value == null ? "—" : `${value > 0 ? "+" : value < 0 ? "−" : ""}${Math.abs(value).toFixed(digits)}`);

/** Doubles: the last pair of shots 0.25–1.2 s apart. */
export function suggestShots(shots) {
  let pair = null;
  for (let index = 1; index < shots.length; index += 1) {
    const gap = shots[index] - shots[index - 1];
    if (gap >= 0.25 && gap <= 1.2) pair = [shots[index - 1], shots[index]];
  }
  return pair;
}

/** A clip's phase marks, filling Shot 1 and Shot 2 from its gunshots when they are not marked. */
export async function marksFor(api, item) {
  const marks = { ...(item.settings?.phases || {}) };
  if (Number.isFinite(marks.shot1)) return marks;
  const shots = await api(`${ENDPOINT}/${item.id}/shots`).then((data) => data.shots).catch(() => []);
  const pair = suggestShots(shots);
  if (pair) Object.assign(marks, { shot1: pair[0], shot2: pair[1], fromAudio: true });
  return marks;
}

/** Where displacements are measured from: Ready, else just before Mount, else 1.5 s before Shot 1. */
export function setupTime(phases) {
  if (Number.isFinite(phases?.ready)) return phases.ready;
  if (Number.isFinite(phases?.mount)) return Math.max(0, phases.mount - 0.2);
  if (Number.isFinite(phases?.shot1)) return Math.max(0, phases.shot1 - 1.5);
  return null;
}

/** Setup time without clamping: composite times are relative to Shot 1 and can be negative. */
function rawSetupTime(marks) {
  if (Number.isFinite(marks?.ready)) return marks.ready;
  if (Number.isFinite(marks?.mount)) return marks.mount - 0.2;
  if (Number.isFinite(marks?.shot1)) return marks.shot1 - 1.5;
  return null;
}

function trackSampler(track, body) {
  return (t) => {
    const index = frameAt(track, t);
    const pose = index >= 0 ? body?.poses[index] : null;
    if (!pose) return null;
    const image = track.image[index];
    return { pose, seen: (joint) => Boolean(image?.[joint]?.ok), index };
  };
}

function compositeSampler(data) {
  return (tau) => {
    const sample = compositeAt(data, tau);
    return sample ? { pose: sample.pose, seen: (joint) => (sample.count?.[joint] ?? 0) > 0 } : null;
  };
}

/** Key-position values for one analyzed take. */
export function trackKeys(track, body, marks, setup, handedness) {
  const setupAt = track.times[setup];
  const baseAt = Number.isFinite(marks.mount) ? marks.mount : marks.shot1;
  return keyPositions({ sample: trackSampler(track, body), marks, setupAt, baseAt, handedness });
}

/** Key-position values for a saved reference motion (times relative to its Shot 1). */
export function compositeKeys(data, handedness) {
  const marks = data.anchors;
  let setupAt = rawSetupTime(marks);
  if (setupAt != null) setupAt = Math.max(setupAt, data.frames[0].t);
  const baseAt = Number.isFinite(marks.mount) ? marks.mount : marks.shot1;
  return keyPositions({ sample: compositeSampler(data), marks, setupAt, baseAt, handedness });
}

/**
 * A take's 3D track with Mount filled in from the head drop when it is not marked.
 * Returns {marks, setup, body, mountFromPose}.
 */
export function prepareTake(track, marks) {
  let setup = setupIndex(track, marks);
  let body = bodyTrack(track, setup);
  const next = { ...marks };
  let mountFromPose = false;
  if (body && !Number.isFinite(next.mount) && Number.isFinite(next.shot1)) {
    const mount = detectMount(trackSampler(track, body), next.shot1);
    if (mount != null) {
      next.mount = mount;
      mountFromPose = true;
      setup = setupIndex(track, next);
      body = bodyTrack(track, setup);
    }
  }
  return { marks: next, setup, body, mountFromPose };
}

function setupIndex(track, phases) {
  const time = setupTime(phases);
  const index = time == null ? -1 : frameAt(track, time);
  if (index >= 0 && track.image[index]) return index;
  return Math.max(0, track.image.findIndex(Boolean));
}

/** Image-unit points for a body-frame pose seen from `camera`, placed on the shooter's hips. */
function placeReference(pose, camera, mine, track) {
  const screen = project(pose, camera);
  const scale = track.bodyHeight * (camera.zoom ?? 100) / 100;
  let anchor = null;
  if (mine && visible(mine, J.lHip, J.rHip)) {
    anchor = { x: (mine[J.lHip].x + mine[J.rHip].x) / 2, y: (mine[J.lHip].y + mine[J.rHip].y) / 2 };
  }
  if (!anchor) return null;
  const hips = { x: (screen[J.lHip].x + screen[J.rHip].x) / 2, y: (screen[J.lHip].y + screen[J.rHip].y) / 2 };
  const dx = anchor.x - hips.x * scale + (camera.x ?? 0) / 100 * track.aspect;
  const dy = anchor.y - hips.y * scale + (camera.y ?? 0) / 100;
  return screen.map((point) => ({ x: point.x * scale + dx, y: point.y * scale + dy, ok: true }));
}

/** Readouts for a reference pose projected into this clip's view (hip-centered, so no dip or shift). */
function projectedMetrics(points, bodyHeight) {
  const pose = points.map((point) => ({ ...point, ok: true }));
  const result = metricsAt({ image: [pose], segment: [0], bodyHeight }, 0, 0);
  const reason = "The reference motion is centered on the hips, so it has no dip or shift.";
  for (const key of ["dip", "shift", "footShift"]) result[key] = { value: null, reason };
  return result;
}

export function createMotion(context) {
  const { api, report, message, video, overlay, root } = context;
  const get = (id) => root.querySelector(`#vr-${id}`);
  const state = {
    item: null, analysis: null, track: null, body: null, corrections: [], shots: [], match: null,
    rows: [], reference: null, refSeries: null, version: null, running: null, tool: null, loadVersion: 0,
    keys: null, scoreTab: "shot1", focus: null, compare: null,
  };
  let avatar = null;
  let avatarLoading = null;
  const versionCache = new Map();

  const draft = () => context.draft();
  const phases = () => draft()?.phases || {};
  const camera = () => draft()?.camera || {};

  // ---------- Loading ----------

  async function load(item) {
    const version = ++state.loadVersion;
    Object.assign(state, {
      item, analysis: null, track: null, body: null, corrections: [], shots: [], match: null,
      rows: [], reference: null, refSeries: null, version: null, tool: null, keys: null, focus: null, ranking: null,
    });
    renderPanel();
    const [analysis, corrections, shots] = await Promise.all([
      api(`${ENDPOINT}/${item.id}/analyses/latest`).catch(() => null),
      api(`${ENDPOINT}/${item.id}/corrections`).then((data) => data.corrections).catch(() => []),
      api(`${ENDPOINT}/${item.id}/shots`).then((data) => data.shots).catch(() => []),
    ]);
    if (version !== state.loadVersion) return;
    Object.assign(state, { analysis, corrections, shots });
    applyDetectedShots();
    rebuild();
    await loadReference();
  }

  function applyDetectedShots() {
    const current = draft();
    if (!current || Number.isFinite(current.phases?.shot1)) return;
    const pair = suggestShots(state.shots);
    if (!pair) return;
    current.phases = { ...(current.phases || {}), shot1: pair[0], shot2: pair[1] };
    current.phase_source = { ...(current.phase_source || {}), shot1: "audio", shot2: "audio" };
    context.scheduleSave();
  }

  function rebuild() {
    if (!state.analysis) {
      state.track = null;
      renderPanel();
      return;
    }
    state.track = prepareTrack(state.analysis, state.corrections);
    const take = prepareTake(state.track, phases());
    if (take.mountFromPose) {
      const current = draft();
      current.phases = { ...(current.phases || {}), mount: take.marks.mount };
      current.phase_source = { ...(current.phase_source || {}), mount: "pose" };
      context.scheduleSave();
    }
    const setup = take.setup;
    state.body = take.body;
    state.setup = setup;
    state.match = matchView(state.track, state.body);
    state.rows = state.track.times.map((_, index) => metricsAt(state.track, index, setup));
    const cam = camera();
    // Show the overlay right away when the view can be matched and the user has not set one.
    if (state.match && state.match.quality !== "poor" && !cam.matched && !cam.locked) {
      Object.assign(cam, { azimuth: state.match.azimuth, tilt: state.match.tilt, matched: true });
      context.renderCamera?.();
      context.scheduleSave();
    }
    state.refSeries = null;
    computeKeys();
    renderPanel();
  }

  function handedness() {
    return state.item?.details?.handedness || "right";
  }

  function referenceHandedness() {
    const ref = state.reference;
    if (ref?.kind === "version") return ref.data.data.handedness || "right";
    return ref?.item?.details?.handedness || "right";
  }

  /** Key positions for this clip and the reference, and the scorecard comparing them. */
  function computeKeys() {
    state.keys = null;
    if (!state.track || !state.body) return;
    const mine = trackKeys(state.track, state.body, phases(), state.setup, handedness());
    const ref = state.reference;
    let reference = null;
    let ranges = {};
    try {
      if (ref?.kind === "version") {
        reference = compositeKeys(ref.data.data, referenceHandedness());
        ranges = takeRanges(ref.data.data.keys);
      } else if (ref?.kind === "clip" && ref.body) {
        reference = trackKeys(ref.track, ref.body, ref.phases, ref.setup, referenceHandedness());
      }
    } catch (error) {
      report(error);
    }
    state.keys = { mine, reference, ranges, card: scorecard(mine, reference, ranges) };
    saveKeyPositions(mine);
    void rankReferences();
  }

  /** Keep this clip's key-position values with its review so later clips can show the trend. */
  function saveKeyPositions(mine) {
    const current = draft();
    if (!current) return;
    const rounded = Object.fromEntries(Object.entries(mine).map(([position, values]) => [position,
      Object.fromEntries(Object.entries(values).map(([key, value]) => [key, value == null || !Number.isFinite(value) ? null : Math.round(value * 100) / 100]))]));
    if (JSON.stringify(current.key_positions || {}) === JSON.stringify(rounded)) return;
    current.key_positions = rounded;
    context.scheduleSave();
  }

  /** Your earlier clips' values for one measure at one position, oldest first. */
  function historyFor(position, key) {
    return (context.history?.() || [])
      .map((item) => ({ name: item.name, date: item.created_at.slice(0, 10), value: item.settings.key_positions?.[position]?.[key] }))
      .filter((entry) => entry.value != null);
  }

  /** Score this clip against every saved reference, best first ("which Elliott take is this closest to?"). */
  async function rankReferences() {
    const list = context.versions?.() || [];
    const mine = state.keys?.mine;
    const version = state.loadVersion;
    if (!mine || !list.length) {
      state.ranking = null;
      return;
    }
    const ranked = [];
    for (const entry of list) {
      let data = versionCache.get(entry.id);
      if (!data) {
        data = await api(`${ENDPOINT}/reference-versions/${entry.id}`).catch(() => null);
        if (data) versionCache.set(entry.id, data);
      }
      if (!data || version !== state.loadVersion) continue;
      const card = scorecard(mine, compositeKeys(data.data, data.data.handedness || "right"), takeRanges(data.data.keys));
      ranked.push({ id: entry.id, label: `${entry.name} v${entry.version}`, score: card.overall });
    }
    if (version !== state.loadVersion || state.keys?.mine !== mine) return;
    ranked.sort((a, b) => (b.score ?? -1) - (a.score ?? -1));
    state.ranking = ranked;
    renderRanking();
    // With nothing chosen to compare against, start from the closest reference (once per clip).
    const current = draft();
    if (current && !current.reference_version && !current.comparison && ranked[0]?.score != null && state.autoPicked !== state.item?.id) {
      state.autoPicked = state.item.id;
      context.useVersion?.(ranked[0].id);
      message(`Comparing with ${ranked[0].label}, the closest reference (score ${ranked[0].score}). Change it under Movement → Reference.`);
    }
  }

  function renderRanking() {
    const box = get("score-rank");
    const ranking = state.ranking;
    box.hidden = !ranking?.length;
    if (!ranking?.length) return;
    const current = draft()?.reference_version;
    const label = document.createElement("span");
    label.textContent = "Closest references:";
    const buttons = ranking.slice(0, 4).map((entry) => {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = `${entry.label.replace(/^[^·]+· /, "")} · ${entry.score ?? "—"}`;
      button.title = `Score ${entry.score ?? "—"} against ${entry.label}`;
      button.setAttribute("aria-pressed", String(entry.id === current));
      button.addEventListener("click", () => context.useVersion?.(entry.id));
      return button;
    });
    box.replaceChildren(label, ...buttons);
  }

  /** Turning the opposite way from the reference usually means a different station or pair. */
  function directionWarning() {
    const mine = state.keys?.mine;
    const ref = state.keys?.reference;
    if (!mine || !ref) return "";
    const opposite = (a, b) => a != null && b != null && Math.abs(a) > 5 && Math.abs(b) > 5 && Math.sign(a) !== Math.sign(b);
    const checks = [
      [mine.shot1?.shoulderTurn, ref.shot1?.shoulderTurn],
      [mine.swing?.shoulderTurn, ref.swing?.shoulderTurn],
      [mine.shot1?.hipTurn, ref.shot1?.hipTurn],
    ];
    if (!checks.some(([a, b]) => opposite(a, b))) return "";
    return "You turn the opposite way from this reference, which usually means a different station or pair. Compare with a reference for the same station and pair.";
  }

  /** Live 3D measures at a moment of this clip and of the reference. */
  function liveAngles(time, index) {
    if (!state.body || index < 0 || !state.body.poses[index]) return null;
    const marks = phases();
    const setupPose = state.body.poses[state.setup];
    const baseAt = Number.isFinite(marks.mount) ? marks.mount : marks.shot1;
    const baseIndex = Number.isFinite(baseAt) ? frameAt(state.track, baseAt) : -1;
    const image = state.track.image[index];
    const mine = anglesAt(state.body.poses[index], {
      seen: (joint) => Boolean(image?.[joint]?.ok), setup: setupPose,
      base: baseIndex >= 0 ? state.body.poses[baseIndex] : null, handedness: handedness(),
    });
    let reference = null;
    const ref = state.reference;
    const tRef = ref ? referenceTime(time) : null;
    if (tRef != null && ref.kind === "version") {
      const data = ref.data.data;
      const sample = compositeSampler(data);
      let setupAt = rawSetupTime(data.anchors);
      if (setupAt != null) setupAt = Math.max(setupAt, data.frames[0].t);
      const now = sample(tRef);
      const setup = setupAt == null ? null : sample(setupAt);
      const base = sample(Number.isFinite(data.anchors.mount) ? data.anchors.mount : data.anchors.shot1);
      if (now) reference = anglesAt(now.pose, { seen: now.seen, setup: setup?.pose, base: base?.pose, handedness: referenceHandedness() });
    } else if (tRef != null && ref.kind === "clip" && ref.body) {
      const sample = trackSampler(ref.track, ref.body);
      const now = sample(tRef);
      const setup = ref.body.poses[ref.setup];
      const baseAt = Number.isFinite(ref.phases.mount) ? ref.phases.mount : ref.phases.shot1;
      const base = Number.isFinite(baseAt) ? sample(baseAt)?.pose : null;
      if (now) reference = anglesAt(now.pose, { seen: now.seen, setup, base, handedness: referenceHandedness() });
    }
    return { mine, reference };
  }

  /** Load a clip's latest analysis as a comparable take: track, 3D body, setup frame and phase marks. */
  async function loadClip(other) {
    const analysis = await api(`${ENDPOINT}/${other.id}/analyses/latest`).catch(() => null);
    if (!analysis) return null;
    const track = prepareTrack(analysis);
    const take = prepareTake(track, await marksFor(api, other));
    const { setup, body } = take;
    return {
      kind: "clip", item: other, track, body, setup, phases: { ...take.marks, fromAudio: take.marks.fromAudio }, label: other.name,
      height: (other.details?.height_cm || 180) / 100, match: matchView(track, body),
    };
  }

  async function loadReference() {
    const current = draft();
    const item = state.item;
    const version = state.loadVersion;
    state.reference = null;
    state.refSeries = null;
    state.compare = null;
    try {
      const other = context.comparison();
      const clip = other ? await loadClip(other) : null;
      if (version !== state.loadVersion || context.comparison()?.id !== other?.id) return;
      state.compare = clip;
      if (current?.reference_version) {
        const data = await api(`${ENDPOINT}/reference-versions/${current.reference_version}`);
        if (version !== state.loadVersion) return;
        state.reference = { kind: "version", data, label: `${data.name} v${data.version}`, height: (data.height_cm || 180) / 100 };
      } else state.reference = clip;
      // Compare clips line up on Shot 1 by default, so the two videos show the same moment.
      const mine = phases().shot1;
      if (clip && Number.isFinite(mine) && Number.isFinite(clip.phases.shot1) && current.comparison_origin == null) {
        context.setAlignment?.(mine, clip.phases.shot1);
      }
    } catch (error) {
      report(error);
    }
    if (item === state.item) {
      computeKeys();
      renderPanel();
      context.redraw();
    }
  }

  // ---------- Compare: posture lines on both clips ----------

  /** 3D measures for one frame of a take ({track, body, setup, phases}). */
  function clipAngles(clip, index, hand) {
    if (!clip?.body || index < 0 || !clip.body.poses[index]) return null;
    const marks = clip.phases || {};
    const baseAt = Number.isFinite(marks.mount) ? marks.mount : marks.shot1;
    const baseIndex = Number.isFinite(baseAt) ? frameAt(clip.track, baseAt) : -1;
    const image = clip.track.image[index];
    return anglesAt(clip.body.poses[index], {
      seen: (joint) => Boolean(image?.[joint]?.ok), setup: clip.body.poses[clip.setup],
      base: baseIndex >= 0 ? clip.body.poses[baseIndex] : null, handedness: hand,
    });
  }

  const POSTURE_ROWS = [
    { key: "spine", label: "Spine lean", color: "#ffd34d" },
    { key: "shoulderTurn", label: "Shoulder turn", color: "#5fd4ff" },
    { key: "hipTurn", label: "Hip turn", color: "#5fd4ff" },
    { key: "frontKnee", label: "Front knee", color: "#c792ff" },
    { key: "stance", label: "Feet apart", color: "#ffd34d" },
    { key: "headLift", label: "Head drop", color: "#ffffff", mounted: true },
  ];

  function postureJoints(hand) {
    const right = hand !== "left";
    return {
      lShoulder: J.lShoulder, rShoulder: J.rShoulder, lHip: J.lHip, rHip: J.rHip, nose: J.nose,
      knee: right ? [J.lHip, J.lKnee, J.lAnkle] : [J.rHip, J.rKnee, J.rAnkle], heels: [J.lHeel, J.rHeel],
    };
  }

  function postureValue(key, value, heightCm) {
    if (value == null) return "—";
    if (key === "stance") return `${Math.round(stanceCm(value, heightCm))} cm`;
    const measure = ANGLE[key];
    return measure.unit === "°" ? `${fmt(Math.round(value) || 0, 0)}°` : `${fmt(value, measure.digits)}%`;
  }

  /** Plain words for a gap: "12 cm wider", "5° more lean", or "about the same". */
  function gapWords(key, mine, theirs, myHeight, theirHeight) {
    if (mine == null || theirs == null) return { text: "—", tone: "plain" };
    const close = Math.abs(mine - theirs) <= ANGLE[key].tolerance;
    if (key === "stance") {
      const cm = Math.round(stanceCm(mine, myHeight) - stanceCm(theirs, theirHeight));
      return { text: close || !cm ? "About the same" : `${Math.abs(cm)} cm ${cm > 0 ? "wider" : "narrower"}`, tone: close ? "good" : "off" };
    }
    const d = mine - theirs;
    const unit = ANGLE[key].unit === "°" ? "°" : "%";
    const size = unit === "°" ? Math.round(Math.abs(d)) : Math.abs(d).toFixed(1);
    const words = {
      spine: d > 0 ? "more lean forward" : "more upright",
      shoulderTurn: "turn difference",
      hipTurn: "turn difference",
      frontKnee: d > 0 ? "more bend" : "straighter",
      headLift: d < 0 ? "lower — head still dropping" : "higher",
    }[key];
    return { text: close ? "About the same" : `${size}${unit} ${words}`, tone: close ? "good" : "off" };
  }

  function momentName(time) {
    const marks = phases();
    const names = { ready: "Ready", mount: "Mount", shot1: "Shot 1", shot2: "Shot 2", finish: "Finish" };
    let best = null;
    for (const [key, at] of Object.entries(marks)) {
      if (!names[key] || !Number.isFinite(at)) continue;
      if (Math.abs(at - time) <= 0.05 && (!best || Math.abs(at - time) < best.gap)) best = { key, gap: Math.abs(at - time) };
    }
    return best ? `At ${names[best.key]}` : `At ${time.toFixed(2)} s`;
  }

  function clipTitle(item) {
    const d = item?.details || {};
    const who = d.athlete || item?.name || "Clip";
    const where = [d.station ? `St ${d.station}` : "", d.house ? `${d.house} pair` : ""].filter(Boolean).join(" ");
    return [who, where].filter(Boolean).join(" · ");
  }

  /** The numbers for both clips at this moment, in one table under the two videos. */
  function renderCompareTable({ time, mine, theirs, mounted, clip, theirHeight }) {
    const box = get("compare-strip");
    box.hidden = !state.track;
    if (box.hidden) return;
    const myName = state.item?.details?.athlete?.split(" ")[0] || "This clip";
    const theirName = clip?.item.details?.athlete || clip?.item.name || "Comparison";
    const mineStation = state.item?.details?.station;
    const theirStation = clip?.item.details?.station;
    const other = mineStation && theirStation && mineStation !== theirStation
      ? ` — different station, so turn angles will differ; Station ${mineStation} is the fair comparison` : "";
    get("compare-strip-head").textContent = `${momentName(time)} · ${clipTitle(state.item)} vs ${clip ? clipTitle(clip.item) : "choose a clip"}${other}`;
    get("compare-strip-mine").textContent = myName;
    get("compare-strip-theirs").textContent = theirName;
    const rows = POSTURE_ROWS.filter((row) => !row.mounted || mounted).map((row) => {
      const a = mine?.[row.key]?.value ?? null;
      const b = theirs?.[row.key]?.value ?? null;
      const gap = gapWords(row.key, a, b, myHeightCm(), theirHeight);
      const tr = document.createElement("tr");
      const name = document.createElement("th");
      name.scope = "row";
      const swatch = document.createElement("span");
      swatch.className = "vr-swatch";
      swatch.style.background = row.color;
      name.append(swatch, row.label);
      const cells = [postureValue(row.key, a, myHeightCm()), postureValue(row.key, b, theirHeight)].map((text) => {
        const td = document.createElement("td");
        td.textContent = text;
        return td;
      });
      const verdict = document.createElement("td");
      verdict.className = `vr-gap vr-gap-${gap.tone}`;
      verdict.textContent = gap.text;
      tr.append(name, ...cells, verdict);
      return tr;
    });
    get("compare-strip-rows").replaceChildren(...rows);
  }

  function drawCompare(time) {
    const display = draft().display || {};
    const lines = display.angles !== false;
    const mineIndex = state.track ? frameAt(state.track, time) : -1;
    const clip = state.compare;
    const refVideo = get("reference-video");
    const refIndex = clip ? frameAt(clip.track, refVideo.currentTime || 0) : -1;
    const myClip = { track: state.track, body: state.body, setup: state.setup, phases: phases() };
    const mine = clipAngles(myClip, mineIndex, handedness());
    const theirs = clipAngles(clip, refIndex, clip?.item?.details?.handedness || "right");
    const marks = phases();
    const mounted = Number.isFinite(marks.mount) ? time >= marks.mount : Number.isFinite(marks.shot1) && time >= marks.shot1 - 0.4;
    const theirHeight = (clip?.height || 1.8) * 100;
    if (state.track && mineIndex >= 0) {
      drawPosture(overlay, video, { pose: state.track.image[mineIndex], aspect: state.track.aspect, joints: postureJoints(handedness()), lines });
    } else overlay.getContext("2d").clearRect(0, 0, overlay.width, overlay.height);
    const refCanvas = get("reference-overlay");
    if (clip && refIndex >= 0) {
      drawPosture(refCanvas, refVideo, {
        pose: clip.track.image[refIndex], aspect: clip.track.aspect, joints: postureJoints(clip.item.details?.handedness || "right"), lines,
      });
    } else refCanvas.getContext("2d").clearRect(0, 0, refCanvas.width, refCanvas.height);
    renderCompareTable({ time, mine, theirs, mounted, clip, theirHeight });
    const note = !state.track ? "Analyze this clip to draw posture lines."
      : context.comparison() && !clip ? "Analyze the comparison clip to draw its posture lines." : "";
    get("stage-note").textContent = note;
    get("stage-note").hidden = !note;
  }

  // ---------- Time mapping ----------

  /** Reference time for a time in this clip: by shared phases, else by the comparison alignment. */
  function referenceTime(t) {
    const ref = state.reference;
    if (!ref) return null;
    if (ref.kind === "version") return warpTime(t, phases(), ref.data.data.anchors);
    const byPhase = warpTime(t, phases(), ref.phases);
    if (byPhase != null) return byPhase;
    const current = draft();
    const origin = current.comparison_origin ?? 0;
    const anchor = current.comparison_anchor ?? 0;
    return pairedTime(t, origin, anchor);
  }

  function referencePose(t) {
    const ref = state.reference;
    const tRef = referenceTime(t);
    if (tRef == null) return null;
    if (ref.kind === "version") {
      const sample = compositeAt(ref.data.data, tRef);
      return sample ? { pose: sample.pose, spread: sample.spread, count: sample.count, time: tRef } : null;
    }
    const index = frameAt(ref.track, tRef);
    if (index < 0 || !ref.body?.poses[index]) return null;
    return { pose: ref.body.poses[index], index, time: tRef };
  }

  function referenceMetrics(t, mine) {
    const ref = state.reference;
    if (!ref) return null;
    const sample = referencePose(t);
    if (!sample) return null;
    if (ref.kind === "clip") return metricsAt(ref.track, sample.index, ref.setup);
    const points = placeReference(sample.pose, { ...camera(), x: 0, y: 0, zoom: 100 }, mine, state.track)
      || placeReference(sample.pose, { ...camera(), x: 0, y: 0, zoom: 100 }, state.track.image[state.setup], state.track);
    return points ? projectedMetrics(points, state.track.bodyHeight) : null;
  }

  function buildRefSeries() {
    if (!state.track || !state.reference) return null;
    const key = `${camera().azimuth}|${camera().tilt}|${JSON.stringify(phases())}|${draft().comparison_origin}|${draft().comparison_anchor}`;
    if (state.refSeries?.key === key) return state.refSeries.rows;
    const rows = state.track.times.map((t, index) => referenceMetrics(t, state.track.image[index]));
    state.refSeries = { key, rows };
    return rows;
  }

  // ---------- Rendering per frame ----------

  function viewMismatch() {
    const ref = state.reference;
    if (ref?.kind !== "clip" || !state.match || !ref.match) return null;
    const difference = Math.abs(((state.match.azimuth - ref.match.azimuth + 540) % 360) - 180);
    if (difference <= 30) return null;
    return `Views differ by about ${Math.round(difference)}°, so image-plane readouts are not directly comparable.`;
  }

  function render(time) {
    const mode = draft()?.mode;
    const index = state.track ? frameAt(state.track, time) : -1;
    const mine = index >= 0 ? state.track.image[index] : null;
    if (mode === "overlay") drawLandmarks(time, mine);
    if (mode === "mannequin") drawAvatar(time, index);
    if (mode === "side") drawCompare(time);
    renderReadouts(time, index);
  }

  function drawLandmarks(time, mine) {
    if (state.track && root.classList.contains("vr-simple")) {
      drawPosture(overlay, video, { pose: mine, aspect: state.track.aspect, joints: postureJoints(handedness()) });
      get("stage-note").textContent = mine ? "" : "No pose at this moment.";
      get("stage-note").hidden = Boolean(mine);
      return;
    }
    if (!state.track) {
      overlay.getContext("2d").clearRect(0, 0, overlay.width, overlay.height);
      get("stage-note").textContent = state.analysis === null ? "Analyze this clip to see tracked landmarks." : "";
      get("stage-note").hidden = !get("stage-note").textContent;
      return;
    }
    const display = draft().display || {};
    const sample = state.reference && display.reference !== false ? referencePose(time) : null;
    const cam = camera();
    const points = sample ? placeReference(sample.pose, cam, mine, state.track) : null;
    const selected = METRIC[draft().metric];
    const legend = [];
    if (display.observed !== false) legend.push({ label: `Tracked · ${state.item.name}`, color: COLORS.observed });
    if (points) {
      const approximate = state.match?.quality !== "matched" ? " (approximate view)" : "";
      legend.push({ label: `Reference · ${state.reference.label}${approximate}`, color: COLORS.reference, dashed: true });
    }
    const focus = state.focus ? measureJoints(ANGLE[state.focus] || {}, handedness()) : null;
    const index = frameAt(state.track, time);
    drawOverlay(overlay, video, {
      mine, reference: points, aspect: state.track.aspect, highlight: focus || selected?.joints || [],
      opacity: (cam.opacity ?? 65) / 100, show: display, legend: display.labels === false ? [] : legend,
      angles: display.angles === false || !mine ? [] : angleLabels(time, index, mine),
    });
    const notes = [];
    if (!mine) notes.push("No pose at this moment.");
    else if (sample && !points) notes.push("The hips are hidden here, so the reference trace has nothing to anchor to.");
    if (state.reference && !sample) notes.push("The reference has no pose at this moment.");
    if (state.reference && state.match?.quality === "poor") notes.push("The camera view could not be matched: compare side by side instead.");
    get("stage-note").textContent = notes.join(" ");
    get("stage-note").hidden = !notes.length;
  }

  /** Golf-style angle chips on the video: 3D values, with the reference value and a color for how close. */
  function angleLabels(time, index, mine) {
    const live = liveAngles(time, index);
    if (!live) return [];
    const side = handedness() === "left" ? { knee: J.rKnee } : { knee: J.lKnee };
    const refName = state.reference ? referenceName() : "";
    const chip = (key, anchor, extra = {}) => {
      const measure = ANGLE[key];
      const value = live.mine[key]?.value;
      if (value == null || !anchor) return null;
      const ref = live.reference?.[key]?.value;
      const unit = measure.unit === "°" ? "°" : measure.unit === "% height" ? "%" : measure.unit;
      const text = key === "stance"
        ? (v, height = myHeightCm()) => `${Math.round(stanceCm(v, height))} cm`
        : (v) => `${measure.unit === "°" ? String(Math.round(v)).replace("-", "−") : fmt(v, measure.digits)}${unit}`;
      const close = ref == null ? null : Math.abs(value - ref) <= measure.tolerance;
      return {
        anchor, ...extra,
        text: `${key === "stance" ? "Feet" : measure.label.replace(" flex", "").replace("Front ", "")} ${text(value)}${ref != null ? ` · ${refName} ${text(ref, referenceHeightCm())}` : ""}`,
        tone: close == null ? "plain" : close ? "good" : "off",
        focus: state.focus === key,
      };
    };
    const hips = visible(mine, J.lHip, J.rHip) ? { x: (mine[J.lHip].x + mine[J.rHip].x) / 2, y: (mine[J.lHip].y + mine[J.rHip].y) / 2 } : null;
    const shoulders = visible(mine, J.lShoulder, J.rShoulder) ? { x: (mine[J.lShoulder].x + mine[J.rShoulder].x) / 2, y: (mine[J.lShoulder].y + mine[J.rShoulder].y) / 2 } : null;
    const marks = phases();
    const mounted = Number.isFinite(marks.mount) ? time >= marks.mount : Number.isFinite(marks.shot1) && time >= marks.shot1 - 0.4;
    return [
      chip("spine", hips, shoulders ? { guide: { from: hips, to: shoulders } } : {}),
      chip("shoulderTurn", shoulders),
      chip("frontKnee", mine[side.knee]?.ok ? mine[side.knee] : null),
      mounted ? chip("headLift", mine[J.nose]?.ok ? mine[J.nose] : null) : null,
      visible(mine, J.lHeel, J.rHeel)
        ? chip("stance", { x: (mine[J.lHeel].x + mine[J.rHeel].x) / 2, y: Math.min(mine[J.lHeel].y, mine[J.rHeel].y) - 0.09 },
          { line: { from: mine[J.lHeel], to: mine[J.rHeel] } })
        : null,
    ].filter(Boolean);
  }

  async function ensureAvatar() {
    if (avatar) return avatar;
    avatarLoading ??= import("./review-avatar.js?v=4").then(({ createAvatar }) => {
      avatar = createAvatar(get("avatar"));
      avatar.setView(camera().azimuth ?? 0, camera().tilt ?? 8);
      avatar.controls.addEventListener("end", () => {
        const view = avatar.getView();
        Object.assign(camera(), { azimuth: view.azimuth, tilt: Math.max(-30, Math.min(85, view.tilt)) });
        context.renderCamera?.({ skipAvatar: true });
        context.scheduleSave();
      });
      return avatar;
    }).catch((error) => {
      avatarLoading = null;
      report(new Error(`The 3D view could not start: ${error.message}`));
    });
    return avatarLoading;
  }

  /** Value tags for the 3D figures: the same 3D measures as the scorecard, colored by how close you are. */
  function avatarTags(time, index, haveMine, haveReference) {
    const live = haveMine ? liveAngles(time, index) : null;
    const marks = phases();
    const mounted = Number.isFinite(marks.mount) ? time >= marks.mount : Number.isFinite(marks.shot1) && time >= marks.shot1 - 0.4;
    const keys = ["spine", "shoulderTurn", "frontKnee", "stance", ...(mounted ? ["headLift"] : [])];
    const names = { spine: "Spine", shoulderTurn: "Shoulders", frontKnee: "Knee", stance: "Feet", headLift: "Head" };
    const text = (key, value, heightCm) => {
      if (value == null) return null;
      if (key === "stance") return `${names[key]} ${Math.round(stanceCm(value, heightCm))} cm`;
      const measure = ANGLE[key];
      return `${names[key]} ${measure.unit === "°" ? `${fmt(value, 0)}°` : `${fmt(value, measure.digits)}%`}`;
    };
    const out = { mine: [{ key: "name", text: myName() }], reference: [{ key: "name", text: referenceFullName() }] };
    for (const key of keys) {
      const mine = live?.mine?.[key]?.value ?? null;
      const theirs = live?.reference?.[key]?.value ?? null;
      const close = mine == null || theirs == null ? null : Math.abs(mine - theirs) <= ANGLE[key].tolerance;
      const tone = close == null ? "plain" : close ? "good" : "off";
      const a = text(key, mine, myHeightCm());
      const b = text(key, theirs, referenceHeightCm());
      if (a) out.mine.push({ key, text: a, tone });
      if (b && haveReference) out.reference.push({ key, text: b, tone: "ref" });
    }
    return out;
  }

  function drawAvatar(time, index) {
    if (!avatar) {
      void ensureAvatar().then(() => context.redraw());
      return;
    }
    const display = draft().display || {};
    const which = display.avatar || "both";
    const mine = which !== "reference" && index >= 0 ? state.body?.poses[index] : null;
    const sample = which !== "mine" && state.reference ? referencePose(time) : null;
    const pose = state.track && index >= 0 ? state.track.image[index] : null;
    const seen = pose ? Object.fromEntries(TRACKED.map((joint) => [joint, Boolean(pose[joint]?.ok)])) : null;
    const layout = display.layout || "side";
    const lines = display.lines !== false;
    const gun = display.gun !== false;
    avatar.update({
      mine, reference: sample?.pose || null,
      mineHeight: myHeightCm() / 100,
      referenceHeight: state.reference?.height || 1.8,
      visible: seen, guides: display.joints !== false && layout === "overlay",
      gun, lines, layout,
      handedness: handedness(), referenceHandedness: referenceHandedness(),
      tags: lines ? avatarTags(time, index, Boolean(mine), Boolean(sample)) : { mine: [], reference: [] },
    });
    for (const button of get("avatar-tools").querySelectorAll("[data-avatar]")) {
      const [field, value] = button.dataset.avatar.split(":");
      const on = value ? (display[field] || "side") === value : display[field] !== false;
      button.setAttribute("aria-pressed", String(on));
    }
    const key = [];
    const add = (color, text) => {
      const span = document.createElement("span");
      span.className = "vr-key";
      span.style.setProperty("--key", color);
      span.textContent = text;
      key.push(span);
    };
    if (mine) add("#c8ccc6", myName());
    if (sample) add("#ff9b54", referenceFullName());
    if (lines && (mine || sample)) {
      add("#ffd34d", "Spine vs vertical · heel to heel");
      add("#5fd4ff", "Shoulders, hips");
      add("#c792ff", "Front knee");
      if (mine && sample) add("#7cf29a", "Tag green: close to him · orange: off");
    }
    get("avatar-legend").replaceChildren(...key);
    get("avatar-legend").hidden = !key.length;
    const notes = [];
    if (!state.track) notes.push("Analyze this clip to animate the figure.");
    else if (!mine && which !== "reference") notes.push("No pose at this moment.");
    get("avatar-note").textContent = notes.join(" ");
  }

  function setAvatarView(azimuth, tilt) {
    avatar?.setView(azimuth, tilt);
  }

  // ---------- Panel ----------

  function renderPanel() {
    const panel = get("motion");
    if (!panel || !state.item) return;
    renderStatus();
    renderPhases();
    renderFocus();
    renderScore();
    renderCards();
    renderTools();
    context.redraw();
  }

  function renderStatus() {
    const status = get("motion-status");
    const button = get("analyze");
    const subject = get("pick-subject");
    if (state.running) {
      button.textContent = "Cancel analysis";
      subject.hidden = true;
      return;
    }
    button.textContent = state.analysis ? "Analyze again" : "Analyze movement";
    subject.hidden = !state.analysis;
    if (!state.analysis) {
      status.textContent = "Not analyzed yet. Analysis runs in this browser and is saved, so it only runs once.";
      return;
    }
    const a = state.analysis;
    const parts = [
      `${a.detected_count} of ${a.frame_count} frames have a pose`,
      a.multiple_count ? `more than one person in ${a.multiple_count} frames` : "",
      `${a.model_version}, ${a.created_at.slice(0, 16).replace("T", " ")}`,
    ].filter(Boolean);
    const cuts = state.track ? new Set([...state.track.segment].filter((value) => value >= 0)).size - 1 : 0;
    if (cuts > 0) parts.push(`${cuts} possible camera cut${cuts > 1 ? "s" : ""} or subject switch${cuts > 1 ? "es" : ""}`);
    status.textContent = parts.join(" · ") + ".";
    const match = state.match;
    get("match").textContent = match
      ? `Camera view: ${Math.round(match.azimuth)}° around, ${Math.round(match.tilt)}° up · fit error ${(match.error * 100).toFixed(1)}% of height over ${match.frames} frames (${match.quality}).`
      : "Camera view: not enough of the body is visible to match.";
    const errors = labelErrors();
    get("label-error").textContent = errors
      ? `Model vs your ${errors.count} hand-placed point${errors.count > 1 ? "s" : ""}: mean ${errors.mean.toFixed(1)}%, worst ${errors.worst.toFixed(1)}% of height (prototype target: within 5%).`
      : "";
  }

  /** Distance between the raw model landmark and each hand-placed point, as % of body height. */
  function labelErrors() {
    if (!state.analysis || !state.track?.bodyHeight) return null;
    const aspect = state.track.aspect;
    const distances = [];
    for (const correction of state.corrections) {
      if (correction.kind !== "joint") continue;
      const index = frameAt(state.track, correction.t_us / 1e6);
      const raw = state.analysis.frames[index]?.p?.[correction.joint];
      if (!raw) continue;
      distances.push(Math.hypot((raw[0] - correction.x) * aspect, raw[1] - correction.y) / state.track.bodyHeight * 100);
    }
    if (!distances.length) return null;
    return { count: distances.length, mean: distances.reduce((a, b) => a + b, 0) / distances.length, worst: Math.max(...distances) };
  }

  function renderPhases() {
    const bar = get("phases");
    const marks = phases();
    const source = draft()?.phase_source || {};
    const duration = Number.isFinite(video.duration) ? video.duration : 0;
    const nodes = PHASES.map(({ key, label }) => {
      const wrap = document.createElement("span");
      wrap.className = "vr-phase";
      const jump = document.createElement("button");
      jump.type = "button";
      jump.className = "vr-phase-jump";
      const value = marks[key];
      jump.textContent = Number.isFinite(value) ? `${label} ${clock(value)}` : `${label} —`;
      if (source[key] === "audio") jump.title = "Suggested from the gunshot sound. Mark it again to confirm.";
      if (source[key] === "pose") jump.title = "Suggested from the head dropping onto the stock. Mark it again to confirm.";
      jump.dataset.source = source[key] || "";
      jump.disabled = !Number.isFinite(value);
      jump.addEventListener("click", () => context.seek(value, { pause: true }));
      const mark = document.createElement("button");
      mark.type = "button";
      mark.className = "vr-phase-mark";
      mark.textContent = "Mark";
      mark.setAttribute("aria-label", `Mark ${label} at the current frame`);
      mark.addEventListener("click", () => {
        const current = draft();
        current.phases = { ...marks, [key]: Math.round(context.currentFrame() * 1e6) / 1e6 };
        current.phase_source = { ...source, [key]: "user" };
        context.scheduleSave();
        onPhasesChanged();
      });
      const clear = document.createElement("button");
      clear.type = "button";
      clear.className = "vr-phase-clear";
      clear.textContent = "×";
      clear.hidden = !Number.isFinite(value);
      clear.setAttribute("aria-label", `Clear ${label}`);
      clear.addEventListener("click", () => {
        const current = draft();
        const next = { ...marks };
        delete next[key];
        current.phases = next;
        const sources = { ...source };
        delete sources[key];
        current.phase_source = sources;
        context.scheduleSave();
        onPhasesChanged();
      });
      wrap.append(jump, mark, clear);
      return wrap;
    });
    bar.replaceChildren(...nodes);
    const ticks = get("phase-ticks");
    ticks.replaceChildren(...PHASES.filter(({ key }) => Number.isFinite(marks[key]) && duration).map(({ key, label }) => {
      const tick = document.createElement("span");
      tick.className = "vr-tick";
      tick.style.left = `${(marks[key] / duration) * 100}%`;
      tick.title = label;
      tick.textContent = label.replace("Shot ", "S");
      return tick;
    }));
    const shots = suggestShots(state.shots);
    get("shots-note").textContent = state.shots.length
      ? `Gunshots heard at ${state.shots.map((shot) => clock(shot)).join(", ")}${shots ? "" : " (no doubles pair found)"}.`
      : "";
  }

  function onPhasesChanged() {
    if (state.analysis) rebuild();
    else renderPhases();
  }

  // ---------- What to work on ----------

  /** The reference clip and its time for a phase, for side-by-side viewing. */
  function referenceMoment(at) {
    const ref = state.reference;
    if (!ref) return null;
    if (ref.kind === "clip") {
      const time = at === "setup" ? ref.track.times[ref.setup] : ref.phases[at];
      return Number.isFinite(time) ? { reviewId: ref.item.id, time } : null;
    }
    // Prefer the take that is open in Compare (the same station), then the composite's takes in order.
    const takes = [...(ref.data.takes || [])].sort((a, b) =>
      Number(b.review_id === state.compare?.item.id) - Number(a.review_id === state.compare?.item.id));
    for (const take of takes) {
      const marks = take.marks || {};
      const time = at === "setup" ? rawSetupTime(marks) : marks[at];
      if (Number.isFinite(time)) return { reviewId: take.review_id, time: Math.max(0, time) };
    }
    return null;
  }

  function renderFocus() {
    const box = get("focus");
    const keys = state.keys;
    box.hidden = !keys?.reference;
    if (!keys?.reference) return;
    const name = referenceName();
    const takes = state.reference?.kind === "version" ? state.reference.data.data.keys : null;
    const { issues, minor, strengths } = focusAreas({ mine: keys.mine, reference: keys.reference, ranges: keys.ranges, takes });
    get("focus-intro").textContent = issues.length
      ? `Your top ${Math.min(3, issues.length)} fix${issues.length === 1 ? "" : "es"}, most important first.`
      : `Nice: nothing stands out against ${name}. Keep doing what you're doing.`;
    const label = (key) => POSITIONS.find((position) => position.key === key)?.label || "Setup";
    const show = (value, measure, heightCm = myHeightCm()) => {
      if (value == null) return "—";
      if (measure.key === "stance") return `${Math.round(stanceCm(value, heightCm))} cm`;
      if (measure.unit === "s") return `${value.toFixed(2)} s`;
      return `${measure.unit === "°" ? Math.round(value) : fmt(value, measure.digits)}${measure.unit === "% height" ? "% of height" : measure.unit}`;
    };
    const where = (check, measure) => {
      if (check.position === "derived" || measure.unit === "s") return "";
      if (check.position === "swing") return " between shots";
      const at = label(check.position);
      return check.label?.endsWith("before") ? ` ${at}` : ` at ${at}`;
    };
    const items = issues.slice(0, 3).map((issue, index) => {
      const item = document.createElement("li");
      item.className = "vr-focus-item";
      const head = document.createElement("strong");
      head.className = "vr-focus-title";
      head.textContent = issue.title;
      const tip = document.createElement("p");
      tip.className = "vr-focus-try";
      tip.textContent = issue.do;
      const actions = document.createElement("div");
      actions.className = "vr-focus-actions";
      const at = issue.check.at;
      const mine = positionTime(at === "mount" ? "mount" : at);
      const moment = referenceMoment(at);
      const side = document.createElement("button");
      side.type = "button";
      side.className = "btn btn-primary";
      side.textContent = "Show me";
      side.title = `Your clip next to ${name} at this moment`;
      side.disabled = mine == null || !moment;
      side.addEventListener("click", () => {
        if (ANGLE[issue.check.measure]) state.focus = issue.check.measure;
        context.showSideBySide?.({ reviewId: moment.reviewId, mine, theirs: moment.time, label: at === "mount" ? "Mount" : label(at) });
      });
      // Numbers and the reason stay one tap away.
      const more = document.createElement("details");
      more.className = "vr-focus-why";
      const summary = document.createElement("summary");
      summary.textContent = "Details";
      const evidence = document.createElement("p");
      evidence.className = "vr-focus-evidence";
      const [low, high] = issue.range.map((value) => show(value, issue.measure, referenceHeightCm()));
      const spread = low !== high ? ` (his takes ${low} to ${high})` : "";
      evidence.textContent = `${issue.check.label || issue.measure.label}${where(issue.check, issue.measure)}: you ${show(issue.value, issue.measure)} · ${name} ${show(issue.reference, issue.measure, referenceHeightCm())}${spread}.`;
      const why = document.createElement("p");
      why.textContent = issue.why;
      const drill = document.createElement("p");
      drill.textContent = `Drill: ${issue.try}`;
      more.append(summary, evidence, why, drill);
      actions.append(side, more);
      const number = document.createElement("span");
      number.className = "vr-focus-number";
      number.textContent = String(index + 1);
      const body = document.createElement("div");
      body.append(head, tip, actions);
      item.append(number, body);
      return item;
    });
    get("focus-list").replaceChildren(...items);
    renderOtherDifferences({ issues, minor, strengths, name, label, show, where });
    const plain = { spine: "posture", sideBend: "balance", headLift: "head height", headStill: "head still", split: "timing between shots", mountTime: "mount timing", hipTurn: "hip turn", shoulderTurn: "shoulder turn", weight: "weight", stance: "stance" };
    const at = (entry) => (["setup", "shot1", "shot2"].includes(entry.check.position) ? ` at ${label(entry.check.position)}` : "");
    const goodWords = [...new Set(strengths.map((entry) => `${plain[entry.check.measure] || entry.measure.label.toLowerCase()}${at(entry)}`))];
    get("focus-good").textContent = goodWords.length ? `Already like ${name}: ${goodWords.slice(0, 5).join(", ")}.` : "";
  }

  /**
   * Every other difference, smallest list first: findings past the top 3, smaller ones (outside his
   * range by less than a tolerance), and any scorecard measure under 90 that no finding covers.
   */
  /** A plain instruction for a scorecard measure, from which way you differ. */
  function measureAdvice(key, mine, theirs) {
    if (mine == null || theirs == null) return null;
    const up = mine > theirs;
    const bigger = Math.abs(mine) > Math.abs(theirs);
    return {
      weight: up ? "Keep a little more weight on your back foot." : "Shift your weight forward: hips more over your front foot.",
      stance: up ? "Bring your feet a little closer together." : "Widen your feet a little.",
      spine: up ? "Stand a little taller." : "Lean slightly more forward from the hips.",
      sideBend: "Keep your shoulders level side to side.",
      frontKnee: up ? "Straighten your front knee a little." : "Soften your front knee a little.",
      backKnee: up ? "Straighten your back knee a little." : "Soften your back knee a little.",
      hipTurn: bigger ? "Turn your hips a little less here." : "Turn your hips a little more here.",
      shoulderTurn: bigger ? "Turn your shoulders a little less here." : "Turn your shoulders a little more here.",
      separation: "Turn your hips and shoulders together as one unit.",
      headLift: up ? "Keep your head a little lower on the stock." : "Don't push your head down as far onto the stock.",
    }[key] || null;
  }

  function renderOtherDifferences({ issues, minor, strengths, name, label, show, where }) {
    const covered = new Set([...issues, ...minor, ...strengths]
      .filter((entry) => entry.check.position !== "derived")
      .map((entry) => `${entry.check.position}.${entry.check.measure}`));
    const rows = [];
    for (const issue of [...issues.slice(3), ...minor]) {
      rows.push({
        title: issue.title, size: Math.abs(issue.gap) >= 1 ? "Big" : "Small", do: issue.do,
        numbers: `you ${show(issue.value, issue.measure)} · ${name} ${show(issue.reference, issue.measure, referenceHeightCm())}`,
        at: issue.check.at,
      });
    }
    for (const [position, list] of Object.entries(state.keys?.card?.rows || {})) {
      for (const row of list) {
        if (row.score == null || row.score >= 90 || covered.has(`${position}.${row.key}`)) continue;
        const at = position === "swing" ? "shot2" : position;
        const place = position === "swing" ? "between shots" : `at ${label(position)}`;
        rows.push({
          title: `${row.measure.label} ${place}`, size: row.score < 75 ? "Big" : "Small",
          do: measureAdvice(row.key, row.value, row.reference) || `Watch it next to ${name} and match his ${row.measure.label.toLowerCase()}.`,
          numbers: `you ${show(row.value, row.measure)} · ${name} ${show(row.reference, row.measure, referenceHeightCm())}`,
          at,
        });
      }
    }
    rows.sort((a, b) => (a.size === b.size ? 0 : a.size === "Big" ? -1 : 1));
    const box = get("focus-more");
    box.hidden = !rows.length;
    get("focus-more-title").textContent = `Other differences (${rows.length})`;
    get("focus-more-list").replaceChildren(...rows.map((row) => {
      const li = document.createElement("li");
      const tag = document.createElement("span");
      tag.className = `vr-diff-size vr-diff-${row.size.toLowerCase()}`;
      tag.textContent = row.size;
      const text = document.createElement("div");
      const title = document.createElement("strong");
      title.textContent = row.title;
      const line = document.createElement("span");
      line.textContent = ` — ${row.do} `;
      const numbers = document.createElement("small");
      numbers.textContent = `(${row.numbers})`;
      text.append(title, line, numbers);
      const button = document.createElement("button");
      button.type = "button";
      button.className = "btn btn-ghost vr-diff-show";
      button.textContent = "Show me";
      const mine = positionTime(row.at === "mount" ? "mount" : row.at);
      const moment = referenceMoment(row.at);
      button.disabled = mine == null || !moment;
      button.addEventListener("click", () => context.showSideBySide?.({ reviewId: moment.reviewId, mine, theirs: moment.time, label: label(row.at) }));
      li.append(tag, text, button);
      return li;
    }));
  }

  // ---------- Key positions scorecard ----------

  /** Short name for labels: the athlete's last name, else "Ref". */
  function myHeightCm() {
    return state.item?.details?.height_cm || 175;
  }

  function referenceHeightCm() {
    return (state.reference?.height || 1.8) * 100;
  }

  function myName() {
    const athlete = state.item?.details?.athlete;
    return athlete || "This clip";
  }

  function referenceFullName() {
    const ref = state.reference;
    return ref?.data?.athlete || ref?.item?.details?.athlete || ref?.label || "Reference";
  }

  function referenceName() {
    const ref = state.reference;
    const athlete = ref?.data?.athlete || ref?.item?.details?.athlete;
    return athlete || "Reference";
  }

  function positionTime(key) {
    const marks = phases();
    if (key === "setup") return state.track?.times[state.setup] ?? null;
    if (key === "mount") return marks.mount ?? null;
    if (key === "swing") return marks.shot1 ?? null;
    return marks[key] ?? null;
  }

  function renderScore() {
    const box = get("score");
    const keys = state.keys;
    box.hidden = !keys;
    if (!keys) return;
    const ref = state.reference;
    const refName = ref ? referenceName() : "Reference";
    get("score-total").textContent = keys.card.overall ?? "—";
    get("score-total").dataset.tone = keys.card.overall == null ? "" : keys.card.overall >= 75 ? "good" : keys.card.overall >= 50 ? "ok" : "off";
    get("score-against").textContent = ref
      ? `vs ${ref.label} · ${keys.card.count} measure${keys.card.count === 1 ? "" : "s"}`
      : "Choose a reference to score against.";
    get("score-ref-head").textContent = refName;
    get("score-you-head").textContent = state.item?.details?.athlete?.split(" ")[0] || "You";
    const tabs = POSITIONS.map((position) => {
      const button = document.createElement("button");
      button.type = "button";
      button.role = "tab";
      button.textContent = position.label;
      button.setAttribute("aria-selected", String(state.scoreTab === position.key));
      button.addEventListener("click", () => {
        state.scoreTab = position.key;
        const at = positionTime(position.key);
        if (at != null) context.seek(at, { pause: true });
        renderScore();
      });
      return button;
    });
    get("score-tabs").replaceChildren(...tabs);
    const rows = keys.card.rows[state.scoreTab].map((row) => {
      const tr = document.createElement("tr");
      tr.dataset.tone = row.score == null ? "" : row.score >= 75 ? "good" : row.score >= 50 ? "ok" : "off";
      tr.classList.toggle("vr-score-focus", state.focus === row.key);
      const name = document.createElement("th");
      name.scope = "row";
      const button = document.createElement("button");
      button.type = "button";
      button.className = "vr-score-name";
      button.textContent = row.measure.label;
      button.title = row.measure.about;
      button.addEventListener("click", () => {
        state.focus = state.focus === row.key ? null : row.key;
        if (state.focus && ANGLE[row.key] && draft().mode !== "overlay" && draft().mode !== "mannequin") context.setMode("overlay");
        renderScore();
        context.redraw();
      });
      name.append(button);
      const unit = row.measure.unit === "% height" ? "%" : row.measure.unit;
      const value = (v) => (v == null ? "—" : `${row.measure.unit === "°" || row.measure.unit === "%" ? Math.round(v) : fmt(v, row.measure.digits)}${unit === "s" ? " s" : unit}`);
      const you = document.createElement("td");
      const theirs = document.createElement("td");
      theirs.textContent = value(row.reference);
      you.textContent = value(row.value);
      if (row.key === "stance") {
        const extra = (v, height) => (v == null ? "" : ` · ${Math.round(stanceCm(v, height))} cm`);
        you.textContent += extra(row.value, myHeightCm());
        theirs.textContent = value(row.reference) + extra(row.reference, referenceHeightCm());
      }
      if (row.value == null) you.title = "Hidden at this moment, or the phase is not marked.";
      const range = document.createElement("td");
      range.append(rangeBar(row, historyFor(state.scoreTab, row.key)));
      const points = document.createElement("td");
      points.className = "vr-score-points";
      points.textContent = row.score ?? "—";
      tr.append(name, you, theirs, range, points);
      return tr;
    });
    get("score-rows").replaceChildren(...rows);
    const warning = directionWarning();
    get("score-warn").textContent = warning;
    get("score-warn").hidden = !warning;
    renderRanking();
    const notes = [];
    const marks = phases();
    if (!Number.isFinite(marks.shot1) || !Number.isFinite(marks.shot2)) notes.push("Mark Shot 1 and Shot 2 to score the shots.");
    if (!Number.isFinite(marks.ready)) {
      notes.push(Number.isFinite(marks.mount)
        ? "Setup is taken just before Mount; mark Ready to choose it."
        : "Setup is estimated 1.5 s before Shot 1; mark Ready (or Mount) to choose it.");
    }
    if (ref?.kind === "version" && ref.data.kind === "composite" && ref.data.takes.length < 3) notes.push(`This reference averages only ${ref.data.takes.length} takes, so treat it as provisional.`);
    notes.push(`3D estimates from one camera, so they compare across camera angles but are not lab measurements.${ref ? ` A value inside ${refName}'s own range of takes scores 100; one tolerance away scores 75.` : ""} Tap a measure to highlight it on the video.`);
    get("score-note").textContent = notes.join(" ");
  }

  function rangeBar(row, history = []) {
    const bar = document.createElement("span");
    bar.className = "vr-range";
    const values = [row.value, row.reference, ...(row.range || []), ...history.map((entry) => entry.value)].filter((v) => v != null);
    if (!values.length) return bar;
    const pad = Math.max(row.measure.tolerance, (Math.max(...values) - Math.min(...values)) * 0.15);
    const low = Math.min(...values) - pad;
    const high = Math.max(...values) + pad;
    const at = (v) => `${((v - low) / (high - low)) * 100}%`;
    if (row.range) {
      const band = document.createElement("span");
      band.className = "vr-range-band";
      band.style.left = at(row.range[0]);
      band.style.width = `calc(${at(row.range[1])} - ${at(row.range[0])} + 3px)`;
      band.title = `Takes: ${row.range.map((v) => v.toFixed(1)).join(" to ")}`;
      bar.append(band);
    }
    for (const entry of history) {
      const mark = document.createElement("span");
      mark.className = "vr-range-past";
      mark.style.left = at(entry.value);
      mark.title = `${entry.name} (${entry.date}): ${entry.value.toFixed(1)}`;
      bar.append(mark);
    }
    if (history.length) bar.title = `Grey dots: your earlier clips (${history.length}).`;
    for (const [v, kind] of [[row.reference, "ref"], [row.value, "you"]]) {
      if (v == null) continue;
      const mark = document.createElement("span");
      mark.className = `vr-range-${kind}`;
      mark.style.left = at(v);
      bar.append(mark);
    }
    return bar;
  }

  function renderCards() {
    const grid = get("cards");
    if (!state.track) {
      grid.replaceChildren();
      get("cards-head").hidden = true;
      return;
    }
    get("cards-head").hidden = false;
    const setupAt = state.track.times[state.setup];
    get("cards-zero").textContent = `Zero at ${clock(setupAt)}${Number.isFinite(phases().ready) ? " (Ready)" : " (estimated setup — mark Ready to choose it)"}. Distances are % of nose-to-heel height.`;
    const ref = state.reference;
    const aligned = !ref ? "" : ref.kind === "version"
      ? (warpTime(0, phases(), ref.data.data.anchors) == null ? " Mark Shot 1 to line this clip up with the reference." : " Lined up by phase marks.")
      : (warpTime(0, phases(), ref.phases) != null
        ? ` Lined up by phase marks${ref.phases.fromAudio ? " (its shots heard in the audio)" : ""}.`
        : " Lined up by the comparison alignment.");
    get("cards-compare").textContent = state.reference
      ? `Compared with ${state.reference.label}${state.reference.kind === "version" ? ` (${state.reference.data.kind === "composite" ? `composite of ${state.reference.data.takes.length} takes` : "single take"}, projected into this view: illustrative)` : ""}.${aligned} ${viewMismatch() || ""}`
      : "Choose a reference or a comparison clip to compare.";
    const nodes = METRICS.map((metric) => {
      const card = document.createElement("button");
      card.type = "button";
      card.className = "vr-card";
      card.dataset.metric = metric.key;
      card.setAttribute("aria-pressed", String(draft().metric === metric.key));
      card.innerHTML = `
        <span class="vr-card-label"></span>
        <span class="vr-card-values"><strong class="vr-card-mine"></strong><span class="vr-card-ref"></span></span>
        <canvas class="vr-card-chart" aria-hidden="true"></canvas>
        <span class="vr-card-reason"></span>
        <span class="vr-card-about"></span>`;
      card.querySelector(".vr-card-label").textContent = `${metric.label} · ${metric.unit}`;
      card.querySelector(".vr-card-about").textContent = `${metric.about} Uses ${metric.joints.map((joint) => JOINT_NAMES[joint]).join(", ")}.`;
      card.addEventListener("click", (event) => {
        const chart = card.querySelector(".vr-card-chart");
        if (event.target === chart && Number.isFinite(video.duration)) {
          const box = chart.getBoundingClientRect();
          context.seek(((event.clientX - box.left) / box.width) * video.duration, { pause: true });
          return;
        }
        draft().metric = draft().metric === metric.key ? null : metric.key;
        context.scheduleSave();
        for (const other of grid.querySelectorAll(".vr-card")) {
          other.setAttribute("aria-pressed", String(draft().metric === other.dataset.metric));
        }
        context.redraw();
      });
      return card;
    });
    grid.replaceChildren(...nodes);
  }

  function renderReadouts(time, index) {
    const grid = get("cards");
    if (!state.track || !grid.children.length) return;
    const now = index >= 0 ? state.rows[index] : null;
    const refRows = buildRefSeries();
    const refNow = refRows && index >= 0 ? refRows[index] : (state.reference ? referenceMetrics(time, null) : null);
    const duration = Number.isFinite(video.duration) ? video.duration : state.track.times.at(-1);
    const mismatch = viewMismatch();
    for (const card of grid.children) {
      const metric = METRIC[card.dataset.metric];
      const mine = now?.[metric.key];
      const ref = refNow?.[metric.key];
      card.querySelector(".vr-card-mine").textContent = mine?.value != null ? `${fmt(mine.value, metric.digits)}` : "—";
      const refText = state.reference
        ? ref?.value != null
          ? `ref ${fmt(ref.value, metric.digits)}${mine?.value != null ? ` · Δ ${fmt(mine.value - ref.value, metric.digits)}` : ""}`
          : "ref —"
        : "";
      card.querySelector(".vr-card-ref").textContent = refText;
      const reasons = [];
      if (!mine || mine.value == null) reasons.push(mine?.reason || "No pose at this moment.");
      if (mine?.flag) reasons.push(mine.flag);
      if (mine?.note) reasons.push(mine.note);
      if (state.reference && ref?.value == null && ref?.reason && !reasons.includes(ref.reason)) reasons.push(`Reference: ${ref.reason}`);
      if (mismatch && ref?.value != null) reasons.push(mismatch);
      card.querySelector(".vr-card-reason").textContent = reasons.join(" ");
      card.classList.toggle("vr-card-off", mine?.value == null);
      drawSeries(card.querySelector(".vr-card-chart"), {
        mine: state.rows.map((row, i) => ({ t: state.track.times[i], value: row[metric.key]?.value ?? null })),
        reference: refRows ? refRows.map((row, i) => ({ t: state.track.times[i], value: row?.[metric.key]?.value ?? null })) : null,
        duration, time,
      });
    }
  }

  // ---------- Corrections and subject ----------

  function renderTools() {
    const select = get("fix-joint");
    if (!select.options.length) {
      select.append(...TRACKED.map((joint) => new Option(JOINT_NAMES[joint], joint)));
    }
    get("fix-tools").hidden = !state.analysis;
    get("fix-hint").textContent = state.tool === "joint"
      ? `Click where the ${JOINT_NAMES[select.value].toLowerCase()} is in this frame.`
      : state.tool === "subject" ? "Click the shooter in the video." : "";
    overlay.classList.toggle("vr-picking", Boolean(state.tool));
  }

  async function addCorrection(body) {
    const saved = await api(`${ENDPOINT}/${state.item.id}/corrections`, { method: "POST", body: JSON.stringify(body) });
    state.corrections = state.corrections.filter((entry) =>
      !(body.kind === "subject" ? entry.kind === "subject" : entry.t_us === saved.t_us && entry.joint === saved.joint));
    state.corrections.push(saved);
    return saved;
  }

  /** Clicks on the overlay while a tool is active. Returns true when handled. */
  async function handleOverlayClick(event) {
    if (!state.tool) return false;
    const point = eventToImage(event, overlay, video);
    if (!point) return true;
    const tool = state.tool;
    state.tool = null;
    renderTools();
    try {
      if (tool === "joint") {
        await addCorrection({ kind: "joint", t: context.currentFrame(), joint: Number(get("fix-joint").value), ...point });
        rebuild();
        message("Point saved. It overrides the model at this frame and is kept if the clip is analyzed again.");
      } else if (tool === "subject") {
        await addCorrection({ kind: "subject", t: context.currentFrame(), ...point });
        message("Shooter marked. Analyzing again from this frame…");
        await analyze();
      }
    } catch (error) { report(error); }
    return true;
  }

  // ---------- Running the model ----------

  async function analyze() {
    if (state.running) {
      state.running.abort();
      return;
    }
    const item = state.item;
    const frames = context.frames();
    if (!frames.length) {
      message("Wait for the frame index to finish, then analyze.");
      return;
    }
    const controller = new AbortController();
    state.running = controller;
    renderStatus();
    const progress = get("progress");
    progress.hidden = false;
    progress.value = 0;
    try {
      const { extractPoses, MODEL, MODEL_VERSION } = await import("./pose-extract.js?v=3");
      const subject = state.corrections.find((entry) => entry.kind === "subject");
      const stride = Math.max(1, Math.ceil(frames.length / 3000));
      const started = performance.now();
      const result = await extractPoses({
        url: item.media_url + (item.playback_copy ? "?copy=1" : ""), frames, stride,
        subject: subject ? { t: subject.t_us / 1e6, x: subject.x, y: subject.y } : null,
        signal: controller.signal,
        onProgress: (fraction) => {
          progress.value = fraction;
          const left = ((performance.now() - started) / fraction) * (1 - fraction) / 1000;
          get("motion-status").textContent = `Analyzing ${Math.round(fraction * 100)}% · about ${Math.ceil(left)} s left. Playback keeps working.`;
        },
      });
      const body = {
        model: MODEL, model_version: MODEL_VERSION, width: result.width, height: result.height, stride,
        multiple: result.multiple, frames: result.frames,
        subject: subject ? { t: subject.t_us / 1e6, x: subject.x, y: subject.y } : null,
      };
      await api(`${ENDPOINT}/${item.id}/analyses`, { method: "POST", body: JSON.stringify(body) });
      if (state.item?.id !== item.id) return;
      state.analysis = await api(`${ENDPOINT}/${item.id}/analyses/latest`);
      rebuild();
      context.onAnalyzed?.(item);
      const many = result.multiple / Math.max(1, result.frames.length);
      message(many > 0.2
        ? "Analysis saved. More than one person is often in view: use Pick the shooter if the landmarks follow someone else."
        : "Analysis saved.");
    } catch (error) {
      if (error.name === "AbortError") message("Analysis cancelled. The clip still plays normally.");
      else report(new Error(`Analysis failed: ${error.message}. The clip still plays normally; try again.`));
    } finally {
      state.running = null;
      progress.hidden = true;
      if (state.item?.id === item.id) renderStatus();
    }
  }

  function bind() {
    for (const type of ["seeked", "timeupdate"]) {
      get("reference-video").addEventListener(type, () => { if (draft()?.mode === "side") drawCompare(context.currentFrame()); });
    }
    for (const button of get("avatar-tools").querySelectorAll("[data-avatar]")) {
      button.addEventListener("click", () => {
        const [field, value] = button.dataset.avatar.split(":");
        const display = draft().display || {};
        const next = value ? value : display[field] === false;
        draft().display = { ...display, [field]: next };
        context.scheduleSave();
        context.redraw();
      });
    }
    for (const button of get("avatar-views").querySelectorAll("[data-view-angle]")) {
      button.addEventListener("click", () => {
        let azimuth;
        let tilt;
        if (button.dataset.viewAngle === "match") {
          if (!state.match) return message("Analyze the clip first so its camera angle can be matched.");
          ({ azimuth, tilt } = state.match);
        } else [azimuth, tilt] = button.dataset.viewAngle.split(",").map(Number);
        // Side buttons are named for a right-handed shooter; mirror them for a left-handed one.
        if (handedness() === "left" && Math.abs(Math.abs(azimuth) - 90) < 1) azimuth = -azimuth;
        Object.assign(camera(), { azimuth, tilt: Math.max(-30, Math.min(85, tilt)) });
        setAvatarView(azimuth, tilt);
        context.renderCamera?.({ skipAvatar: true });
        context.scheduleSave();
      });
    }
    get("analyze").addEventListener("click", () => { void analyze(); });
    get("pick-subject").addEventListener("click", () => {
      state.tool = state.tool === "subject" ? null : "subject";
      if (state.tool) context.setMode("overlay");
      renderTools();
    });
    get("fix-place").addEventListener("click", () => {
      context.pause();
      state.tool = state.tool === "joint" ? null : "joint";
      if (state.tool) context.setMode("overlay");
      renderTools();
    });
    get("fix-hide").addEventListener("click", async () => {
      try {
        await addCorrection({ kind: "hidden", t: context.currentFrame(), joint: Number(get("fix-joint").value) });
        rebuild();
        message("Marked hidden at this frame.");
      } catch (error) { report(error); }
    });
    get("fix-joint").addEventListener("change", renderTools);
    get("use-match").addEventListener("click", () => {
      if (!state.match) return;
      Object.assign(camera(), { azimuth: state.match.azimuth, tilt: state.match.tilt, matched: true, x: 0, y: 0, zoom: 100 });
      context.renderCamera?.();
      context.scheduleSave();
      setAvatarView(state.match.azimuth, state.match.tilt);
    });
  }
  bind();

  return {
    load, loadReference, render, handleOverlayClick, setAvatarView, ensureAvatar,
    get state() { return state; },
    renderPhases,
    onCameraChange() { state.refSeries = null; },
  };
}

// ---------- Reference builder (library) ----------

export async function buildReference({ api, takes, name, athlete, heightCm, kind }) {
  const prepared = [];
  for (const take of takes) {
    const analysis = await api(`${ENDPOINT}/${take.id}/analyses/latest`);
    const marks = await marksFor(api, take);
    delete marks.fromAudio;
    if (!Number.isFinite(marks.shot1)) throw new Error(`${take.name} needs a Shot 1 mark: no gunshot pair was heard.`);
    const track = prepareTrack(analysis);
    const prepared_ = prepareTake(track, marks);
    const { body, setup } = prepared_;
    if (!body) throw new Error(`${take.name} has no usable 3D pose.`);
    const handed = take.details?.handedness || "right";
    prepared.push({
      id: take.id, analysisId: analysis.id, track, body, marks: prepared_.marks,
      keys: trackKeys(track, body, prepared_.marks, setup, handed), handed,
    });
  }
  const data = buildComposite(prepared);
  const hands = [...new Set(prepared.map((take) => take.handed))];
  return api(`${ENDPOINT}/reference-versions`, {
    method: "POST",
    body: JSON.stringify({
      name, kind, athlete: athlete || null, height_cm: heightCm || null,
      takes: prepared.map((take) => ({ review_id: take.id, analysis_id: take.analysisId, marks: take.marks })),
      data: {
        rate: data.rate, start: data.start, anchors: data.anchors, frames: data.frames,
        handedness: hands.length === 1 ? hands[0] : null, keys: prepared.map((take) => take.keys),
      },
    }),
  });
}

export { fitPlacement };
