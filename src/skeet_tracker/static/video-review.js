import { DEFAULT_CAMERA } from "./review-mannequin.js?v=1";
import { buildReference, createMotion } from "./review-motion.js?v=23";
import { pairedTime, rangeState, snapTime, stepTime } from "./review-sync.js?v=1";
import { captureStill, createDrawing } from "./review-draw.js?v=2";

const ENDPOINT = "/api/video-reviews";
const MAX_UPLOAD = 512 * 1024 * 1024;
const clamp = (value, min, max) => Math.min(max, Math.max(min, value));
const clock = (seconds, precise = false) => {
  const millis = Math.max(0, Math.round((seconds || 0) * 1000));
  const whole = Math.floor(millis / 1000);
  const hours = Math.floor(whole / 3600);
  const minutes = hours ? String(Math.floor(whole / 60) % 60).padStart(2, "0") : Math.floor(whole / 60);
  const part = String(whole % 60).padStart(2, "0");
  return `${hours ? hours + ":" : ""}${minutes}:${part}${precise ? "." + String(millis % 1000).padStart(3, "0") : ""}`;
};

const parseClock = (text) => {
  const value = String(text ?? "").trim();
  if (!value) return null;
  if (!/^\d+(?::\d{1,2}){0,2}(?:\.\d+)?$/.test(value)) return Number.NaN;
  return value.split(":").reduce((total, part) => total * 60 + Number(part), 0);
};

function detailsSummary(details = {}, { athlete = true } = {}) {
  const parts = [];
  if (athlete && details.athlete) parts.push(details.athlete);
  if (details.station) parts.push(`Station ${details.station}`);
  if (details.shot) {
    const house = details.house ? `${details.house} ${details.shot === "doubles" ? "pair" : "house"}` : "";
    parts.push([details.shot === "doubles" ? "Doubles" : "Singles", house].filter(Boolean).join(", "));
  }
  if (details.view) parts.push(VIEW_LABELS[details.view]);
  return parts.join(" · ");
}

function bookmarkHref(url, start) {
  const link = new URL(url);
  if (/(^|\.)(youtube\.com|youtu\.be)$/.test(link.hostname)) link.searchParams.set("t", `${Math.floor(start)}s`);
  else link.hash = `t=${start}`;
  return link.href;
}

const VIEW_LABELS = {
  front: "Front", "front-oblique": "Front oblique", side: "Side",
  "rear-oblique": "Rear oblique", rear: "Rear",
};
const VIEW_AZIMUTH = { front: 0, "front-oblique": 45, side: 90, "rear-oblique": 135, rear: 180 };

const template = `
  <div class="hero-strip video-hero">
    <div>
      <h1 class="page-title">Video Review</h1>
      <p class="lede" id="vr-context">Local clips and reference replays</p>
    </div>
    <label class="btn btn-primary vr-upload" for="vr-file">Upload video</label>
    <input class="vr-file" id="vr-file" type="file" accept="video/mp4,video/quicktime,video/webm,.mp4,.mov,.webm,.m4v" />
  </div>
  <p id="vr-status" class="vr-status" role="status"></p>
  <div class="vr-workspace">
    <div class="vr-main">
      <section class="panel vr-empty" id="vr-empty">
        <h2 class="panel-title">Open your first clip</h2>
        <p>Upload a full video to review it frame by frame, mark moments, and save a baseline.</p>
      </section>
      <section class="panel vr-review" id="vr-review" hidden>
        <header class="vr-review-head">
          <div class="vr-heading">
            <p class="vr-file-tag" id="vr-file-tag"></p>
            <h2 class="panel-title"><span id="vr-title"></span><span class="vr-versus" id="vr-versus" hidden></span></h2>
            <p class="vr-file-tag" id="vr-details-summary" hidden></p>
          </div>
          <div class="vr-toolbar">
            <button class="btn btn-ghost" id="vr-simple-toggle" type="button" aria-pressed="true">Show all tools</button>
            <button class="btn btn-ghost" id="vr-baseline" type="button" data-advanced>Set as baseline</button>
            <details class="vr-menu">
              <summary class="btn btn-ghost">More</summary>
              <div class="vr-menu-items">
                <button class="btn btn-ghost" id="vr-save" type="button">Save review now</button>
                <button class="btn btn-ghost" id="vr-reload" type="button" hidden>Reload saved review</button>
                <a class="btn btn-ghost" id="vr-download">Download original</a>
                <button class="btn btn-ghost vr-delete" id="vr-delete" type="button">Delete video</button>
              </div>
            </details>
          </div>
        </header>
        <div class="vr-toolbar vr-compare-entry" id="vr-compare-entry" data-advanced>
          <button class="btn btn-ghost" id="vr-cmp-baseline" type="button" hidden></button>
          <button class="btn btn-ghost" id="vr-cmp-last" type="button" hidden>Compare with last review</button>
          <button class="btn btn-ghost" id="vr-cmp-choose" type="button">Choose a reference</button>
        </div>
        <div class="vr-quick" id="vr-quick-compare" role="group" aria-label="Compare with" hidden>
          <span class="vr-quick-label">Compare with</span>
          <div class="vr-quick-list" id="vr-quick-list"></div>
        </div>
        <div class="vr-toolbar vr-modes" role="group" aria-label="Review view">
          <button class="btn btn-ghost" type="button" data-mode="mannequin">3D figures</button>
          <button class="btn btn-ghost" type="button" data-mode="overlay"><span class="vr-simple-only">Posture lines</span><span class="vr-full-only">Landmarks</span></button>
          <button class="btn btn-ghost" type="button" data-mode="side">Side by side</button>
          <button class="btn btn-ghost" type="button" data-mode="full">Full clip</button>
        </div>
        <div class="vr-viewers" id="vr-viewers">
          <div class="vr-stage" id="vr-stage">
            <video id="vr-video" playsinline preload="metadata" aria-label="Review video"></video>
            <span class="vr-stage-label vr-mine-label" id="vr-mine-label" hidden></span>
            <canvas id="vr-overlay" role="img" aria-label="Tracked landmarks on the video" hidden></canvas>
            <canvas id="vr-draw" class="vr-draw" aria-label="Your drawings on the video"></canvas>
            <p class="vr-stage-note" id="vr-stage-note" hidden></p>
            <p class="vr-stage-message" id="vr-media-status" hidden></p>
          </div>
          <div class="vr-stage vr-model" id="vr-model">
            <div class="vr-avatar" id="vr-avatar" role="img" aria-label="3D figure at the current moment. Drag to orbit."></div>
            <span class="vr-stage-label" title="Single-view 3D: body shapes are estimated from one camera. Feet distance uses each shooter's entered height; the gun is drawn from the hands.">3D figure · drag to orbit</span>
            <div class="vr-avatar-band">
              <div class="vr-avatar-tools" id="vr-avatar-tools" role="group" aria-label="3D figure options">
                <button type="button" data-avatar="layout:side" aria-pressed="true" data-advanced>Side by side</button>
                <button type="button" data-avatar="layout:overlay" aria-pressed="false" data-advanced>Overlaid</button>
                <button type="button" data-avatar="lines" aria-pressed="true">Lines &amp; angles</button>
                <button type="button" data-avatar="gun" aria-pressed="true">Gun</button>
              </div>
              <div class="vr-avatar-views" id="vr-avatar-views" role="group" aria-label="3D viewing angle">
                <button type="button" data-view-angle="0,8">Front</button>
                <button type="button" data-view-angle="90,8" data-advanced>Front-hand side</button>
                <button type="button" data-view-angle="180,8" data-advanced>Back</button>
                <button type="button" data-view-angle="-90,8">Gun side</button>
                <button type="button" data-view-angle="-135,25" data-advanced>Behind, above</button>
                <button type="button" data-view-angle="0,80">Top (feet)</button>
                <button type="button" data-view-angle="match" data-advanced>Camera view</button>
              </div>
              <p class="vr-avatar-legend" id="vr-avatar-legend" data-advanced></p>
            </div>
            <p class="vr-stage-note vr-avatar-note" id="vr-avatar-note"></p>
          </div>
          <div class="vr-stage" id="vr-reference" hidden>
            <video id="vr-reference-video" playsinline muted preload="metadata" aria-label="Comparison video"></video>
            <canvas id="vr-reference-overlay" class="vr-passive" role="img" aria-label="Posture lines on the comparison clip"></canvas>
            <span class="vr-stage-label" id="vr-reference-label"></span>
            <p class="vr-stage-message" id="vr-reference-status" hidden></p>
          </div>
        </div>
        <section class="vr-compare-strip" id="vr-compare-strip" hidden aria-label="Numbers for both clips at this moment">
          <p class="vr-compare-strip-head" id="vr-compare-strip-head"></p>
          <table>
            <thead><tr><th scope="col">Same lines on both</th><th scope="col" id="vr-compare-strip-mine">You</th><th scope="col" id="vr-compare-strip-theirs">Reference</th><th scope="col">Difference</th></tr></thead>
            <tbody id="vr-compare-strip-rows"></tbody>
          </table>
        </section>
        <div class="vr-timeline">
          <div class="vr-timeline-head">
            <output id="vr-time" aria-label="Current time" aria-live="off">0:00.000</output>
            <span id="vr-window-readout"></span>
            <output id="vr-duration" aria-label="Total duration">0:00</output>
          </div>
          <div class="vr-scrub-wrap">
            <div class="vr-ticks" id="vr-phase-ticks" aria-hidden="true"></div>
            <input id="vr-scrub" type="range" min="0" max="0" step="0.001" value="0" aria-label="Full video timeline" />
          </div>
          <div class="vr-transport">
            <div class="vr-toolbar">
              <button class="btn btn-primary" id="vr-play" type="button">Play</button>
              <button class="btn btn-ghost" id="vr-frame-back" type="button" aria-label="Previous frame">‹ Frame</button>
              <button class="btn btn-ghost" id="vr-frame-next" type="button" aria-label="Next frame">Frame ›</button>
              <label class="vr-inline">Speed
                <select id="vr-speed" aria-label="Playback speed">
                  <option value="0.1">0.1×</option><option value="0.25">0.25×</option>
                  <option value="0.5">0.5×</option><option value="1" selected>1×</option>
                  <option value="1.5">1.5×</option>
                </select>
              </label>
            </div>
            <form id="vr-note-form" class="vr-note-form" data-advanced>
              <label class="vr-note-input">
                <span class="vr-sr">Note at <output id="vr-note-time">0:00.000</output></span>
                <input id="vr-note" type="text" maxlength="1000" required placeholder="Note at this moment" />
              </label>
              <button class="btn btn-primary" type="submit">Add note</button>
            </form>
          </div>
          <div class="vr-toolbar vr-draw-tools" role="group" aria-label="Drawing tools" data-advanced>
            <button class="btn btn-ghost" id="vr-draw-line" type="button" aria-pressed="false" title="Line (L)">Line</button>
            <button class="btn btn-ghost" id="vr-draw-angle" type="button" aria-pressed="false" title="Angle (A)">Angle</button>
            <button class="btn btn-ghost" id="vr-draw-clear" type="button" hidden>Clear drawing</button>
            <button class="btn btn-ghost" id="vr-still" type="button" title="Save this frame as a picture (S)">Save still</button>
            <span class="vr-muted" id="vr-draw-hint"></span>
            <span class="vr-muted vr-keys">Keys: Space play · ← → frame · Shift+← → 1 s · N note · L line · A angle · S still</span>
          </div>
          <div class="vr-phases" id="vr-phases" role="group" aria-label="Phase marks"></div>
          <p class="vr-muted vr-shots" id="vr-shots-note" data-advanced></p>
          <details class="vr-secondary" data-advanced>
            <summary>Loop, window, and sound</summary>
            <div class="vr-toolbar vr-window-tools">
              <label class="vr-inline"><input id="vr-loop" type="checkbox" /> Loop window</label>
              <button class="btn btn-ghost" id="vr-start" type="button">Set window start</button>
              <button class="btn btn-ghost" id="vr-end" type="button">Set window end</button>
              <button class="btn btn-ghost" id="vr-reset" type="button">Full window</button>
              <label class="vr-inline"><input id="vr-mute" type="checkbox" checked /> Mute</label>
            </div>
          </details>
          <p class="vr-index" aria-live="polite" data-advanced><span id="vr-index-state" class="vr-muted"></span>
            <button class="btn btn-ghost" id="vr-retry" type="button" hidden>Retry frame index</button></p>
          <p class="vr-muted vr-quality" id="vr-quality" hidden data-advanced></p>
        </div>
        <section id="vr-motion" class="vr-motion" aria-label="Movement analysis">
          <div class="vr-motion-head">
            <h3 class="vr-subhead">Movement</h3>
            <div class="vr-toolbar">
              <label class="vr-inline" data-advanced>Scored against <select id="vr-reference-version"></select></label>
              <button class="btn btn-ghost" id="vr-analyze" type="button">Analyze movement</button>
              <button class="btn btn-ghost" id="vr-pick-subject" type="button" hidden data-advanced>Pick the shooter</button>
            </div>
          </div>
          <progress id="vr-progress" max="1" value="0" hidden></progress>
          <p class="vr-muted" id="vr-motion-status" data-advanced></p>
          <section class="vr-focus" id="vr-focus" hidden aria-label="What to work on">
            <h4 class="vr-focus-head">What to work on</h4>
            <p class="vr-muted" id="vr-focus-intro"></p>
            <ol class="vr-focus-list" id="vr-focus-list"></ol>
            <section class="vr-focus-more" id="vr-focus-more" hidden>
              <h5 id="vr-focus-more-title">Other differences</h5>
              <p class="vr-muted">Everything else where you differ from him, bigger ones first. Work on the top 3 first.</p>
              <ul id="vr-focus-more-list"></ul>
            </section>
            <p class="vr-focus-good" id="vr-focus-good"></p>
          </section>
          <section class="vr-score" id="vr-score" hidden aria-label="Key positions compared with the reference">
            <div class="vr-score-head">
              <div class="vr-score-total"><span>Match score</span><strong id="vr-score-total">—</strong><small id="vr-score-against"></small></div>
              <div class="vr-score-tabs" id="vr-score-tabs" role="tablist" aria-label="Key position"></div>
            </div>
            <table class="vr-score-table">
              <thead><tr><th scope="col">Measure</th><th scope="col" id="vr-score-you-head">You</th><th scope="col" id="vr-score-ref-head">Reference</th><th scope="col">Range of takes</th><th scope="col">Score</th></tr></thead>
              <tbody id="vr-score-rows"></tbody>
            </table>
            <div class="vr-score-rank" id="vr-score-rank" hidden></div>
            <p class="vr-score-warn" id="vr-score-warn" hidden></p>
            <p class="vr-muted" id="vr-score-note" data-advanced></p>
          </section>
          <details class="vr-secondary vr-charts" data-advanced>
          <summary>Movement over time (charts)</summary>
          <div id="vr-cards-head" hidden>
            <p class="vr-muted" id="vr-cards-zero"></p>
            <p class="vr-muted" id="vr-cards-compare"></p>
          </div>
          <div class="vr-cards" id="vr-cards"></div>
          </details>
          <details class="vr-secondary" id="vr-fix" data-advanced>
            <summary>Check and correct landmarks</summary>
            <p class="vr-muted" id="vr-match"></p>
            <div class="vr-toolbar"><button class="btn btn-ghost" id="vr-use-match" type="button">Use matched view</button></div>
            <p class="vr-muted" id="vr-label-error"></p>
            <div class="vr-toolbar" id="vr-fix-tools" hidden>
              <label class="vr-inline">Joint <select id="vr-fix-joint"></select></label>
              <button class="btn btn-ghost" id="vr-fix-place" type="button">Place it in this frame</button>
              <button class="btn btn-ghost" id="vr-fix-hide" type="button">Hidden in this frame</button>
            </div>
            <p class="vr-muted" id="vr-fix-hint"></p>
          </details>
        </section>
        <section id="vr-compare" class="vr-options" aria-label="Clip comparison" hidden data-advanced>
          <div class="vr-toolbar">
            <label class="vr-inline">Compare with <select id="vr-comparison"></select></label>
          </div>
          <div class="vr-align" id="vr-align">
            <p class="vr-align-readout" id="vr-align-readout"></p>
            <div class="vr-toolbar">
              <span class="vr-inline">Comparison clip <output id="vr-ref-time">0:00.000</output></span>
              <button class="btn btn-ghost" id="vr-ref-back" type="button" aria-label="Comparison clip previous frame">‹ Frame</button>
              <button class="btn btn-ghost" id="vr-ref-next" type="button" aria-label="Comparison clip next frame">Frame ›</button>
              <button class="btn btn-primary" id="vr-align-here" type="button">Align these frames</button>
            </div>
            <p class="vr-muted">Pause your clip on a moment, step the comparison clip to the same moment, then align. Play, seeks, frame steps, slow motion, and loops keep that offset.</p>
          </div>
          <div class="vr-pairs">
            <h3 class="vr-subhead">Bookmark pairs</h3>
            <p class="vr-muted" id="vr-pairs-empty">Save matching moments, such as mount or the second shot, to jump both clips there.</p>
            <ul id="vr-pairs"></ul>
            <form id="vr-pair-form" class="vr-note-form">
              <label class="vr-note-input"><span class="vr-sr">Pair name</span>
                <input id="vr-pair-name" type="text" maxlength="80" required placeholder="Pair name, e.g. Mount" /></label>
              <button class="btn btn-ghost" type="submit">Save current frames as pair</button>
            </form>
          </div>
        </section>
        <details id="vr-alignment" class="vr-secondary" data-advanced>
          <summary>View, camera, and display</summary>
          <div class="vr-toolbar vr-display">
            <label class="vr-inline"><input type="checkbox" data-display="observed" /> Tracked landmarks</label>
            <label class="vr-inline"><input type="checkbox" data-display="reference" /> Reference trace</label>
            <label class="vr-inline"><input type="checkbox" data-display="labels" /> Legend</label>
            <label class="vr-inline"><input type="checkbox" data-display="joints" /> Joint guides</label>
            <label class="vr-inline"><input type="checkbox" data-display="angles" /> Angle labels</label>
            <label class="vr-inline">3D shows <select data-display="avatar">
              <option value="both">Me and reference</option><option value="mine">Me</option><option value="reference">Reference</option>
            </select></label>
          </div>
          <div class="vr-toolbar">
            <button class="btn btn-ghost" type="button" data-preset="0">Front</button>
            <button class="btn btn-ghost" type="button" data-preset="45">Front oblique</button>
            <button class="btn btn-ghost" type="button" data-preset="90">Side</button>
            <button class="btn btn-ghost" type="button" data-preset="135">Rear oblique</button>
            <button class="btn btn-ghost" type="button" data-preset="180">Rear</button>
            <label class="vr-inline"><input id="vr-lock" type="checkbox" /> Lock view</label>
            <label class="vr-inline" id="vr-stick-label"><input id="vr-stick" type="checkbox" /> Gun prop (illustrative)</label>
          </div>
          <div class="vr-sliders">
            <label>Rotation <output></output><input data-camera="azimuth" type="range" min="-180" max="180" step="1" /></label>
            <label>Elevation <output></output><input data-camera="tilt" type="range" min="-30" max="85" step="1" /></label>
            <label>Zoom <output></output><input data-camera="zoom" type="range" min="30" max="250" step="1" /></label>
            <label data-overlay-control>Horizontal <output></output><input data-camera="x" type="range" min="-50" max="50" step="1" /></label>
            <label data-overlay-control>Vertical <output></output><input data-camera="y" type="range" min="-50" max="50" step="1" /></label>
            <label data-overlay-control>Opacity <output></output><input data-camera="opacity" type="range" min="10" max="100" step="1" /></label>
          </div>
          <p class="vr-muted" id="vr-align-hint" hidden>Rotation and elevation set the view the reference is projected from; drag the video to nudge the trace. Lock the view to save it for this review.</p>
        </details>
        <details id="vr-details" class="vr-secondary" data-advanced>
          <summary>Clip details</summary>
          <form id="vr-details-form" class="vr-details-form">
            <label>Athlete <input name="athlete" type="text" maxlength="80" /></label>
            <fieldset class="vr-height"><legend>Height</legend>
              <label><input name="feet" type="number" min="3" max="7" step="1" aria-label="Feet" /> ft</label>
              <label><input name="inches" type="number" min="0" max="11" step="1" aria-label="Inches" /> in</label>
            </fieldset>
            <label>Shoots <select name="handedness"><option value="">Not set</option>
              <option value="right">Right-handed</option><option value="left">Left-handed</option></select></label>
            <label>Event <input name="event" type="text" maxlength="120" /></label>
            <label>Station <select name="station"><option value="">Not set</option>
              ${[1, 2, 3, 4, 5, 6, 7, 8].map((n) => `<option value="${n}">${n}</option>`).join("")}</select></label>
            <label>Shot <select name="shot"><option value="">Not set</option>
              <option value="singles">Singles</option><option value="doubles">Doubles</option></select></label>
            <label><span id="vr-house-label">Pair</span> <select name="house"><option value="">Not set</option>
              <option value="high">High</option><option value="low">Low</option></select></label>
            <label>Camera view <select name="view"><option value="">Not set</option>
              ${Object.entries(VIEW_LABELS).map(([value, label]) => `<option value="${value}">${label}</option>`).join("")}</select></label>
            <div class="vr-toolbar"><button class="btn btn-primary" type="submit">Save details</button></div>
          </form>
        </details>
      </section>
      <section id="vr-notes-panel" class="panel vr-notes" hidden data-advanced>
        <h2 class="panel-title">Timestamped notes</h2>
        <p class="vr-muted" id="vr-notes-empty">Pause on a moment and use Add note under the video.</p>
        <ul id="vr-notes"></ul>
      </section>
    </div>
    <aside class="vr-library" aria-label="Review library">
      <section class="panel">
        <h2 class="panel-title">Your videos</h2>
        <p id="vr-personal-empty" class="vr-muted">Uploads appear here.</p>
        <ul class="vr-list" id="vr-personal"></ul>
      </section>
      <section class="panel">
        <h2 class="panel-title">Reference library</h2>
        <label class="btn btn-ghost vr-upload" for="vr-ref-file">Add local references</label>
        <input id="vr-ref-file" class="vr-file" type="file" multiple accept="video/mp4,video/quicktime,video/webm,.mp4,.mov,.webm,.m4v" />
        <div id="vr-local-refs"></div>
        <div id="vr-sources" data-advanced></div>
        <details class="vr-secondary" id="vr-builder-panel" data-advanced>
          <summary>Build a reference motion</summary>
          <div id="vr-builder"></div>
        </details>
        <details class="vr-secondary vr-add-bookmark" data-advanced>
          <summary>Add a bookmark</summary>
          <form id="vr-bookmark-form" class="vr-details-form">
            <label>Event <input name="event" type="text" maxlength="120" required /></label>
            <label>Label <input name="label" type="text" maxlength="120" required /></label>
            <label>Link <input name="url" type="url" maxlength="500" required placeholder="https://" /></label>
            <label>Start <input name="start" type="text" required placeholder="1:26:10" /></label>
            <label>End <input name="end" type="text" placeholder="Optional" /></label>
            <label>View <input name="view" type="text" maxlength="60" placeholder="e.g. Side, wide" /></label>
            <label>What it shows <input name="description" type="text" maxlength="300" /></label>
            <div class="vr-toolbar"><button class="btn btn-primary" type="submit">Save bookmark</button></div>
          </form>
        </details>
      </section>
    </aside>
  </div>
  <dialog class="vr-delete-dialog" id="vr-delete-dialog">
    <form method="dialog">
      <h2 class="panel-title">Delete this video?</h2>
      <p>The stored clip, playback copy, and notes will be removed.</p>
      <div class="vr-toolbar">
        <button class="btn btn-ghost" value="cancel">Cancel</button>
        <button class="btn btn-primary" value="delete">Delete video</button>
      </div>
    </form>
  </dialog>
`;

export function createVideoReview({ api, showToast }) {
  const root = document.querySelector("#view-video");
  root.innerHTML = template;
  const get = (id) => root.querySelector(`#vr-${id}`);
  const video = get("video");
  const referenceVideo = get("reference-video");
  const overlay = get("overlay");
  let drawing = null;
  const scrub = get("scrub");
  const compareSelect = get("comparison");
  const indexStatus = get("index-state");
  const status = get("status");
  const cameraFields = [...root.querySelectorAll("[data-camera]")];
  const presets = [...root.querySelectorAll("[data-preset]")];
  const modeButtons = [...root.querySelectorAll("[data-mode]")];
  const attemptedCopies = new Set();
  const copyJobs = new Map();

  let reviews = [];
  let versions = [];
  let sources = [];
  let bookmarks = [];
  let session = null;
  let active = null;
  let reference = null;
  let draft = null;
  let frames = [];
  let referenceFrames = [];
  let pairs = [];
  let presentedTime = null;
  let autoSaveTimer;
  let pollTimer;
  let loadVersion = 0;
  let viewVersion = 0;
  let changes = 0;
  let savedChanges = 0;
  let saving = null;
  let uploading = false;
  let drag = null;
  let motion = null;

  function message(text) {
    status.textContent = text;
  }

  // Simple view (default): only what is needed to compare; "All tools" shows everything.
  let simple = localStorage.getItem("vr-simple") !== "0";
  const simpleMode = (mode) => mode;
  function renderSimple() {
    root.classList.toggle("vr-simple", simple);
    get("simple-toggle").textContent = simple ? "Show all tools" : "Back to simple view";
    get("simple-toggle").setAttribute("aria-pressed", String(!simple));
  }

  function setMode(mode) {
    mode = simpleMode(mode);
    if (!draft || draft.mode === mode) return;
    draft.mode = mode;
    renderMode();
    scheduleSave();
  }

  function report(error) {
    message(error.message);
    showToast(error.message, true);
  }

  async function refresh() {
    const data = await api(ENDPOINT);
    reviews = data.reviews;
    sources = data.sources;
    bookmarks = data.bookmarks || [];
    versions = await api(`${ENDPOINT}/reference-versions`).then((result) => result.versions).catch(() => []);
  }

  function makeLibraryItem(item) {
    const li = document.createElement("li");
    const open = document.createElement("button");
    open.type = "button";
    open.className = "vr-library-item";
    const comparing = item.is_reference && item.id === reference?.id && active && !active.is_reference;
    open.setAttribute("aria-current", item.id === active?.id || comparing ? "true" : "false");
    const name = document.createElement("strong");
    name.textContent = item.name;
    const info = document.createElement("span");
    const day = item.week_start ? `Week of ${item.week_start} · Day ${item.day_slot}` : "";
    info.textContent = item.is_reference
      ? detailsSummary(item.details, { athlete: false }) || "Add clip details"
      : [item.baseline ? "Baseline" : "", day || item.created_at.slice(0, 10)].filter(Boolean).join(" · ");
    open.append(name, info);
    const mine = ownClip();
    if (item.is_reference && mine) {
      const hint = document.createElement("span");
      hint.className = "vr-library-hint";
      hint.textContent = comparing ? "Next to your clip now" : `Compare with ${mine.name}`;
      open.append(hint);
    }
    open.addEventListener("click", async () => {
      try {
        // A reference clip goes next to your clip; it opens on its own only when you have no clip yet.
        if (item.is_reference && mine) await compareWithReference(item);
        else await openReview(item);
      } catch (error) {
        report(error);
      }
    });
    li.append(open);
    if (item.is_reference && mine) {
      const alone = document.createElement("button");
      alone.type = "button";
      alone.className = "btn btn-ghost vr-open-alone";
      alone.dataset.advanced = "";
      alone.textContent = "Open on its own";
      alone.addEventListener("click", () => { void openReview(item).catch(report); });
      li.append(alone);
    }
    return li;
  }

  /** The clip of yours to compare: the open one if it is yours, else your newest. */
  function ownClip() {
    return active && !active.is_reference ? active : reviews.find((item) => !item.is_reference) || null;
  }

  /** Show both clips at your Shot 1 (they line up on Shot 1) so the comparison starts at a real moment. */
  function jumpToShot1() {
    const at = draft?.phases?.shot1;
    if (Number.isFinite(at)) {
      pause();
      seek(at);
    }
  }

  async function compareWithReference(item) {
    const mine = ownClip();
    if (active?.id !== mine.id) await openReview(mine);
    compareSelect.value = item.id;
    compareSelect.dispatchEvent(new Event("change"));
    if (draft.mode !== "side" && draft.mode !== "mannequin") setMode("side");
    jumpToShot1();
    message(`${mine.name} next to ${item.details?.athlete || item.name}${item.details?.station ? ` · Station ${item.details.station}` : ""}.`);
    get("viewers").scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function renderLibrary() {
    const own = reviews.filter((item) => !item.is_reference);
    const scoped = session ? own.filter((item) =>
      item.week_start === session.week && item.day_slot === session.slot
    ) : [];
    const ordered = [...scoped, ...own.filter((item) => !scoped.includes(item))];
    get("personal").replaceChildren(...ordered.map(makeLibraryItem));
    get("personal-empty").hidden = Boolean(own.length);
    const refGroups = new Map();
    for (const item of reviews.filter((entry) => entry.is_reference)) {
      const key = item.details?.athlete || item.details?.event || "Local references";
      if (!refGroups.has(key)) refGroups.set(key, []);
      refGroups.get(key).push(item);
    }
    get("local-refs").replaceChildren(...[...refGroups].map(([title, items]) => {
      const section = document.createElement("section");
      section.className = "vr-ref-group";
      const heading = document.createElement("h3");
      heading.textContent = title;
      const list = document.createElement("ul");
      list.className = "vr-list";
      const ordered = [...items].sort((a, b) =>
        (a.details?.station ?? 99) - (b.details?.station ?? 99) || a.name.localeCompare(b.name));
      list.append(...ordered.map(makeLibraryItem));
      section.append(heading, list);
      return section;
    }));

    const events = new Map();
    const eventRows = (event) => {
      if (!events.has(event)) events.set(event, []);
      return events.get(event);
    };
    for (const group of sources) {
      for (const clip of group.clips) {
        eventRows(group.event || group.title).push({
          ...clip, href: bookmarkHref(`https://www.youtube.com/watch?v=${group.video}`, clip.start),
        });
      }
    }
    for (const mark of bookmarks) {
      eventRows(mark.event).push({ ...mark, href: bookmarkHref(mark.url, mark.start), custom: true });
    }
    const replayGroups = [...events].map(([event, rows]) => {
      const section = document.createElement("section");
      section.className = "vr-replay";
      const heading = document.createElement("h3");
      heading.textContent = event;
      const list = document.createElement("ul");
      for (const clip of rows) {
        const row = document.createElement("li");
        const line = document.createElement("div");
        line.className = "vr-replay-line";
        const anchor = document.createElement("a");
        anchor.href = clip.href;
        anchor.target = "_blank";
        anchor.rel = "noopener noreferrer";
        anchor.textContent = clip.label;
        const time = document.createElement("span");
        time.textContent = clock(clip.start) + (clip.end ? "–" + clock(clip.end) : "");
        line.append(anchor, time);
        row.append(line);
        const about = [clip.view, clip.description].filter(Boolean).join(" · ");
        if (about) {
          const text = document.createElement("p");
          text.className = "vr-replay-about";
          text.textContent = about;
          row.append(text);
        }
        if (clip.custom) {
          const remove = document.createElement("button");
          remove.type = "button";
          remove.className = "vr-link-button";
          remove.textContent = "Remove";
          remove.setAttribute("aria-label", `Remove bookmark ${clip.label}`);
          remove.addEventListener("click", async () => {
            try {
              await api(`${ENDPOINT}/bookmarks/${clip.id}`, { method: "DELETE" });
              bookmarks = bookmarks.filter((entry) => entry.id !== clip.id);
              renderLibrary();
            } catch (error) { report(error); }
          });
          row.append(remove);
        }
        list.append(row);
      }
      section.append(heading, list);
      return section;
    });
    get("sources").replaceChildren(...replayGroups);
    renderBuilder();
  }

  function renderBuilder() {
    const box = get("builder");
    const refs = reviews.filter((item) => item.is_reference);
    if (!refs.length) {
      box.textContent = "Add reference clips first.";
      return;
    }
    const form = document.createElement("form");
    form.className = "vr-builder";
    const list = document.createElement("ul");
    list.className = "vr-builder-list";
    for (const item of refs) {
      const row = document.createElement("li");
      const label = document.createElement("label");
      const box = document.createElement("input");
      box.type = "checkbox";
      box.value = item.id;
      const marks = item.settings?.phases || {};
      const ready = Number.isFinite(marks.shot1);
      const text = document.createElement("span");
      text.textContent = `${item.name} · ${detailsSummary(item.details, { athlete: false }) || "no details"}`;
      const status = document.createElement("small");
      status.textContent = ready ? `Shot 1 at ${clock(marks.shot1, true)}` : "Open it, analyze, and mark Shot 1";
      label.append(box, text);
      row.append(label, status);
      list.append(row);
    }
    const name = document.createElement("input");
    name.type = "text";
    name.maxLength = 120;
    name.required = true;
    name.placeholder = "Name, e.g. Elliott · Doubles low pair · Stations 4–5";
    name.setAttribute("aria-label", "Reference name");
    const build = document.createElement("button");
    build.type = "submit";
    build.className = "btn btn-primary";
    build.textContent = "Build reference";
    const note = document.createElement("p");
    note.className = "vr-muted";
    note.textContent = "Two or more takes make a composite (median motion with its spread); with only two it is the average of both and marked provisional. One take saves a single take. Takes are aligned by their phase marks. Rebuilding saves a new version; reviews keep the version they used.";
    form.append(list, name, build, note);
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const chosen = refs.filter((item) => form.querySelector(`input[value="${item.id}"]`).checked);
      if (!chosen.length) return message("Choose at least one take.");
      const athletes = [...new Set(chosen.map((item) => item.details?.athlete).filter(Boolean))];
      const heights = chosen.map((item) => item.details?.height_cm).filter(Boolean);
      const kind = chosen.length >= 2 ? "composite" : "single";
      build.disabled = true;
      message(`Building ${kind === "composite" ? `a composite of ${chosen.length} takes` : "a single-take reference"}…`);
      try {
        const saved = await buildReference({
          api, takes: chosen, name: name.value.trim(), kind,
          athlete: athletes.length === 1 ? athletes[0] : null, heightCm: heights[0] || null,
        });
        await refresh();
        renderLibrary();
        if (active) renderReferenceVersions();
        message(`Saved ${saved.name} v${saved.version}. Choose it under Movement → Reference.`);
      } catch (error) { report(error); } finally { build.disabled = false; }
    });
    const existing = document.createElement("ul");
    existing.className = "vr-builder-versions";
    for (const entry of versions) {
      const row = document.createElement("li");
      row.textContent = `${entry.name} v${entry.version} · ${entry.kind === "composite" ? `composite of ${entry.takes.length}` : "single take"} · ${entry.created_at.slice(0, 10)}`;
      existing.append(row);
    }
    box.replaceChildren(form, existing);
  }

  function pause() {
    video.pause();
    referenceVideo.pause();
  }

  function mediaURL(item) {
    return item.media_url + (item.playback_copy ? "?copy=1" : "");
  }

  function clearPlayer(player) {
    player.pause();
    if (player.hasAttribute("src")) {
      player.removeAttribute("src");
      player.load();
    }
  }

  function clearReview() {
    clearTimeout(pollTimer);
    loadVersion += 1;
    active = null;
    reference = null;
    draft = null;
    frames = [];
    clearPlayer(video);
    clearPlayer(referenceVideo);
    get("review").hidden = true;
    get("notes-panel").hidden = true;
    get("empty").hidden = false;
  }

  async function open(context) {
    const view = ++viewVersion;
    try {
      if (!await flush()) return;
      await refresh();
      if (view !== viewVersion) return;
      session = context ?? null;
      message("");
      get("context").textContent = session
        ? `Week of ${session.week} · Day ${session.slot}`
        : "Local clips and reference replays";
      const candidate = session
        ? reviews.find((item) => item.week_start === session.week && item.day_slot === session.slot)
        : reviews.find((item) => item.id === active?.id) || reviews.find((item) => !item.is_reference) || reviews[0];
      if (candidate) await openReview(candidate);
      else {
        clearReview();
        renderLibrary();
      }
    } catch (error) {
      report(error);
    }
  }

  async function upload(files, asReference) {
    const queue = [...files];
    if (!queue.length || uploading) return;
    if (!await flush()) return;
    const target = asReference ? null : session;
    const view = viewVersion;
    uploading = true;
    get("file").disabled = true;
    get("ref-file").disabled = true;
    let last = null;
    let saved = 0;
    try {
      for (const [index, file] of queue.entries()) {
        if (!file.size || file.size > MAX_UPLOAD) {
          report(new Error(`${file.name}: choose a video file between 1 byte and 512 MiB.`));
          continue;
        }
        const query = new URLSearchParams({ name: Array.from(file.name).slice(0, 255).join("") });
        if (asReference) query.set("reference", "true");
        if (target) {
          query.set("week_start", target.week);
          query.set("day_slot", target.slot);
        }
        message(queue.length > 1 ? `Uploading ${file.name} (${index + 1} of ${queue.length})…` : `Uploading ${file.name}…`);
        try {
          last = await api(`${ENDPOINT}?${query}`, {
            method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: file,
          });
          saved += 1;
        } catch (error) {
          report(error);
        }
      }
      if (!last) return;
      await refresh();
      if (view === viewVersion) await openReview(reviews.find((entry) => entry.id === last.id) || last);
      else renderLibrary();
      message(saved > 1 ? `${saved} videos saved locally.` : "Video saved locally.");
    } catch (error) {
      report(error);
    } finally {
      uploading = false;
      get("file").disabled = false;
      get("ref-file").disabled = false;
    }
  }

  async function openReview(item) {
    if (!await flush()) return;
    const version = ++loadVersion;
    clearTimeout(pollTimer);
    pause();
    active = item;
    draft = { ...item.settings, camera: { ...DEFAULT_CAMERA, ...item.settings.camera }, notes: item.settings.notes || [] };
    draft.mode ??= "full";
    changes = 0;
    savedChanges = 0;
    frames = [];
    presentedTime = null;
    get("loop").checked = false;
    get("note").value = "";
    get("title").textContent = item.name;
    get("download").href = item.media_url + "?original=true";
    get("empty").hidden = true;
    get("review").hidden = false;
    get("notes-panel").hidden = false;
    get("media-status").hidden = true;
    get("reload").hidden = true;
    video.muted = get("mute").checked;
    video.src = mediaURL(item);
    video.load();
    renderReviewActions();
    renderDetails();
    renderComparisons();
    renderNotes();
    renderLibrary();
    renderMode();
    updateTimeline();
    renderReferenceVersions();
    void motion.load(item).catch(report);
    await updateIndex(version);
  }

  function renderReviewActions() {
    get("file-tag").textContent = active.is_reference ? "Local reference"
      : active.baseline ? "Personal baseline"
        : active.day_slot ? `Day ${active.day_slot} · ${active.week_start}` : "Local video";
    get("baseline").hidden = Boolean(active.is_reference);
    get("baseline").textContent = active.baseline ? "Remove baseline" : "Set as baseline";
    get("baseline").setAttribute("aria-pressed", String(Boolean(active.baseline)));
    renderCompareEntry();
  }

  function previousReview() {
    const activeIndex = reviews.findIndex((item) => item.id === active.id);
    return reviews.slice(activeIndex + 1).find((item) => !item.is_reference);
  }

  function renderCompareEntry() {
    const baseline = reviews.find((item) => item.baseline && item.id !== active.id);
    const previous = previousReview();
    const baselineButton = get("cmp-baseline");
    baselineButton.hidden = !baseline;
    if (baseline) {
      baselineButton.textContent = baseline.day_slot ? `Compare with Day ${baseline.day_slot}` : "Compare with baseline";
    }
    get("cmp-last").hidden = !previous || previous.id === baseline?.id;
  }

  function compareWith(item) {
    draft.mode = "side";
    if (item) {
      draft.comparison = item.id;
      draft.comparison_anchor = null;
    }
    renderComparisons();
    renderMode();
    scheduleSave();
    if (!item) compareSelect.focus();
  }

  function renderVersus() {
    const versus = get("versus");
    const who = (item) => {
      const d = item?.details || {};
      return [d.athlete || item?.name, d.station ? `Station ${d.station}` : "", d.house ? `${d.house} pair` : ""].filter(Boolean).join(" · ");
    };
    get("mine-label").textContent = active ? who(active) : "";
    get("mine-label").hidden = draft?.mode !== "side" || !active;
    get("reference-label").textContent = reference ? who(reference) : "";
    const version = versions.find((entry) => entry.id === draft?.reference_version);
    const label = draft?.mode === "side" && reference ? reference.name
      : version ? `${version.name} v${version.version}` : reference && draft?.mode !== "full" ? reference.name : "";
    versus.hidden = !label;
    versus.textContent = label ? ` vs ${label}` : "";
  }

  function renderReferenceVersions() {
    const select = get("reference-version");
    const options = [new Option("Comparison clip", "")];
    for (const entry of versions) {
      const kind = entry.kind === "composite" ? `composite of ${entry.takes.length}` : "single take";
      options.push(new Option(`${entry.name} v${entry.version} (${kind})`, entry.id));
    }
    select.replaceChildren(...options);
    select.value = versions.some((entry) => entry.id === draft?.reference_version) ? draft.reference_version : "";
    renderVersus();
  }

  function renderDetails() {
    const form = get("details-form");
    const details = active.details || {};
    for (const key of ["athlete", "event", "handedness", "station", "shot", "house", "view"]) {
      form.elements[key].value = details[key] ?? "";
    }
    const inches = details.height_cm ? Math.round(details.height_cm / 2.54) : null;
    form.elements.feet.value = inches ? Math.floor(inches / 12) : "";
    form.elements.inches.value = inches ? inches % 12 : "";
    get("house-label").textContent = details.shot === "singles" ? "House" : "Pair";
    const summary = detailsSummary(details);
    get("details-summary").textContent = summary;
    get("details-summary").hidden = !summary;
  }

  function effectiveWindow() {
    const total = Number.isFinite(video.duration) ? video.duration : Infinity;
    const start = Math.min(draft?.start ?? active?.suggested_start ?? 0, total);
    const end = Math.min(draft?.end ?? active?.suggested_end ?? total, total);
    return start < end ? { start, end } : { start: 0, end: total };
  }

  async function updateIndex(version, tries = 0) {
    if (version !== loadVersion || !active) return;
    const item = active;
    get("retry").hidden = true;
    if (item.scan_status === "pending" && tries < 68) {
      indexStatus.textContent = "Indexing video frames…";
      pollTimer = setTimeout(async () => {
        try {
          const updated = await api(`${ENDPOINT}/${item.id}`);
          if (version !== loadVersion) return;
          // The index and review edits are persisted independently.
          Object.assign(active, {
            scan_status: updated.scan_status,
            suggested_start: updated.suggested_start,
            suggested_end: updated.suggested_end,
          });
          updateTimeline();
          await updateIndex(version, tries + 1);
        } catch (error) {
          if (version !== loadVersion) return;
          indexStatus.textContent = "Frame index unavailable. You can still review the video.";
          get("retry").hidden = false;
        }
      }, 2000);
      return;
    }
    if (item.scan_status === "ready") {
      try {
        const indexed = await api(`${ENDPOINT}/${item.id}/frames`);
        if (version !== loadVersion) return;
        frames = indexed;
        indexStatus.textContent = item.suggested_start != null && draft.start == null
          ? "Suggested preview window" : "Frames indexed";
        void showQuality(item, version);
        return;
      } catch (error) {
        if (version !== loadVersion) return;
      }
    }
    indexStatus.textContent = "Frame index unavailable. Frame stepping is approximate.";
    get("retry").hidden = false;
  }

  /** Recording facts and quality warnings (dark, soft, small, or low frame rate footage). */
  async function showQuality(item, version) {
    const box = get("quality");
    box.hidden = true;
    const quality = await api(`${ENDPOINT}/${item.id}/quality`).catch(() => null);
    if (!quality || version !== loadVersion) return;
    const facts = [
      quality.width && quality.height ? `${quality.width}×${quality.height}` : "",
      quality.fps ? `${Math.round(quality.fps)} fps` : "",
      quality.codec ? quality.codec.toUpperCase() : "",
    ].filter(Boolean).join(" · ");
    const verdict = quality.warnings.length ? quality.warnings.join(" ") : "Light and focus look good for tracking.";
    box.textContent = `Recording: ${facts}. ${verdict} ${quality.tips.join(" ")}`.trim();
    box.classList.toggle("vr-quality-warn", quality.warnings.length > 0);
    box.hidden = false;
  }

  function scheduleSave() {
    changes += 1;
    clearTimeout(autoSaveTimer);
    autoSaveTimer = setTimeout(() => { void flush(); }, 550);
  }

  async function flush() {
    clearTimeout(autoSaveTimer);
    if (saving) {
      if (!await saving) return false;
    }
    if (!active || changes === savedChanges) return true;
    const item = active;
    const version = changes;
    const outgoing = { ...draft, revision: item.revision };
    if (outgoing.comparison && !reviews.some((entry) => entry.id === outgoing.comparison)) {
      outgoing.comparison = "";
    }
    saving = api(`${ENDPOINT}/${item.id}`, { method: "PUT", body: JSON.stringify(outgoing) })
      .then((updated) => {
        item.revision = updated.revision;
        item.settings = updated.settings;
        const inLibrary = reviews.find((entry) => entry.id === item.id);
        if (inLibrary) Object.assign(inLibrary, { revision: updated.revision, settings: updated.settings });
        savedChanges = version;
        return true;
      })
      .catch((error) => {
        get("reload").hidden = false;
        report(error);
        return false;
      })
      .finally(() => { saving = null; });
    if (!await saving) return false;
    return changes === savedChanges || flush();
  }

  /** One button per reference clip by another shooter, best match first: no dropdown needed. */
  function renderQuickCompare(items) {
    const mine = active.details || {};
    const best = suggestedComparison(items);
    const others = items.filter((item) => item.is_reference && item.details?.athlete !== mine.athlete)
      .sort((a, b) => (a === best ? -1 : b === best ? 1 : (a.details?.station ?? 99) - (b.details?.station ?? 99)));
    get("quick-compare").hidden = !others.length;
    get("quick-list").replaceChildren(...others.map((item) => {
      const d = item.details || {};
      const button = document.createElement("button");
      button.type = "button";
      button.className = "vr-quick-item";
      button.dataset.id = item.id;
      const who = d.athlete || "";
      button.textContent = [who, d.station ? `Station ${d.station}` : item.name, d.house ? `${d.house} pair` : ""].filter(Boolean).join(" · ");
      const same = others.filter((other) => other.details?.station === d.station && other.details?.house === d.house);
      if (same.length > 1) button.textContent += ` (${item.name.replace(/\.[^.]+$/, "")})`;
      if (item === best) button.textContent += " ★";
      button.title = `${item.name}${item === best ? " — same station and pair as this clip" : ""}`;
      button.addEventListener("click", () => {
        compareSelect.value = item.id;
        compareSelect.dispatchEvent(new Event("change"));
        if (draft.mode !== "side" && draft.mode !== "mannequin") setMode("side");
        jumpToShot1();
      });
      return button;
    }));
    markQuickCompare();
  }

  function markQuickCompare() {
    for (const button of get("quick-list").children) {
      button.setAttribute("aria-pressed", String(button.dataset.id === (reference?.id ?? "")));
    }
  }

  /** The reference clip that best matches this one: another shooter, same station, then same pair. */
  function suggestedComparison(items) {
    const mine = active.details || {};
    const others = items.filter((item) => item.is_reference && item.details?.athlete !== mine.athlete);
    const score = (item) => {
      const d = item.details || {};
      return (mine.station && d.station === mine.station ? 4 : 0) + (mine.house && d.house === mine.house ? 2 : 0)
        + (mine.shot && d.shot === mine.shot ? 1 : 0);
    };
    return others.sort((a, b) => score(b) - score(a))[0] || null;
  }

  function comparisonOptions() {
    return reviews.filter((item) => item.id !== active.id);
  }

  function renderComparisons() {
    const items = comparisonOptions();
    const baseline = items.find((item) => item.baseline);
    const previous = previousReview();
    const options = [new Option("Choose a video", "")];
    for (const item of items) {
      const prefix = item.baseline ? "Baseline · " : item === previous ? "Last review · " : "";
      const d = item.details || {};
      const about = [d.athlete, d.station ? `Station ${d.station}` : "", d.house ? `${d.house} pair` : ""].filter(Boolean).join(" · ");
      options.push(new Option(`${prefix}${about ? `${about} · ` : ""}${item.name}`, item.id));
    }
    compareSelect.replaceChildren(...options);
    renderQuickCompare(items);
    compareSelect.value = draft.comparison ?? suggestedComparison(items)?.id ?? baseline?.id ?? previous?.id ?? "";
    if (!compareSelect.value) compareSelect.value = "";
    selectReference(items.find((item) => item.id === compareSelect.value));
  }

  function selectReference(item) {
    const next = item || null;
    if (next?.id !== reference?.id) clearPlayer(referenceVideo);
    reference = next;
    markQuickCompare();
    renderLibrary();
    get("reference-label").textContent = next?.name || "";
    if (next) get("reference-status").hidden = true;
    else playerMessage(referenceVideo, "Choose a baseline or add a reference clip.");
    for (const id of ["align-here", "ref-back", "ref-next"]) get(id).disabled = !next;
    get("pair-form").hidden = !next;
    renderVersus();
    renderAlignment();
    void loadReferenceData(next);
    if (active) void motion.loadReference();
    syncReference(true);
  }

  function anchorTime() {
    return draft?.comparison_anchor ?? reference?.settings.start ?? reference?.suggested_start ?? 0;
  }

  function originTime() {
    return draft?.comparison_origin ?? effectiveWindow().start;
  }

  function renderAlignment() {
    if (!reference) {
      get("align-readout").textContent = "";
      return;
    }
    get("align-readout").textContent =
      `Play together from ${clock(originTime(), true)} in ${active.name} = ${clock(anchorTime(), true)} in ${reference.name}.`;
  }

  function renderReferenceTime() {
    get("ref-time").textContent = clock(referenceVideo.currentTime || 0, true);
  }

  async function loadReferenceData(item) {
    referenceFrames = [];
    pairs = [];
    renderPairs();
    if (!item) return;
    const version = loadVersion;
    const [indexed, saved] = await Promise.all([
      item.scan_status === "ready" ? api(`${ENDPOINT}/${item.id}/frames`).catch(() => []) : [],
      api(`${ENDPOINT}/${active.id}/pairs?comparison=${item.id}`).catch((error) => { report(error); return { pairs: [] }; }),
    ]);
    if (version !== loadVersion || reference?.id !== item.id) return;
    referenceFrames = indexed;
    pairs = saved.pairs;
    renderPairs();
  }

  function jumpToPair(pair) {
    pause();
    draft.comparison_origin = pair.time_a;
    draft.comparison_anchor = pair.time_b;
    renderAlignment();
    seek(pair.time_a);
    scheduleSave();
    message(`Both clips paused on “${pair.name}”.`);
  }

  function renderPairs() {
    const list = get("pairs");
    const nodes = pairs.map((pair) => {
      const row = document.createElement("li");
      const name = document.createElement("input");
      name.type = "text";
      name.maxLength = 80;
      name.value = pair.name;
      name.setAttribute("aria-label", "Pair name");
      const times = document.createElement("span");
      times.className = "vr-pair-times";
      times.textContent = `${clock(pair.time_a, true)} · ${clock(pair.time_b, true)}`;
      times.title = `${active.name} at ${clock(pair.time_a, true)}, ${reference?.name} at ${clock(pair.time_b, true)}`;
      const jump = document.createElement("button");
      jump.type = "button";
      jump.className = "btn btn-ghost";
      jump.textContent = "Jump to pair";
      jump.addEventListener("click", () => jumpToPair(pair));
      const update = document.createElement("button");
      update.type = "button";
      update.className = "btn btn-ghost";
      update.textContent = "Use current frames";
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "btn btn-ghost";
      remove.textContent = "Remove";
      remove.setAttribute("aria-label", `Remove pair ${pair.name}`);
      const save = async (changes) => {
        try {
          const updated = await api(`${ENDPOINT}/${active.id}/pairs/${pair.id}`, {
            method: "PUT", body: JSON.stringify({ name: pair.name, time_a: pair.time_a, time_b: pair.time_b, ...changes }),
          });
          Object.assign(pair, updated);
          pairs.sort((a, b) => a.time_a - b.time_a);
          renderPairs();
        } catch (error) { report(error); }
      };
      name.addEventListener("change", () => {
        const value = name.value.trim();
        if (value && value !== pair.name) void save({ name: value });
        else name.value = pair.name;
      });
      update.addEventListener("click", () => {
        if (!Number.isFinite(referenceVideo.duration)) return;
        void save({ time_a: currentFrame(), time_b: referenceVideo.currentTime });
      });
      remove.addEventListener("click", async () => {
        try {
          await api(`${ENDPOINT}/${active.id}/pairs/${pair.id}`, { method: "DELETE" });
          pairs = pairs.filter((entry) => entry.id !== pair.id);
          renderPairs();
        } catch (error) { report(error); }
      });
      row.append(name, times, jump, update, remove);
      return row;
    });
    list.replaceChildren(...nodes);
    get("pairs-empty").hidden = nodes.length > 0;
  }

  function renderMode() {
    if (!draft) return;
    if (simpleMode(draft.mode) !== draft.mode) draft.mode = simpleMode(draft.mode);
    const mode = draft.mode;
    root.dataset.reviewMode = mode;
    get("viewers").classList.toggle("vr-two", mode === "mannequin" || mode === "side");
    get("model").hidden = mode !== "mannequin";
    get("reference").hidden = mode !== "side";
    get("compare").hidden = mode !== "side";
    if (mode !== "side") get("compare-strip").hidden = true;
    get("stick-label").hidden = true; // The gun now has its own button on the 3D stage.
    get("align-hint").hidden = mode !== "overlay";
    overlay.hidden = mode !== "overlay" && mode !== "side";
    overlay.classList.toggle("vr-passive", mode === "side");
    get("stage-note").hidden = overlay.hidden || !get("stage-note").textContent;
    if (mode === "mannequin") void motion.ensureAvatar().then(() => motion.setAvatarView(draft.camera.azimuth, draft.camera.tilt));
    for (const element of root.querySelectorAll("[data-overlay-control]")) element.hidden = mode !== "overlay";
    for (const button of modeButtons) button.setAttribute("aria-pressed", String(button.dataset.mode === mode));
    renderVersus();
    renderCamera();
    syncReference(true);
  }

  function renderCamera({ skipAvatar = false } = {}) {
    if (!draft) return;
    const camera = draft.camera;
    get("lock").checked = camera.locked;
    get("stick").checked = camera.stick;
    const display = draft.display || {};
    for (const field of root.querySelectorAll("[data-display]")) {
      const value = display[field.dataset.display];
      if (field.type === "checkbox") field.checked = value !== false;
      else field.value = value || "both";
    }
    motion.onCameraChange();
    if (!skipAvatar && draft.mode === "mannequin") motion.setAvatarView(camera.azimuth, camera.tilt);
    for (const button of presets) button.disabled = camera.locked;
    for (const field of cameraFields) {
      const key = field.dataset.camera;
      field.value = camera[key];
      field.disabled = camera.locked && key !== "opacity";
      const output = field.parentElement.querySelector("output");
      const unit = ["azimuth", "tilt"].includes(key) ? "°" : "%";
      output.textContent = `${Math.round(camera[key])}${unit}`;
    }
    redraw();
  }

  function redraw() {
    if (!draft || root.hidden || !active) return;
    motion.render(currentFrame());
    drawing?.draw();
  }

  function updateTimeline() {
    if (!active) return;
    const duration = Number.isFinite(video.duration) ? video.duration : 0;
    const current = video.currentTime || 0;
    get("time").textContent = clock(current, true);
    get("note-time").textContent = clock(current, true);
    get("duration").textContent = clock(duration);
    get("play").textContent = video.paused ? "Play" : "Pause";
    scrub.max = duration;
    scrub.value = current;
    scrub.disabled = !duration;
    const { start, end } = effectiveWindow();
    get("window-readout").textContent = Number.isFinite(end)
      ? `${clock(start)}–${clock(end)} window` : "";
    get("window-readout").hidden = !duration;
    if (reference && draft?.comparison_origin == null) renderAlignment();
  }

  function syncReference(force = false) {
    if (!reference || draft?.mode !== "side") {
      referenceVideo.pause();
      return;
    }
    if (!referenceVideo.hasAttribute("src")) referenceVideo.src = mediaURL(reference);
    if (referenceVideo.readyState < 1) return;
    const playing = !video.paused && !video.seeking;
    const desired = pairedTime(playing ? video.currentTime : currentFrame(), originTime(), anchorTime());
    const place = rangeState(desired, referenceVideo.duration);
    if (!place.inside) {
      const seconds = place.by.toFixed(2);
      playerMessage(referenceVideo, place.edge === "before"
        ? `This moment is ${seconds} s before ${reference.name} starts.`
        : `This moment is ${seconds} s after ${reference.name} ends.`);
      referenceVideo.pause();
      if (force) referenceVideo.currentTime = place.target;
      return;
    }
    playerMessage(referenceVideo, "");
    referenceVideo.playbackRate = video.playbackRate;
    if (playing) {
      if (force || Math.abs(referenceVideo.currentTime - desired) > 0.12) referenceVideo.currentTime = desired;
      if (referenceVideo.paused) void referenceVideo.play().catch(() => {});
      return;
    }
    referenceVideo.pause();
    const target = snapTime(referenceFrames, desired);
    if (force || Math.abs(referenceVideo.currentTime - target) > 0.0005) referenceVideo.currentTime = target;
  }

  function seek(time) {
    if (!Number.isFinite(video.duration)) return;
    presentedTime = null;
    video.currentTime = clamp(time, 0, video.duration);
    updateTimeline();
    syncReference(true);
  }

  function currentFrame() {
    return video.paused && presentedTime !== null && Math.abs(video.currentTime - presentedTime) < 0.2
      ? presentedTime : video.currentTime;
  }

  function step(direction) {
    video.pause();
    seek(stepTime(frames, currentFrame(), direction));
  }

  function onTime() {
    updateTimeline();
    if (!draft) return;
    redraw();
    const { start, end } = effectiveWindow();
    if (get("loop").checked && !video.paused && video.currentTime >= end) seek(start);
    else syncReference();
  }

  function playerMessage(player, text) {
    const box = get(player === video ? "media-status" : "reference-status");
    box.textContent = text;
    box.hidden = !text;
  }

  async function recoverPlayback(player) {
    const item = player === video ? active : reference;
    if (!item || !player.getAttribute("src") || player.error?.code === 1) return;
    const sameItem = () => (player === video ? active : reference)?.id === item.id;
    if (item.playback_copy || (attemptedCopies.has(item.id) && !copyJobs.has(item.id))) {
      playerMessage(player, "This video could not be played. Try an H.264 MP4 export.");
      return;
    }
    try {
      playerMessage(player, "Creating a browser-compatible playback copy…");
      if (!copyJobs.has(item.id)) {
        attemptedCopies.add(item.id);
        const job = api(`${ENDPOINT}/${item.id}/playback-copy`, { method: "POST" })
          .finally(() => copyJobs.delete(item.id));
        copyJobs.set(item.id, job);
      }
      const updated = await copyJobs.get(item.id);
      if (!sameItem()) return;
      item.playback_copy = updated.playback_copy;
      const inLibrary = reviews.find((entry) => entry.id === item.id);
      if (inLibrary) inLibrary.playback_copy = updated.playback_copy;
      player.src = mediaURL(item);
      player.load();
    } catch (error) {
      if (sameItem()) playerMessage(player, error.message);
    }
  }

  function renderNotes() {
    const nodes = [...draft.notes].sort((a, b) => a.time - b.time).map((note) => {
      const row = document.createElement("li");
      const jump = document.createElement("button");
      jump.type = "button";
      jump.className = "btn btn-ghost";
      jump.textContent = clock(note.time, true);
      jump.addEventListener("click", () => { pause(); seek(note.time); });
      const text = document.createElement("span");
      text.textContent = note.text;
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "btn btn-ghost";
      remove.textContent = "Remove";
      remove.setAttribute("aria-label", `Remove note at ${clock(note.time, true)}`);
      remove.addEventListener("click", () => {
        draft.notes = draft.notes.filter((entry) => entry.id !== note.id);
        renderNotes();
        scheduleSave();
      });
      row.append(jump, text, remove);
      return row;
    });
    get("notes").replaceChildren(...nodes);
    get("notes-empty").hidden = nodes.length > 0;
  }

  function bindInput(id, asReference) {
    const input = get(id);
    input.addEventListener("change", () => {
      const files = [...input.files];
      input.value = "";
      void upload(files, asReference);
    });
  }
  motion = createMotion({
    api, report, message, video, overlay, root,
    draft: () => draft,
    comparison: () => reference,
    setAlignment: (mine, theirs) => {
      if (!draft || draft.comparison_origin != null) return;
      draft.comparison_origin = Math.round(mine * 1e6) / 1e6;
      draft.comparison_anchor = Math.round(theirs * 1e6) / 1e6;
      renderAlignment();
      syncReference(true);
      scheduleSave();
    },
    frames: () => frames,
    scheduleSave,
    currentFrame,
    pause,
    setMode,
    redraw,
    renderCamera,
    versions: () => versions,
    showSideBySide: ({ reviewId, mine, theirs, label }) => {
      const item = reviews.find((entry) => entry.id === reviewId);
      if (!item) return message("That reference clip is no longer in the library.");
      pause();
      draft.comparison = item.id;
      draft.comparison_origin = Math.round(mine * 1e6) / 1e6;
      draft.comparison_anchor = Math.round(theirs * 1e6) / 1e6;
      draft.mode = "side";
      renderComparisons();
      renderMode();
      seek(mine);
      scheduleSave();
      message(`Side by side at ${label}: your clip on the left, ${item.name} on the right. Play to watch both from here.`);
      get("viewers").scrollIntoView({ behavior: "smooth", block: "start" });
    },
    history: () => reviews
      .filter((item) => !item.is_reference && item.id !== active?.id && Object.keys(item.settings?.key_positions || {}).length)
      .sort((a, b) => a.created_at.localeCompare(b.created_at)),
    useVersion: (id) => {
      draft.reference_version = id;
      get("reference-version").value = id;
      scheduleSave();
      renderVersus();
      void motion.loadReference();
    },
    seek: (time, { pause: stop = false } = {}) => {
      if (stop) pause();
      seek(time);
    },
  });

  bindInput("file", false);
  bindInput("ref-file", true);
  renderSimple();
  get("simple-toggle").addEventListener("click", () => {
    simple = !simple;
    localStorage.setItem("vr-simple", simple ? "1" : "0");
    renderSimple();
    if (draft) renderMode();
    redraw();
  });

  for (const button of modeButtons) {
    button.addEventListener("click", () => {
      draft.mode = button.dataset.mode;
      renderMode();
      scheduleSave();
    });
  }
  for (const field of cameraFields) {
    field.addEventListener("input", () => {
      draft.camera[field.dataset.camera] = Number(field.value);
      renderCamera();
      scheduleSave();
    });
  }
  for (const button of presets) {
    button.addEventListener("click", () => {
      draft.camera.azimuth = Number(button.dataset.preset);
      draft.camera.tilt = 0;
      renderCamera();
      scheduleSave();
    });
  }
  for (const field of root.querySelectorAll("[data-display]")) {
    field.addEventListener("change", () => {
      draft.display = { ...(draft.display || {}), [field.dataset.display]: field.type === "checkbox" ? field.checked : field.value };
      scheduleSave();
      redraw();
    });
  }
  for (const [id, key] of [["lock", "locked"], ["stick", "stick"]]) {
    get(id).addEventListener("change", (event) => {
      const input = event.currentTarget;
      draft.camera[key] = input.type === "checkbox" ? input.checked : input.value;
      renderCamera();
      scheduleSave();
    });
  }

  function bindDrag(surface) {
    surface.addEventListener("pointerdown", (event) => {
      if (!draft || draft.camera.locked || event.button !== 0) return;
      surface.setPointerCapture(event.pointerId);
      drag = { id: event.pointerId, x: event.clientX, y: event.clientY };
    });
    surface.addEventListener("pointermove", (event) => {
      if (!drag || drag.id !== event.pointerId || draft.camera.locked) return;
      const dx = event.clientX - drag.x;
      const dy = event.clientY - drag.y;
      if (surface === overlay) {
        const { width, height } = surface.getBoundingClientRect();
        const aspect = video.videoWidth / video.videoHeight;
        const viewWidth = aspect ? Math.min(width, height * aspect) : width;
        const viewHeight = aspect ? Math.min(height, width / aspect) : height;
        draft.camera.x = clamp(draft.camera.x + 100 * dx / viewWidth, -50, 50);
        draft.camera.y = clamp(draft.camera.y + 100 * dy / viewHeight, -50, 50);
      } else {
        draft.camera.azimuth = ((draft.camera.azimuth + dx * 0.6 + 540) % 360) - 180;
        draft.camera.tilt = clamp(draft.camera.tilt + dy * 0.35, -30, 30);
      }
      drag.x = event.clientX;
      drag.y = event.clientY;
      renderCamera();
      scheduleSave();
    });
    surface.addEventListener("lostpointercapture", () => { drag = null; });
  }
  overlay.addEventListener("pointerdown", (event) => {
    if (!motion.state.tool) return;
    event.stopImmediatePropagation();
    void motion.handleOverlayClick(event);
  }, true);
  bindDrag(overlay);
  drawing = createDrawing({
    canvas: get("draw"), video,
    onChange: (tool) => {
      get("draw-line").setAttribute("aria-pressed", String(tool === "line"));
      get("draw-angle").setAttribute("aria-pressed", String(tool === "angle"));
      get("draw-clear").hidden = drawing.count === 0;
      get("draw-hint").textContent = drawing.hint();
    },
  });
  get("draw-line").addEventListener("click", () => { pause(); drawing.setTool("line"); });
  get("draw-angle").addEventListener("click", () => { pause(); drawing.setTool("angle"); });
  get("draw-clear").addEventListener("click", () => drawing.clear());
  get("still").addEventListener("click", () => { void saveStill(); });

  async function saveStill() {
    if (!active) return;
    pause();
    const blob = await captureStill(video, [overlay, get("draw")]);
    if (!blob) return message("The frame is not ready yet. Try again in a moment.");
    const link = document.createElement("a");
    const time = clock(currentFrame(), true).replace(/[:.]/g, "-");
    link.href = URL.createObjectURL(blob);
    link.download = `${active.name.replace(/\.[^.]+$/, "")}-${time}.png`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 5000);
    message("Still saved with the landmarks and drawings that are showing.");
  }

  // Keyboard shortcuts while a clip is open, except when typing in a field.
  document.addEventListener("keydown", (event) => {
    if (root.hidden || !active || !root.offsetParent) return;
    const target = event.target;
    if (target.closest?.("input, textarea, select, [contenteditable]") || event.metaKey || event.ctrlKey || event.altKey) return;
    const key = event.key;
    if (key === " ") get("play").click();
    else if (key === "ArrowLeft" || key === "ArrowRight") {
      const direction = key === "ArrowLeft" ? -1 : 1;
      if (event.shiftKey) {
        pause();
        seek(currentFrame() + direction);
      } else step(direction);
    } else if (key === "n" || key === "N" || key === "b" || key === "B") {
      pause();
      get("note").focus();
    } else if (key === "l" || key === "L") { pause(); drawing.setTool("line"); }
    else if (key === "a" || key === "A") { pause(); drawing.setTool("angle"); }
    else if (key === "s" || key === "S") void saveStill();
    else if (key === "Escape" && drawing.tool) drawing.setTool(drawing.tool);
    else return;
    event.preventDefault();
  });

  const resize = new ResizeObserver(redraw);
  resize.observe(get("stage"));
  resize.observe(get("model"));

  get("play").addEventListener("click", () => {
    if (!video.paused) { pause(); return; }
    const { start, end } = effectiveWindow();
    if (get("loop").checked && (video.currentTime < start || video.currentTime >= end)) seek(start);
    void video.play().catch((error) => {
      if (error.name !== "AbortError" && !video.error) playerMessage(video, "The video is still loading.");
    });
  });
  get("frame-back").addEventListener("click", () => step(-1));
  get("frame-next").addEventListener("click", () => step(1));
  scrub.addEventListener("input", () => seek(Number(scrub.value)));
  get("speed").addEventListener("change", (event) => {
    video.playbackRate = Number(event.currentTarget.value);
    syncReference();
  });
  get("mute").addEventListener("change", (event) => { video.muted = event.currentTarget.checked; });
  get("start").addEventListener("click", () => {
    const start = currentFrame();
    if (!video.duration || start >= effectiveWindow().end) return message("Choose a frame before the window end.");
    draft.start = start;
    draft.end = effectiveWindow().end;
    updateTimeline();
    scheduleSave();
  });
  get("end").addEventListener("click", () => {
    const end = currentFrame();
    if (!video.duration || end <= effectiveWindow().start) return message("Choose a frame after the window start.");
    draft.start = effectiveWindow().start;
    draft.end = end;
    updateTimeline();
    scheduleSave();
  });
  get("reset").addEventListener("click", () => {
    if (!Number.isFinite(video.duration)) return;
    draft.start = 0;
    draft.end = video.duration;
    updateTimeline();
    scheduleSave();
  });

  for (const event of ["timeupdate", "playing", "play", "pause", "ended", "seeked", "seeking", "ratechange"]) {
    video.addEventListener(event, onTime);
  }
  video.addEventListener("ended", () => {
    if (get("loop").checked) {
      seek(effectiveWindow().start);
      void video.play().catch(() => {});
    }
  });
  video.addEventListener("loadedmetadata", () => {
    video.playbackRate = Number(get("speed").value);
    playerMessage(video, "");
    updateTimeline();
    redraw();
  });
  referenceVideo.addEventListener("loadedmetadata", () => {
    playerMessage(referenceVideo, "");
    syncReference(true);
  });
  for (const event of ["timeupdate", "seeked", "loadedmetadata"]) {
    referenceVideo.addEventListener(event, renderReferenceTime);
  }
  if (typeof video.requestVideoFrameCallback === "function") {
    const presented = (_now, metadata) => {
      presentedTime = metadata.mediaTime;
      onTime();
      video.requestVideoFrameCallback(presented);
    };
    video.requestVideoFrameCallback(presented);
  }
  video.addEventListener("error", () => { void recoverPlayback(video); });
  referenceVideo.addEventListener("error", () => { void recoverPlayback(referenceVideo); });

  compareSelect.addEventListener("change", () => {
    draft.comparison = compareSelect.value;
    draft.comparison_anchor = null;
    draft.comparison_origin = null;
    selectReference(reviews.find((item) => item.id === draft.comparison));
    scheduleSave();
  });
  function stepReference(direction) {
    if (!reference || !Number.isFinite(referenceVideo.duration)) return;
    referenceVideo.pause();
    referenceVideo.currentTime = Math.min(stepTime(referenceFrames, referenceVideo.currentTime, direction), referenceVideo.duration);
  }
  get("ref-back").addEventListener("click", () => stepReference(-1));
  get("ref-next").addEventListener("click", () => stepReference(1));
  get("align-here").addEventListener("click", () => {
    if (!reference || !Number.isFinite(referenceVideo.duration) || !Number.isFinite(video.duration)) return;
    pause();
    draft.comparison_origin = currentFrame();
    draft.comparison_anchor = referenceVideo.currentTime;
    renderAlignment();
    playerMessage(referenceVideo, "");
    scheduleSave();
    message("Clips aligned on these frames.");
  });
  get("pair-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!reference || !Number.isFinite(referenceVideo.duration)) return;
    const input = get("pair-name");
    const item = active;
    const comparison = reference;
    const body = {
      comparison_id: comparison.id, name: input.value.trim(),
      time_a: currentFrame(), time_b: referenceVideo.currentTime,
    };
    if (!body.name) return;
    try {
      const saved = await api(`${ENDPOINT}/${item.id}/pairs`, { method: "POST", body: JSON.stringify(body) });
      if (active?.id !== item.id || reference?.id !== comparison.id) return;
      pairs.push(saved);
      pairs.sort((a, b) => a.time_a - b.time_a);
      input.value = "";
      renderPairs();
      message(`Saved pair “${saved.name}”.`);
    } catch (error) { report(error); }
  });

  get("retry").addEventListener("click", async () => {
    const version = loadVersion;
    try {
      const item = await api(`${ENDPOINT}/${active.id}/index`, { method: "POST" });
      if (version === loadVersion) {
        active.scan_status = item.scan_status;
        await updateIndex(version);
      }
    } catch (error) { report(error); }
  });
  get("save").addEventListener("click", async () => {
    if (await flush()) {
      get("reload").hidden = true;
      message("Review saved.");
    }
  });
  get("reload").addEventListener("click", async () => {
    if (!active) return;
    try {
      const latest = await api(`${ENDPOINT}/${active.id}`);
      savedChanges = changes;
      await openReview(latest);
      message("Reloaded the saved review.");
    } catch (error) { report(error); }
  });
  get("baseline").addEventListener("click", async () => {
    if (!active) return;
    const item = active;
    try {
      const updated = await api(`${ENDPOINT}/${item.id}/baseline`, {
        method: "PUT", body: JSON.stringify({ enabled: !item.baseline }),
      });
      for (const entry of reviews) {
        if (entry.id === item.id) entry.baseline = updated.baseline;
        else if (updated.baseline) entry.baseline = 0;
      }
      if (active?.id === item.id) {
        active.baseline = updated.baseline;
        renderReviewActions();
        renderComparisons();
      }
      renderLibrary();
      message(updated.baseline ? "Personal baseline saved." : "Personal baseline removed.");
    } catch (error) { report(error); }
  });
  get("note-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const input = get("note");
    const text = input.value.trim();
    if (!text || !video.duration) return;
    if (draft.notes.length >= 200) return message("This review already has 200 notes.");
    draft.notes.push({ id: crypto.randomUUID(), time: currentFrame(), text });
    input.value = "";
    renderNotes();
    scheduleSave();
  });

  get("reference-version").addEventListener("change", (event) => {
    draft.reference_version = event.currentTarget.value || null;
    scheduleSave();
    renderVersus();
    void motion.loadReference();
  });

  get("cmp-baseline").addEventListener("click", () =>
    compareWith(reviews.find((item) => item.baseline && item.id !== active.id)));
  get("cmp-last").addEventListener("click", () => compareWith(previousReview()));
  get("cmp-choose").addEventListener("click", () => compareWith(null));

  const detailsForm = get("details-form");
  detailsForm.elements.shot.addEventListener("change", () => {
    get("house-label").textContent = detailsForm.elements.shot.value === "singles" ? "House" : "Pair";
  });
  detailsForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!active) return;
    const item = active;
    const fields = detailsForm.elements;
    const feet = fields.feet.valueAsNumber;
    const inches = Number.isFinite(fields.inches.valueAsNumber) ? fields.inches.valueAsNumber : 0;
    const body = {
      athlete: fields.athlete.value, event: fields.event.value,
      height_cm: Number.isFinite(feet) ? Math.round((feet * 12 + inches) * 2.54 * 100) / 100 : null,
    };
    for (const key of ["handedness", "shot", "house", "view"]) body[key] = fields[key].value || null;
    body.station = fields.station.value ? Number(fields.station.value) : null;
    try {
      const updated = await api(`${ENDPOINT}/${item.id}/details`, { method: "PUT", body: JSON.stringify(body) });
      item.details = updated.details;
      const inLibrary = reviews.find((entry) => entry.id === item.id);
      if (inLibrary) inLibrary.details = updated.details;
      if (active?.id === item.id) renderDetails();
      renderLibrary();
      message("Clip details saved.");
    } catch (error) { report(error); }
  });

  const bookmarkForm = get("bookmark-form");
  bookmarkForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const fields = bookmarkForm.elements;
    const start = parseClock(fields.start.value);
    const end = parseClock(fields.end.value);
    if (!Number.isFinite(start) || Number.isNaN(end)) {
      message("Enter times as seconds or h:mm:ss, for example 1:26:10.");
      return;
    }
    const body = {
      event: fields.event.value, label: fields.label.value, url: fields.url.value, start, end,
      view: fields.view.value.trim() || null, description: fields.description.value.trim() || null,
    };
    try {
      const saved = await api(`${ENDPOINT}/bookmarks`, { method: "POST", body: JSON.stringify(body) });
      bookmarks.push(saved);
      bookmarkForm.reset();
      renderLibrary();
      message("Bookmark saved.");
    } catch (error) { report(error); }
  });

  const menu = root.querySelector(".vr-menu");
  menu.addEventListener("click", (event) => {
    if (event.target.closest(".vr-menu-items .btn")) menu.open = false;
  });

  const deleteButton = get("delete");
  const deleteDialog = get("delete-dialog");
  deleteButton.addEventListener("click", () => {
    deleteDialog.returnValue = "cancel";
    deleteDialog.showModal();
  });
  deleteDialog.addEventListener("close", async () => {
    if (deleteDialog.returnValue !== "delete" || !active) return;
    clearTimeout(autoSaveTimer);
    const item = active;
    try {
      if (saving) await saving;
      await api(`${ENDPOINT}/${item.id}`, { method: "DELETE" });
      if (active?.id === item.id) clearReview();
      await open(session);
      message("Video deleted.");
    } catch (error) { report(error); }
  });

  return { open, pause };
}
