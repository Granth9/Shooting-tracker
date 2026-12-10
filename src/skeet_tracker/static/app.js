import { createVideoReview } from "./video-review.js?v=34";

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

function setText(sel, text) {
  const el = $(sel);
  if (el) el.textContent = text;
}

function pct(rate) {
  if (rate == null || Number.isNaN(rate)) return "—";
  return `${(rate * 100).toFixed(1)}%`;
}

function evidenceSection(title, bodyHtml) {
  if (!bodyHtml) return "";
  return `<div class="plan-evidence-section"><strong>${escapeText(title)}</strong>${bodyHtml}</div>`;
}

function evidenceBlock(ev) {
  if (!ev || !ev.headline) return "";
  const status = escapeText(ev.status || "");
  const rounds = ev.rounds || {};
  const drills = ev.drills || {};
  const todayR = rounds.today || {};
  const priorR = rounds.prior || {};
  const todayD = drills.today || {};
  const priorD = drills.prior || {};
  const low = ev.low_rounds;
  const trend = ev.trend;
  const within = ev.within_day;
  const transfer = ev.transfer;
  const contexts = ev.contexts;
  const effort = ev.effort;
  const alertNote =
    ev.alert_checked && ev.alert_allowed
      ? `<p class="plan-evidence-note">Checked against your log</p>`
      : ev.alert_checked && ev.alert_allowed === false
        ? `<p class="plan-evidence-note">Alert held back — hasn’t persisted in your history</p>`
        : "";

  const lowHtml = low?.low_count
    ? `<p>${low.low_count} of ${low.total_rounds} rounds below your day average</p>`
    : "";
  const trendHtml = trend?.rolling_mean != null
    ? `<p>Trend ${escapeText(trend.trend || "—")} · rolling ${pct(trend.rolling_mean)}${trend.label && ev.alert_allowed !== false ? ` · ${escapeText(trend.label)}` : ""}</p>`
    : "";
  const withinHtml = within
    ? `<p>${escapeText(within.label || "")}</p>
      <details class="plan-evidence-scores"><summary>Round scores</summary>
        <ul>${(within.scores || [])
          .map(
            (s) =>
              `<li>${s.hits}/${s.attempts} (${pct(s.rate)})${s.event_type ? ` · ${escapeText(s.event_type)}` : ""}</li>`
          )
          .join("")}</ul>
      </details>`
    : "";

  let transferHtml = "";
  if (transfer) {
    const bits = [];
    if (transfer.seen_in_drills?.length) {
      bits.push(
        `<p><em>Seen in drills</em> · ${transfer.seen_in_drills
          .map((x) => `St${escapeText(x.station)} ${escapeText(x.date)}`)
          .join(", ")}</p>`
      );
    }
    if (transfer.also_in_later_rounds?.length) {
      bits.push(
        `<p><em>Also seen in later full rounds</em> · ${transfer.also_in_later_rounds
          .map((x) => `St${escapeText(x.station)} → ${escapeText(x.follow_up_date)}`)
          .join(", ")}</p>`
      );
    }
    if (transfer.follow_up_missing?.length) {
      bits.push(
        `<p><em>Follow-up still missing</em> · ${transfer.follow_up_missing
          .map((x) => `St${escapeText(x.station)} ${escapeText(x.date)}`)
          .join(", ")}</p>`
      );
    }
    transferHtml = bits.join("");
  }

  let contextHtml = "";
  if (contexts) {
    contextHtml = Object.entries(contexts)
      .map(([k, v]) => {
        const label = k === "competition" ? "Competition" : k === "drill" ? "Drills" : "Practice";
        if (v.thin) {
          return `<p><em>${label}</em> · ${escapeText(v.note || `Only ${v.prior?.n_days ?? 0} available`)}</p>`;
        }
        const t = v.today || {};
        const p = v.prior || {};
        if (!t.attempts && !p.attempts) return "";
        return `<p><em>${label}</em> · today ${pct(t.rate)} (${t.hits ?? 0}/${t.attempts ?? 0}) · prior ${pct(p.rate)} · ${p.n_days ?? 0} days</p>`;
      })
      .filter(Boolean)
      .join("");
  }

  const effortHtml = effort?.label
    ? `<p>${escapeText(effort.label)} · ${effort.prior_n} earlier sessions</p>`
    : ev.logged_rpe != null
      ? `<p>Logged effort · RPE ${ev.logged_rpe}/10</p>`
      : "";

  const sections = [
    evidenceSection("Low rounds", lowHtml),
    evidenceSection("Unusual vs trend", trendHtml),
    evidenceSection("Inside the score", withinHtml),
    evidenceSection("Transfer", transferHtml),
    evidenceSection("By context", contextHtml),
    evidenceSection("Effort", effortHtml),
    evidenceSection(
      "Full rounds",
      ev.rounds ? `<p>Session ${todayR.hits ?? 0}/${todayR.attempts ?? 0} (${pct(todayR.rate)})</p>
       <p>Prior ${priorR.n_days ?? 0} days · ${priorR.hits ?? 0}/${priorR.attempts ?? 0} (${pct(priorR.rate)}) · comparable ${priorR.comparable_days ?? 0}</p>`
      : ""
    ),
    evidenceSection(
      "Drills",
      todayD.attempts || priorD.attempts
        ? `<p>Session ${todayD.hits ?? 0}/${todayD.attempts ?? 0} (${pct(todayD.rate)})</p>
           <p>Prior ${priorD.n_days ?? 0} days · ${priorD.hits ?? 0}/${priorD.attempts ?? 0} (${pct(priorD.rate)})</p>`
        : ""
    ),
  ]
    .filter(Boolean)
    .join("");

  return `<details class="plan-evidence status-${status}">
    <summary>${escapeText(ev.headline)}</summary>
    <div class="plan-evidence-body">
      <p class="plan-evidence-note">${[
        ev.focus_date,
        { linked: "Linked logs", date: "Matched by date", ambiguous: "Link the logs to a session to compare results" }[ev.log_source],
      ].filter(Boolean).map(escapeText).join(" · ")}</p>
      ${alertNote}
      ${sections}
    </div>
  </details>`;
}

function fmt(n, digits = 2) {
  if (n == null || Number.isNaN(n)) return "—";
  return Number(n).toFixed(digits);
}

function showToast(msg, isError = false) {
  const el = $("#toast");
  el.hidden = false;
  el.textContent = msg;
  el.classList.toggle("is-error", isError);
  clearTimeout(showToast._t);
  showToast._t = setTimeout(() => {
    el.hidden = true;
  }, 3200);
}

async function api(path, opts) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(opts?.headers || {}) },
    ...opts,
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = body.detail || JSON.stringify(body);
    } catch {
      /* ignore */
    }
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  if (res.status === 204) return null;
  return res.json();
}

/* ---------- Navigation ---------- */
const videoReview = createVideoReview({ api, showToast });

function showView(name, logMode) {
  if (name !== "video") videoReview.pause();
  $$(".view").forEach((v) => {
    const on = v.id === `view-${name}`;
    v.hidden = !on;
    v.classList.toggle("is-visible", on);
  });
  $$(".nav-btn").forEach((b) => {
    b.classList.toggle("is-active", b.dataset.view === name);
  });
  const loaders = {
    overview: loadOverview,
    plan: loadPlan,
    log: () => ensureLogReady(logMode),
    results: loadResults,
    stations: loadStations,
    doubles: loadDoubles,
    readiness: loadReadiness,
    video: () => videoReview.open(logMode),
  };
  return loaders[name]?.();
}

let planState = null;
let pendingPlanTemplateId = "";

const PLAN_LINK_KEY = "planSessionLink";
const PLAN_OPEN_DAY_KEY = "planDayOpen";

function markPlanReturn() {
  try {
    sessionStorage.setItem("planReturn", "1");
  } catch {
    /* private mode */
  }
}

function consumePlanReturn() {
  try {
    if (sessionStorage.getItem("planReturn") === "1") {
      sessionStorage.removeItem("planReturn");
      return true;
    }
  } catch {
    /* private mode */
  }
  return false;
}

function stashPlanSessionLink({
  weekStart,
  daySlot,
  stepIndex,
  templateId,
} = {}) {
  try {
    if (!weekStart || daySlot == null || Number.isNaN(Number(daySlot))) {
      sessionStorage.removeItem(PLAN_LINK_KEY);
      return;
    }
    sessionStorage.setItem(
      PLAN_LINK_KEY,
      JSON.stringify({
        plan_week_start: String(weekStart),
        plan_day_slot: Number(daySlot),
        plan_step_index:
          stepIndex == null || stepIndex === "" || Number.isNaN(Number(stepIndex))
            ? null
            : Number(stepIndex),
        plan_template_id: templateId || null,
      })
    );
  } catch {
    /* private mode */
  }
}

function consumePlanSessionLink() {
  try {
    const raw = sessionStorage.getItem(PLAN_LINK_KEY);
    sessionStorage.removeItem(PLAN_LINK_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (!parsed?.plan_week_start || parsed.plan_day_slot == null) return null;
    return parsed;
  } catch {
    return null;
  }
}

function peekPlanSessionLink() {
  try {
    const raw = sessionStorage.getItem(PLAN_LINK_KEY);
    if (!raw) return null;
    return JSON.parse(raw);
  } catch {
    return null;
  }
}

function rememberOpenPlanDay(weekStart, daySlot) {
  try {
    if (!weekStart || daySlot == null) return;
    sessionStorage.setItem(PLAN_OPEN_DAY_KEY, `${weekStart}:${daySlot}`);
  } catch {
    /* private mode */
  }
}

function readRememberedOpenPlanDay() {
  try {
    const raw = sessionStorage.getItem(PLAN_OPEN_DAY_KEY);
    if (!raw) return null;
    const [weekStart, slot] = raw.split(":");
    if (!weekStart || slot == null) return null;
    return { weekStart, daySlot: Number(slot) };
  } catch {
    return null;
  }
}

function focusPlanNextUp() {
  const fixing = $(".plan-day.is-fixing");
  if (fixing) {
    fixing.scrollIntoView({ behavior: "smooth", block: "nearest" });
    return;
  }
  const openDay = $(".plan-day[open]");
  if (openDay) {
    openDay.scrollIntoView({ behavior: "smooth", block: "nearest" });
    return;
  }
  const card = $(".plan-next-card");
  if (!card) return;
  card.scrollIntoView({ behavior: "smooth", block: "start" });
}

function planSessionStarted(day) {
  return Boolean(day.session?.started_at || day.linked_rounds > 0);
}

function canEditPlanBlocks(day) {
  return !day.completed && !day.skipped && day.day_type !== "match" && !planSessionStarted(day);
}

function dayStatusChip(day) {
  if (day.completed) return `<span class="plan-status-chip is-done">Done</span>`;
  if (day.skipped) return `<span class="plan-status-chip is-skipped">Skipped</span>`;
  if (planSessionStarted(day))
    return `<span class="plan-status-chip is-locked" title="Uses the version you started">Started</span>`;
  if (day.day_type === "match")
    return `<span class="plan-status-chip is-locked" title="Fixed match session">Fixed</span>`;
  return `<span class="plan-status-chip is-open" title="Editable until you start">Can update</span>`;
}

function dayRowHint(day) {
  if (day.session?.job_line) return day.session.job_line;
  const steps = day.session?.steps || [];
  const first = steps.find(
    (s) =>
      s.kind !== "mobility" &&
      s.kind !== "setup" &&
      s.kind !== "break" &&
      (s.title || s.estimated_shots)
  );
  return first?.title || "";
}

/* ---------- Plan ---------- */
function volumeBadge(dayType) {
  if (dayType === "training") return '<span class="vol-badge vol-mid">Training</span>';
  if (dayType === "taper") return `<span class="vol-badge vol-taper">Taper</span>`;
  if (dayType === "on_site") return `<span class="vol-badge vol-onsite">On-site</span>`;
  if (dayType === "coach") return `<span class="vol-badge vol-coach">Coach</span>`;
  if (dayType === "match") return `<span class="vol-badge vol-match">Match</span>`;
  if (dayType === "dual_peak") return `<span class="vol-badge vol-dual_peak">Dual-peak</span>`;
  if (dayType === "dress") return `<span class="vol-badge vol-dress">Dress</span>`;
  if (dayType === "qual_125") return `<span class="vol-badge vol-qual_125">Qual 125</span>`;
  const label = dayType === "high" ? "High" : dayType === "mid" ? "Mid" : "Low";
  return `<span class="vol-badge vol-${dayType || "low"}">${label}</span>`;
}

function recountSessionShots(session) {
  if (!session?.steps) return session;
  const total = session.steps.reduce(
    (sum, s) => sum + (Number(s.estimated_shots) || 0),
    0
  );
  return { ...session, estimated_shots: total };
}

const PLAN_REMOVAL_REASONS = ["Duplicate", "Doesn’t fit today", "Other"];

function planStepKey(step) {
  return JSON.stringify([step.kind, step.template_id, step.title, step.estimated_shots]);
}

function planStepDifference(left, right) {
  const keys = right.map(planStepKey);
  return left.filter((step) => {
    const match = keys.indexOf(planStepKey(step));
    if (match < 0) return true;
    keys.splice(match, 1);
    return false;
  });
}

const automaticPlanBaselines = new Map();

function trackAutomaticPlanChanges(previous, current) {
  const oldWeeks = [previous?.this_week, previous?.next_week];
  const eligible = (day) => day?.session?.steps &&
    canEditPlanBlocks(day) && !day.locked && !day.edited;
  const active = new Set();
  for (const week of [current.this_week, current.next_week]) {
    if (!week) continue;
    const oldWeek = oldWeeks.find((item) => item?.week_start === week.week_start);
    for (const day of week.days || []) {
      if (!eligible(day)) continue;
      const key = `${week.week_start}:${day.slot}`;
      active.add(key);
      const old = oldWeek?.days?.find((item) => item.slot === day.slot);
      if (eligible(old) && old.session.steps.map(planStepKey).join() !== day.session.steps.map(planStepKey).join()) {
        automaticPlanBaselines.set(key, old.session.steps);
      }
    }
  }
  for (const key of automaticPlanBaselines.keys()) {
    if (!active.has(key)) automaticPlanBaselines.delete(key);
  }
}

function renderPlanChanges(day, week) {
  if (!day?.session) return "";
  const { steps = [], planner_edits: edits } = day.session;
  const automatic = automaticPlanBaselines.get(`${week?.week_start}:${day.slot}`);
  const baseline = automatic || edits?.baseline;
  const removed = baseline ? planStepDifference(baseline, steps) : [];
  const added = baseline ? planStepDifference(steps, baseline) : [];
  const reordered = baseline && !added.length && !removed.length &&
    baseline.map(planStepKey).join() !== steps.map(planStepKey).join();
  const changeLines = [
    ...removed.map((step) => `Removed · ${step.title || "Block"}`),
    ...added.map((step) => `Added · ${step.title || "Block"}`),
    ...(reordered ? ["Block order changed"] : []),
  ];
  const originalTotal = baseline?.reduce((sum, step) => sum + (Number(step.estimated_shots) || 0), 0);
  if (originalTotal != null && originalTotal !== day.session.estimated_shots) {
    changeLines.push(`Planned total · ${originalTotal} → ${day.session.estimated_shots}`);
  }
  const removals = new Map();
  for (const other of week?.days || []) {
    for (const { step } of other.session?.planner_edits?.removals || []) {
      if (!step?.template_id) continue;
      const record = removals.get(step.template_id) || { title: step.title || "Block", days: new Set() };
      record.days.add(other.slot);
      removals.set(step.template_id, record);
    }
  }
  const repeated = [...removals.values()].filter(({ days }) => days.size > 1);
  if (!changeLines.length && !repeated.length) return "";
  return `<aside class="plan-changes" aria-label="What changed">
    <p class="plan-changes-title">${automatic ? "Latest automatic update" : "What changed"}</p>
    ${changeLines.length ? `<ul>${changeLines.map((line) => `<li>${escapeText(line)}</li>`).join("")}</ul>` : ""}
    ${repeated.length ? `<ul class="plan-changes-repeat">
      ${repeated.map(({ title, days }) => `<li>Removed on ${days.size} days · ${escapeText(title)}</li>`).join("")}
    </ul>` : ""}
  </aside>`;
}

async function savePlanSessionDraft(card, session, { completed } = {}) {
  const notesEl = $(".plan-session-notes", card);
  const rpeEl = $(".plan-session-rpe", card);
  const body = {
    week_start: card.dataset.weekStart,
    day_slot: Number(card.dataset.daySlot),
    notes: notesEl?.value ?? "",
  };
  if (session) body.session = session;
  if (completed !== undefined) body.completed = completed;
  if ($(".plan-review-input", card)) body.review = readReviewFields(card);
  const rpeVal = rpeEl?.value ? Number(rpeEl.value) : null;
  if (rpeVal >= 1 && rpeVal <= 10) body.rpe = rpeVal;
  return api("/api/plan/session", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

function renderLegacyBlockClear(data) {
  if (!data?.block_approved || !data?.approved_block) return "";
  const n = data.approved_block.sessions?.length || 0;
  return `<div class="plan-legacy-block" role="status">
    <p>Legacy week freeze is on (${n} sessions). The plan stays editable — clear this if you want the generator fully free.</p>
    <button type="button" class="btn btn-ghost" id="btn-block-clear">Clear approval</button>
  </div>`;
}

function renderPathChart(data) {
  const chart = data?.path_chart;
  const weeks = chart?.weeks || data?.weeks || [];
  if (!weeks.length) return `<p class="empty-inline">No weeks left.</p>`;
  const maxShells = Math.max(
    Number(chart?.max_shells || 0),
    ...weeks.map((w) => Number(w.shot_targets || 0)),
    1
  );
  return `<div class="plan-path-chart" role="img" aria-label="Weeks ahead by planned shells">
    ${weeks
      .map((w) => {
        const shells = w.shot_targets != null ? Number(w.shot_targets) : null;
        const pct =
          shells != null && shells > 0
            ? Math.max(8, Math.round((shells / maxShells) * 100))
            : w.is_blackout
              ? 4
              : 6;
        const cls = [
          "plan-path-bar",
          w.is_current ? "is-current" : "",
          w.is_next ? "is-next" : "",
          w.has_lesson ? "has-lesson" : "",
          w.on_site ? "is-onsite" : "",
          w.is_blackout ? "is-blackout" : "",
        ]
          .filter(Boolean)
          .join(" ");
        const titleBits = [
          `${w.week_start || ""} → ${w.week_end || ""}`,
          w.phase,
          shells != null ? `~${shells} shells` : w.on_site ? "on-site" : null,
          w.is_blackout ? "blackout" : null,
          w.has_lesson ? "lesson" : null,
        ]
          .filter(Boolean)
          .join(" · ");
        return `<div class="${cls}" title="${escapeText(titleBits)}" style="--bar:${pct}%">
          <span class="plan-path-bar-fill"></span>
          <span class="plan-path-bar-label">${escapeText(w.label || "")}</span>
          <span class="plan-path-bar-shells">${
            w.is_blackout
              ? "off"
              : shells != null
                ? shells
                : w.on_site
                  ? "site"
                  : "—"
          }</span>
        </div>`;
      })
      .join("")}
  </div>`;
}

function renderReturnChecklist(data) {
  const rc = data?.return_checklist;
  if (!rc?.items?.length) return "";
  return `<section class="panel plan-return-check" aria-label="Return checklist">
    <h2 class="panel-title">${escapeText(rc.title || "Restart checklist")}</h2>
    <p class="panel-note muted">${escapeText(rc.window || "")}</p>
    <ul class="plan-return-list">
      ${rc.items.map((it) => `<li>${escapeText(it)}</li>`).join("")}
    </ul>
  </section>`;
}

function renderMeetSnapshot(data) {
  const review = data?.meet_review;
  const snap = review?.snapshot || data?.meet_snapshot;
  if (!snap) return "";
  const softRows = (rows) =>
    (rows || [])
      .map((r) => {
        const rate =
          r.hit_rate != null ? `${Math.round(Number(r.hit_rate) * 100)}%` : "—";
        return `<li><span>${escapeText(r.label || "—")}</span><span class="val">${rate}</span></li>`;
      })
      .join("") || `<li class="muted">No soft rows locked</li>`;
  if (review) {
    return `<section class="panel plan-meet-snap" aria-label="Meet form review">
      <h2 class="panel-title">After ${escapeText(review.match_label || "match")}</h2>
      <p class="panel-note muted">Form photo vs soft now — observation only.</p>
      <div class="plan-meet-compare">
        <div>
          <h3>Before (${escapeText(snap.taken_at || "")})</h3>
          <ul class="watch-list">${softRows(snap.soft)}</ul>
        </div>
        <div>
          <h3>After</h3>
          <ul class="watch-list">${softRows(review.after_soft)}</ul>
        </div>
      </div>
    </section>`;
  }
  return `<section class="panel plan-meet-snap" aria-label="Pre-match form photo">
    <h2 class="panel-title">Form photo · ${escapeText(snap.label || "match")}</h2>
    <p class="panel-note muted">${escapeText(snap.note || "Locked before the match.")}</p>
    <ul class="watch-list">${softRows(snap.soft)}</ul>
  </section>`;
}

const REVIEW_QUESTIONS = [
  ["worked", "What worked?", "e.g. hold point on 4 felt right"],
  ["cost", "What cost targets?", "e.g. rushed the 2nd bird on 5 reverse"],
  ["next_time", "One thing next time", "e.g. see the 2nd bird before moving"],
];

function renderReviewFields(review = {}) {
  return `<fieldset class="plan-review" aria-label="Session review">
    <legend>Session review</legend>
    ${REVIEW_QUESTIONS.map(
      ([key, label, ph]) => `<label class="plan-review-q">
        <span>${label}</span>
        <input type="text" class="plan-review-input" data-review-key="${key}" maxlength="280"
          placeholder="${escapeText(ph)}" value="${escapeText(review?.[key] || "")}">
      </label>`
    ).join("")}
  </fieldset>`;
}

function readReviewFields(card) {
  const out = {};
  $$(".plan-review-input", card).forEach((el) => {
    out[el.dataset.reviewKey] = el.value.trim();
  });
  return out;
}

function renderCarryOver(carry) {
  if (!carry?.text) return "";
  return `<p class="plan-carry-over" role="note">
    <span>Last time you said</span> ${escapeText(carry.text)}
  </p>`;
}

function renderRecentReviews(reviews) {
  if (!reviews?.length) return "";
  const rows = reviews
    .map(
      (r) => `<li>
        <span class="plan-review-date">${escapeText(r.date || "")}</span>
        ${r.worked ? `<p><strong>Worked:</strong> ${escapeText(r.worked)}</p>` : ""}
        ${r.cost ? `<p><strong>Cost targets:</strong> ${escapeText(r.cost)}</p>` : ""}
        ${r.next_time ? `<p><strong>Next time:</strong> ${escapeText(r.next_time)}</p>` : ""}
      </li>`
    )
    .join("");
  return `<details class="plan-fold plan-reviews-fold">
    <summary>Your session reviews (${reviews.length})</summary>
    <ul class="plan-review-list">${rows}</ul>
  </details>`;
}

function renderNextSessionCard(data) {
  const nxt = data?.next_session;
  const decision = data?.planner_decision;
  const decisionBanner = decision
    ? `<aside class="plan-decision" role="status" data-decision-id="${escapeText(decision.id || "")}"
        data-week-start="${escapeText(decision.week_start || "")}"
        data-day-slot="${decision.day_slot ?? ""}">
        <div>
          <strong>${escapeText(decision.title || "Needs a decision")}</strong>
          <p>${escapeText(decision.detail || "")}</p>
        </div>
        <div class="plan-decision-actions">
          ${(decision.actions || [])
            .map((a) => {
              const label = a === "ok" ? "Got it" : a.charAt(0).toUpperCase() + a.slice(1);
              return `<button type="button" class="btn ${a === "complete" ? "btn-primary" : "btn-ghost"} btn-plan-decision" data-action="${escapeText(a)}">${label}</button>`;
            })
            .join("")}
        </div>
      </aside>`
    : "";
  if (!nxt) {
    return `${decisionBanner}<section class="panel plan-next-card is-empty">
      <p class="plan-next-empty">No open sessions in this stretch — schedule is clear.</p>
    </section>`;
  }
  const canStart = !nxt.is_preview && !decision && nxt.day_type !== "training";
  const trainTypes = new Set(["high", "mid", "low", "taper"]);
  const canWeather =
    canStart && trainTypes.has(nxt.day_type) && nxt.week_start && nxt.day_slot;
  const summary = (nxt.session_summary || [])
    .filter(
      (s) =>
        s.kind !== "mobility" &&
        !/pre-round stretch/i.test(s.title || "")
    )
    .map((s) => {
      const role = s.role_label ? ` · ${escapeText(s.role_label)}` : "";
      const shots = s.estimated_shots != null ? ` · ${s.estimated_shots}` : "";
      return `<li>${escapeText(s.title || "Step")}${role}${shots}</li>`;
    })
    .join("");
  const startBtn = canStart
    ? `<button type="button" class="btn btn-primary btn-plan-next-start"
        data-week="${escapeText(nxt.week_key || "this_week")}"
        data-day="${nxt.day_index ?? 0}"
        data-step="${nxt.startable_step_index ?? ""}"
        data-kind="${escapeText(nxt.startable_step?.kind || "")}">Start</button>`
    : nxt.is_preview
      ? `<span class="plan-next-preview-tag">Next week</span>`
      : "";
  const weatherBtn = canWeather
    ? `<button type="button" class="btn btn-ghost btn-plan-weather-skip"
        data-week-start="${escapeText(nxt.week_start)}"
        data-day-slot="${nxt.day_slot}"
        title="Skip for weather and bank makeup onto mid/low">Weather skip</button>`
    : "";
  const coachQ = data?.coach_question;
  const nextWeek = data[nxt.week_key || "this_week"];
  const nextDay = nextWeek?.days?.[nxt.day_index];
  const coachLine = coachQ?.text
    ? `<div class="plan-coach-question" role="status">
        <span>Open coach question</span>
        <p>${escapeText(coachQ.text)}</p>
        <button type="button" class="btn btn-ghost btn-coach-resolve">Resolve</button>
      </div>`
    : "";

  return `${decisionBanner}
  <section class="panel plan-next-card" aria-label="Next session">
    <header class="plan-next-head">
      <div>
        <p class="plan-next-eyebrow">Next up</p>
        <h2 class="plan-next-title">${escapeText(nxt.label || "Session")}</h2>
        <p class="plan-next-when">${escapeText(nxt.start_hint || "")}</p>
        ${nextDay ? dayStatusChip(nextDay) : ""}
        ${
          nxt.job_line
            ? `<p class="plan-job-line">${escapeText(nxt.job_line)}</p>`
            : ""
        }
        ${evidenceBlock(nxt.evidence)}
        ${coachLine}
        ${renderCarryOver(data?.carry_over)}
        ${renderPlanChanges(nextDay, nextWeek)}
      </div>
      <div class="plan-next-meta">
        ${volumeBadge(nxt.day_type)}
        <strong>${escapeText(nxt.shot_label || "")}</strong>
        <span>~${nxt.estimated_shots ?? "—"} shots</span>
        ${startBtn}
        ${canStart && nxt.week_start && nxt.day_slot ? videoReviewButton(nxt.week_start, nxt.day_slot) : ""}
        ${weatherBtn}
      </div>
    </header>
    ${summary ? `<ul class="plan-next-summary">${summary}</ul>` : ""}
  </section>`;
}

function videoReviewButton(weekStart, daySlot) {
  return `<button type="button" class="btn btn-ghost"
    data-video-week="${escapeText(weekStart)}" data-video-slot="${daySlot}">Video review</button>`;
}

function renderWeekPanel(week, key, { preview = false, offRangeOpen = false } = {}) {
  if (!week) return "";
  const focus = week.focus || {};
  const isPreview = preview || week.is_preview;
  const days = (week.days || [])
    .map((day, di) => {
      const canEdit = !isPreview && canEditPlanBlocks(day);
      const sessionSteps = day.session?.steps || [];
      const stepList = sessionSteps.filter(
        (s) => s.kind !== "mobility"
      );
      const lastRemoval = day.session?.planner_edits?.removals?.at(-1);
      const canUndoRemoval = canEdit && lastRemoval?.after === JSON.stringify(stepList);
      const stepCount = stepList.length;
      const lockedCount = stepList.filter(
        (x) => x.kind === "mobility" || x.kind === "warm_up"
      ).length;
      const steps = stepList
        .map((s, si) => {
          const sessionStepIndex = sessionSteps.indexOf(s);
          const shots =
            s.kind === "mobility" || s.kind === "coach"
              ? ""
              : s.estimated_shots != null
                ? `${s.estimated_shots} shots`
                : "";
          const startable =
            !isPreview && s.template_id && s.kind !== "break"
            ? `<button type="button" class="btn btn-ghost btn-plan-start" data-week="${key}" data-day="${di}" data-step="${sessionStepIndex}">Start</button>`
            : !isPreview && (s.kind === "full_round" || s.kind === "warm_up")
              ? `<button type="button" class="btn btn-ghost btn-plan-round">Log round</button>`
              : !isPreview && (s.kind === "final" || s.kind === "final_seg")
                ? `<button type="button" class="btn btn-ghost btn-plan-final">Log final</button>`
                : s.kind === "break"
                  ? `<span class="plan-break-tag">${s.duration_minutes ? `~${Math.round(s.duration_minutes / 60)}h rest` : "Rest gap"}</span>`
                  : "";
          const cleanBadge = s.clean_run
            ? `<span class="clean-badge">Clean ${s.clean_needed || 1}×</span>`
            : "";
          const roleBadge = s.role_label
            ? `<span class="role-badge role-${escapeText(s.role || "")}">${escapeText(s.role_label)}</span>`
            : "";
          const lockedStep = s.kind === "mobility" || s.kind === "warm_up";
          const editControls =
            canEdit && !lockedStep
              ? `<div class="plan-step-edit" role="group" aria-label="Edit step">
                <button type="button" class="btn btn-ghost btn-step-up" data-week="${key}" data-day="${di}" data-step="${si}" ${si <= lockedCount ? "disabled" : ""} title="Move up">↑</button>
                <button type="button" class="btn btn-ghost btn-step-down" data-week="${key}" data-day="${di}" data-step="${si}" ${si >= stepCount - 1 ? "disabled" : ""} title="Move down">↓</button>
                <button type="button" class="btn btn-ghost btn-step-remove" data-week="${key}" data-day="${di}" data-step="${si}" aria-label="Remove ${escapeText(s.title || "block")} for this session">Remove</button>
              </div>`
              : lockedStep && canEdit
                ? `<span class="plan-step-locked">Locked</span>`
                : "";
          const stepCls = [
            "plan-step",
            s.clean_run ? "is-pressure" : "",
            s.role ? `is-role-${s.role}` : "",
            s.kind === "mobility" ? "is-mobility" : "",
            s.kind === "setup" ? "is-setup" : "",
            s.kind === "coach" ? "is-coach" : "",
            s.kind === "break" ? "is-break" : "",
            s.kind === "final_seg" ? "is-final-seg" : "",
          ]
            .filter(Boolean)
            .join(" ");
          const isPremade =
            s.kind === "saved_drill" || s.source === "user";
          const showDetail = !isPremade && s.detail;
          const showWhy = !!s.why && (!isPremade || s.role === "glue" || s.role === "settle" || s.role === "close" || s.role === "soft");
          return `<li class="${stepCls}" data-step-index="${sessionStepIndex}">
            <div>
              <strong>${escapeText(s.title || "")}</strong> ${roleBadge} ${cleanBadge}
              ${showDetail ? `<p class="plan-detail">${escapeText(s.detail)}</p>` : ""}
              ${showWhy ? `<p class="plan-why-text">${escapeText(s.why)}</p>` : ""}
            </div>
            <div class="plan-step-meta">
              <span>${shots}</span>
              ${startable}
              ${editControls}
            </div>
          </li>`;
        })
        .join("");
      const freezeTag = day.note && day.note.includes("TECH FREEZE")
        ? `<span class="plan-freeze-badge">Tech freeze</span>`
        : "";
      const setup = day.setup;
      let dayNote = (day.note || "").replace(/\s*·\s*TECH FREEZE \(no new technique\)/g, "");
      if (setup && setup.summary) {
        dayNote = dayNote.replace(setup.summary, "").replace(/^\s*·\s*/, "").trim();
      }
      const setupCard = setup
        ? `<div class="plan-setup" role="group" aria-label="Range setup">
            <strong class="plan-setup-label">Set once · leave all day</strong>
            <div class="plan-setup-row"><span>Choke</span><em>${escapeText(setup.choke?.title || "")}</em></div>
            <div class="plan-setup-row"><span>Targets</span><em>${escapeText(setup.targets?.title || "")}</em></div>
            <p class="plan-setup-detail">${escapeText(
              [setup.choke?.detail, setup.targets?.detail].filter(Boolean).join(" ")
            )}</p>
          </div>`
        : "";
      const hint = dayRowHint(day);
      const linked =
        day.linked_rounds > 0
          ? `<span class="plan-linked-rounds">${day.linked_rounds} linked round${day.linked_rounds === 1 ? "" : "s"}</span>`
          : "";
      return `<details class="plan-day vol-${day.day_type}${day.completed ? " is-complete" : ""}${day.edited || day.locked ? " is-edited" : ""}" data-week-start="${week.week_start || ""}" data-day-slot="${day.slot}" data-week-key="${key}" data-day-index="${di}">
        <summary class="plan-day-summary">
          <div class="plan-day-summary-main">
            <strong class="plan-day-summary-title">${escapeText(day.label || `Day ${day.slot}`)}</strong>
            ${dayStatusChip(day)}
            ${freezeTag}
            ${
              hint
                ? `<span class="plan-day-summary-hint">${escapeText(hint)}</span>`
                : ""
            }
          </div>
          <div class="plan-day-summary-meta">
            ${volumeBadge(day.day_type)}
            <strong>${escapeText(day.shot_label || "")}</strong>
            <span>~${day.session?.estimated_shots ?? "—"}</span>
          </div>
        </summary>
        <div class="plan-day-body">
          <header class="plan-day-head">
            <div>
              ${setupCard}
              ${
                day.session?.job_line
                  ? `<p class="plan-job-line">${escapeText(day.session.job_line)}</p>`
                  : ""
              }
              ${evidenceBlock(day.evidence)}
              ${renderPlanChanges(day, week)}
              ${dayNote ? `<p class="plan-day-note">${escapeText(dayNote)}</p>` : ""}
              ${linked}
            </div>
            <div class="plan-day-vol">
              ${volumeBadge(day.day_type)}
              <strong>${day.shot_label}</strong>
              <span>~${day.session?.estimated_shots ?? "—"}</span>
            </div>
          </header>
          <ol class="plan-steps">${steps}</ol>
          ${canUndoRemoval ? `<div class="plan-day-corrections">
            <span>Removed · ${escapeText(lastRemoval.step.title || "Block")}</span>
            <button type="button" class="btn btn-ghost btn-step-undo">Undo removal</button>
            <label>Reason <select class="plan-removal-reason">
              <option value="">Optional</option>
              ${PLAN_REMOVAL_REASONS.map((reason) => `<option${reason === lastRemoval.reason ? " selected" : ""}>${reason}</option>`).join("")}
            </select></label>
          </div>` : ""}
          ${
            isPreview
              ? ""
              : `<footer class="plan-day-wrap">
            ${day.is_lesson || day.day_type === "coach" ? "" : renderReviewFields(day.review)}
            <label class="plan-session-note">
              <span>${day.is_lesson || day.day_type === "coach" ? "Notes" : "Other notes"}</span>
              <textarea class="plan-session-notes" rows="2" placeholder="${day.is_lesson || day.day_type === "coach" ? "Shells · themes worked · coach takeaways" : "Feel / what stuck"}">${escapeText(day.session_notes || "")}</textarea>
            </label>
            <label class="plan-session-rpe-wrap" title="${escapeText(window.__planRpeHelp || "Session RPE 1–10")}">
              <span>RPE</span>
              <select class="plan-session-rpe" aria-label="Session RPE">
                <option value="">—</option>
                ${[1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
                  .map(
                    (n) =>
                      `<option value="${n}"${Number(day.rpe) === n ? " selected" : ""}>${n}</option>`
                  )
                  .join("")}
              </select>
            </label>
            <div class="plan-day-actions">
              ${sessionSteps.length || day.completed ? videoReviewButton(week.week_start, day.slot) : ""}
              ${
                day.completed
                  ? `<button type="button" class="btn btn-ghost btn-plan-complete">Undo</button>`
                  : `<button type="button" class="btn btn-primary btn-plan-complete">Complete</button>
              <button type="button" class="btn btn-ghost btn-plan-add-drill">Log extra drill</button>
              <details class="plan-adjust">
                <summary>Adjust</summary>
                <div class="plan-day-corrections" role="group" aria-label="Adjust this day">
                  <button type="button" class="btn btn-ghost btn-plan-move" title="Reorder later in this week">Move</button>
                  <button type="button" class="btn btn-ghost btn-plan-skip" title="Skip this day only">Skip</button>
                  ${
                    ["high", "mid", "low", "taper"].includes(day.day_type)
                      ? `<button type="button" class="btn btn-ghost btn-plan-weather-skip" data-week-start="${escapeText(week.week_start || "")}" data-day-slot="${day.slot}" title="Weather skip — bank makeup to mid/low">Weather skip</button>`
                      : ""
                  }
                  <button type="button" class="btn btn-ghost btn-plan-fix-day" title="Edit steps for this day only">Fix this day</button>
                  ${
                    planState?.block_approved
                      ? `<button type="button" class="btn btn-ghost btn-block-save-day" title="Save edits into the approved block">Save to block</button>
                  <button type="button" class="btn btn-ghost btn-block-as-backup" title="Store current session as backup">Set backup</button>
                  ${
                    day.has_backup
                      ? `<button type="button" class="btn btn-ghost btn-block-use-backup" title="Load preassigned backup">Use backup</button>`
                      : ""
                  }`
                      : `<button type="button" class="btn btn-ghost btn-plan-update-rule" data-day-type="${escapeText(day.day_type || "")}" title="Save a lasting scheduling preference">Update rule</button>`
                  }
                </div>
              </details>`
              }
            </div>
          </footer>`
          }
        </div>
      </details>`;
    })
    .join("");
  const dayCount = week.days?.length || 3;
  const title = isPreview
    ? `Next week · ${week.week_start || ""}`
    : `This week`;
  const metaBits = [
    focus.title ? `Focus: ${focus.title}` : null,
    `~${week.weekly_volume ?? "—"} shots`,
    `${dayCount} sessions`,
    isPreview ? "preview" : null,
  ]
    .filter(Boolean)
    .join(" · ");
  return `<section class="panel plan-week-panel ${isPreview ? "is-preview-week" : "is-current-week"}">
    <h2 class="panel-title">${title}</h2>
    <p class="plan-week-meta">${escapeText(metaBits)}${focus.idea ? ` — ${escapeText(focus.idea)}` : ""}</p>
    ${week.tech_freeze ? `<p class="plan-load-alert" role="status">Tech freeze — rounds + finals only.</p>` : ""}
    ${week.rest_note && !isPreview ? `<p class="plan-day-note">${escapeText(week.rest_note)}</p>` : ""}
    ${week.week_start ? `<details class="plan-fold off-range-calendar" data-week-start="${escapeText(week.week_start)}"${offRangeOpen ? " open" : ""}>
      <summary>Off-range calendar</summary>
      <div class="off-range-body"></div>
    </details>` : ""}
    <div class="plan-days">${days}</div>
  </section>`;
}

function renderStationComparison(data, reviewDate) {
  const recentLabel = reviewDate ? "From date" : "Recent";
  const priorLabel = reviewDate ? "Before date" : "Prior";
  const dates = ({ start, end }) => `${escapeText(start)} to ${escapeText(end)}`;
  const periodDates = `<p class="panel-note muted">
    <span class="plan-comparison-line">${recentLabel} · ${dates(data.recent)}</span>
    <span class="plan-comparison-line">${priorLabel} · ${dates(data.prior)}</span>
  </p>`;
  if (!data.stations.length) {
    return periodDates + '<p class="panel-note muted">No full rounds or drills logged in these windows.</p>';
  }

  function periodLine(label, counts) {
    if (!counts) {
      return `<span class="plan-comparison-line muted">${label} · No entries</span>`;
    }
    const rate = pct(counts.hits / counts.attempts);
    const days = counts.days === 1 ? "1 day" : `${counts.days} days`;
    const concentrated = counts.days > 1 && counts.busiest_day_attempts * 2 > counts.attempts;
    return `<span class="plan-comparison-line">${label} · <strong>${rate}</strong>
      <span class="muted">(${counts.hits}/${counts.attempts}, ${days})</span>
      ${concentrated ? '<span class="plan-comparison-line muted">Most attempts on one day</span>' : ""}
    </span>`;
  }

  function change(source) {
    const { recent, prior } = source;
    if (!recent || !prior) return 0;
    return Math.sign(recent.hits * prior.attempts - prior.hits * recent.attempts);
  }

  function periodCell({ recent, prior }) {
    return `${periodLine(recentLabel, recent)}${periodLine(priorLabel, prior)}`;
  }

  function renderDetails(presentations, daily) {
    const presentationRows = presentations.map(({ house, position, rounds, drills }) => {
      const kind = ["Single", "Pair first", "Pair second"][position];
      return `<tr><th scope="row">${escapeText(house)} · ${kind}</th>
        <td>${periodCell(rounds)}</td><td>${periodCell(drills)}</td></tr>`;
    });
    const dayCount = (counts) => counts ? `${counts.hits}/${counts.attempts}` : "—";
    const dayRows = daily.map(({ date, rounds, drills }) => `<tr>
      <th scope="row"><time datetime="${escapeText(date)}">${escapeText(date)}</time></th>
      <td>${dayCount(rounds)}</td><td>${dayCount(drills)}</td>
    </tr>`);
    const columns = "<th scope=\"col\">Full rounds</th><th scope=\"col\">Drills</th>";
    return `
      ${presentationRows.length ? `<table class="data-table">
        <caption>Recorded presentations</caption>
        <thead><tr><th scope="col">Presentation</th>${columns}</tr></thead>
        <tbody>${presentationRows.join("")}</tbody>
      </table>` : '<p class="panel-note muted">No presentation details logged.</p>'}
      <table class="data-table">
        <caption>Day by day · hits/attempts</caption>
        <thead><tr><th scope="col">Date</th>${columns}</tr></thead>
        <tbody>${dayRows.join("")}</tbody>
      </table>`;
  }

  const rows = data.stations.map(({ station, rounds, drills, presentations, daily }) => {
    const opposite = change(rounds) * change(drills) < 0;
    const detailId = `station-review-${station}`;
    return `<tr>
      <th scope="row">
        <button type="button" class="plan-comparison-toggle" aria-label="Station ${station} details"
          aria-expanded="false" aria-controls="${detailId}">${station}</button>
        ${opposite ? '<span class="plan-comparison-line">Opposite changes</span>' : ""}
      </th>
      <td>${periodCell(rounds)}</td>
      <td>${periodCell(drills)}</td>
    </tr>
    <tr id="${detailId}" class="plan-comparison-details" hidden>
      <td colspan="3">${renderDetails(presentations, daily)}</td>
    </tr>`;
  });

  return `${periodDates}
  <div class="table-wrap">
    <table class="data-table plan-comparison-table" aria-label="Station results by source and period">
      <thead><tr><th scope="col">Station</th><th scope="col">Full rounds</th><th scope="col">Drills</th></tr></thead>
      <tbody>${rows.join("")}</tbody>
    </table>
  </div>
  <p class="panel-note muted">Full rounds include logged 25-target practice and qualification rounds.
    Rates reflect the mix of presentations logged in each source and period.</p>`;
}

function renderWeeklyRecap(recap, expanded = false) {
  if (!recap) return "";
  const { practice, prior_practice: prior } = recap;
  const count = (n, noun, plural = `${noun}s`) => `${n} ${n === 1 ? noun : plural}`;
  const change = recap.practice_change;
  const delta = change == null ? "" : ` · ${change > 0 ? "+" : ""}${fmt(change, 1)} vs prior week`;
  const results = practice.rounds
    ? `${fmt(practice.average, 1)}/25 avg · ${count(practice.rounds, "round")} on ${count(practice.days, "day")}${delta}`
    : "No complete practice rounds logged this week";
  const followUp = [
    recap.completed_without_links
      ? `${count(recap.completed_without_links, "completed session")} without linked logs` : null,
    recap.unlinked_entries ? count(recap.unlinked_entries, "unlinked entry", "unlinked entries") : null,
    recap.coach_question ? "Coach question open" : null,
  ].filter(Boolean);
  function scores(title, data) {
    return `<div class="plan-evidence-section"><strong>${title}</strong>
      ${data.daily.length ? `<ul class="watch-list">${data.daily.map(({ date, scores }) => `<li>
        <time datetime="${escapeText(date)}">${escapeText(date)}</time>
        <span class="val">${scores.map((score) => `${score}/25`).join(", ")}</span>
      </li>`).join("")}</ul>` : '<p class="panel-note muted">No complete practice rounds.</p>'}</div>`;
  }
  return `<section class="panel" aria-labelledby="weekly-recap-title">
    <h2 class="panel-title" id="weekly-recap-title">Weekly recap</h2>
    <p class="plan-week-meta"><strong>Schedule</strong> · ${recap.completed}/${recap.scheduled} complete${recap.skipped ? ` · ${recap.skipped} skipped` : ""}
      · ${count(recap.logged_entries, "log")} on ${count(recap.logged_days, "day")}</p>
    <p class="plan-week-meta"><strong>Practice results</strong> · ${results}</p>
    <p class="plan-week-meta"><strong>Follow-up</strong> · ${followUp.join(" · ") || "None flagged"}</p>
    <details class="plan-fold" id="weekly-recap-details"${expanded ? " open" : ""}>
      <summary>View dates and round scores</summary>
      <p class="panel-note muted">Current week · ${escapeText(recap.start)} to ${escapeText(recap.through)}.
        Scores include complete 25-target practice rounds. A week-to-week difference is shown once each week has scores from at least two dates.</p>
      ${scores("This week", practice)}
      ${scores("Previous week", prior)}
      ${recap.unlinked_logs?.length && recap.completed_slots?.length ? `<form id="recap-link-log" class="plan-review-date">
        <label>Unlinked log <select name="round_id" required>
          ${recap.unlinked_logs.map((log) => `<option value="${escapeText(log.round_id)}">${escapeText(log.date)} · ${escapeText(log.event || "Log")} · ${log.hits}/${log.attempts}</option>`).join("")}
        </select></label>
        <label>Completed session <select name="day_slot" required>
          ${recap.completed_slots.map((slot) => `<option value="${slot}">Day ${slot}</option>`).join("")}
        </select></label>
        <button type="submit" class="btn btn-ghost">Link log</button>
      </form>` : ""}
      ${recap.coach_question ? `<p class="panel-note"><strong>Coach question</strong> · ${escapeText(recap.coach_question)}</p>` : ""}
    </details>
  </section>`;
}

const offRangeLabels = {
  strength: "Strength", aerobic: "Aerobic", mobility: "Mobility", recovery: "Recovery", other: "Other",
};

function calendarDateOffset(isoDate, days) {
  const date = new Date(`${isoDate}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
}

function wireOffRangeCalendar(panel, today) {
  const weekStart = panel.dataset.weekStart;
  const body = $(".off-range-body", panel);
  let requestId = 0;
  let loading = false;
  let calendar;

  function render(edit = null) {
    const { week_start: start, week_end: end, activities } = calendar;
    const dateLabel = (day) => new Date(`${day}T00:00:00Z`).toLocaleDateString(
      undefined, { weekday: "short", month: "short", day: "numeric", timeZone: "UTC" },
    );
    const rows = Array.from({ length: 7 }, (_, index) => {
      const day = calendarDateOffset(start, index);
      const scheduled = activities.filter((activity) => activity.activity_date === day);
      return `<li>
        <time datetime="${day}"><strong>${dateLabel(day)}</strong></time>
        ${scheduled.length ? `<ul class="watch-list">${scheduled.map((activity) => `<li>
          <span>${escapeText(activity.title)} · ${offRangeLabels[activity.kind]}
            ${activity.minutes ? ` · ${activity.minutes} min` : ""}
            ${activity.completed ? " · Done" : ""}</span>
          <div class="plan-day-corrections">
            <button type="button" class="btn btn-ghost btn-sm" data-toggle-off-range="${activity.activity_id}">${activity.completed ? "Reopen" : "Mark done"}</button>
            <button type="button" class="btn btn-ghost btn-sm" data-edit-off-range="${activity.activity_id}">Edit</button>
          </div>
        </li>`).join("")}</ul>` : '<span class="muted">Open</span>'}
      </li>`;
    }).join("");
    const defaultDay = today >= start && today <= end ? today : start;
    body.innerHTML = `
      <ul class="off-range-days">${rows}</ul>
      <form class="plan-review-date off-range-form" data-activity-id="${edit?.activity_id ?? ""}">
        <label>Activity <input name="title" required maxlength="120" value="${escapeText(edit?.title || "")}" /></label>
        <label>Date <input type="date" name="activity_date" min="${start}" max="${end}" required value="${edit?.activity_date || defaultDay}" /></label>
        <label>Type <select name="kind">${Object.entries(offRangeLabels).map(([kind, label]) =>
          `<option value="${kind}"${kind === (edit?.kind || "strength") ? " selected" : ""}>${label}</option>`).join("")}</select></label>
        <label>Minutes <input type="number" name="minutes" min="1" max="1440" value="${edit?.minutes ?? ""}" /></label>
        <button type="submit" class="btn btn-primary">${edit ? "Save changes" : "Add activity"}</button>
        ${edit ? `<button type="button" class="btn btn-ghost" data-delete-off-range="${edit.activity_id}">Delete</button>
          <button type="button" class="btn btn-ghost" data-cancel-off-range>Cancel</button>` : ""}
      </form>`;
  }

  async function refresh() {
    const request = ++requestId;
    loading = true;
    calendar = null;
    body.innerHTML = '<p class="panel-note muted" role="status">Loading calendar…</p>';
    try {
      const result = await api(`/api/plan/off-range?${new URLSearchParams({ week_start: weekStart })}`);
      if (request !== requestId) return;
      calendar = result;
      render();
    } catch {
      if (request === requestId) {
        body.innerHTML = '<p class="panel-note" role="status">Could not load the off-range calendar.</p>';
      }
    } finally {
      if (request === requestId) loading = false;
    }
  }

  async function change(path, options, button) {
    button.disabled = true;
    try {
      await api(path, options);
      await refresh();
    } catch (err) {
      showToast(err.message || "Could not save the activity", true);
    } finally {
      button.disabled = false;
    }
  }

  panel.addEventListener("submit", (event) => {
    event.preventDefault();
    const form = event.target;
    const fields = new FormData(form);
    const id = Number(form.dataset.activityId) || null;
    const activity = {
      activity_id: id,
      activity_date: fields.get("activity_date"),
      title: fields.get("title"),
      kind: fields.get("kind"),
      minutes: Number(fields.get("minutes")) || null,
      completed: Boolean(calendar.activities.find((row) => row.activity_id === id)?.completed),
    };
    change("/api/plan/off-range", { method: "POST", body: JSON.stringify(activity) }, $("button[type=submit]", form));
  });
  panel.addEventListener("click", (event) => {
    const button = event.target.closest("button");
    if (!button) return;
    if (button.hasAttribute("data-cancel-off-range")) {
      render();
      return;
    }
    const { editOffRange, toggleOffRange, deleteOffRange } = button.dataset;
    const id = Number(editOffRange || toggleOffRange || deleteOffRange);
    const activity = calendar?.activities.find((row) => row.activity_id === id);
    if (!activity) return;
    if (editOffRange) {
      render(activity);
      $(".off-range-form input[name=title]", panel).focus();
    } else if (toggleOffRange) {
      change("/api/plan/off-range", {
        method: "POST", body: JSON.stringify({ ...activity, completed: !activity.completed }),
      }, button);
    } else if (confirm(`Delete ${activity.title}?`)) {
      change(`/api/plan/off-range/${id}`, { method: "DELETE" }, button);
    }
  });
  function loadOnOpen() {
    if (panel.open && !calendar && !loading) refresh();
  }
  panel.addEventListener("toggle", loadOnOpen);
  loadOnOpen();
}

async function loadPlan() {
  const root = $("#plan-body");
  if (!root) return;
  const data = await api("/api/plan");
  trackAutomaticPlanChanges(planState, data);
  planState = data;
  window.__planRpeHelp = data.rpe_help || "";
  const drills = (data.user_drills || [])
    .map((d) => `<li><span>${escapeText(d.name)}</span><span class="val">${d.target_count ?? "—"}</span></li>`)
    .join("");
  const ammoOnHand = Number(data.ammo_remaining || 0);
  const ammoSpend = Number(data.ammo_projected_spend || 0);
  const ammoHint =
    ammoSpend > 0 && ammoSpend <= ammoOnHand
      ? `~${ammoSpend.toLocaleString()} home · lesson/on-site separate`
      : ammoSpend > ammoOnHand
        ? `sized to ${ammoOnHand.toLocaleString()} on hand`
        : "lesson/on-site separate";

  const previousComparison = $("#plan-station-results", root);
  const comparisonOpen = previousComparison?.open;
  const reviewDate = previousComparison?.dataset.reviewDate || "";
  const settingsWasOpen = $("#plan-settings-fold", root)?.open;
  const recapWasOpen = $("#weekly-recap-details", root)?.open;
  const openOffRangeWeeks = new Set(
    $$(".off-range-calendar[open]", root).map((panel) => panel.dataset.weekStart),
  );
  root.innerHTML = `
    <section class="panel plan-overview plan-overview-top" aria-label="Path and ammo">
      <div class="metric-row plan-metrics">
        <article class="metric metric-accent">
          <p class="metric-label">Phase</p>
          <p class="metric-value">${(data.phase || "—").replace(/^./, (c) => c.toUpperCase())}</p>
          <p class="metric-hint">${data.weeks_left ?? "—"} wks · ${escapeText(data.phase_goal || "")}</p>
        </article>
        <article class="metric">
          <p class="metric-label">This week</p>
          <p class="metric-value plan-metric-focus">${data.sessions_per_week || 0}×</p>
          <p class="metric-hint">~${data.weekly_volume || "—"} · ${escapeText(data.this_week?.focus?.title || "—")}</p>
        </article>
        <article class="metric">
          <p class="metric-label">Ammo</p>
          <p class="metric-value">${ammoOnHand.toLocaleString()}</p>
          <p class="metric-hint">${ammoHint}</p>
        </article>
      </div>
      ${data.load_alert ? `<p class="plan-load-alert" role="status">${escapeText(data.load_alert)}</p>` : ""}
      <div class="plan-path-strip">
        ${renderPathChart(data)}
      </div>
    </section>

    ${renderReturnChecklist(data)}
    ${renderMeetSnapshot(data)}
    ${renderNextSessionCard(data)}
    ${renderWeeklyRecap(data.weekly_recap, recapWasOpen)}
    ${renderRecentReviews(data.recent_reviews)}
    ${renderWeekPanel(data.this_week, "this_week", {
      offRangeOpen: openOffRangeWeeks.has(data.this_week?.week_start),
    })}
    ${renderWeekPanel(data.next_week, "next_week", {
      preview: true,
      offRangeOpen: openOffRangeWeeks.has(data.next_week?.week_start),
    })}

    <details class="plan-fold plan-settings-fold" id="plan-settings-fold"${settingsWasOpen ? " open" : ""}>
      <summary>Dates, ammo &amp; rules</summary>
      <section class="panel plan-overview">
        <details class="plan-fold" id="plan-station-results"${comparisonOpen ? " open" : ""}>
          <summary class="btn btn-primary">Station results</summary>
          <form class="plan-review-date">
            <label>Review date <input type="date" name="review_date" value="${escapeText(reviewDate)}" /></label>
            <button type="submit" class="btn btn-ghost">Apply</button>
            <button type="button" class="btn btn-ghost plan-review-reset">Recent 28 days</button>
          </form>
          <div class="plan-station-results-body"></div>
        </details>
        <form id="plan-settings" class="plan-settings meta-grid">
          <label>
            <span>Peak meet (qual)</span>
            <input type="date" id="plan-target" value="${data.target_date || ""}" required />
          </label>
          <label>
            <span>Lesson start</span>
            <input type="date" id="plan-lesson-start" value="${data.lesson_start || ""}" required />
          </label>
          <label>
            <span>Lesson end</span>
            <input type="date" id="plan-lesson-end" value="${data.lesson_end || ""}" required />
          </label>
          <label>
            <span>Pathway start</span>
            <input type="date" id="plan-next-comp-start" value="${data.next_comp_start || ""}" />
          </label>
          <label>
            <span>Pathway end</span>
            <input type="date" id="plan-next-comp-end" value="${data.next_comp_end || ""}" />
          </label>
          <label>
            <span>Ammo remaining</span>
            <input type="number" id="plan-ammo" min="0" step="100" value="${data.ammo_remaining ?? ""}" />
          </label>
          <div class="plan-settings-actions">
            <button type="submit" class="btn btn-primary">Save</button>
          </div>
        </form>
        <div class="plan-rules-fold">
          <p class="panel-note muted">Disruption rules (set once)</p>
          <label class="plan-rule-check">
            <input type="checkbox" id="plan-rule-skip-keeps" ${data.planner_prefs?.skip_keeps_session_next !== false ? "checked" : ""} />
            <span>On Skip, keep this saved session next in the week queue</span>
          </label>
          <label class="plan-rule-check">
            <input type="checkbox" id="plan-rule-blackout-skip" ${data.planner_prefs?.blackout_prefer_skip !== false ? "checked" : ""} />
            <span>On blackout conflict, prefer Skip</span>
          </label>
          <label class="plan-rule-check">
            <input type="checkbox" id="plan-rule-short-high" ${data.planner_prefs?.short_high_days || data.short_high_days ? "checked" : ""} />
            <span>Short high days — trim glue (~72% shells)</span>
          </label>
          <label class="plan-coach-q-edit">
            <span>Coach question</span>
            <input type="text" id="plan-coach-q" maxlength="240" placeholder="One open question to carry forward" value="${escapeText(data.coach_question?.text || "")}" />
            <button type="button" class="btn btn-ghost" id="btn-coach-q-save">Save question</button>
          </label>
        </div>
        ${renderLegacyBlockClear(data)}
        ${
          data.peaking_model
            ? `<details class="plan-fold"><summary>Peaking notes</summary><p class="panel-note muted">${escapeText(data.peaking_model)}</p></details>`
            : ""
        }
        ${
          drills
            ? `<details class="plan-fold"><summary>Your drills in the mix</summary><ul class="watch-list">${drills}</ul></details>`
            : ""
        }
      </section>
    </details>

    <div class="plan-actions">
      <button type="button" class="btn btn-ghost" id="btn-plan-save">Save this week’s plan drills</button>
    </div>`;

  $$(".off-range-calendar", root).forEach((panel) => wireOffRangeCalendar(panel, data.today));
  $("#recap-link-log", root)?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    const fields = new FormData(form);
    const button = $("button", form);
    button.disabled = true;
    try {
      await api("/api/plan/session/link-log", {
        method: "POST",
        body: JSON.stringify({
          week_start: data.weekly_recap.start,
          day_slot: Number(fields.get("day_slot")),
          round_id: fields.get("round_id"),
        }),
      });
      showToast("Log linked to session");
      await loadPlan();
    } catch (err) {
      showToast(err.message || "Could not link log", true);
    } finally {
      button.disabled = false;
    }
  });

  const comparison = $("#plan-station-results", root);
  const comparisonBody = $(".plan-station-results-body", comparison);
  const reviewForm = $(".plan-review-date", comparison);
  const reviewInput = $('input[name="review_date"]', reviewForm);
  comparison.dataset.reviewDate = reviewDate;
  let comparisonRequested = false;
  let requestId = 0;
  async function loadStationComparison(selectedDate) {
    const currentRequest = ++requestId;
    comparisonRequested = true;
    comparison.dataset.reviewDate = selectedDate;
    comparisonBody.innerHTML = '<p class="panel-note muted" role="status">Loading station results…</p>';
    const query = selectedDate ? `?${new URLSearchParams({ review_date: selectedDate })}` : "";
    try {
      const results = await api(`/api/plan/station-results${query}`);
      if (currentRequest === requestId) {
        comparisonBody.innerHTML = renderStationComparison(results, selectedDate);
      }
    } catch {
      if (currentRequest !== requestId) return;
      comparisonRequested = false;
      comparisonBody.innerHTML = '<p class="panel-note" role="status">Could not load station results. Check the review date and try again.</p>';
    }
  }
  function loadOpenComparison() {
    if (comparison.open && !comparisonRequested) loadStationComparison(comparison.dataset.reviewDate);
  }
  comparison.addEventListener("toggle", loadOpenComparison);
  loadOpenComparison();
  reviewForm.addEventListener("submit", (event) => {
    event.preventDefault();
    loadStationComparison(reviewInput.value);
  });
  $(".plan-review-reset", reviewForm).addEventListener("click", () => {
    reviewInput.value = "";
    loadStationComparison("");
  });
  comparisonBody.addEventListener("click", (event) => {
    const toggle = event.target.closest(".plan-comparison-toggle");
    if (!toggle) return;
    const row = document.getElementById(toggle.getAttribute("aria-controls"));
    row.hidden = !row.hidden;
    toggle.setAttribute("aria-expanded", String(!row.hidden));
  });

  $("#plan-settings")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("/api/plan/settings", {
        method: "POST",
        body: JSON.stringify({
          target_date: $("#plan-target").value,
          lesson_start: $("#plan-lesson-start").value,
          lesson_end: $("#plan-lesson-end").value,
          next_comp_start: $("#plan-next-comp-start")?.value || null,
          next_comp_end: $("#plan-next-comp-end")?.value || null,
          ammo_remaining: $("#plan-ammo")?.value
            ? Number($("#plan-ammo").value)
            : null,
        }),
      });
      showToast("Plan dates saved");
      await loadPlan();
    } catch (err) {
      showToast(err.message || "Could not save dates", true);
    }
  });

  $("#btn-plan-save")?.addEventListener("click", async () => {
    try {
      const result = await api("/api/plan/save-drills", { method: "POST", body: "{}" });
      const n = result.templates?.length || 0;
      showToast(n ? `Saved ${n} plan drills for this week` : "Nothing to save");
      drillMeta = {};
    } catch (err) {
      showToast(err.message || "Could not save drills", true);
    }
  });

  const startingPlanDays = new WeakSet();
  async function startPlanDay(day, card) {
    if (!day?.session || !card) return null;
    if (day.completed || day.session.started_at) return day;
    if (startingPlanDays.has(day)) return null;
    startingPlanDays.add(day);
    try {
      const session = { ...day.session, started_at: new Date().toISOString() };
      await savePlanSessionDraft(card, session);
      day.session = session;
      day.locked = true;
      return day;
    } catch (err) {
      showToast(err.message || "Could not save the session start", true);
      return null;
    } finally {
      startingPlanDays.delete(day);
    }
  }
  function pinDayBeforeStart(btn) {
    const card = btn.closest(".plan-day");
    const day = planState?.[card?.dataset.weekKey]?.days?.[Number(card?.dataset.dayIndex)];
    return startPlanDay(day, card);
  }
  $$(".btn-plan-start", root).forEach((btn) => {
    btn.addEventListener("click", async () => {
      const day = await pinDayBeforeStart(btn);
      const step = day?.session?.steps?.[Number(btn.dataset.step)];
      const card = btn.closest(".plan-day");
      if (step?.template_id) {
        stashPlanSessionLink({
          weekStart: card?.dataset.weekStart || day?.week_start,
          daySlot: card ? Number(card.dataset.daySlot) : day?.slot,
          stepIndex: Number(btn.dataset.step),
          templateId: step.template_id,
        });
        markPlanReturn();
        startPlanDrill(step.template_id, step.clean_run, step.clean_needed);
      }
    });
  });
  $$(".btn-plan-round", root).forEach((btn) => {
    btn.addEventListener("click", async () => {
      const day = await pinDayBeforeStart(btn);
      if (!day) return;
      const card = btn.closest(".plan-day");
      stashPlanSessionLink({
        weekStart: card?.dataset.weekStart,
        daySlot: card ? Number(card.dataset.daySlot) : day?.slot,
        stepIndex: btn.closest(".plan-step")?.dataset.stepIndex,
      });
      pendingPlanTemplateId = "";
      markPlanReturn();
      showView("log", "round");
    });
  });
  $$(".btn-plan-final", root).forEach((btn) => {
    btn.addEventListener("click", async () => {
      const day = await pinDayBeforeStart(btn);
      if (!day) return;
      const card = btn.closest(".plan-day");
      stashPlanSessionLink({
        weekStart: card?.dataset.weekStart,
        daySlot: card ? Number(card.dataset.daySlot) : day?.slot,
        stepIndex: btn.closest(".plan-step")?.dataset.stepIndex,
      });
      pendingPlanTemplateId = "";
      markPlanReturn();
      showView("log", "final");
    });
  });

  $$(".plan-review-input", root).forEach((el) => {
    el.addEventListener("change", async () => {
      const card = el.closest(".plan-day");
      if (!card) return;
      try {
        await api("/api/plan/session", {
          method: "POST",
          body: JSON.stringify({
            week_start: card.dataset.weekStart,
            day_slot: Number(card.dataset.daySlot),
            review: readReviewFields(card),
          }),
        });
        showToast("Review saved");
      } catch (err) {
        showToast(err.message || "Could not save review", true);
      }
    });
  });

  $$(".plan-session-notes", root).forEach((el) => {
    el.addEventListener("change", async () => {
      const card = el.closest(".plan-day");
      if (!card) return;
      try {
        await api("/api/plan/session", {
          method: "POST",
          body: JSON.stringify({
            week_start: card.dataset.weekStart,
            day_slot: Number(card.dataset.daySlot),
            notes: el.value,
          }),
        });
        showToast("Session notes saved");
      } catch (err) {
        showToast(err.message || "Could not save notes", true);
      }
    });
  });

  const savingPlanEdits = new Set();
  async function persistPlanEdit(card, day, session, message) {
    const key = `${card.dataset.weekStart}:${card.dataset.daySlot}`;
    if (savingPlanEdits.has(key)) return;
    savingPlanEdits.add(key);
    try {
      await savePlanSessionDraft(card, session);
      day.session = session;
      day.edited = true;
      showToast(message);
      await loadPlan();
    } catch (err) {
      showToast(err.message || "Could not save session edit", true);
    } finally {
      savingPlanEdits.delete(key);
    }
  }

  async function mutatePlanSteps(btn, mutator, { removing = false } = {}) {
    const weekKey = btn.dataset.week;
    const dayIndex = Number(btn.dataset.day);
    const stepIndex = Number(btn.dataset.step);
    const week = planState?.[weekKey];
    const day = week?.days?.[dayIndex];
    const card = btn.closest(".plan-day");
    if (!week || !day?.session?.steps || !card || !canEditPlanBlocks(day)) return;
    const cur = day.session.steps[stepIndex];
    if (cur && (cur.kind === "mobility" || cur.kind === "warm_up")) {
      showToast("Mobility and cold round stay locked", true);
      return;
    }
    const steps = [...day.session.steps];
    if (mutator(steps, stepIndex) === false) return;
    // Keep locked prefix (mobility / cold) at the front
    const locked = steps.filter((s) => s.kind === "mobility" || s.kind === "warm_up");
    const rest = steps.filter((s) => s.kind !== "mobility" && s.kind !== "warm_up");
    const ordered = removing ? steps : [...locked, ...rest];
    const prior = day.session.planner_edits;
    const edits = {
      baseline: prior?.baseline || day.session.steps,
      removals: [...(prior?.removals || [])],
    };
    if (removing) {
      edits.removals.push({ index: stepIndex, step: cur, after: JSON.stringify(ordered) });
    }
    const session = recountSessionShots({
      ...day.session,
      steps: ordered,
      planner_edits: edits,
    });
    await persistPlanEdit(card, day, session, removing ? "Block removed for this session" : "Session updated");
  }

  $$(".btn-step-up", root).forEach((btn) => {
    btn.addEventListener("click", () => {
      mutatePlanSteps(btn, (steps, i) => {
        if (i <= 0) return;
        [steps[i - 1], steps[i]] = [steps[i], steps[i - 1]];
      });
    });
  });
  $$(".btn-step-down", root).forEach((btn) => {
    btn.addEventListener("click", () => {
      mutatePlanSteps(btn, (steps, i) => {
        if (i >= steps.length - 1) return;
        [steps[i], steps[i + 1]] = [steps[i + 1], steps[i]];
      });
    });
  });
  $$(".btn-step-remove", root).forEach((btn) => {
    btn.addEventListener("click", () => {
      mutatePlanSteps(btn, (steps, i) => {
        if (steps.length <= 1 || !steps[i]) return false;
        steps.splice(i, 1);
      }, { removing: true });
    });
  });

  async function updateLastRemoval(control, undo) {
    const card = control.closest(".plan-day");
    const day = planState?.[card.dataset.weekKey]?.days?.[Number(card.dataset.dayIndex)];
    const session = day?.session;
    const edits = session?.planner_edits;
    const last = edits?.removals?.at(-1);
    if (!last || !canEditPlanBlocks(day) || last.after !== JSON.stringify(session.steps)) return;
    const steps = [...session.steps];
    const removals = edits.removals.slice(0, -1);
    if (undo) {
      steps.splice(last.index, 0, last.step);
    } else {
      removals.push({ ...last, reason: control.value });
    }
    await persistPlanEdit(card, day, recountSessionShots({
      ...session, steps, planner_edits: { ...edits, removals },
    }), undo ? "Block restored" : "Removal reason saved");
  }
  $$(".btn-step-undo", root).forEach((btn) => {
    btn.addEventListener("click", () => updateLastRemoval(btn, true));
  });
  $$(".plan-removal-reason", root).forEach((input) => {
    input.addEventListener("change", () => updateLastRemoval(input, false));
  });

  function nextUpToast(res) {
    const nxt = res?.next_session;
    if (!nxt?.label) return "";
    return ` · Next: ${nxt.label}${nxt.start_hint ? ` (${nxt.start_hint})` : ""}`;
  }

  async function planDayAction(card, body) {
    return api("/api/plan/session", {
      method: "POST",
      body: JSON.stringify({
        week_start: card.dataset.weekStart,
        day_slot: Number(card.dataset.daySlot),
        notes: $(".plan-session-notes", card)?.value ?? "",
        ...body,
      }),
    });
  }

  $$(".btn-plan-complete", root).forEach((btn) => {
    btn.addEventListener("click", async () => {
      const card = btn.closest(".plan-day");
      if (!card) return;
      const weekKey = card.dataset.weekKey;
      const dayIndex = Number(card.dataset.dayIndex);
      const day = planState?.[weekKey]?.days?.[dayIndex];
      const markingDone = !card.classList.contains("is-complete");
      try {
        const res = await savePlanSessionDraft(
          card,
          markingDone ? day?.session : undefined,
          { completed: markingDone }
        );
        if (markingDone) {
          const base = res?.soft_pivoted
            ? "Day locked · soft focus pivoted from this week’s shots"
            : res?.soft_reassessed
              ? "Day locked · soft reassessed · remaining week rebuilt"
              : res?.evidence_updated
                ? "Day locked · evidence updated"
                : "Day locked";
          showToast(base + nextUpToast(res));
        } else {
          showToast("Marked incomplete · day can rebuild");
        }
        const onPlan = $("#view-plan")?.classList.contains("is-visible");
        if (onPlan) {
          await loadPlan();
        } else {
          showView("plan");
        }
      } catch (err) {
        showToast(err.message || "Could not update session", true);
      }
    });
  });

  $$(".btn-plan-skip", root).forEach((btn) => {
    btn.addEventListener("click", async () => {
      const card = btn.closest(".plan-day");
      if (!card) return;
      try {
        const res = await planDayAction(card, { skipped: true });
        showToast("Skipped this day" + nextUpToast(res));
        await loadPlan();
      } catch (err) {
        showToast(err.message || "Could not skip day", true);
      }
    });
  });

  $$(".btn-plan-move", root).forEach((btn) => {
    btn.addEventListener("click", async () => {
      const card = btn.closest(".plan-day");
      if (!card) return;
      try {
        const res = await api("/api/plan/session/move", {
          method: "POST",
          body: JSON.stringify({
            week_start: card.dataset.weekStart,
            day_slot: Number(card.dataset.daySlot),
          }),
        });
        const to = res?.swapped_with_slot
          ? ` · swapped with Day slot ${res.swapped_with_slot}`
          : "";
        showToast(`Reordered this week${to}` + nextUpToast(res));
        await loadPlan();
      } catch (err) {
        showToast(err.message || "Could not move day", true);
      }
    });
  });

  $$(".btn-plan-fix-day", root).forEach((btn) => {
    btn.addEventListener("click", () => {
      const card = btn.closest(".plan-day");
      if (!card) return;
      card.open = true;
      card.classList.add("is-fixing");
      rememberOpenPlanDay(card.dataset.weekStart, card.dataset.daySlot);
      const firstEdit = $(".btn-step-up, .btn-step-remove", card);
      firstEdit?.focus();
      showToast("Edit steps on this day only — then Complete when done");
      card.scrollIntoView({ behavior: "smooth", block: "nearest" });
    });
  });

  $$(".btn-plan-update-rule", root).forEach((btn) => {
    btn.addEventListener("click", async () => {
      const card = btn.closest(".plan-day");
      const dayType = btn.dataset.dayType || "";
      if (!card) return;
      try {
        await api("/api/plan/rules", {
          method: "POST",
          body: JSON.stringify({
            rule: "deprioritize_day_type_when_conflict",
            day_type: dayType || null,
            detail: `Prefer Skip over Move for ${dayType || "this"} days when the queue conflicts`,
          }),
        });
        showToast("Scheduling rule saved · applies on next conflict");
        await loadPlan();
      } catch (err) {
        showToast(err.message || "Could not save rule", true);
      }
    });
  });

  $("#btn-coach-q-save")?.addEventListener("click", async () => {
    try {
      await api("/api/plan/coach-question", {
        method: "POST",
        body: JSON.stringify({ text: $("#plan-coach-q")?.value || "" }),
      });
      showToast("Coach question saved");
      await loadPlan();
    } catch (err) {
      showToast(err.message || "Could not save question", true);
    }
  });

  $$(".btn-coach-resolve", root).forEach((btn) => {
    btn.addEventListener("click", async () => {
      const note = window.prompt("Resolution note (optional)") ?? "";
      try {
        await api("/api/plan/coach-question", {
          method: "POST",
          body: JSON.stringify({ resolve: true, resolution: note }),
        });
        showToast("Coach question archived");
        await loadPlan();
      } catch (err) {
        showToast(err.message || "Could not resolve", true);
      }
    });
  });

  async function saveDisruptionRules() {
    try {
      await api("/api/plan/rules", {
        method: "POST",
        body: JSON.stringify({
          rule: "",
          skip_keeps_session_next: !!$("#plan-rule-skip-keeps")?.checked,
          blackout_prefer_skip: !!$("#plan-rule-blackout-skip")?.checked,
          short_high_days: !!$("#plan-rule-short-high")?.checked,
        }),
      });
      showToast("Disruption rules saved");
      await loadPlan();
    } catch (err) {
      showToast(err.message || "Could not save rules", true);
    }
  }
  $("#plan-rule-skip-keeps")?.addEventListener("change", saveDisruptionRules);
  $("#plan-rule-blackout-skip")?.addEventListener("change", saveDisruptionRules);
  $("#plan-rule-short-high")?.addEventListener("change", saveDisruptionRules);

  $$(".btn-plan-weather-skip", root).forEach((btn) => {
    btn.addEventListener("click", async () => {
      const weekStart = btn.dataset.weekStart;
      const daySlot = Number(btn.dataset.daySlot);
      if (!weekStart || !daySlot) return;
      try {
        const res = await api("/api/plan/weather-skip", {
          method: "POST",
          body: JSON.stringify({ week_start: weekStart, day_slot: daySlot }),
        });
        showToast(
          (res.makeup_note || "Weather skipped") + nextUpToast(res)
        );
        await loadPlan();
      } catch (err) {
        showToast(err.message || "Could not weather-skip", true);
      }
    });
  });

  $("#btn-block-clear")?.addEventListener("click", async () => {
    try {
      await api("/api/plan/block/clear", { method: "POST", body: "{}" });
      showToast("Block approval cleared");
      await loadPlan();
    } catch (err) {
      showToast(err.message || "Could not clear block", true);
    }
  });

  function wirePlanDayAccordion() {
    const nxt = data.next_session;
    const remembered = readRememberedOpenPlanDay();
    let openCard = null;
    if (remembered?.weekStart) {
      openCard = $(
        `.plan-day[data-week-start="${remembered.weekStart}"][data-day-slot="${remembered.daySlot}"]`,
        root
      );
    }
    if (!openCard && nxt?.week_start != null && nxt?.day_slot != null) {
      openCard = $(
        `.plan-day[data-week-start="${nxt.week_start}"][data-day-slot="${nxt.day_slot}"]`,
        root
      );
    }
    if (!openCard) {
      openCard = $$(".plan-day:not(.is-complete)", root)[0] || null;
    }
    if (openCard) {
      openCard.open = true;
      rememberOpenPlanDay(openCard.dataset.weekStart, openCard.dataset.daySlot);
    }
    $$(".plan-week-panel", root).forEach((panel) => {
      $$(".plan-day", panel).forEach((dayEl) => {
        dayEl.addEventListener("toggle", () => {
          if (!dayEl.open) return;
          rememberOpenPlanDay(dayEl.dataset.weekStart, dayEl.dataset.daySlot);
          $$(".plan-day", panel).forEach((other) => {
            if (other !== dayEl) other.open = false;
          });
        });
      });
    });
  }
  wirePlanDayAccordion();

  async function saveDayIntoBlock(card, { asBackup = false } = {}) {
    const weekKey = card.dataset.weekKey;
    const dayIndex = Number(card.dataset.dayIndex);
    const day = planState?.[weekKey]?.days?.[dayIndex];
    if (!day?.session) {
      showToast("Nothing to save on this day", true);
      return;
    }
    let scope = "this_day";
    if (!asBackup) {
      const choice = window.prompt(
        "Save to block:\n  1 = This day only\n  2 = Update remaining days in the block\n\nEnter 1 or 2:",
        "1"
      );
      if (choice == null) return;
      scope = String(choice).trim() === "2" ? "future" : "this_day";
    }
    try {
      await savePlanSessionDraft(card, day.session);
      const res = await api("/api/plan/block/replace", {
        method: "POST",
        body: JSON.stringify({
          week_start: card.dataset.weekStart,
          day_slot: Number(card.dataset.daySlot),
          session: day.session,
          scope,
          as_backup: asBackup,
        }),
      });
      if (asBackup) {
        showToast("Backup saved for this session");
      } else {
        showToast(
          scope === "future"
            ? "Block updated for this day and remaining days"
            : "Block updated for this day only"
        );
      }
      await loadPlan();
      return res;
    } catch (err) {
      showToast(err.message || "Could not update block", true);
    }
  }

  $$(".btn-block-save-day", root).forEach((btn) => {
    btn.addEventListener("click", async () => {
      const card = btn.closest(".plan-day");
      if (card) await saveDayIntoBlock(card, { asBackup: false });
    });
  });

  $$(".btn-block-as-backup", root).forEach((btn) => {
    btn.addEventListener("click", async () => {
      const card = btn.closest(".plan-day");
      if (card) await saveDayIntoBlock(card, { asBackup: true });
    });
  });

  $$(".btn-block-use-backup", root).forEach((btn) => {
    btn.addEventListener("click", async () => {
      const card = btn.closest(".plan-day");
      if (!card) return;
      try {
        const res = await api("/api/plan/block/use-backup", {
          method: "POST",
          body: JSON.stringify({
            week_start: card.dataset.weekStart,
            day_slot: Number(card.dataset.daySlot),
          }),
        });
        showToast("Backup loaded for this session" + nextUpToast(res));
        await loadPlan();
      } catch (err) {
        showToast(err.message || "No backup assigned", true);
      }
    });
  });

  $$(".btn-plan-next-start", root).forEach((btn) => {
    btn.addEventListener("click", async () => {
      const weekKey = btn.dataset.week;
      const dayIndex = Number(btn.dataset.day);
      const day = planState?.[weekKey]?.days?.[dayIndex];
      if (!day?.session) return;
      const card =
        $(`.plan-day[data-week-key="${weekKey}"][data-day-index="${dayIndex}"]`, root) ||
        null;
      const stepIndex = btn.dataset.step === "" ? -1 : Number(btn.dataset.step);
      const step = stepIndex >= 0 ? day.session.steps?.[stepIndex] : null;
      const kind = btn.dataset.kind || step?.kind || "";
      if (!step?.template_id && !["full_round", "warm_up", "final", "final_seg"].includes(kind)) {
        showToast("Open the day below to start a step", true);
        return;
      }
      if (!await startPlanDay(day, card)) return;
      stashPlanSessionLink({
        weekStart:
          card?.dataset.weekStart ||
          planState?.[weekKey]?.week_start ||
          day.week_start,
        daySlot: day.slot,
        stepIndex: stepIndex >= 0 ? stepIndex : null,
        templateId: step?.template_id || null,
      });
      if (step?.template_id) {
        markPlanReturn();
        startPlanDrill(step.template_id, step.clean_run, step.clean_needed);
      } else if (kind === "full_round" || kind === "warm_up") {
        pendingPlanTemplateId = "";
        markPlanReturn();
        showView("log", "round");
      } else if (kind === "final" || kind === "final_seg") {
        pendingPlanTemplateId = "";
        markPlanReturn();
        showView("log", "final");
      }
    });
  });

  $$(".btn-plan-decision", root).forEach((btn) => {
    btn.addEventListener("click", async () => {
      const banner = btn.closest(".plan-decision");
      if (!banner) return;
      const action = btn.dataset.action;
      const weekStart = banner.dataset.weekStart;
      const daySlot = Number(banner.dataset.daySlot);
      try {
        if (action === "ok") {
          banner.remove();
          return;
        }
        if (action === "skip" && weekStart && daySlot) {
          const res = await api("/api/plan/session", {
            method: "POST",
            body: JSON.stringify({ week_start: weekStart, day_slot: daySlot, skipped: true }),
          });
          showToast("Skipped" + nextUpToast(res));
        } else if (action === "move" && weekStart && daySlot) {
          const res = await api("/api/plan/session/move", {
            method: "POST",
            body: JSON.stringify({ week_start: weekStart, day_slot: daySlot }),
          });
          showToast(`Moved${res?.moved_to ? ` → ${res.moved_to}` : ""}` + nextUpToast(res));
        } else if (action === "complete" && weekStart && daySlot) {
          const card = $(`.plan-day[data-week-start="${weekStart}"][data-day-slot="${daySlot}"]`, root);
          const weekKey = card?.dataset.weekKey;
          const dayIndex = Number(card?.dataset.dayIndex);
          const day = planState?.[weekKey]?.days?.[dayIndex];
          if (card) {
            const res = await savePlanSessionDraft(card, day?.session, { completed: true });
            showToast("Day locked" + nextUpToast(res));
          }
        } else if (action === "undo" && weekStart && daySlot) {
          await api("/api/plan/session", {
            method: "POST",
            body: JSON.stringify({
              week_start: weekStart,
              day_slot: daySlot,
              completed: false,
              clear_date_override: true,
            }),
          });
          showToast("Undone · day can rebuild");
        }
        await loadPlan();
      } catch (err) {
        showToast(err.message || "Could not apply decision", true);
      }
    });
  });

  $$(".btn-plan-add-drill", root).forEach((btn) => {
    btn.addEventListener("click", async () => {
      const card = btn.closest(".plan-day");
      stashPlanSessionLink({
        weekStart: card?.dataset.weekStart,
        daySlot: card ? Number(card.dataset.daySlot) : null,
      });
      pendingPlanTemplateId = "";
      markPlanReturn();
      try {
        await showView("log", "drill");
      } catch (err) {
        showToast(err.message || "Could not open the drill log", true);
      }
    });
  });

  $("#btn-add-drill-to-plan")?.addEventListener("click", async () => {
    if (!drillBlocks.length) {
      showToast("Add at least one block", true);
      return;
    }

    const nxt = planState?.next_session;
    if (!nxt?.week_start || nxt?.day_slot == null) {
      showToast("No open scheduled plan day is available", true);
      return;
    }

    const name = $("#f-drill-name").value.trim() || "Custom drill";
    try {
      const saved = await api("/api/drill-templates", {
        method: "POST",
        body: JSON.stringify({
          name,
          blocks: drillBlocks,
          template_id: activeTemplateId || null,
          description: $("#drill-template-desc").textContent || null,
        }),
      });

      const drillMetaData = await api("/api/drills");
      drillMeta.templates = drillMetaData.templates || [];
      fillTemplateSelect();
      loadBlocksFromTemplate(saved.template_id);

      const week = planState[nxt.week_key];
      const day = week?.days?.find((item) => Number(item.slot) === Number(nxt.day_slot));
      if (!day?.session) {
        showToast("Could not locate the next scheduled day", true);
        return;
      }

      const originalSteps = [...(day.session.steps || [])];
      const existingSteps = [...originalSteps];
      existingSteps.push({
        kind: "saved_drill",
        title: saved.name,
        template_name: saved.name,
        template_id: saved.template_id,
        detail: `${saved.target_count || 0} targets · manual append`,
        why: "Added manually to this scheduled day",
        estimated_shots: Number(saved.target_count || 0),
        blocks: saved.blocks || drillBlocks,
        source: "user",
        role: "glue",
        role_label: "Drill",
      });

      const priorEdits = day.session.planner_edits || {};
      const session = recountSessionShots({
        ...day.session,
        steps: existingSteps,
        planner_edits: {
          ...priorEdits,
          baseline: priorEdits.baseline || originalSteps,
        },
      });

      await api("/api/plan/session", {
        method: "POST",
        body: JSON.stringify({
          week_start: nxt.week_start,
          day_slot: Number(nxt.day_slot),
          session,
        }),
      });
      await loadPlan();

      const dateLabel = day.date ? ` for ${day.date}` : "";
      showToast(`Added “${saved.name}” to the plan${dateLabel}`);
    } catch (err) {
      showToast(err.message || "Could not add drill to the plan", true);
    }
  });
}

async function startPlanDrill(templateId, isCleanRun, cleanNeededVal) {
  try {
    await api("/api/plan/save-drills", { method: "POST", body: "{}" });
  } catch (err) {
    showToast(err.message || "Could not save plan drills", true);
    return;
  }
  pendingPlanTemplateId = templateId;
  activeTemplateId = templateId;
  drillMeta = {};
  await showView("log", "drill");
  loadBlocksFromTemplate(templateId);
  pendingPlanTemplateId = "";
  // Clean only when the plan step says so (Start/Finish Strong) — Baseline & volume stay normal
  const cleanCheck = $("#f-clean-run");
  const cleanInput = $("#f-clean-needed");
  const cleanWrap = $("#clean-streak-wrap");
  const wantClean = !!isCleanRun;
  if (cleanCheck) cleanCheck.checked = wantClean;
  if (cleanWrap) cleanWrap.hidden = !wantClean;
  if (cleanInput) {
    cleanInput.value = String(
      wantClean ? Math.max(3, Number(cleanNeededVal) || 3) : 1
    );
  }
  cleanRunMode = wantClean;
  cleanNeeded = wantClean ? Math.max(3, Number(cleanNeededVal) || 3) : 1;
  const startBtn = $("#btn-start-drill");
  if (startBtn) startBtn.click();
}

$$(".nav-btn").forEach((btn) => {
  btn.addEventListener("click", () => showView(btn.dataset.view));
});
$("#plan-body").addEventListener("click", (event) => {
  const button = event.target.closest("[data-video-week]");
  if (button) {
    showView("video", { week: button.dataset.videoWeek, slot: Number(button.dataset.videoSlot) });
  }
});
$("#btn-goto-log")?.addEventListener("click", () => showView("log"));
$$("[data-goto]").forEach((b) => {
  b.addEventListener("click", () => showView(b.dataset.goto));
});

/* ---------- Overview ---------- */
function renderVolume(volume) {
  const life = volume?.lifetime || { shots: 0, hits: 0, rate: null };
  const today = volume?.today || { shots: 0, hits: 0, rate: null };
  const shotsEl = $("#m-shots");
  if (!shotsEl) return;
  shotsEl.textContent = String(life.shots ?? 0);
  $("#m-shots-hint").textContent = life.shots
    ? `${life.hits} hits · ${pct(life.rate)}`
    : "Rounds, finals, and drills";
  $("#m-today").textContent = String(today.shots ?? 0);
  $("#m-today-hint").textContent = today.shots
    ? `${today.hits} hits · ${pct(today.rate)}`
    : "Nothing logged today";

  const days = volume?.by_day || [];
  const maxN = Math.max(...days.map((d) => d.shots), 1);
  const daysEl = $("#volume-days");
  if (daysEl) {
    daysEl.innerHTML = days.length
      ? days
          .map((d) => {
            const width = (d.shots / maxN) * 100;
            const label = (d.date || "").slice(5);
            return `<div class="vol-row">
              <div class="vol-label">${label}</div>
              <div class="vol-bar-wrap"><div class="vol-bar" style="width:${width}%"></div></div>
              <div class="vol-stats"><strong>${d.shots}</strong><span>${d.round_shots ?? 0} rnd · ${d.drill_shots ?? 0} drill</span></div>
            </div>`;
          })
          .join("")
      : "";
  }

  const weak = volume?.weakest_station;
  const note = $("#focus-note");
  if (note) {
    note.textContent = weak
      ? `Most misses: station ${weak.station} · ${weak.hits}/${weak.n} (${pct(weak.hit_rate)}).`
      : "";
  }
}

function targetName(t) {
  const house = t.house === "high" ? "High" : "Low";
  if (t.kind === "single") return `Station ${t.station} ${house.toLowerCase()} single`;
  const bird = t.bird === 1 ? "first bird" : "second bird";
  const order = t.order === "reverse" ? "reverse " : "";
  return `Station ${t.station} ${order}${house.toLowerCase()}, ${bird}`;
}

function renderWatch(targets) {
  const list = $("#watch-list");
  if (!list) return;
  const rows = targets || [];
  list.innerHTML = rows.length
    ? rows
        .map(
          (t) =>
            `<li><span>${targetName(t)}</span><span class="val">${t.hits}/${t.n}</span></li>`
        )
        .join("")
    : "";
}

function sessionLabel(r) {
  if (!r) return "";
  if (r.event_type === "drill" && r.drill_name) return r.drill_name;
  if (r.format === "issf_final_36") return `${r.event_type} final`;
  return r.event_type || "Session";
}

function renderLastSession(sessions, dayNotes) {
  const box = $("#last-session");
  const line = $("#last-session-line");
  const note = $("#last-session-note");
  if (!box || !line) return;
  const last = (sessions || [])[0];
  if (!last) {
    box.hidden = true;
    return;
  }
  const when = (last.timestamp || "").toString().slice(0, 16).replace("T", " ");
  const day = when.slice(0, 10);
  line.textContent = `${sessionLabel(last)} · ${last.hits}/${last.shots}`;
  const dayNote = (dayNotes || {})[day];
  if (note) note.textContent = dayNote ? `${when} · ${dayNote}` : when;
  box.hidden = false;
}

function escapeText(value) {
  return String(value || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

function localDate() {
  const d = new Date();
  const z = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${z(d.getMonth() + 1)}-${z(d.getDate())}`;
}

function renderSessionLog(sessions, dayNotes) {
  const root = $("#session-log");
  if (!root) return;
  const notes = dayNotes || {};
  const groups = new Map();
  for (const r of sessions || []) {
    const day = (r.timestamp || "").toString().slice(0, 10) || "unknown";
    if (!groups.has(day)) groups.set(day, []);
    groups.get(day).push(r);
  }
  if (!groups.size) {
    root.innerHTML = `<p class="empty-inline">No sessions logged yet.</p>`;
    return;
  }
  root.innerHTML = [...groups.entries()]
    .map(([day, rows]) => {
      const items = rows
        .map((r) => {
          const detail = r.notes ? ` · ${escapeText(r.notes)}` : "";
          return `<li><span>${escapeText(sessionLabel(r))}${detail}</span><strong>${r.hits}/${r.shots}</strong></li>`;
        })
        .join("");
      return `<article class="day-log">
        <h3>${day}</h3>
        <textarea class="day-note" data-date="${day}" rows="2" aria-label="Day note for ${day}" placeholder="Sleep hours, fatigue (1–5), travel or unusual stress">${escapeText(notes[day] || "")}</textarea>
        <ul>${items}</ul>
      </article>`;
    })
    .join("");
  $$(".day-note", root).forEach((el) => {
    el.addEventListener("change", async () => {
      try {
        await api("/api/day-notes", {
          method: "POST",
          body: JSON.stringify({ note_date: el.dataset.date, notes: el.value }),
        });
        if (el.dataset.date === localDate() && $("#f-notes")) {
          $("#f-notes").value = el.value;
        }
        showToast("Day note saved");
      } catch (err) {
        showToast(err.message || "Could not save note", true);
      }
    });
  });
}

function renderFullRoundTrend(rounds) {
  const el = $("#full-round-trend");
  const note = $("#full-round-note");
  if (!el) return;
  const list = rounds || [];
  if (!list.length) {
    el.innerHTML = `<p class="empty-inline">Log a 25-target round or a final to see this trend.</p>`;
    return;
  }
  const maxShots = Math.max(...list.map((r) => r.shots || 1), 1);
  el.innerHTML = list
    .map((r) => {
      const width = ((r.hits || 0) / maxShots) * 100;
      const label = (r.timestamp || "").slice(5, 10);
      return `<div class="vol-row">
        <div class="vol-label">${label}</div>
        <div class="vol-bar-wrap"><div class="vol-bar" style="width:${width}%"></div></div>
        <div class="vol-stats"><strong>${r.hits}/${r.shots}</strong><span>${pct(r.rate)}</span></div>
      </div>`;
    })
    .join("");
  if (note && list.length >= 2) {
    const last = list[list.length - 1];
    const earlier = list.slice(0, -1);
    const avg =
      earlier.reduce((sum, r) => sum + (r.rate || 0), 0) / earlier.length;
    const dir = (last.rate || 0) >= avg ? "at or above" : "below";
    note.textContent = `Last full round ${last.hits}/${last.shots}. That is ${dir} the earlier full-round average (${pct(avg)}).`;
  }
}

function renderCompTimeline(el, points, opts = {}) {
  if (!el) return;
  const list = points || [];
  if (!list.length) {
    el.innerHTML = `<p class="empty-inline">No competition meets yet — open Results to seed or add one.</p>`;
    return;
  }
  const max = Math.max(...list.map((p) => p.score), 1);
  const showN = opts.limit ? list.slice(-opts.limit) : list;
  el.innerHTML = `
    <div class="comp-bars">
      ${showN
        .map((p) => {
          const h = Math.max(8, Math.round((p.score / max) * 100));
          const medal = p.medal ? ` medal-${p.medal}` : "";
          const title = `${p.year} · ${p.name}: ${p.score}${p.medal ? ` · ${p.medal}` : ""}`;
          return `<div class="comp-bar-col${medal}" title="${title.replace(/"/g, "&quot;")}">
            <div class="comp-bar" style="height:${h}%"></div>
            <span class="comp-bar-score">${p.score}</span>
            <span class="comp-bar-year">${p.year}</span>
          </div>`;
        })
        .join("")}
    </div>`;
}

function renderContrasts(rows) {
  if (!rows.length) return `<li class="contrast-need">Log full rounds to compare.</li>`;
  return rows
    .map((c) => {
      if (!c.ready) {
        return `<li class="contrast contrast-need">
          <strong>${escapeText(c.label)}</strong>
          <p>${escapeText(c.need || "")}</p>
        </li>`;
      }
      const diff = Number(c.diff || 0);
      const tone = diff <= -0.5 ? "is-loss" : diff >= 0.5 ? "is-gain" : "is-even";
      const sign = diff > 0 ? "+" : "";
      return `<li class="contrast ${tone}">
        <div class="contrast-head">
          <strong>${escapeText(c.label)}</strong>
          <span class="contrast-diff">${sign}${diff.toFixed(1)} <small>per 25</small></span>
        </div>
        <div class="contrast-vals">
          <span>${escapeText(c.a_label)} <b>${Number(c.a).toFixed(1)}</b></span>
          <span>${escapeText(c.b_label)} <b>${Number(c.b).toFixed(1)}</b></span>
        </div>
        <p>${escapeText(c.takeaway || "")}</p>
      </li>`;
    })
    .join("");
}

async function loadOverview() {
  const data = await api("/api/dashboard");
  const empty = $("#overview-empty");
  const content = $("#overview-content");
  const timeline = data.competition_timeline || [];

  // Always show competition timeline even with no logged sessions
  if (data.empty) {
    empty.hidden = false;
    content.hidden = true;
    // Still paint timeline into empty state if we have meets
    if (timeline.length) {
      empty.hidden = true;
      content.hidden = false;
      renderVolume(data.volume);
      renderWatch([]);
      setText("#m-combined", "—");
      setText("#m-combined-hint", "Rounds and drills");
      setText("#m-overall", "—");
      setText("#m-overall-hint", "No full rounds logged yet");
      setText("#m-recent", "—");
      setText("#m-recent-hint", "Most recent full rounds");
      renderFullRoundTrend([]);
      $("#event-list").innerHTML = "";
      $("#drill-note").textContent = "";
      $("#diag-list").innerHTML = "";
      renderLastSession([]);
      renderSessionLog([], {});
      renderCompTimeline($("#comp-timeline"), timeline);
    }
    return;
  }
  empty.hidden = true;
  content.hidden = false;
  renderLastSession(data.recent_rounds || [], data.day_notes || {});
  renderVolume(data.volume);
  renderWatch(data.watch_targets || []);

  setText("#m-combined", pct(data.combined));
  setText(
    "#m-combined-hint",
    data.combined_shots
      ? `${data.combined_hits}/${data.combined_shots} · rounds + drills`
      : "Rounds and drills"
  );
  const last10Shots = data.full_round_shots_last10 ?? data.full_round_shots;
  const last10Hits = data.full_round_hits_last10 ?? data.full_round_hits;
  const last10Rate = data.full_round_rate_last10 ?? data.full_round_rate;
  const last5Shots = data.full_round_shots_last5;
  const last5Hits = data.full_round_hits_last5;
  const last5Rate = data.full_round_rate_last5 ?? data.recent_form;
  setText("#m-overall", pct(last10Rate));
  setText(
    "#m-overall-hint",
    last10Shots
      ? `${last10Hits}/${last10Shots} · last 10 full rounds`
      : "No full rounds yet"
  );
  setText("#m-recent", pct(last5Rate));
  setText(
    "#m-recent-hint",
    last5Shots
      ? `${last5Hits}/${last5Shots} · last 5 full rounds`
      : "Most recent full rounds"
  );
  renderFullRoundTrend(data.full_rounds || []);

  const eventList = $("#event-list");
  eventList.innerHTML = "";
  const order = ["practice", "qualification", "final", "drill"];
  for (const et of order) {
    const b = data.by_event?.[et];
    if (!b) continue;
    const li = document.createElement("li");
    li.innerHTML = `<span>${et}</span><span class="val">${pct(b.rate)} <small>(${b.n})</small></span>`;
    eventList.appendChild(li);
  }
  const note = $("#drill-note");
  if (data.drill_sessions) {
    note.textContent = `Drills on their own: ${data.drill_hits}/${data.drill_shots} (${pct(data.drill_rate)}). They are included in Overall and left out of Full rounds.`;
  } else {
    note.textContent = "";
  }

  $("#diag-list").innerHTML = renderContrasts(data.contrasts || []);

  renderCompTimeline($("#comp-timeline"), timeline);
  renderSessionLog(data.recent_rounds || [], data.day_notes || {});
}

/* ---------- Competition Results ---------- */
let editingMeetId = "";

function medalBadge(medal) {
  if (!medal) return "";
  return `<span class="medal-badge medal-${medal}">${medal}</span>`;
}

function roundsChip(rounds) {
  if (!rounds?.length) return "—";
  return rounds.join(" ");
}

function renderLongDayReview(meets, selected) {
  const reviews = meets.filter((meet) => meet.course_review?.length);
  if (!reviews.length) return "";
  const first = selected[0] ?? (reviews.find((meet) => meet.meet_id === "2026-fall-selection-m21") || reviews[0]).meet_id;
  const second = selected[1] ?? (first !== "2025-fall-selection"
    && reviews.some((meet) => meet.meet_id === "2025-fall-selection") ? "2025-fall-selection" : "");
  const options = (value) => reviews.map((meet) => `<option value="${escapeText(meet.meet_id)}"${value === meet.meet_id ? " selected" : ""}>
    ${escapeText(meet.name)}${meet.category ? ` · ${escapeText(meet.category)}` : ""}</option>`).join("");
  return `<section class="panel" aria-labelledby="long-day-title" id="long-day-review">
    <h2 class="panel-title" id="long-day-title">Long-day review</h2>
    <div class="plan-review-date">
      <label>Meet <select name="primary_meet">${options(first)}</select></label>
      <label>Compare with <select name="comparison_meet"><option value="">No comparison</option>${options(second)}</select></label>
    </div>
    <div class="long-day-results"></div>
  </section>`;
}

function wireLongDayReview(root, meets) {
  const review = $("#long-day-review", root);
  if (!review) return;
  const selects = $$("select", review);
  function render() {
    const ids = new Set(selects.map((select) => select.value));
    const selection = [...ids].map((id) => meets.find((meet) => meet.meet_id === id)).filter(Boolean);
    $(".long-day-results", review).innerHTML = selection.map((meet) => {
      const groups = meet.course_review.map((course, index) => `<li><strong>
        ${course.possible === 125 ? `Course ${index + 1}` : "Remaining rounds"} · ${course.total}/${course.possible}</strong>
        <span class="muted"> · ${course.rounds.map((round) => round.score).join(" · ")}
          ${course.rounds.length > 1 ? ` · ${course.spread}-target spread` : ""}</span></li>`).join("");
      const timings = meet.course_review.flatMap((course) => course.rounds).map((round) => `<li>
        <span>Round ${round.round} · ${round.score}/25</span>
        <span class="val">${round.time ? `<time datetime="${escapeText(round.time)}">${escapeText(round.time.replace("T", " "))}</time>`
          : "Time unrecorded"}${round.gap_minutes != null ? ` · +${round.gap_minutes} min from previous round` : ""}</span>
      </li>`).join("");
      const scoresDiffer = meet.qualification_score != null && meet.rounds_sum !== meet.qualification_score;
      return `<article class="long-day-meet">
        <h3>${escapeText(meet.name)}</h3>
        <ul>${groups}</ul>
        ${scoresDiffer ? `<p class="panel-note muted">Listed rounds total ${meet.rounds_sum}. The source lists qualification as ${meet.qualification_score}.</p>` : ""}
        ${meet.round_times?.length ? `<details class="plan-fold"><summary>Recorded round times</summary>
          <ul class="watch-list">${timings}</ul>
          <p class="panel-note muted">Time differences use adjacent timestamps from the same day.</p>
        </details>` : '<p class="panel-note muted">No round times recorded. You can add them when editing the meet.</p>'}
      </article>`;
    }).join("");
  }
  selects.forEach((select) => select.addEventListener("change", render));
  render();
}

function meetFormHtml(meet = null) {
  const m = meet || {};
  return `
    <section class="panel meet-form-panel" id="meet-form-panel">
      <h2 class="panel-title">${meet ? "Edit meet" : "Add meet"}</h2>
      <form id="meet-form" class="meet-form">
        <div class="meta-grid">
          <label class="full-label">
            <span>Name</span>
            <input type="text" id="mf-name" required value="${(m.name || "").replace(/"/g, "&quot;")}" />
          </label>
          <label>
            <span>Year</span>
            <input type="number" id="mf-year" required min="1990" max="2100" value="${m.year || new Date().getFullYear()}" />
          </label>
          <label>
            <span>Date (optional)</span>
            <input type="date" id="mf-date" value="${m.date_precision === "day" ? m.event_date || "" : ""}" />
          </label>
          <label>
            <span>Category</span>
            <input type="text" id="mf-category" value="${(m.category || "").replace(/"/g, "&quot;")}" placeholder="Skeet · M21" />
          </label>
          <label>
            <span>Level</span>
            <select id="mf-level">
              <option value="domestic" ${m.level !== "international" ? "selected" : ""}>Domestic</option>
              <option value="international" ${m.level === "international" ? "selected" : ""}>International</option>
            </select>
          </label>
          <label>
            <span>Qualification</span>
            <input type="number" id="mf-qual" min="0" max="500" value="${m.qualification_score ?? ""}" />
          </label>
          <label>
            <span>Final</span>
            <input type="number" id="mf-final" min="0" max="200" value="${m.final_score ?? ""}" />
          </label>
          <label>
            <span>Selection aggregate</span>
            <input type="number" id="mf-agg" min="0" max="999" value="${m.selection_aggregate ?? ""}" />
          </label>
          <label>
            <span>Placing</span>
            <input type="number" id="mf-placing" min="1" max="999" value="${m.placing ?? ""}" />
          </label>
          <label>
            <span>Medal</span>
            <select id="mf-medal">
              <option value="">—</option>
              <option value="gold" ${m.medal === "gold" ? "selected" : ""}>Gold</option>
              <option value="silver" ${m.medal === "silver" ? "selected" : ""}>Silver</option>
              <option value="bronze" ${m.medal === "bronze" ? "selected" : ""}>Bronze</option>
            </select>
          </label>
          <label class="full-label">
            <span>Rounds (paste e.g. 24 22 23 23 23)</span>
            <input type="text" id="mf-rounds" value="${roundsChip(m.rounds) === "—" ? "" : roundsChip(m.rounds)}" />
          </label>
          ${m.rounds?.length ? `<details class="full-label plan-fold">
            <summary>Round times (optional)</summary>
            <p class="panel-note muted">Enter recorded local dates and times. Leave unknown times blank.</p>
            <div class="meta-grid">${m.rounds.map((score, index) => `<label>
              <span>Round ${index + 1} · ${score}/25</span>
              <input type="datetime-local" name="meet-round-time" value="${escapeText(m.round_times?.[index] || "")}" />
            </label>`).join("")}</div>
          </details>` : ""}
          <label class="full-label">
            <span>Source URL</span>
            <input type="url" id="mf-source" value="${(m.source_url || "").replace(/"/g, "&quot;")}" />
          </label>
          <label class="full-label">
            <span>Notes</span>
            <input type="text" id="mf-notes" value="${(m.notes || "").replace(/"/g, "&quot;")}" />
          </label>
        </div>
        <div class="form-actions">
          <button type="button" class="btn btn-ghost" id="mf-cancel">Cancel</button>
          <button type="submit" class="btn btn-primary">Save meet</button>
        </div>
      </form>
    </section>`;
}

async function loadResults() {
  const data = await api("/api/competitions");
  const root = $("#results-body");
  const seasons = data.seasons || [];
  const meets = data.meets || [];
  const totals = data.totals || {};
  const selection = data.selection_benchmark;
  const reviewSelection = $$("#long-day-review select", root).map((select) => select.value);

  const seasonStrip = seasons.length
    ? `<div class="season-strip">${seasons
        .map((s) => {
          const medals = [];
          if (s.medals.gold) medals.push(`${s.medals.gold}G`);
          if (s.medals.silver) medals.push(`${s.medals.silver}S`);
          if (s.medals.bronze) medals.push(`${s.medals.bronze}B`);
          return `<article class="season-card">
            <p class="season-year">${s.year}</p>
            <p class="season-best">${s.best_qual != null ? s.best_qual : "—"}</p>
            <p class="season-meta">${s.meet_count} meet${s.meet_count === 1 ? "" : "s"}${
              medals.length ? " · " + medals.join(" ") : ""
            }</p>
          </article>`;
        })
        .join("")}</div>`
    : "";

  const meetRows = meets
    .map((m) => {
      const place =
        m.placing != null ? `#${m.placing}` : m.medal ? "" : "—";
      const src = m.source_url
        ? `<a href="${m.source_url}" target="_blank" rel="noopener">source</a>`
        : "";
      return `<article class="meet-card" data-meet-id="${m.meet_id}">
        <div class="meet-top">
          <div>
            <h3 class="meet-name">${m.name}</h3>
            <p class="meet-cat">${m.year} · ${m.category || m.level}${
              m.level === "international" ? " · intl" : ""
            }</p>
          </div>
          <div class="meet-score">
            <strong>${m.qualification_score ?? "—"}</strong>
            ${medalBadge(m.medal)}
            <span class="meet-place">${place}</span>
          </div>
        </div>
        <p class="meet-rounds">${roundsChip(m.rounds)}</p>
        <div class="meet-actions">
          ${src}
          ${m.final_score != null ? `<span>Final ${m.final_score}</span>` : ""}
          ${m.selection_aggregate != null ? `<span>Agg ${m.selection_aggregate}</span>` : ""}
          <button type="button" class="btn btn-ghost btn-sm btn-edit-meet" data-id="${m.meet_id}">Edit</button>
          <button type="button" class="btn btn-ghost btn-sm btn-del-meet" data-id="${m.meet_id}">Delete</button>
        </div>
      </article>`;
    })
    .join("");

  root.innerHTML = `
    <div class="metric-row">
      <article class="metric">
        <p class="metric-label">Meets</p>
        <p class="metric-value">${totals.meets || 0}</p>
        <p class="metric-hint">Domestic + international</p>
      </article>
      <article class="metric metric-accent">
        <p class="metric-label">Medals</p>
        <p class="metric-value">${(totals.gold || 0) + (totals.silver || 0) + (totals.bronze || 0)}</p>
        <p class="metric-hint">${totals.gold || 0}G · ${totals.silver || 0}S · ${totals.bronze || 0}B</p>
      </article>
    </div>
    ${selection ? `<section class="panel" aria-label="Development Team benchmarks">
      <h2 class="panel-title">Development Team benchmarks</h2>
      <p class="panel-note"><strong>2026 Fall qualification</strong> · ${selection.qualification ?? "—"}/250 · 8th scored ${selection.qualification_eighth}/250</p>
      <p class="panel-note"><strong>2026 combined roster selection</strong> · ${selection.selection_total ?? "—"} · 8th scored ${selection.selection_eighth}</p>
      <p class="panel-note"><strong>2027 New Delhi and Lonato Open selection</strong> · ${selection.qualification ?? "—"} carried in from Fall. Winter qualification and eligible Winter final points are added under the published rules.</p>
      <p class="panel-note"><a href="${escapeText(selection.results_source)}">2026 score sheet</a> ·
        <a href="${escapeText(selection.procedures_source)}">2027 selection procedures</a></p>
    </section>` : ""}
    ${seasonStrip}
    ${renderLongDayReview(meets, reviewSelection)}
    <section class="panel">
      <h2 class="panel-title">Qualification timeline</h2>
      <div id="results-timeline" class="comp-timeline"></div>
    </section>
    <div id="meet-form-slot"></div>
    <section class="panel">
      <h2 class="panel-title">Meets</h2>
      <div class="meet-list">${meetRows || `<p class="empty-inline">No meets yet.</p>`}</div>
    </section>`;

  renderCompTimeline($("#results-timeline"), data.timeline || []);
  wireLongDayReview(root, meets);

  $$(".btn-edit-meet").forEach((btn) => {
    btn.addEventListener("click", () => {
      const meet = meets.find((x) => x.meet_id === btn.dataset.id);
      if (!meet) return;
      editingMeetId = meet.meet_id;
      $("#meet-form-slot").innerHTML = meetFormHtml(meet);
      wireMeetForm();
      $("#meet-form-panel")?.scrollIntoView({ behavior: "smooth", block: "start" });
    });
  });

  $$(".btn-del-meet").forEach((btn) => {
    btn.addEventListener("click", async () => {
      if (!confirm("Delete this meet?")) return;
      try {
        await api(`/api/competitions/${encodeURIComponent(btn.dataset.id)}`, {
          method: "DELETE",
        });
        showToast("Meet deleted");
        await loadResults();
      } catch (err) {
        showToast(err.message || "Delete failed", true);
      }
    });
  });
}

function openNewMeetForm() {
  editingMeetId = "";
  const slot = $("#meet-form-slot");
  if (!slot) return;
  slot.innerHTML = meetFormHtml();
  wireMeetForm();
  $("#meet-form-panel")?.scrollIntoView({ behavior: "smooth", block: "start" });
}

function wireMeetForm() {
  $("#mf-cancel")?.addEventListener("click", () => {
    editingMeetId = "";
    const slot = $("#meet-form-slot");
    if (slot) slot.innerHTML = "";
  });
  $("#meet-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const dateVal = $("#mf-date").value;
    const year = Number($("#mf-year").value);
    const body = {
      meet_id: editingMeetId || null,
      name: $("#mf-name").value.trim(),
      year,
      event_date: dateVal || `${year}-01-01`,
      date_precision: dateVal ? "day" : "year",
      category: $("#mf-category").value.trim() || null,
      level: $("#mf-level").value,
      qualification_score: $("#mf-qual").value === "" ? null : Number($("#mf-qual").value),
      final_score: $("#mf-final").value === "" ? null : Number($("#mf-final").value),
      selection_aggregate: $("#mf-agg").value === "" ? null : Number($("#mf-agg").value),
      placing: $("#mf-placing").value === "" ? null : Number($("#mf-placing").value),
      medal: $("#mf-medal").value || null,
      rounds_text: $("#mf-rounds").value.trim() || null,
      round_times: $$('input[name="meet-round-time"]', e.currentTarget).map((input) => input.value || null),
      source_url: $("#mf-source").value.trim() || null,
      notes: $("#mf-notes").value.trim() || null,
    };
    try {
      await api("/api/competitions", { method: "POST", body: JSON.stringify(body) });
      showToast("Meet saved");
      editingMeetId = "";
      await loadResults();
    } catch (err) {
      showToast(err.message || "Save failed", true);
    }
  });
}

$("#btn-new-meet")?.addEventListener("click", async () => {
  // Reveal Results without the fire-and-forget loader race
  $$(".view").forEach((v) => {
    const on = v.id === "view-results";
    v.hidden = !on;
    v.classList.toggle("is-visible", on);
  });
  $$(".nav-btn").forEach((b) => {
    b.classList.toggle("is-active", b.dataset.view === "results");
  });
  await loadResults();
  openNewMeetForm();
});

/* ---------- Log modes ---------- */
let mode = "round"; // round | final | drill
let activeSlots = [];
let drillMeta = { templates: [], block_kinds: [] };
let drillBlocks = []; // {station, kind, reps}
let activeTemplateId = "";
let drillScoring = false;
let drillCursor = 0;
let drillAttempt = 1;
let cleanRunMode = false; // only Start/Finish Strong (and plan Clean steps) turn this on
let cleanNeeded = 1; // consecutive clean passes required
let cleanStreak = 0; // completed clean passes in a row
/** Every shell fired across clean-run attempts (including failed laps). */
let cleanFiredLog = [];
const shotState = new Map();
// Miss direction (optional, one tap after a miss): sequence_order → direction
const missDir = new Map();
let lastMiss = null; // { order } in normal mode, { shot } in clean-run mode

const MODE_COPY = {
  round: "Official ISSF 25-target sequence. Tap green = hit, slate = miss.",
  final:
    "ISSF 2026 Final sequence (stations 3–4–5). Pick how many targets you completed.",
  drill: "Pick a saved drill (or build one). Clean run = miss restarts the drill.",
};

$$(".mode-btn").forEach((btn) => {
  btn.addEventListener("click", () => setMode(btn.dataset.mode));
});

function setLogActionBars() {
  const isDrill = mode === "drill";
  $("#board-actions").hidden = isDrill;
  $("#drill-start-actions").hidden = !(isDrill && !drillScoring);
  $("#drill-save-actions").hidden = !(isDrill && drillScoring);
  $("#shot-board").hidden = isDrill;
}

function kindName(kind) {
  return (drillMeta.block_kinds || []).find((k) => k.id === kind)?.name || kind;
}

function targetsForBlock(b) {
  const per =
    (drillMeta.block_kinds || []).find((k) => k.id === b.kind)?.targets_per_rep || 1;
  return b.reps * per;
}

function totalDrillTargets() {
  return drillBlocks.reduce((n, b) => n + targetsForBlock(b), 0);
}

function renderBlockList() {
  const list = $("#block-list");
  list.innerHTML = "";
  if (!drillBlocks.length) {
    $("#drill-desc").textContent =
      "Add blocks in order — e.g. Station 1: High single, Low single, 2× High pair.";
    $("#live-den").textContent = "/ 0";
    return;
  }
  drillBlocks.forEach((b, idx) => {
    const li = document.createElement("li");
    const t = targetsForBlock(b);
    li.innerHTML = `
      <div>
        <strong>Station ${b.station}</strong> · ${b.reps}× ${kindName(b.kind)}
        <div class="block-meta">${t} target${t === 1 ? "" : "s"}</div>
      </div>
      <button type="button" class="block-remove" data-idx="${idx}">Remove</button>`;
    list.appendChild(li);
  });
  $$(".block-remove", list).forEach((btn) => {
    btn.addEventListener("click", () => {
      drillBlocks.splice(Number(btn.dataset.idx), 1);
      renderBlockList();
    });
  });
  const total = totalDrillTargets();
  $("#drill-desc").textContent = `${drillBlocks.length} blocks · ${total} targets in one clean run`;
  $("#live-den").textContent = `/ ${total}`;
}

function renderDrillCards() {
  const root = $("#drill-cards");
  root.innerHTML = "";
  for (const t of drillMeta.templates || []) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "drill-card" + (t.template_id === activeTemplateId ? " is-active" : "");
    btn.dataset.id = t.template_id;
    btn.innerHTML = `<strong>${t.name}</strong><span>${t.target_count} targets · tap to load</span>`;
    btn.addEventListener("click", () => {
      $("#f-drill-template").value = t.template_id;
      loadBlocksFromTemplate(t.template_id);
      renderDrillCards();
    });
    root.appendChild(btn);
  }
}

function fillTemplateSelect() {
  const sel = $("#f-drill-template");
  const current = sel.value;
  sel.innerHTML = `<option value="">Custom</option>`;
  for (const t of drillMeta.templates || []) {
    const opt = document.createElement("option");
    opt.value = t.template_id;
    opt.textContent = t.name;
    sel.appendChild(opt);
  }
  if ([...sel.options].some((o) => o.value === current)) sel.value = current;
  renderDrillCards();
}

function loadBlocksFromTemplate(templateId) {
  activeTemplateId = templateId || "";
  $("#btn-delete-template").hidden = !activeTemplateId;
  if (!templateId) {
    $("#drill-template-desc").textContent = "Building a custom drill.";
    renderBlockList();
    renderDrillCards();
    return;
  }
  const t = (drillMeta.templates || []).find((x) => x.template_id === templateId);
  if (!t) return;
  drillBlocks = t.blocks.map((b) => ({
    station: b.station,
    kind: b.kind,
    reps: b.reps,
  }));
  $("#f-drill-name").value = t.name;
  $("#f-drill-name").dataset.auto = "1";
  $("#drill-template-desc").textContent = t.description || "";
  $("#f-drill-template").value = templateId;
  renderBlockList();
  renderDrillCards();
}

async function ensureLogReady(logMode = mode) {
  if (!drillMeta.block_kinds?.length) {
    const data = await api("/api/drills");
    drillMeta = data;
    const kindSel = $("#f-block-kind");
    kindSel.innerHTML = (data.block_kinds || [])
      .map((k) => `<option value="${k.id}">${k.name}</option>`)
      .join("");
    // Prefer high pair as a common default
    if ([...kindSel.options].some((o) => o.value === "high_pair")) {
      kindSel.value = "high_pair";
    }
    fillTemplateSelect();
  }
  await setMode(logMode);
  void loadTodayNote();
}

async function setMode(next) {
  mode = next;
  drillScoring = false;
  $$(".mode-btn").forEach((b) => b.classList.toggle("is-active", b.dataset.mode === mode));
  $("#log-lede").textContent = MODE_COPY[mode];

  const isDrill = mode === "drill";
  const isFinal = mode === "final";
  $("#final-controls").hidden = !isFinal;
  $("#drill-controls").hidden = !isDrill;
  $("#label-round-num").hidden = isDrill || isFinal;
  $("#drill-scorer").hidden = true;
  if ($("#drill-setup")) $("#drill-setup").hidden = !isDrill;
  setLogActionBars();

  const eventSel = $("#f-event");
  if (isFinal) {
    eventSel.innerHTML = `
      <option value="final">Final</option>
      <option value="practice">Practice final</option>`;
  } else if (isDrill) {
    eventSel.innerHTML = `<option value="drill">Drill</option>`;
  } else {
    eventSel.innerHTML = `
      <option value="practice">Practice</option>
      <option value="qualification">Qualification</option>`;
  }

  if (isDrill) {
    await prepareDrillSetup();
  } else if (isFinal) {
    await loadFinalBoard(Number($("#f-final-n").value) || 36);
  } else {
    await loadFixedBoard("issf_25");
  }
}

$("#f-final-n")?.addEventListener("change", () => {
  if (mode === "final") loadFinalBoard(Number($("#f-final-n").value));
});

async function prepareDrillSetup() {
  drillScoring = false;
  shotState.clear();
  activeSlots = [];
  drillAttempt = 1;
  cleanStreak = 0;
  cleanRunMode = false;
  cleanNeeded = 1;
  const cleanCheck = $("#f-clean-run");
  if (cleanCheck) cleanCheck.checked = false;
  const cleanWrap = $("#clean-streak-wrap");
  if (cleanWrap) cleanWrap.hidden = true;
  $("#drill-scorer").hidden = true;
  $("#drill-setup").hidden = false;
  setLogActionBars();
  try {
    const data = await api("/api/drills");
    drillMeta.templates = data.templates || [];
    drillMeta.block_kinds = data.block_kinds || drillMeta.block_kinds;
    const kindSel = $("#f-block-kind");
    if (kindSel && !kindSel.options.length) {
      kindSel.innerHTML = (drillMeta.block_kinds || [])
        .map((k) => `<option value="${k.id}">${k.name}</option>`)
        .join("");
    }
    fillTemplateSelect();
  } catch {
    /* ignore */
  }
  loadBlocksFromTemplate(activeTemplateId || $("#f-drill-template").value || "");
  $("#live-score").textContent = "0";
}

$("#btn-new-custom")?.addEventListener("click", () => {
  activeTemplateId = "";
  $("#f-drill-template").value = "";
  drillBlocks = [];
  $("#f-drill-name").value = "";
  $("#f-drill-name").dataset.auto = "1";
  $("#drill-template-desc").textContent = "Building a custom drill.";
  $("#btn-delete-template").hidden = true;
  renderBlockList();
  renderDrillCards();
});

$("#btn-add-block")?.addEventListener("click", () => {
  const station = Number($("#f-block-station").value);
  const kind = $("#f-block-kind").value;
  let reps = Number($("#f-block-reps").value);
  if (!Number.isFinite(reps) || reps < 1) reps = 1;
  if (reps > 40) reps = 40;
  drillBlocks.push({ station, kind, reps });
  if ($("#f-drill-name").dataset.auto === "1" || !$("#f-drill-name").value) {
    $("#f-drill-name").value = "Custom drill";
    $("#f-drill-name").dataset.auto = "1";
  }
  renderBlockList();
});

$("#f-drill-name")?.addEventListener("input", () => {
  $("#f-drill-name").dataset.auto = "0";
});

$("#btn-save-template")?.addEventListener("click", async () => {
  if (!drillBlocks.length) {
    showToast("Add at least one block", true);
    return;
  }
  const name = $("#f-drill-name").value.trim() || "Custom drill";
  try {
    const saved = await api("/api/drill-templates", {
      method: "POST",
      body: JSON.stringify({
        name,
        blocks: drillBlocks,
        template_id: activeTemplateId || null,
        description: $("#drill-template-desc").textContent || null,
      }),
    });
    showToast(`Saved “${saved.name}”`);
    const data = await api("/api/drills");
    drillMeta.templates = data.templates || [];
    fillTemplateSelect();
    loadBlocksFromTemplate(saved.template_id);
  } catch (err) {
    showToast(err.message || "Could not save", true);
  }
});

$("#btn-delete-template")?.addEventListener("click", async () => {
  if (!activeTemplateId) return;
  if (!confirm("Delete this saved drill?")) return;
  try {
    await api(`/api/drill-templates/${encodeURIComponent(activeTemplateId)}`, {
      method: "DELETE",
    });
    showToast("Deleted");
    activeTemplateId = "";
    drillBlocks = [];
    $("#f-drill-template").value = "";
    const data = await api("/api/drills");
    drillMeta.templates = data.templates || [];
    fillTemplateSelect();
    renderBlockList();
    $("#btn-delete-template").hidden = true;
    $("#drill-template-desc").textContent = "";
  } catch (err) {
    showToast(err.message || "Delete failed", true);
  }
});

async function loadDrillSlots() {
  if (!drillBlocks.length) throw new Error("Add at least one block first");
  const composed = await api("/api/drills/compose", {
    method: "POST",
    body: JSON.stringify({
      name: $("#f-drill-name").value || "Custom drill",
      blocks: drillBlocks,
    }),
  });
  $("#drill-desc").textContent = composed.description;
  return composed.slots.map((s) => ({ ...s }));
}

$("#f-clean-run")?.addEventListener("change", () => {
  $("#clean-streak-wrap").hidden = !$("#f-clean-run").checked;
});

async function startDrillScoring() {
  try {
    activeSlots = await loadDrillSlots();
  } catch (err) {
    showToast(err.message || "Could not build drill", true);
    return;
  }
  if (!activeSlots.length) {
    showToast("No targets in drill", true);
    return;
  }
  shotState.clear();
  drillCursor = 0;
  drillAttempt = 1;
  cleanStreak = 0;
  cleanFiredLog = [];
  cleanRunMode = !!$("#f-clean-run")?.checked;
  cleanNeeded = cleanRunMode
    ? Math.max(1, Number($("#f-clean-needed")?.value || 1))
    : 1;
  drillScoring = true;
  $("#drill-setup").hidden = true;
  $("#drill-scorer").hidden = false;
  $("#scorer-attempt").hidden = !cleanRunMode;
  setLogActionBars();
  renderScorer();
}

function restartAttempt(bumpAttempt) {
  shotState.clear();
  drillCursor = 0;
  if (bumpAttempt) {
    drillAttempt += 1;
    cleanStreak = 0; // miss breaks the streak
  }
  renderScorer();
}

function beginNextCleanLap() {
  shotState.clear();
  drillCursor = 0;
  renderScorer();
  showToast(`Clean ${cleanStreak}/${cleanNeeded} — go again`);
}

function renderScorer() {
  const total = activeSlots.length;
  const done = shotState.size;
  const hits = [...shotState.values()].filter(Boolean).length;
  const finished = cleanRunMode
    ? cleanStreak >= cleanNeeded
    : done >= total;

  $("#scorer-total").textContent = String(total);
  if (cleanRunMode) {
    $("#scorer-hits").textContent = `${cleanStreak}/${cleanNeeded} clean`;
    $("#scorer-attempt").hidden = false;
    $("#scorer-attempt").textContent = cleanStreak >= cleanNeeded
        ? `Done · ${cleanNeeded} in a row`
        : `Attempt ${drillAttempt} · need ${cleanNeeded} in a row · stop whenever it feels right`;
  } else {
    $("#scorer-hits").textContent = `${hits} hit${hits === 1 ? "" : "s"}`;
    $("#scorer-attempt").hidden = true;
  }

  $("#live-score").textContent = String(hits);
  $("#live-den").textContent = `/ ${total}`;

  const slot = activeSlots[Math.min(drillCursor, Math.max(total - 1, 0))];
  $("#scorer-idx").textContent = String(
    finished ? total : Math.min(drillCursor + 1, total)
  );
  $("#scorer-station").textContent = finished
    ? "Complete"
    : `Station ${slot?.station ?? "—"}`;

  if (finished) {
    $("#scorer-label").textContent = cleanRunMode
      ? `${cleanNeeded} clean in a row — save when ready.`
      : `Done — ${hits}/${total}. Save when ready.`;
  } else {
    $("#scorer-label").textContent = (slot?.label || "").replace(
      /^Station \d+ · /,
      ""
    );
  }

  $("#btn-score-hit").disabled = finished;
  $("#btn-score-miss").disabled = finished;
  const saveBtn = $("#btn-save-drill");
  // Clean runs: save anytime you feel done (no attempt cap)
  if (saveBtn) saveBtn.disabled = cleanRunMode ? false : !finished;

  const root = $("#scorer-by-station");
  root.innerHTML = "";
  const byStation = [];
  for (let i = 0; i < total; i++) {
    const st = activeSlots[i].station;
    if (!byStation.length || byStation[byStation.length - 1].station !== st) {
      byStation.push({ station: st, indices: [] });
    }
    byStation[byStation.length - 1].indices.push(i);
  }
  for (const group of byStation) {
    const wrap = document.createElement("div");
    wrap.className = "station-strip";
    wrap.innerHTML = `<h4>Station ${group.station}</h4>`;
    const dots = document.createElement("div");
       dots.className = "scorer-dots";
    for (const i of group.indices) {
      const order = activeSlots[i].sequence_order;
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "scorer-dot";
      btn.title = activeSlots[i].label || `#${order}`;
      if (shotState.has(order)) {
        btn.classList.add(shotState.get(order) ? "is-hit" : "is-miss");
      } else {
        btn.classList.add("is-pending");
      }
      if (!finished && i === drillCursor) btn.classList.add("is-current");
      btn.addEventListener("click", () => {
        if (cleanRunMode) return;
        drillCursor = i;
        for (let j = i; j < total; j++) {
          shotState.delete(activeSlots[j].sequence_order);
        }
        renderScorer();
      });
      dots.appendChild(btn);
    }
    wrap.appendChild(dots);
    root.appendChild(wrap);
  }
}

function _slotToShot(slot, is_hit) {
  return {
    sequence_order: slot.sequence_order,
    is_hit: !!is_hit,
    miss_direction: is_hit ? null : missDir.get(slot.sequence_order) || "unknown",
    station: slot.station,
    target_house: slot.target_house,
    is_double: slot.is_double,
    pair_position: slot.pair_position,
  };
}

/** Flush current attempt into cleanFiredLog (hits so far + optional deciding miss). */
function _flushCleanAttempt(extraMissSlot) {
  if (!cleanRunMode) return;
  const slotByOrder = new Map(activeSlots.map((s) => [s.sequence_order, s]));
  const ordered = [...shotState.entries()].sort((a, b) => a[0] - b[0]);
  for (const [sequence_order, is_hit] of ordered) {
    const slot = slotByOrder.get(sequence_order);
    if (slot) cleanFiredLog.push(_slotToShot(slot, is_hit));
  }
  if (extraMissSlot) cleanFiredLog.push(_slotToShot(extraMissSlot, false));
}

function scoreCurrent(isHit) {
  if (!drillScoring || !activeSlots.length) return;
  if (cleanRunMode && cleanStreak >= cleanNeeded) return;
  if (!cleanRunMode && drillCursor >= activeSlots.length) return;

  hideMissDir();
  if (!isHit && cleanRunMode) {
    const missSlot = activeSlots[drillCursor];
    missDir.delete(missSlot.sequence_order);
    _flushCleanAttempt(missSlot);
    lastMiss = { shot: cleanFiredLog[cleanFiredLog.length - 1] };
    showToast(`Miss — streak reset · back to Station ${activeSlots[0].station}`);
    restartAttempt(true);
    showMissDir();
    return;
  }

  const order = activeSlots[drillCursor].sequence_order;
  shotState.set(order, isHit);
  if (!isHit) {
    missDir.delete(order);
    lastMiss = { order };
  }
  drillCursor += 1;

  if (drillCursor >= activeSlots.length) {
    if (cleanRunMode) {
      _flushCleanAttempt();
      cleanStreak += 1;
      if (cleanStreak >= cleanNeeded) {
        shotState.clear(); // already flushed; avoid double-count on save
        renderScorer();
        showToast(`${cleanNeeded} clean in a row — ready to save`);
        return;
      }
      beginNextCleanLap();
      return;
    }
  }
  renderScorer();
}

function undoScore() {
  if (!drillScoring) return;
  if (cleanRunMode) {
    // Undo only within current attempt
    if (drillCursor <= 0) return;
    drillCursor -= 1;
    shotState.delete(activeSlots[drillCursor].sequence_order);
    renderScorer();
    return;
  }
  if (drillCursor <= 0) return;
  drillCursor -= 1;
  shotState.delete(activeSlots[drillCursor].sequence_order);
  renderScorer();
}

$("#btn-start-drill")?.addEventListener("click", () => startDrillScoring());
$("#btn-score-hit")?.addEventListener("click", () => scoreCurrent(true));
$("#btn-score-miss")?.addEventListener("click", () => {
  scoreCurrent(false);
  if (!cleanRunMode && lastMiss?.order != null) showMissDir();
});

function showMissDir(anchor) {
  const row = $("#miss-dir");
  if (!row) return;
  // Drill scorer: under Hit/Miss. Round/final board: under the station just tapped.
  const target = anchor || $(".scorer-actions");
  if (target && target.nextElementSibling !== row) target.after(row);
  row.hidden = false;
  $$(".miss-dir-btn", row).forEach((b) => b.classList.remove("is-on"));
}

function hideMissDir() {
  const row = $("#miss-dir");
  if (row) row.hidden = true;
}

$$("#miss-dir .miss-dir-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    const dir = btn.dataset.dir;
    if (!lastMiss) return;
    if (lastMiss.shot) {
      lastMiss.shot.miss_direction = dir;
    } else if (lastMiss.order != null) {
      missDir.set(lastMiss.order, dir);
    }
    $$("#miss-dir .miss-dir-btn").forEach((b) => b.classList.toggle("is-on", b === btn));
    setTimeout(hideMissDir, 350);
  });
});
$("#btn-score-undo")?.addEventListener("click", () => undoScore());
$("#btn-score-restart")?.addEventListener("click", () => {
  if (!drillScoring) return;
  restartAttempt(cleanRunMode);
  showToast("Attempt restarted");
});
$("#btn-score-back")?.addEventListener("click", () => prepareDrillSetup());

document.addEventListener("keydown", (e) => {
  if (mode !== "drill" || !drillScoring) return;
  const tag = (e.target && e.target.tagName) || "";
  if (tag === "INPUT" || tag === "SELECT" || tag === "TEXTAREA") return;
  const key = e.key.toLowerCase();
  if (key === "h") {
    e.preventDefault();
    scoreCurrent(true);
  } else if (key === "m") {
    e.preventDefault();
    scoreCurrent(false);
  } else if (key === "u" || key === "backspace") {
    e.preventDefault();
    undoScore();
  }
});

async function loadFixedBoard(formatId) {
  const data = await api(`/api/sequence?format=${formatId}`);
  activeSlots = data.slots;
  $("#shot-board").hidden = false;
  renderShotBoard(activeSlots, {
    groupByStation: formatId === "issf_25",
    groupByStage: formatId === "issf_final_36",
  });
}

async function loadFinalBoard(n) {
  const data = await api("/api/sequence?format=issf_final_36");
  activeSlots = data.slots.slice(0, n);
  $("#shot-board").hidden = false;
  renderShotBoard(activeSlots, { groupByStage: true });
}

function renderShotBoard(slots, { groupByStation = false, groupByStage = false } = {}) {
  const board = $("#shot-board");
  const missRow = $("#miss-dir");
  if (missRow && board.contains(missRow)) {
    missRow.hidden = true;
    $(".scorer-actions")?.after(missRow); // park it before the board is rebuilt
  }
  missDir.clear();
  lastMiss = null;
  board.innerHTML = "";
  shotState.clear();

  let groups;
  if (groupByStage) {
    const map = new Map();
    for (const s of slots) {
      const key = s.stage || 1;
      if (!map.has(key)) map.set(key, []);
      map.get(key).push(s);
    }
    groups = [...map.entries()].map(([stage, items]) => ({
      title: `Stage ${stage}`,
      subtitle: stageSubtitle(stage, items.length),
      items,
    }));
  } else if (groupByStation) {
    const map = new Map();
    for (const s of slots) {
      if (!map.has(s.station)) map.set(s.station, []);
      map.get(s.station).push(s);
    }
    groups = [...map.entries()].map(([station, items]) => ({
      title: `Station ${station}`,
      subtitle: `${items.length} target${items.length > 1 ? "s" : ""}`,
      items,
    }));
  } else {
    groups = [{ title: "Targets", subtitle: `${slots.length} targets`, items: slots }];
  }

  for (const g of groups) {
    const block = document.createElement("div");
    block.className = "station-block";
    block.innerHTML = `
      <div class="station-head">
        <h3>${g.title}</h3>
        <span>${g.subtitle}</span>
      </div>
      <div class="shot-row"></div>`;
    const row = $(".shot-row", block);
    for (const s of g.items) {
      shotState.set(s.sequence_order, true);
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "shot-btn is-hit";
      btn.dataset.order = String(s.sequence_order);
      const meta = (s.label || "").replace(/^St \d+ · /, "").replace(/ · stage \d+$/, "");
      btn.innerHTML = `<span class="ord">#${s.sequence_order}</span><span class="meta">${meta}</span>`;
      btn.addEventListener("click", () => toggleShot(btn, s.sequence_order));
      row.appendChild(btn);
    }
    board.appendChild(block);
  }
  updateLiveScore();
}

function stageSubtitle(stage, count) {
  const hints = {
    1: "8 athletes · then eliminate 7–8",
    2: "6 athletes · then eliminate 5–6",
    3: "4 athletes · eliminate 4th",
    4: "3 athletes · bronze",
    5: "2 athletes · gold / silver",
  };
  return `${count} targets · ${hints[stage] || ""}`;
}

function toggleShot(btn, order) {
  const next = !shotState.get(order);
  shotState.set(order, next);
  btn.classList.toggle("is-hit", next);
  btn.classList.toggle("is-miss", !next);
  missDir.delete(order);
  if (next) {
    if (lastMiss?.order === order) hideMissDir();
  } else {
    lastMiss = { order };
    showMissDir(btn.closest(".station-block") || btn);
  }
  updateLiveScore();
}

function updateLiveScore() {
  let hits = 0;
  for (const v of shotState.values()) if (v) hits += 1;
  $("#live-score").textContent = String(hits);
  $("#live-den").textContent = `/ ${shotState.size}`;
}

$("#btn-all-hit")?.addEventListener("click", () => {
  $$(".shot-btn").forEach((btn) => {
    const order = Number(btn.dataset.order);
    shotState.set(order, true);
    btn.classList.add("is-hit");
    btn.classList.remove("is-miss");
  });
  updateLiveScore();
});

$("#btn-reset-shots")?.addEventListener("click", () => {
  setMode(mode);
});

function sessionNotes() {
  if (mode === "drill" && cleanRunMode) {
    if (cleanStreak >= cleanNeeded) {
      return `${cleanNeeded} clean in a row (${drillAttempt} attempts)`;
    }
    return `Clean ${cleanStreak}/${cleanNeeded} · stopped after ${drillAttempt} attempts`;
  }
  return null;
}

async function loadTodayNote() {
  const input = $("#f-notes");
  if (!input || input.dataset.touched === "1") return;
  try {
    const data = await api("/api/dashboard");
    if (input.dataset.touched !== "1") {
      input.value = (data.day_notes || {})[localDate()] || "";
    }
  } catch {
    /* leave the field as the shooter left it */
  }
}

$("#f-notes")?.addEventListener("input", () => {
  $("#f-notes").dataset.touched = "1";
});

$("#round-form")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  if (mode === "drill") {
    if (!drillScoring) {
      showToast("Tap Start scoring first", true);
      return;
    }
    const cleanDone = cleanRunMode; // feel it out — save anytime once scoring
    const normalDone = !cleanRunMode && shotState.size === activeSlots.length;
    if (!cleanDone && !normalDone) {
      showToast(
        `Score all ${activeSlots.length} targets first (${shotState.size} done)`,
        true
      );
      return;
    }
  }
  if (mode !== "drill" && !shotState.size) {
    showToast("No targets to save", true);
    return;
  }

  const windRaw = $("#f-wind").value;
  const rnRaw = $("#f-round-num").value;

  let format = "issf_25";
  let event_type = $("#f-event").value;
  let drill_name = null;

  if (mode === "final") {
    format = "issf_final_36";
  } else if (mode === "drill") {
    format = "drill";
    event_type = "drill";
  }

  let shots;
  if (mode === "drill" && cleanRunMode) {
    // Prefer the full fired log (all laps + misses). Fall back to N clean passes.
    if (cleanFiredLog.length) {
      // Flush any in-progress attempt not yet recorded
      if (shotState.size) _flushCleanAttempt();
      shots = cleanFiredLog.map((s, i) => ({ ...s, sequence_order: i + 1 }));
    } else if (cleanStreak >= cleanNeeded) {
      // N full clean passes (plan volume) — not just one lap
      shots = [];
      let seq = 1;
      for (let lap = 0; lap < cleanNeeded; lap++) {
        for (const s of activeSlots) {
          shots.push({ ..._slotToShot(s, true), sequence_order: seq++ });
        }
      }
    } else if (shotState.size) {
      const slotByOrder = new Map(activeSlots.map((s) => [s.sequence_order, s]));
      shots = [...shotState.entries()]
        .sort((a, b) => a[0] - b[0])
        .map(([sequence_order, is_hit]) => {
          const slot = slotByOrder.get(sequence_order);
          return _slotToShot(slot, is_hit);
        });
    } else {
      shots = activeSlots.map((s) => _slotToShot(s, false));
    }
    drill_name = $("#f-drill-name").value || "Drill";
  } else {
    const slotByOrder = new Map(activeSlots.map((s) => [s.sequence_order, s]));
    shots = [...shotState.entries()]
      .sort((a, b) => a[0] - b[0])
      .map(([sequence_order, is_hit]) => {
        const slot = slotByOrder.get(sequence_order);
        const base = {
          sequence_order,
          is_hit,
          miss_direction: is_hit ? null : missDir.get(sequence_order) || "unknown",
        };
        if (format === "drill" && slot) {
          return {
            ...base,
            station: slot.station,
            target_house: slot.target_house,
            is_double: slot.is_double,
            pair_position: slot.pair_position,
          };
        }
        return base;
      });
    if (mode === "drill") {
      drill_name = $("#f-drill-name").value || `Station drill (${shots.length})`;
    }
  }

  if (!shots.length) {
    showToast("No targets to save", true);
    return;
  }

  const planLink = peekPlanSessionLink();
  const body = {
    event_type,
    format,
    drill_name,
    location: $("#f-location").value || null,
    round_number: mode === "round" && rnRaw ? Number(rnRaw) : null,
    wind_speed_mph: windRaw === "" ? null : Number(windRaw),
    notes: sessionNotes(),
    shots,
  };
  if (planLink?.plan_week_start != null && planLink?.plan_day_slot != null) {
    body.plan_week_start = planLink.plan_week_start;
    body.plan_day_slot = planLink.plan_day_slot;
    if (planLink.plan_step_index != null) body.plan_step_index = planLink.plan_step_index;
    if (planLink.plan_template_id) body.plan_template_id = planLink.plan_template_id;
  }

  try {
    const result = await api("/api/rounds", {
      method: "POST",
      body: JSON.stringify(body),
    });
    consumePlanSessionLink();
    const ammoBit =
      result.ammo_debited_now > 0
        ? ` · −${result.ammo_debited_now} ammo (${Number(result.ammo_remaining || 0).toLocaleString()} left)`
        : "";
    showToast(`Saved ${result.hits}/${result.shots}${ammoBit}`);
    const dayNote = ($("#f-notes")?.value || "").trim();
    try {
      await api("/api/day-notes", {
        method: "POST",
        body: JSON.stringify({ note_date: localDate(), notes: dayNote }),
      });
    } catch (err) {
      showToast(err.message || "Round saved, day note did not", true);
    }
    const returnToPlan = consumePlanReturn();
    if (returnToPlan) {
      // Start → score → save → Plan next-up (showView reloads plan)
      showView("plan");
    } else {
      try {
        await loadPlan();
      } catch {
        /* plan refresh optional after log */
      }
      await setMode(mode);
    }
  } catch (err) {
    showToast(err.message || "Save failed", true);
  }
});

/* ---------- Stations ---------- */
async function loadStations() {
  const data = await api("/api/stations");
  const root = $("#stations-body");
  if (!data.total_shots) {
    root.innerHTML = `<div class="empty-state"><h2>No station data</h2><p>Log rounds, finals, or drills to see volume by station.</p></div>`;
    return;
  }

  const maxN = Math.max(...(data.by_volume || []).map((s) => s.n), 1);
  const most = data.most_shot;
  const least = data.least_shot;

  const volumeRows = (data.by_volume || [])
    .map((s) => {
      const share = data.total_shots ? (s.n / data.total_shots) * 100 : 0;
      const width = (s.n / maxN) * 100;
      return `
      <div class="vol-row">
        <div class="vol-label">Station ${s.station}</div>
        <div class="vol-bar-wrap">
          <div class="vol-bar" style="width:${width}%"></div>
        </div>
        <div class="vol-stats">
          <strong>${s.n}</strong>
          <span>${share.toFixed(0)}%</span>
          <span>${pct(s.hit_rate)}</span>
        </div>
      </div>`;
    })
    .join("");

  const sdiCards = (data.stations || [])
    .map(
      (s) => `
    <article class="station-card">
      <div class="st-num">Station ${s.station}</div>
      <div class="sdi">${fmt(s.sdi, 3)}</div>
      <ul class="rates">
        <li><span>Hit rate</span><span>${pct(s.hit_rate)}</span></li>
        <li><span>Volume</span><span>${s.n} shots</span></li>
        <li><span>Single</span><span>${pct(s.hit_rate_single)}</span></li>
        <li><span>1st / 2nd</span><span>${pct(s.hit_rate_double_1)} / ${pct(s.hit_rate_double_2)}</span></li>
      </ul>
    </article>`
    )
    .join("");

  const focus = data.focus || [];
  const focusLine = focus.length
    ? focus.map((t) => `${targetName(t)} ${t.hits}/${t.n}`).join(" · ")
    : "";
  const byStation = new Map();
  for (const t of data.targets || []) {
    if (!byStation.has(t.station)) byStation.set(t.station, []);
    byStation.get(t.station).push(t);
  }
  const targetCards = [...byStation.entries()]
    .map(([station, rows]) => {
      const line = (t) => {
        const soft = t.misses > 0 ? "is-soft" : "";
        const name =
          t.kind === "single"
            ? `${t.house === "high" ? "High" : "Low"} single`
            : `${t.house === "high" ? "High" : "Low"}, ${t.bird === 1 ? "first bird" : "second bird"}`;
        return `<li class="${soft}"><span>${name}</span><strong>${t.hits}/${t.n}</strong></li>`;
      };
      const singles = rows.filter((t) => t.kind === "single").map(line).join("");
      const regular = rows.filter((t) => t.kind === "double" && t.order !== "reverse").map(line).join("");
      const reverse = rows.filter((t) => t.order === "reverse").map(line).join("");
      return `<article class="target-card">
        <h3>Station ${station}</h3>
        ${singles ? `<ul>${singles}</ul>` : ""}
        ${regular ? `<p class="pair-kicker">Regular pair</p><ul>${regular}</ul>` : ""}
        ${reverse ? `<p class="pair-kicker is-reverse">Reverse pair</p><ul>${reverse}</ul>` : ""}
      </article>`;
    })
    .join("");
  const missRows = (data.recent_misses || [])
    .map((m) => {
      const when = (m.timestamp || "").toString().slice(0, 16).replace("T", " ");
      const where = m.drill_name || m.event_type || "";
      return `<li><span>${when}${where ? ` · ${where}` : ""}</span><strong>${targetName(m)}</strong></li>`;
    })
    .join("");

  root.innerHTML = `
    <div class="metric-row">
      <article class="metric metric-accent">
        <p class="metric-label">Most shot</p>
        <p class="metric-value">St ${most?.station ?? "—"}</p>
        <p class="metric-hint">${most ? `${most.n} shots · ${pct(most.hit_rate)}` : "—"}</p>
      </article>
      <article class="metric">
        <p class="metric-label">Least shot</p>
        <p class="metric-value">St ${least?.station ?? "—"}</p>
        <p class="metric-hint">${
          least
            ? least.never_shot
              ? "Not shot yet"
              : `${least.n} shots · ${pct(least.hit_rate)}`
            : "—"
        }</p>
      </article>
      <article class="metric">
        <p class="metric-label">Total volume</p>
        <p class="metric-value">${data.total_shots}</p>
        <p class="metric-hint">All sessions · rounds, finals, drills</p>
      </article>
    </div>

    <section class="panel">
      <h2 class="panel-title">Which target</h2>
      <p class="panel-note">${focusLine || "No target with at least 4 shots has a miss yet."}</p>
      <div class="target-board">${targetCards}</div>
    </section>

    <section class="panel">
      <h2 class="panel-title">Misses</h2>
      <ul class="miss-list">${missRows || `<li><span>No misses logged</span></li>`}</ul>
    </section>

    <section class="panel">
      <h2 class="panel-title">Volume by station</h2>
      <p class="vol-legend"><span>Shots</span><span>% of total</span><span>Hit rate</span></p>
      <div class="vol-list">${volumeRows}</div>
    </section>

    <section class="panel">
      <h2 class="panel-title">Difficulty (SDI)</h2>
      <p class="final-explain" style="margin-top:0">Higher SDI = tougher relative to your mix.</p>
      <div class="stations-grid" style="margin-top:0.75rem">${sdiCards}</div>
    </section>`;
}

/* ---------- Doubles ---------- */
function pairBlock(title, note, block) {
  const group = block || { total: 0, counts: {}, by_station: [] };
  const c = group.counts || {};
  const rows = (group.by_station || [])
    .map((s) => {
      const score = s.pairs ? `${s.both_hit}/${s.pairs}` : "—";
      return `<div class="vol-row">
        <div class="vol-label">Station ${s.station}</div>
        <div class="vol-bar-wrap"><div class="vol-bar" style="width:${(s.both_rate || 0) * 100}%"></div></div>
        <div class="vol-stats"><strong>${score}</strong><span>${s.lost_second || 0} lost 2nd</span></div>
      </div>`;
    })
    .join("");
  const empty = group.total
    ? ""
    : `<p class="empty-inline">None logged yet.</p>`;
  return `<section class="panel">
    <h2 class="panel-title">${title}</h2>
    <p class="panel-note">${note}</p>
    ${
      group.total
        ? `<div class="pair-grid">
            <article class="metric pair-card"><p class="metric-label">Both hit</p><strong>${c.hh || 0}</strong><p class="metric-hint">${group.total} pairs</p></article>
            <article class="metric pair-card is-watch"><p class="metric-label">Lost the second</p><strong>${c.hm || 0}</strong><p class="metric-hint">Hit the first, missed the second</p></article>
            <article class="metric pair-card"><p class="metric-label">Saved the second</p><strong>${c.mh || 0}</strong><p class="metric-hint">Missed the first, hit the second</p></article>
            <article class="metric pair-card"><p class="metric-label">Both missed</p><strong>${c.mm || 0}</strong><p class="metric-hint">Neither bird broken</p></article>
          </div>
          <div class="volume-days">${rows}</div>`
        : empty
    }
  </section>`;
}

async function loadDoubles() {
  const data = await api("/api/doubles");
  const root = $("#doubles-body");
  if (data.empty) {
    root.innerHTML = `<div class="empty-state"><h2>No pairs yet</h2><p>Log a round or a drill that includes doubles.</p></div>`;
    return;
  }
  const regular = data.regular || {};
  const reverse = data.reverse || {};
  root.innerHTML = `
    <p class="takeaway">${regular.total || 0} regular pairs · ${reverse.total || 0} reverse pairs. Reverse stays on its own so the smaller sample does not change the regular score.</p>
    ${pairBlock(
      "Regular pairs",
      "The order in a 25-target round. Station 3 is high then low. Station 5 is low then high.",
      regular
    )}
    ${pairBlock(
      "Reverse pairs",
      "The other order: low then high on station 3, high then low on station 5. You shoot these less.",
      reverse
    )}`;
}

/* ---------- Readiness ---------- */
const CHECKIN_FIELDS = [
  ["sleep_quality", "Sleep quality", "Poor", "Great"],
  ["energy", "Energy", "Flat", "Full"],
  ["stress", "Stress", "High", "Calm"],
  ["soreness", "Body", "Sore", "Fresh"],
];

function renderCheckinCard(w) {
  const t = w?.today || {};
  const today = new Date().toISOString().slice(0, 10);
  const scale = ([key, label, lo, hi]) => `<div class="checkin-scale" role="radiogroup" aria-label="${label}">
      <span class="checkin-label">${label}</span>
      <div class="checkin-buttons">
        ${[1, 2, 3, 4, 5]
          .map(
            (n) => `<button type="button" class="checkin-btn${Number(t[key]) === n ? " is-on" : ""}"
              data-key="${key}" data-val="${n}" role="radio" aria-checked="${Number(t[key]) === n}">${n}</button>`
          )
          .join("")}
      </div>
      <span class="checkin-ends"><span>${lo}</span><span>${hi}</span></span>
    </div>`;
  const statusLine = {
    below: "Below your normal today",
    watch: `Watch: ${(w.flags || []).join(", ")}`,
    normal: "In your normal range",
    none: "Not done today",
  }[w?.status || "none"];
  return `<section class="panel checkin-card is-${escapeText(w?.status || "none")}" data-date="${today}">
    <div class="checkin-head">
      <h2 class="panel-title">Today's check-in <small>· 30 seconds</small></h2>
      <span class="checkin-status">${escapeText(statusLine || "")}</span>
    </div>
    <label class="checkin-sleep">
      <span>Sleep last night (hours)</span>
      <input type="number" id="checkin-sleep" min="0" max="16" step="0.5" value="${t.sleep_hours ?? ""}" placeholder="7.5">
    </label>
    <div class="checkin-grid">${CHECKIN_FIELDS.map(scale).join("")}</div>
    <p class="panel-note muted">Saves when you tap. Rated against your own normal${
      w?.normal_days ? ` (${w.normal_days} earlier check-ins)` : ""
    } — short self-ratings track training response better than most gadgets.</p>
  </section>`;
}

function renderLoadChart(series) {
  if (!series?.length) return `<p class="muted">No shooting logged yet.</p>`;
  const max = Math.max(...series.map((s) => s.workload), 1);
  const bars = series
    .map((s) => {
      const d = new Date(s.date + "T12:00:00");
      const label = d.toLocaleDateString(undefined, { month: "short", day: "numeric" });
      const h = s.workload ? Math.max(6, (s.workload / max) * 100) : 0;
      return `<span class="load-bar${s.workload ? "" : " is-rest"}" style="height:${h}%" title="${label}: ${Math.round(s.workload)} shells"></span>`;
    })
    .join("");
  const first = new Date(series[0].date + "T12:00:00").toLocaleDateString(undefined, { month: "short", day: "numeric" });
  const last = new Date(series.at(-1).date + "T12:00:00").toLocaleDateString(undefined, { month: "short", day: "numeric" });
  return `<div class="load-chart" role="img" aria-label="Shells per day, last 28 days">${bars}</div>
    <div class="load-axis"><span>${first}</span><span>Shells per day · last 28 days</span><span>${last}</span></div>`;
}

function renderSleepLink(link) {
  if (!link) return "";
  if (link.short_rate == null) {
    return `<p class="panel-note muted">Sleep vs your shooting: needs ${link.needed} shooting days each with under 7h and 7h+ sleep logged (now ${link.short_days} and ${link.normal_days}).</p>`;
  }
  return `<p class="panel-note">Your hit rate after under 7h sleep: <b>${pct(link.short_rate)}</b> (${link.short_days} days) vs 7h+: <b>${pct(link.normal_rate)}</b> (${link.normal_days} days).</p>`;
}

async function loadReadiness() {
  const data = await api("/api/readiness");
  const root = $("#readiness-body");
  const statusClass = `ready-hero is-${escapeText(data.status || "unknown")}`;
  const formLabel = {
    rising: "Rising",
    holding: "Holding",
    fading: "A bit soft",
    unknown: "Need more rounds",
  }[data.form_signal] || "—";
  const loadLabel = data.planned_break && data.load_signal === "low"
    ? "Planned break"
    : {
        taper_ready: "Freshening",
        sweet: "Sensible",
        high: "High — ease off",
        low: "Low",
        unknown: "Building history",
      }[data.load_signal] || "—";
  const ratio = data.week_ratio;
  const loadHint = data.workload_sufficient
    ? `${data.week_shells ?? 0} shells this week · ${Math.round(data.four_week_avg ?? 0)} weekly avg${ratio != null ? ` (${ratio.toFixed(2)}×)` : ""}`
    : `${data.workload_logged_days ?? 0} of 28 days of history`;
  const w = data.wellness || {};
  const wellLabel = { below: "Below normal", watch: "Watch", normal: "Normal", none: "Not done" }[w.status || "none"];

  root.innerHTML = `
    <section class="panel ${statusClass}">
      <p class="ready-kicker">Peak shape</p>
      <h2 class="ready-status-label">${escapeText(data.status_label || "—")}</h2>
      <p class="ready-detail">${escapeText(data.status_detail || "")}</p>
    </section>
    ${renderCheckinCard(w)}
    <div class="metric-row">
      <article class="metric">
        <p class="metric-label">Form</p>
        <p class="metric-value ready-signal">${escapeText(formLabel)}</p>
        <p class="metric-hint">Full rounds: ${pct(data.short_term_rate)} last 5 · ${pct(data.long_term_rate)} last 25</p>
      </article>
      <article class="metric">
        <p class="metric-label">Load</p>
        <p class="metric-value ready-signal">${escapeText(loadLabel)}</p>
        <p class="metric-hint">${escapeText(loadHint)}</p>
      </article>
      <article class="metric">
        <p class="metric-label">Check-in</p>
        <p class="metric-value ready-signal">${escapeText(wellLabel)}</p>
        <p class="metric-hint">${w.flags?.length ? escapeText(w.flags.join(", ")) : "vs your own normal"}</p>
      </article>
    </div>
    <section class="panel">
      <h2 class="panel-title">Training load</h2>
      ${renderLoadChart(data.series)}
      <p class="panel-note muted">Counted automatically from the shots you log. Add lessons or unlogged shooting below.</p>
      ${renderSleepLink(w.sleep_link)}
      <details class="plan-fold">
        <summary>Model numbers</summary>
        <ul class="diag-list">
          <li><span>Recent ÷ baseline form (last 5 ÷ last 25)</span><span class="val">${fmt(data.rfr, 3)}</span></li>
          <li><span>Form trend per round (last 10)</span><span class="val">${fmt(data.slope_form, 4)}</span></li>
          <li><span>Acute:chronic load (EWMA, 0.8–1.3 sensible)</span><span class="val">${fmt(data.acwr, 2)}</span></li>
          <li><span>Fitness − fatigue (Banister)</span><span class="val">${fmt(data.banister_p, 1)}</span></li>
        </ul>
      </details>
    </section>`;

  wireCheckin(root);
  if (!$("#load-date").value) {
    $("#load-date").value = new Date().toISOString().slice(0, 10);
  }
}

function wireCheckin(root) {
  const card = $(".checkin-card", root);
  if (!card) return;
  async function save() {
    const body = { checkin_date: card.dataset.date };
    const sleep = $("#checkin-sleep", card).value;
    if (sleep !== "") body.sleep_hours = Number(sleep);
    $$(".checkin-btn.is-on", card).forEach((b) => {
      body[b.dataset.key] = Number(b.dataset.val);
    });
    try {
      await api("/api/checkins", { method: "POST", body: JSON.stringify(body) });
      showToast("Check-in saved");
      loadReadiness();
    } catch (err) {
      showToast(err.message || "Could not save check-in", true);
    }
  }
  $$(".checkin-btn", card).forEach((btn) => {
    btn.addEventListener("click", () => {
      $$(`.checkin-btn[data-key="${btn.dataset.key}"]`, card).forEach((b) => {
        b.classList.toggle("is-on", b === btn);
        b.setAttribute("aria-checked", String(b === btn));
      });
      save();
    });
  });
  $("#checkin-sleep", card).addEventListener("change", save);
}

$("#load-form")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    await api("/api/loads", {
      method: "POST",
      body: JSON.stringify({
        load_date: $("#load-date").value,
        workload: Number($("#load-workload").value),
        notes: $("#load-notes").value || null,
      }),
    });
    showToast("Training load saved");
    $("#load-workload").value = "";
    $("#load-notes").value = "";
    loadReadiness();
  } catch (err) {
    showToast(err.message || "Save failed", true);
  }
});

loadOverview().catch((err) => showToast(err.message, true));
