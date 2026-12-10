"""Weekly training plan toward a meet: volume days, soft targets, your drills."""

from __future__ import annotations

import json
import re
import sqlite3
from uuid import uuid4
from datetime import date, datetime, timedelta
from typing import Any

from skeet_tracker.api_data import target_breakdown
from skeet_tracker.drills import BLOCK_KINDS, list_templates, save_template
from skeet_tracker.ingest import fetch_all_shots
from skeet_tracker.sequence import ISSF_FINAL_36, ISSF_SEQUENCE

DEFAULT_TARGET_DATE = "2027-02-06"
DEFAULT_LESSON_START = "2027-01-09"
DEFAULT_LESSON_END = "2027-01-12"
DEFAULT_NEXT_COMP_START = "2027-05-24"
DEFAULT_NEXT_COMP_END = "2027-05-28"
DEFAULT_AMMO_REMAINING = 9000  # shells on hand for the path to peak

LOW_SHOTS = 150
MID_SHOTS = 190
MID_SHOTS_MIN = 180
MID_SHOTS_MAX = 200
HIGH_SHOTS_MIN = 250
HIGH_SHOTS_MAX = 300
HIGH_SHOTS_MID = 275
TAPER_SHOTS = 115
TAPER_SHOTS_MIN = 100
TAPER_SHOTS_MAX = 130
MIN_SESSION_SHOTS = 100
MIN_TRAINING_SHOTS = 130
TRAVEL_PREP_DAYS = 4
# Last high-volume home day ≥3 days before arrival (~72h practice gap + travel-fatigue consensus).
LAST_HARD_BEFORE_ARRIVAL_DAYS = 3
# Home volume around the coach lesson (lesson shells are separate ammo).
# Jan 9–12 lesson: ~20 boxes (500 shells) a day × 4 days.
LESSON_SHELLS_PER_DAY = 500
LESSON_EXPECTED_SHELLS_MIN = 1500
LESSON_EXPECTED_SHELLS_MAX = 2000
LESSON_VOLUME_SCALE = 0.70  # home days during lesson week(s)
LESSON_FLANK_SCALE = 0.80  # week before / week after lesson block
HIGH_RPE_VOLUME_SCALE = 0.85
MATCH_SHOTS = 161  # 5×25 match + 36 finals ladder (home meet shape)
DUAL_PEAK_SHOTS = 136  # 4×25 qual + 36 finals ladder (dress stays full 125+finals)
DRESS_SHOTS = 161  # 125 qual + 36 finals ladder
QUAL_125_SHOTS = 125
DUAL_PEAK_QUAL_ROUNDS = 4  # dual-peak = real qual block, not a 2-round tease
TECH_FREEZE_DAYS = 5  # no new technique installs before qualification
# Full 125-target qual sim in the home window before dress week
QUAL_125_ARRIVAL_MIN_DAYS = 11
QUAL_125_ARRIVAL_MAX_DAYS = 21
# Dress rehearsal ~5 days before PET, then go short (archery/shooting taper practice)
DRESS_BEFORE_PET_DAYS = 5
POST_DRESS_VOLUME_SCALE = 0.75
# Progressive peaking load: crest early–mid Jan → cut late sharpen → taper
LATE_SHARPEN_VOLUME_SCALE = 0.62  # ~2–3 wk out: shells down, pressure up
TAPER_WEEK_VOLUME_SCALE = 0.88
# Soft-gap mesocycle: close gaps early Jan; after lesson = maintain (not grind)
SOFT_MAINTAIN_FOCUS_SCALE = 0.55
SOFT_CONSTRAIN_FOCUS_SCALE = 0.75
# After Peak #1 (Feb): real break, then plan May later (not an auto Peak #2 rebuild)
POST_PEAK_BREAK_NOTE_DAYS = 21  # messaging window only — no sessions prescribed

# Session block roles — every live block answers a job (selection + UI).
ROLE_LABELS: dict[str, str] = {
    "mobility": "Mobility",
    "setup": "Setup",
    "cold": "Truth",
    "settle": "Settle",
    "soft": "Soft gap",
    "transfer": "Transfer",
    "glue": "Field glue",
    "close": "Pressure close",
    "match": "Match",
    "finals": "Finals",
    "coach": "Coach",
    "break": "Break",
}
# Same-day family caps (match/dress/qual exempt from Clean cap)
MAX_CLEAN_MULTIPLIERS_PER_DAY = 2  # transfer + close; no third Clean×N pad
PAIR_HEAVY_RATIO = 0.55  # ≥55% pair shots ⇒ pair-heavy (don't stack two glue)
# Arrive night before first on-site training day
ARRIVE_AT_NIGHT = True
MAX_SCORED_ROUNDS_NORMAL = 3  # cold + up to 2 more on non-match/qual/dress days
QUAL_FINAL_BREAK_MINUTES = 120
SOFT_SHRINK_PRIOR = 8  # Bayesian shrink toward mean — small samples less dramatic
FOCUS_SINGLE_MAX = 10
FOCUS_SINGLE_TARGET_VOLUME = 20
FOCUS_PRIMARY_MIN_TARGETS = 16
FOCUS_PAIR_MAX = 15  # hard cap on soft-focus pairs (reps, not targets)
# Soft targets that look fixed in the recent window drop off (don't grind recovered work).
SOFT_RECOVERED_LOOKBACK_DAYS = 14
SOFT_RECOVERED_MIN_N = 30  # need real reps before calling a weak target fixed
SOFT_RECOVERED_MIN_HR = 0.95
# Weak = hit rate credibly below your field average (95% Wilson upper bound).
SOFT_WILSON_Z = 1.96
# Rank weak targets by targets lost: qualification (5×25) first, final half-weight
# (you have to make the final before final-only targets can cost you).
QUAL_ROUNDS = 5
FINAL_IMPACT_WEIGHT = 0.5
# Athlete calendar constraints (path to Feb 2027 meet)
# Coach mid-season rest (Thanksgiving → Christmas): protect Feb peak — don't peak in Nov.
# Research (ISSF/NSRA-style periodization): ~2–3+ weeks active recovery between blocks;
# extended total inactivity risks detraining — keep off-range stability; live fire off.
AVAILABILITY_CAPS: list[dict[str, Any]] = [
    {
        "start": date(2026, 11, 23),
        "end": date(2026, 11, 29),
        "max_sessions": 2,
        "label": "Thanksgiving week — light only (2 days)",
        "compensate_extra_sessions": 1,
        "compensate_volume": 1.08,
    },
    {
        # Trip + Christmas — shoot early December, then off from the 15th
        "start": date(2026, 12, 15),
        "end": date(2027, 1, 3),
        "max_sessions": 0,
        "label": "Trip + Christmas — ZERO live fire (Dec 15–Jan 3)",
        "compensate_extra_sessions": 0,
        "compensate_volume": 1.0,
    },
    {
        "start": date(2027, 1, 4),
        "end": date(2027, 1, 4),
        "max_sessions": 0,
        "label": "Jan 4 off — first live day back is Jan 5",
        "compensate_extra_sessions": 0,
        "compensate_volume": 1.0,
    },
]

# Standing Middle Walk on every non-match training day until the Dec trip break.
MIDDLE_WALK_STANDING_END = date(2026, 12, 14)  # last live day before Dec 15–Jan 3 blackout
MIDDLE_WALK_TEMPLATE_IDS: tuple[str, ...] = (
    "builtin-middle-walk",
    "builtin-middle-walk-high",
    "builtin-middle-walk-low",
    "builtin-middle-walk-72",
    "builtin-middle-walk-72-high",
    "builtin-middle-walk-72-low",
)

# First few days back after the long break: light volume only.
# Then immediately ramp to 6×/wk — short window into February.
RETURN_FROM_BREAK_START = date(2027, 1, 5)  # Jan 4 off; first live day Jan 5
RETURN_FROM_BREAK_END = date(2027, 1, 8)  # last home day before the Jan 9–12 lesson
RETURN_FROM_BREAK_SCALE = 0.85
RETURN_DAY = RETURN_FROM_BREAK_START  # first live day back — short, ISSF only
RETURN_DAY_SCALE = 0.70  # extra cut on top of return-week scale
# Athlete-set day types that override the generated week (calendar-fixed).
# Jan 5–8: four full mid days at home right before the 4-day lesson.
FIXED_DAY_TYPES: dict[date, str] = {
    # Pre-break: extra high day Fri, match is the last session (clean benchmark)
    date(2026, 12, 11): "high",
    date(2026, 12, 14): "match",
    date(2027, 1, 5): "mid",
    date(2027, 1, 6): "mid",
    date(2027, 1, 7): "mid",
    date(2027, 1, 8): "mid",
}
VARIATION_RESUME = RETURN_DAY + timedelta(days=2)  # first day target variation is allowed again
# Late sharpen (week before taper): ISSF targets every day
ISSF_LOCK_WEEKS_LEFT = 3.0

# Whole-day range setup — set once at the start, do not change mid-session.
FULL_CHOKE_WEEK_STARTS: tuple[date, ...] = (
    date(2026, 12, 7),
)
COMPETITION_CHOKE_SWITCH = date(2026, 12, 9)

TARGET_SETUPS: list[dict[str, str]] = [
    {
        "id": "issf",
        "title": "ISSF standard",
        "detail": "Normal ISSF speed and height — set once, leave all day.",
    },
    {
        "id": "faster",
        "title": "Slightly faster",
        "detail": "Ask the club for slightly faster birds — whole session.",
    },
    {
        "id": "slower",
        "title": "Slightly slower",
        "detail": "Ask for slightly slower birds — whole session.",
    },
    {
        "id": "high_house_high",
        "title": "High house high / floaty",
        "detail": "High-house birds a touch high/floaty — whole session.",
    },
    {
        "id": "low_house_low",
        "title": "Low house low / diving",
        "detail": "Low-house birds a touch low/diving — whole session.",
    },
]

CHOKE_FULL = {
    "id": "full",
    "title": "FULL choke",
    "detail": (
        "Full choke all session (binary smoke/miss feedback). "
        "Do not swap mid-session."
    ),
}
CHOKE_COMP = {
    "id": "competition",
    "title": "Competition / open choke",
    "detail": "Your normal competition chokes all day — do not swap mid-session.",
}

MAX_SESSIONS_PER_WEEK = 6  # never exceed sharpen-style frequency when compensating


def _choke_for_week(
    week_start: date, *, on_site: bool = False, day_date: date | None = None
) -> dict[str, str]:
    """Use the week's setup, with the December switch applied to each day."""
    if on_site or (day_date or week_start + timedelta(days=6)) >= COMPETITION_CHOKE_SWITCH:
        return dict(CHOKE_COMP)
    if monday_of(week_start) in FULL_CHOKE_WEEK_STARTS:
        return dict(CHOKE_FULL)
    return dict(CHOKE_COMP)


def _issf_targets_locked(
    day_date: date,
    *,
    phase: str,
    weeks_left: float,
    day_type: str,
) -> bool:
    """ISSF-only: return days, late sharpen before taper, and scored day types."""
    if day_type in (
        "match",
        "qual_125",
        "dress",
        "dual_peak",
        "taper",
        "on_site",
        "coach",
    ):
        return True
    # First day(s) back after the break only — not all of pre-Jan history
    if RETURN_DAY <= day_date < VARIATION_RESUME:
        return True
    if phase == "sharpen" and weeks_left <= ISSF_LOCK_WEEKS_LEFT:
        return True
    return False


def _target_setup_for_day(
    week_index: int,
    day_slot: int,
    day_type: str,
    *,
    day_date: date | None = None,
    phase: str = "base",
    weeks_left: float = 99.0,
) -> dict[str, str]:
    """One target presentation for the whole day (no mid-day changes)."""
    if day_date is not None and _issf_targets_locked(
        day_date, phase=phase, weeks_left=weeks_left, day_type=day_type
    ):
        return dict(TARGET_SETUPS[0])
    if day_type in (
        "match",
        "qual_125",
        "dress",
        "dual_peak",
        "taper",
        "on_site",
        "coach",
    ):
        return dict(TARGET_SETUPS[0])
    idx = (week_index * 5 + day_slot) % len(TARGET_SETUPS)
    return dict(TARGET_SETUPS[idx])


def _day_range_setup(
    week_start: date,
    *,
    week_index: int,
    day_slot: int,
    day_type: str,
    on_site: bool = False,
    day_date: date | None = None,
    phase: str = "base",
    weeks_left: float = 99.0,
) -> dict[str, Any]:
    """Balanced choke (week) + targets (day) card — set once, leave."""
    d = day_date or week_start
    choke = _choke_for_week(
        week_start, on_site=on_site or day_type == "on_site", day_date=d
    )
    # Return window: always competition choke (never full)
    if RETURN_FROM_BREAK_START <= d <= RETURN_FROM_BREAK_END:
        choke = dict(CHOKE_COMP)
    targets = _target_setup_for_day(
        week_index,
        day_slot,
        day_type,
        day_date=d,
        phase=phase,
        weeks_left=weeks_left,
    )
    summary = (
        f"SETUP · Choke: {choke['title']} · Targets: {targets['title']} "
        f"(set once, leave all day)"
    )
    return {
        "choke": choke,
        "targets": targets,
        "summary": summary,
        "full_choke_week": choke["id"] == "full",
        "issf_locked": targets["id"] == "issf"
        and _issf_targets_locked(
            d, phase=phase, weeks_left=weeks_left, day_type=day_type
        ),
    }


def _return_from_break_scale(week_start: date) -> tuple[float, str | None]:
    """Ease volume only the first few days back (Jan 4–7); then full load."""
    week_end = week_start + timedelta(days=6)
    if week_end < RETURN_FROM_BREAK_START or week_start > RETURN_FROM_BREAK_END:
        return 1.0, None
    return (
        RETURN_FROM_BREAK_SCALE,
        (
            f"First days back — ~{int(round(RETURN_FROM_BREAK_SCALE * 100))}% "
            "volume, then 6×/wk ramp (short window to Feb)"
        ),
    )


def _peak_load_scale(phase: str, weeks_left: float) -> tuple[float, str | None]:
    """Crest early–mid January, then progressive cut into Peak #1 (research taper)."""
    if phase == "sharpen" and weeks_left <= 3.0:
        # Last week before the taper: full volume, more pressure / match sims
        return 1.0, "Last week before taper — full volume · pressure + match sims up"
    if phase == "taper":
        return (
            TAPER_WEEK_VOLUME_SCALE,
            "Taper — cut volume, keep intensity + session frequency",
        )
    return 1.0, None


def _post_break_ramp_types(
    day_types: list[str],
    *,
    week_start: date,
    phase: str,
    weeks_left: float,
    has_lesson: bool,
    on_site: bool,
    week_index: int,
) -> list[str]:
    """After coach break, force sharpen-style 6× as soon as live fire resumes."""
    if (
        on_site
        or week_start < RETURN_FROM_BREAK_START
        or phase not in ("build", "sharpen")
        or len(day_types) >= 6
    ):
        return day_types
    return _week_day_types(
        "sharpen",
        weeks_left,
        has_lesson=has_lesson,
        on_site=False,
        week_index=week_index,
    )


SHOT_LABELS = {
    "high": "250–300",
    "mid": "180–200",
    "low": "150",
    "match": "125+finals",
    "dual_peak": "100+finals",
    "dress": "125+finals",
    "qual_125": "125",
    "taper": "100–130",
    "on_site": "75–100",
    "coach": "—",
}

PLAN_PREFIX = "plan-"

PHASE_GOALS = {
    "base": (
        "Technical foundation · stay sharp without peaking · cold + Baseline + soft focus · "
        "each day has fixed choke + target setup (no mid-day changes) · mini-match every 3rd week · "
        "shoot early Dec, trip break from Dec 15."
    ),
    "build": (
        "Post-break ramp · 6× ASAP (short window to Feb) · match day/week · pressure mid/high · "
        "whole-day setup card (choke week + targets day) · no mid-session swaps."
    ),
    "sharpen": (
        "Volume crest early–mid Jan (close soft gaps) · late Jan = fewer shells, more "
        "pressure/match sims · NOT mostly rounds/finals yet — that waits for taper · Clean 4–5×."
    ),
    "taper": (
        "Progressive cut · keep frequency, shorten sessions · 125 qual + dress ~5d before PET · "
        "then go short · tech freeze last 5d · Peak #1 qualification."
    ),
}

# Soft focus stays blocked for one week unless hit_rate still soft (persists).
SOFT_PERSIST_HIT_RATE = 0.90
ON_SITE_SHOTS = 100

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _parse_date(value: str, label: str = "date") -> date:
    if not _DATE_RE.fullmatch(value or ""):
        raise ValueError(f"{label} must be YYYY-MM-DD")
    return date.fromisoformat(value)


def _rows(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    return [dict(r) for r in rows]



def ensure_plan_sessions_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS plan_sessions (
            week_start TEXT NOT NULL,
            day_slot INTEGER NOT NULL,
            completed INTEGER NOT NULL DEFAULT 0,
            notes TEXT NOT NULL DEFAULT '',
            completed_at TEXT,
            session_json TEXT,
            updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (week_start, day_slot)
        )
        """
    )
    cols = {row[1] for row in conn.execute("PRAGMA table_info(plan_sessions)")}
    if "session_json" not in cols:
        conn.execute("ALTER TABLE plan_sessions ADD COLUMN session_json TEXT")
    if "rpe" not in cols:
        conn.execute("ALTER TABLE plan_sessions ADD COLUMN rpe INTEGER")
    if "skipped" not in cols:
        conn.execute(
            "ALTER TABLE plan_sessions ADD COLUMN skipped INTEGER NOT NULL DEFAULT 0"
        )
    if "date_override" not in cols:
        conn.execute("ALTER TABLE plan_sessions ADD COLUMN date_override TEXT")
    if "ammo_debited" not in cols:
        conn.execute(
            "ALTER TABLE plan_sessions ADD COLUMN ammo_debited INTEGER NOT NULL DEFAULT 0"
        )
    if "review_json" not in cols:
        conn.execute(
            "ALTER TABLE plan_sessions ADD COLUMN review_json TEXT NOT NULL DEFAULT '{}'"
        )


# Post-session review: three short answers (self-regulated learning loop).
REVIEW_FIELDS: tuple[str, ...] = ("worked", "cost", "next_time")
REVIEW_MAX_CHARS = 280


def _clean_review(raw: Any) -> dict[str, str]:
    """Keep only the three known answers, trimmed; drop empty ones."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw or "{}")
        except json.JSONDecodeError:
            raw = {}
    if not isinstance(raw, dict):
        return {}
    out: dict[str, str] = {}
    for key in REVIEW_FIELDS:
        val = str(raw.get(key) or "").strip()[:REVIEW_MAX_CHARS]
        if val:
            out[key] = val
    return out


def fetch_plan_sessions(
    conn: sqlite3.Connection, week_start: str
) -> dict[int, dict[str, Any]]:
    ensure_plan_sessions_table(conn)
    rows = conn.execute(
        """
        SELECT day_slot, completed, notes, completed_at, session_json, rpe, skipped,
               date_override, ammo_debited, review_json
        FROM plan_sessions
        WHERE week_start = ?
        """,
        (week_start,),
    ).fetchall()
    out: dict[int, dict[str, Any]] = {}
    for r in rows:
        keys = r.keys()
        out[int(r["day_slot"])] = {
            "completed": bool(r["completed"]),
            "notes": r["notes"] or "",
            "completed_at": r["completed_at"],
            "session_json": r["session_json"],
            "rpe": r["rpe"],
            "skipped": bool(r["skipped"]) if "skipped" in keys else False,
            "date_override": (r["date_override"] if "date_override" in keys else None)
            or None,
            "ammo_debited": int(r["ammo_debited"] or 0)
            if "ammo_debited" in keys
            else 0,
            "review": _clean_review(r["review_json"] if "review_json" in keys else None),
        }
    return out


def save_plan_session(
    conn: sqlite3.Connection,
    *,
    week_start: str,
    day_slot: int,
    notes: str | None = None,
    completed: bool | None = None,
    session_json: str | None = None,
    clear_session: bool = False,
    rpe: int | None = None,
    skipped: bool | None = None,
    date_override: str | None = None,
    clear_date_override: bool = False,
    commit: bool = True,
    moving: bool = False,
    review: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Upsert notes and/or completion for a planned day slot.

    When completed, pass session_json to freeze that day's prescription.
    Marking incomplete clears the freeze so the day can rebuild.
    rpe: optional session RPE 1–10 (how hard the day felt).
    skipped: drop this day from the active week (off / travel / rest).
    date_override: move this slot to a different calendar day (this week only).
    """
    ensure_plan_sessions_table(conn)
    _parse_date(week_start, "week_start")
    if day_slot < 1 or day_slot > 14:
        raise ValueError("day_slot must be 1–14")
    existing = fetch_plan_sessions(conn, week_start).get(day_slot, {})
    note_text = existing.get("notes", "") if notes is None else (notes or "").strip()
    is_done = existing.get("completed", False) if completed is None else bool(completed)
    is_skipped = (
        existing.get("skipped", False) if skipped is None else bool(skipped)
    )
    if is_skipped:
        # Skipped days are not completed work
        is_done = False
    now = datetime.now().isoformat(sep=" ", timespec="seconds")
    completed_at = existing.get("completed_at")
    if completed is True and not is_skipped:
        completed_at = now
    elif completed is False or is_skipped:
        completed_at = None
    snap = existing.get("session_json")
    if clear_session or is_skipped:
        snap = None
    elif session_json is not None:
        # Explicit draft/freeze wins — including pin while still incomplete
        snap = session_json
        try:
            snapshot = json.loads(snap)
            prior_snapshot = json.loads(existing.get("session_json") or "{}")
            if isinstance(snapshot, dict):
                prior_id = prior_snapshot.get("session_id") if isinstance(prior_snapshot, dict) else None
                snapshot["session_id"] = (snapshot.get("session_id") if moving else prior_id) or uuid4().hex
                snap = json.dumps(snapshot)
        except (TypeError, json.JSONDecodeError):
            pass
    elif completed is False:
        # Mark incomplete with no new draft → allow rebuild
        snap = None
    rpe_val = existing.get("rpe")
    if is_skipped:
        rpe_val = None
    elif rpe is not None:
        if rpe < 1 or rpe > 10:
            raise ValueError("rpe must be 1–10")
        rpe_val = int(rpe)
    elif completed is False:
        rpe_val = None
    review_val = existing.get("review") or {}
    if review is not None:
        review_val = _clean_review(review)
    override = existing.get("date_override")
    if clear_date_override or is_skipped:
        override = None
    elif date_override is not None:
        ov = _parse_date(date_override, "date_override")
        monday = _parse_date(week_start, "week_start")
        if ov < monday or ov > monday + timedelta(days=6):
            raise ValueError("date_override must fall in the same week")
        override = ov.isoformat()
    conn.execute(
        """
        INSERT INTO plan_sessions (
            week_start, day_slot, completed, notes, completed_at, session_json,
            rpe, skipped, date_override, review_json, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(week_start, day_slot) DO UPDATE SET
            review_json = excluded.review_json,
            completed = excluded.completed,
            notes = excluded.notes,
            completed_at = excluded.completed_at,
            session_json = excluded.session_json,
            rpe = excluded.rpe,
            skipped = excluded.skipped,
            date_override = excluded.date_override,
            updated_at = excluded.updated_at
        """,
        (
            week_start,
            day_slot,
            1 if is_done else 0,
            note_text,
            completed_at,
            snap,
            rpe_val,
            1 if is_skipped else 0,
            override,
            json.dumps(review_val),
            now,
        ),
    )
    if commit:
        conn.commit()
    return {
        "review": review_val,
        "week_start": week_start,
        "day_slot": day_slot,
        "completed": is_done,
        "notes": note_text,
        "completed_at": completed_at,
        "rpe": rpe_val,
        "skipped": is_skipped,
        "date_override": override,
        "frozen": bool(snap),
    }


def fetch_recent_reviews(
    conn: sqlite3.Connection, *, limit: int = 6
) -> list[dict[str, Any]]:
    """Latest session reviews (newest first) across all weeks."""
    ensure_plan_sessions_table(conn)
    rows = conn.execute(
        """
        SELECT week_start, day_slot, completed_at, updated_at, review_json
        FROM plan_sessions
        WHERE review_json IS NOT NULL AND review_json NOT IN ('', '{}')
        ORDER BY COALESCE(completed_at, updated_at) DESC
        LIMIT ?
        """,
        (int(limit),),
    ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        review = _clean_review(r["review_json"])
        if not review:
            continue
        when = str(r["completed_at"] or r["updated_at"] or "")[:10]
        out.append(
            {
                "week_start": r["week_start"],
                "day_slot": int(r["day_slot"]),
                "date": when,
                **review,
            }
        )
    return out


def move_plan_day(
    conn: sqlite3.Connection,
    *,
    week_start: str,
    day_slot: int,
    target_date: str | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    """Reorder one incomplete day later in the week queue (swap with next open slot).

    Week-only: does not assign calendar dates. ``target_date`` is ignored.
    Affects only this day and the following incomplete slot.
    """
    del target_date  # week queue — no calendar moves
    ensure_plan_sessions_table(conn)
    plan = build_training_plan(conn, today=today)
    week = None
    for key in ("this_week", "next_week"):
        w = plan.get(key)
        if w and w.get("week_start") == week_start:
            week = w
            break
    if not week:
        raise ValueError("week_start is not the active or next plan week")
    days = sorted(
        [d for d in week.get("days") or [] if not d.get("skipped")],
        key=lambda d: int(d.get("slot") or 0),
    )
    idx = next(
        (i for i, d in enumerate(days) if int(d.get("slot") or 0) == day_slot),
        None,
    )
    if idx is None:
        raise ValueError("day_slot not found in that week")
    day = days[idx]
    if day.get("completed"):
        raise ValueError("Cannot move a completed day — Undo first")
    # Next incomplete slot after this one
    partner = next(
        (d for d in days[idx + 1 :] if not d.get("completed")),
        None,
    )
    if partner is None:
        raise ValueError("Nothing later in this week to swap with")
    a_slot = int(day["slot"])
    b_slot = int(partner["slot"])
    logged = fetch_plan_sessions(conn, week_start)

    def _snap(d: dict[str, Any]) -> str | None:
        sess = d.get("session")
        if isinstance(sess, dict) and sess.get("steps"):
            return json.dumps({
                **sess,
                "session_id": sess.get("session_id") or uuid4().hex,
                "schedule_kind": d["day_type"],
                "schedule_display": {"setup": d.get("setup"), "note": d.get("note")},
            })
        return None

    a_json = _snap(day)
    b_json = _snap(partner)
    a_notes = day.get("session_notes") or logged.get(a_slot, {}).get("notes") or ""
    b_notes = partner.get("session_notes") or logged.get(b_slot, {}).get("notes") or ""
    a_rpe = day.get("rpe") if day.get("rpe") is not None else logged.get(a_slot, {}).get("rpe")
    b_rpe = (
        partner.get("rpe")
        if partner.get("rpe") is not None
        else logged.get(b_slot, {}).get("rpe")
    )
    with conn:
        for dest, source, snapshot, notes, effort in (
            (a_slot, b_slot, b_json, b_notes, b_rpe),
            (b_slot, a_slot, a_json, a_notes, a_rpe),
        ):
            save_plan_session(
                conn, week_start=week_start, day_slot=dest, session_json=snapshot,
                notes=notes, clear_date_override=True, clear_session=snapshot is None,
                commit=False, moving=True,
                review=logged.get(source, {}).get("review") or {},
            )
            conn.execute(
                "UPDATE plan_sessions SET rpe = ?, ammo_debited = ? WHERE week_start = ? AND day_slot = ?",
                (effort, logged.get(source, {}).get("ammo_debited") or 0, week_start, dest),
            )
        conn.execute(
            "UPDATE rounds SET plan_day_slot = CASE plan_day_slot WHEN ? THEN ? ELSE ? END "
            "WHERE plan_week_start = ? AND plan_day_slot IN (?, ?)",
            (a_slot, b_slot, a_slot, week_start, a_slot, b_slot),
        )
        from skeet_tracker.video_review import swap_review_sessions

        swap_review_sessions(conn, week_start, a_slot, b_slot)
    rebuilt = build_training_plan(conn, today=today)
    status = fetch_plan_sessions(conn, week_start).get(a_slot, {})
    return {
        "ok": True,
        "session": status,
        "moved_to": f"slot {b_slot}",
        "swapped_with_slot": b_slot,
        "this_week": rebuilt["this_week"],
        "next_week": rebuilt.get("next_week"),
        "next_session": rebuilt.get("next_session"),
        "planner_decision": rebuilt.get("planner_decision"),
    }


def ensure_plan_defaults(conn: sqlite3.Connection) -> None:
    row = conn.execute("SELECT id FROM plan_settings WHERE id = 1").fetchone()
    if not row:
        conn.execute(
            """
            INSERT INTO plan_settings (id, target_date, lesson_start, lesson_end, updated_at)
            VALUES (1, ?, ?, ?, ?)
            """,
            (
                DEFAULT_TARGET_DATE,
                DEFAULT_LESSON_START,
                DEFAULT_LESSON_END,
                datetime.now().isoformat(sep=" ", timespec="seconds"),
            ),
        )
        conn.commit()
    cols = {r[1] for r in conn.execute("PRAGMA table_info(plan_settings)")}
    if "coach_notes" not in cols:
        conn.execute(
            "ALTER TABLE plan_settings ADD COLUMN coach_notes TEXT NOT NULL DEFAULT ''"
        )
        conn.commit()
    if "next_comp_start" not in cols:
        conn.execute(
            "ALTER TABLE plan_settings ADD COLUMN next_comp_start TEXT NOT NULL DEFAULT ''"
        )
        conn.execute(
            "ALTER TABLE plan_settings ADD COLUMN next_comp_end TEXT NOT NULL DEFAULT ''"
        )
        conn.execute(
            """
            UPDATE plan_settings
            SET next_comp_start = ?, next_comp_end = ?
            WHERE id = 1 AND (next_comp_start = '' OR next_comp_start IS NULL)
            """,
            (DEFAULT_NEXT_COMP_START, DEFAULT_NEXT_COMP_END),
        )
        conn.commit()
    cols = {r[1] for r in conn.execute("PRAGMA table_info(plan_settings)")}
    if "ammo_remaining" not in cols:
        conn.execute(
            "ALTER TABLE plan_settings ADD COLUMN ammo_remaining INTEGER NOT NULL DEFAULT 9000"
        )
        conn.execute(
            """
            UPDATE plan_settings SET ammo_remaining = ?
            WHERE id = 1
            """,
            (DEFAULT_AMMO_REMAINING,),
        )
        conn.commit()
    cols = {r[1] for r in conn.execute("PRAGMA table_info(plan_settings)")}
    if "makeup_week_start" not in cols:
        conn.execute(
            "ALTER TABLE plan_settings ADD COLUMN makeup_week_start TEXT NOT NULL DEFAULT ''"
        )
        conn.execute(
            "ALTER TABLE plan_settings ADD COLUMN makeup_shots INTEGER NOT NULL DEFAULT 0"
        )
        conn.commit()
    cols = {r[1] for r in conn.execute("PRAGMA table_info(plan_settings)")}
    if "planner_prefs" not in cols:
        conn.execute(
            "ALTER TABLE plan_settings ADD COLUMN planner_prefs TEXT NOT NULL DEFAULT '{}'"
        )
        conn.commit()


DEFAULT_PLANNER_PREFS: dict[str, Any] = {
    "skip_keeps_session_next": True,
    "blackout_prefer_skip": True,
    "short_high_days": False,
    "open_coach_question": None,
    "coach_question_archive": [],
    "scheduling_rules": [],
    "approved_block": None,
    "meet_snapshots": [],
}

# Visible checklist on Plan during the post-Christmas return window.
RETURN_CHECKLIST: tuple[str, ...] = (
    "Light volume first — return scaling is on (don’t force a full high day).",
    "Jan 4 off. Jan 5–8 are four mid days; Jan 5 stays ISSF targets only.",
    "Settle (Baseline) before soft grind — own gaps after you’re sharp again.",
    "Lesson Jan 9–12 (~500 shells/day with coach) — the week after eases.",
    "Match days: solo 125 + finals; no soft installs on those days.",
)


def _parse_planner_prefs(raw: str | None) -> dict[str, Any]:
    prefs = dict(DEFAULT_PLANNER_PREFS)
    if not raw:
        return prefs
    try:
        data = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return prefs
    if isinstance(data, dict):
        prefs.update(data)
    return prefs


def get_plan_settings(conn: sqlite3.Connection) -> dict[str, Any]:
    ensure_plan_defaults(conn)
    row = conn.execute(
        """
        SELECT target_date, lesson_start, lesson_end, coach_notes,
               next_comp_start, next_comp_end, ammo_remaining,
               makeup_week_start, makeup_shots, planner_prefs
        FROM plan_settings WHERE id = 1
        """
    ).fetchone()
    ammo = row["ammo_remaining"]
    if ammo is None:
        ammo = DEFAULT_AMMO_REMAINING
    keys = set(row.keys())
    prefs = _parse_planner_prefs(
        row["planner_prefs"] if "planner_prefs" in keys else "{}"
    )
    return {
        "target_date": row["target_date"],
        "lesson_start": row["lesson_start"],
        "lesson_end": row["lesson_end"],
        "coach_notes": row["coach_notes"] or "",
        "next_comp_start": row["next_comp_start"] or DEFAULT_NEXT_COMP_START,
        "next_comp_end": row["next_comp_end"] or DEFAULT_NEXT_COMP_END,
        "ammo_remaining": int(ammo),
        "makeup_week_start": (
            (row["makeup_week_start"] or "") if "makeup_week_start" in keys else ""
        ),
        "makeup_shots": (
            int(row["makeup_shots"] or 0) if "makeup_shots" in keys else 0
        ),
        "planner_prefs": prefs,
    }


def save_planner_prefs(
    conn: sqlite3.Connection, prefs: dict[str, Any]
) -> dict[str, Any]:
    """Merge and persist exception-planner preferences."""
    ensure_plan_defaults(conn)
    current = get_plan_settings(conn)
    merged = dict(current.get("planner_prefs") or DEFAULT_PLANNER_PREFS)
    merged.update(prefs or {})
    now = datetime.now().isoformat(sep=" ", timespec="seconds")
    conn.execute(
        """
        UPDATE plan_settings
        SET planner_prefs = ?, updated_at = ?
        WHERE id = 1
        """,
        (json.dumps(merged), now),
    )
    conn.commit()
    return get_plan_settings(conn)


def set_coach_question(
    conn: sqlite3.Connection,
    *,
    text: str | None = None,
    resolve: bool = False,
    resolution: str | None = None,
) -> dict[str, Any]:
    """Carry one open coach question, or archive it when resolved."""
    settings = get_plan_settings(conn)
    prefs = dict(settings.get("planner_prefs") or {})
    archive = list(prefs.get("coach_question_archive") or [])
    now = datetime.now().isoformat(sep=" ", timespec="seconds")
    if resolve:
        open_q = prefs.get("open_coach_question")
        if open_q:
            archive.append(
                {
                    **open_q,
                    "resolved_at": now,
                    "resolution": (resolution or "").strip(),
                }
            )
            prefs["coach_question_archive"] = archive[-20:]
            prefs["open_coach_question"] = None
    elif text is not None:
        cleaned = (text or "").strip()
        if cleaned:
            prefs["open_coach_question"] = {
                "text": cleaned,
                "opened_at": now,
            }
        else:
            prefs["open_coach_question"] = None
    return save_planner_prefs(conn, prefs)


def add_scheduling_rule(
    conn: sqlite3.Connection,
    *,
    rule: str,
    day_type: str | None = None,
    detail: str | None = None,
) -> dict[str, Any]:
    """Persist a lasting scheduling preference (Update the scheduling rule)."""
    settings = get_plan_settings(conn)
    prefs = dict(settings.get("planner_prefs") or {})
    rules = list(prefs.get("scheduling_rules") or [])
    entry = {
        "rule": rule,
        "day_type": day_type,
        "detail": (detail or "").strip(),
        "saved_at": datetime.now().isoformat(sep=" ", timespec="seconds"),
    }
    # Dedupe same rule+day_type
    rules = [
        r
        for r in rules
        if not (r.get("rule") == rule and r.get("day_type") == day_type)
    ]
    rules.append(entry)
    prefs["scheduling_rules"] = rules[-30:]
    if rule == "blackout_prefer_skip":
        prefs["blackout_prefer_skip"] = True
    if rule == "skip_keeps_session_next":
        prefs["skip_keeps_session_next"] = True
    return save_planner_prefs(conn, prefs)


def set_week_makeup(
    conn: sqlite3.Connection, week_start: str, shots: int
) -> dict[str, Any]:
    """Bank shell makeup for open days later in this week (short/cut session)."""
    ensure_plan_defaults(conn)
    _parse_date(week_start, "week_start")
    shots_i = max(0, int(shots))
    conn.execute(
        """
        UPDATE plan_settings
        SET makeup_week_start = ?, makeup_shots = ?, updated_at = ?
        WHERE id = 1
        """,
        (
            week_start if shots_i > 0 else "",
            shots_i,
            datetime.now().isoformat(sep=" ", timespec="seconds"),
        ),
    )
    conn.commit()
    return get_plan_settings(conn)


def weather_skip_day(
    conn: sqlite3.Connection,
    *,
    week_start: str,
    day_slot: int,
    today: date | None = None,
) -> dict[str, Any]:
    """One-tap weather skip: drop the day and bank makeup shells onto mid/low.

    Banks onto later open mid/low days this week when possible; otherwise the
    next Monday. Makeup never lands on high/match.
    """
    today = today or date.today()
    week = _parse_date(week_start, "week_start")
    slot = int(day_slot)
    plan = build_training_plan(conn, today=today)
    day = None
    for d in plan.get("this_week", {}).get("days") or []:
        if int(d.get("slot") or 0) == slot:
            day = d
            break
    if not day:
        raise ValueError(f"No day slot {slot} in this week")
    if day.get("completed") or day.get("skipped"):
        raise ValueError("Day is already done or skipped")
    if day.get("day_type") in ("match", "dress", "dual_peak", "qual_125", "coach"):
        raise ValueError("Use Adjust for match / coach days — weather skip is for training days")

    est = int((day.get("session") or {}).get("estimated_shots") or day.get("shot_target") or 0)
    # Cap bank so one weather day doesn't flood the week (research/makeup practice ~100)
    bank = max(50, min(120, est // 2 if est else 100))

    save_plan_session(
        conn,
        week_start=week_start,
        day_slot=slot,
        skipped=True,
        notes="Weather skip — makeup banked to mid/low",
    )

    # Prefer remaining mid/low this week; else next week
    open_mid_low = [
        d
        for d in plan.get("this_week", {}).get("days") or []
        if int(d.get("slot") or 0) != slot
        and not d.get("completed")
        and not d.get("skipped")
        and d.get("day_type") in ("low", "mid")
    ]
    settings = get_plan_settings(conn)
    if open_mid_low:
        prior = (
            int(settings.get("makeup_shots") or 0)
            if settings.get("makeup_week_start") == week_start
            else 0
        )
        set_week_makeup(conn, week_start, prior + bank)
        makeup_note = f"+{bank} makeup on later mid/low this week"
    else:
        next_monday = (week + timedelta(days=7)).isoformat()
        prior = (
            int(settings.get("makeup_shots") or 0)
            if settings.get("makeup_week_start") == next_monday
            else 0
        )
        set_week_makeup(conn, next_monday, prior + bank)
        makeup_note = f"+{bank} makeup banked to next week (mid/low)"

    plan_out = build_training_plan(conn, today=today)
    return {
        "ok": True,
        "banked": bank,
        "makeup_note": makeup_note,
        "next_session": plan_out.get("next_session"),
        "planner_decision": plan_out.get("planner_decision"),
        "this_week": plan_out.get("this_week"),
        "next_week": plan_out.get("next_week"),
        "ammo_remaining": plan_out.get("ammo_remaining"),
    }


def _soft_snapshot_rows(soft: list[dict[str, Any]], limit: int = 5) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for t in soft[:limit]:
        rows.append(
            {
                "station": t.get("station"),
                "house": t.get("house"),
                "kind": t.get("kind"),
                "hit_rate": t.get("hit_rate"),
                "hits": t.get("hits"),
                "n": t.get("n"),
                "label": (
                    f"St{t.get('station')} {t.get('house') or ''} "
                    f"{t.get('kind') or ''}"
                ).strip(),
            }
        )
    return rows


def ensure_meet_form_snapshot(
    prefs: dict[str, Any],
    *,
    this_week: dict[str, Any],
    soft: list[dict[str, Any]],
    today: date,
) -> dict[str, Any] | None:
    """Lock a pre-match form photo the first time a match day is upcoming this week."""
    match_day = next(
        (
            d
            for d in this_week.get("days") or []
            if d.get("day_type") == "match" and not d.get("completed") and not d.get("skipped")
        ),
        None,
    )
    if not match_day:
        return None
    week_start = this_week.get("week_start") or ""
    slot = int(match_day.get("slot") or 0)
    snaps = list(prefs.get("meet_snapshots") or [])
    if not isinstance(snaps, list):
        snaps = []
    existing = next(
        (
            s
            for s in snaps
            if isinstance(s, dict)
            and s.get("week_start") == week_start
            and int(s.get("day_slot") or 0) == slot
        ),
        None,
    )
    if existing:
        return existing
    snap = {
        "id": f"meet-{week_start}-{slot}",
        "week_start": week_start,
        "day_slot": slot,
        "label": match_day.get("label") or f"Day {slot}",
        "taken_at": today.isoformat(),
        "soft": _soft_snapshot_rows(soft),
        "note": "Form photo locked before the match — compare after you Complete.",
    }
    snaps.append(snap)
    prefs["meet_snapshots"] = snaps[-12:]
    return snap


def meet_snapshot_review(
    prefs: dict[str, Any],
    *,
    this_week: dict[str, Any],
    soft: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """If a match day was completed this week, show form photo vs current soft."""
    done_match = next(
        (
            d
            for d in this_week.get("days") or []
            if d.get("day_type") == "match" and d.get("completed")
        ),
        None,
    )
    if not done_match:
        return None
    week_start = this_week.get("week_start") or ""
    slot = int(done_match.get("slot") or 0)
    snaps = prefs.get("meet_snapshots") or []
    snap = next(
        (
            s
            for s in snaps
            if isinstance(s, dict)
            and s.get("week_start") == week_start
            and int(s.get("day_slot") or 0) == slot
        ),
        None,
    )
    if not snap:
        return None
    return {
        "snapshot": snap,
        "after_soft": _soft_snapshot_rows(soft),
        "match_label": done_match.get("label") or f"Day {slot}",
    }


def return_checklist_payload(today: date) -> dict[str, Any] | None:
    """Show post-break checklist from return day through the first full week back."""
    end = RETURN_FROM_BREAK_END + timedelta(days=7)
    if not (RETURN_FROM_BREAK_START <= today <= end):
        return None
    return {
        "title": "Back from break — restart checklist",
        "window": f"{RETURN_FROM_BREAK_START.isoformat()} → {end.isoformat()}",
        "items": list(RETURN_CHECKLIST),
    }


def set_plan_settings(
    conn: sqlite3.Connection,
    target_date: str,
    lesson_start: str | None = None,
    lesson_end: str | None = None,
    coach_notes: str | None = None,
    next_comp_start: str | None = None,
    next_comp_end: str | None = None,
    ammo_remaining: int | None = None,
) -> dict[str, Any]:
    ensure_plan_defaults(conn)
    current = get_plan_settings(conn)
    t = _parse_date(target_date, "target_date")
    ls = _parse_date(lesson_start or current["lesson_start"], "lesson_start")
    le = _parse_date(lesson_end or current["lesson_end"], "lesson_end")
    if le < ls:
        raise ValueError("lesson_end must be on or after lesson_start")
    notes = (
        current.get("coach_notes", "")
        if coach_notes is None
        else (coach_notes or "").strip()
    )
    ncs = _parse_date(
        next_comp_start or current.get("next_comp_start") or DEFAULT_NEXT_COMP_START,
        "next_comp_start",
    )
    nce = _parse_date(
        next_comp_end or current.get("next_comp_end") or DEFAULT_NEXT_COMP_END,
        "next_comp_end",
    )
    if nce < ncs:
        raise ValueError("next_comp_end must be on or after next_comp_start")
    ammo = (
        current["ammo_remaining"]
        if ammo_remaining is None
        else int(ammo_remaining)
    )
    if ammo < 0:
        raise ValueError("ammo_remaining must be ≥ 0")
    now = datetime.now().isoformat(sep=" ", timespec="seconds")
    conn.execute(
        """
        UPDATE plan_settings
        SET target_date = ?, lesson_start = ?, lesson_end = ?,
            coach_notes = ?, next_comp_start = ?, next_comp_end = ?,
            ammo_remaining = ?, updated_at = ?
        WHERE id = 1
        """,
        (
            t.isoformat(),
            ls.isoformat(),
            le.isoformat(),
            notes,
            ncs.isoformat(),
            nce.isoformat(),
            ammo,
            now,
        ),
    )
    conn.commit()
    return get_plan_settings(conn)


def debit_linked_round_ammo(
    conn: sqlite3.Connection,
    *,
    week_start: str,
    day_slot: int,
    shot_count: int,
) -> dict[str, Any]:
    """Debit ammo when a plan-linked home round/drill is saved.

    Tracks ammo_debited on the plan day so Complete only charges the remainder.
    """
    ensure_plan_sessions_table(conn)
    n = max(0, int(shot_count))
    slot = int(day_slot)
    _parse_date(week_start, "week_start")
    if slot < 1 or slot > 14:
        raise ValueError("day_slot must be 1–14")
    if n <= 0:
        return {
            "ammo_remaining": int(
                get_plan_settings(conn).get("ammo_remaining") or 0
            ),
            "ammo_debited": int(
                fetch_plan_sessions(conn, week_start).get(slot, {}).get("ammo_debited")
                or 0
            ),
            "debited_now": 0,
        }
    existing = fetch_plan_sessions(conn, week_start).get(slot)
    if not existing:
        # Ensure a plan_sessions row exists so we can track debits
        save_plan_session(conn, week_start=week_start, day_slot=slot)
        existing = fetch_plan_sessions(conn, week_start).get(slot, {})
    prior = int(existing.get("ammo_debited") or 0)
    now = datetime.now().isoformat(sep=" ", timespec="seconds")
    conn.execute(
        """
        UPDATE plan_sessions
        SET ammo_debited = ?, updated_at = ?
        WHERE week_start = ? AND day_slot = ?
        """,
        (prior + n, now, week_start, slot),
    )
    conn.commit()
    remaining = adjust_ammo_remaining(conn, -n)
    return {
        "ammo_remaining": remaining,
        "ammo_debited": prior + n,
        "debited_now": n,
    }


def adjust_ammo_remaining(conn: sqlite3.Connection, delta: int) -> int:
    """Add delta shells to ammo_remaining (negative when a session is shot)."""
    ensure_plan_defaults(conn)
    current = int(get_plan_settings(conn).get("ammo_remaining") or 0)
    new_val = max(0, current + int(delta))
    conn.execute(
        """
        UPDATE plan_settings
        SET ammo_remaining = ?, updated_at = ?
        WHERE id = 1
        """,
        (new_val, datetime.now().isoformat(sep=" ", timespec="seconds")),
    )
    conn.commit()
    return new_val


# Session fill often runs a bit over shot_target — pad ammo math so we don't overspend.
AMMO_FILL_BUFFER = 1.08


def _lesson_touching_mondays(lesson_start: date, lesson_end: date) -> set[date]:
    out: set[date] = set()
    d = lesson_start
    while d <= lesson_end:
        out.add(monday_of(d))
        d += timedelta(days=1)
    return out


def lesson_home_scale(
    week_start: date, lesson_start: date, lesson_end: date
) -> tuple[float, str | None]:
    """Scale home sessions around the coach lesson (lesson ammo is separate)."""
    touch = _lesson_touching_mondays(lesson_start, lesson_end)
    if week_start in touch:
        return (
            LESSON_VOLUME_SCALE,
            (
                f"lighter — lesson week (~{LESSON_EXPECTED_SHELLS_MIN}–"
                f"{LESSON_EXPECTED_SHELLS_MAX} shells with coach · separate ammo, "
                "not in your budget)"
            ),
        )
    if (week_start + timedelta(days=7)) in touch:
        return LESSON_FLANK_SCALE, "lighter — week before lesson"
    return 1.0, None


def _lesson_dates_in_week(
    week_start: date, lesson_start: date, lesson_end: date
) -> list[date]:
    """Calendar days in this Mon–Sun week that fall inside the lesson block."""
    out: list[date] = []
    for i in range(7):
        d = week_start + timedelta(days=i)
        if lesson_start <= d <= lesson_end:
            out.append(d)
    return out


def _merge_lesson_days(
    day_types: list[str],
    week_start: date,
    lesson_start: date,
    lesson_end: date,
) -> list[str]:
    """Place one coach slot per lesson calendar day (e.g. 3-day Jan block)."""
    lesson_dates = _lesson_dates_in_week(week_start, lesson_start, lesson_end)
    if not lesson_dates:
        return day_types
    shoot = [t for t in day_types if t != "coach"]
    n_lesson = len(lesson_dates)
    shoot_budget = max(0, min(len(shoot), MAX_SESSIONS_PER_WEEK - n_lesson))
    # Drop lighter days first so match / weekend high survive a multi-day lesson
    while len(shoot) > shoot_budget:
        dropped = False
        for pref in ("low", "mid"):
            for i, t in enumerate(shoot):
                if t != pref:
                    continue
                if i == len(shoot) - 1 and t in ("high", "qual_125", "dress"):
                    continue
                shoot.pop(i)
                dropped = True
                break
            if dropped:
                break
        if not dropped:
            shoot.pop(0)
    lesson_offsets = {(d - week_start).days for d in lesson_dates}
    merged: list[str] = []
    si = 0
    for i in range(7):
        if i in lesson_offsets:
            merged.append("coach")
        elif si < len(shoot):
            merged.append(shoot[si])
            si += 1
    while si < len(shoot) and len(merged) < MAX_SESSIONS_PER_WEEK:
        merged.append(shoot[si])
        si += 1
    return merged


def _blackout_dates_for_week(week_start: date) -> set[date]:
    """Calendar days with max_sessions=0 blackouts this week."""
    week_end = week_start + timedelta(days=6)
    blocked: set[date] = set()
    for rule in AVAILABILITY_CAPS:
        if int(rule["max_sessions"]) != 0:
            continue
        rs, re_ = rule["start"], rule["end"]
        if re_ < week_start or rs > week_end:
            continue
        for i in range(7):
            d = week_start + timedelta(days=i)
            if rs <= d <= re_:
                blocked.add(d)
    return blocked


def _trim_shoot_types(shoot: list[str], budget: int) -> list[str]:
    """Trim short weeks: drop extra mids first, keep easy low + match/high."""
    shoot = list(shoot)
    while len(shoot) > budget:
        dropped = False
        # Prefer dropping mid (not the waved easy-low, not trailing high)
        for pref in ("mid", "low"):
            for i, t in enumerate(shoot):
                if t != pref:
                    continue
                if i == len(shoot) - 1 and t in ("high", "qual_125", "dress"):
                    continue
                shoot.pop(i)
                dropped = True
                break
            if dropped:
                break
        if not dropped:
            shoot.pop(0)
    return shoot


def _schedule_week_days(
    day_types: list[str],
    week_start: date,
    lesson_start: date,
    lesson_end: date,
) -> list[tuple[date, str]]:
    """Map session types onto free calendar days (Mon→Sun order)."""
    blocked = _blackout_dates_for_week(week_start)
    lesson_dates = [
        d
        for d in _lesson_dates_in_week(week_start, lesson_start, lesson_end)
        if d not in blocked
    ]
    lesson_set = set(lesson_dates)
    free_shoot = [
        week_start + timedelta(days=i)
        for i in range(7)
        if (week_start + timedelta(days=i)) not in blocked
        and (week_start + timedelta(days=i)) not in lesson_set
    ]
    avail_cap, _ = _availability_for_week(week_start)
    shoot = [t for t in day_types if t != "coach"]
    max_shoot = min(
        len(free_shoot),
        max(0, MAX_SESSIONS_PER_WEEK - len(lesson_dates)),
    )
    if avail_cap is not None:
        max_shoot = min(max_shoot, max(0, avail_cap - len(lesson_dates)))
    shoot = _trim_shoot_types(shoot, max_shoot)

    out: list[tuple[date, str]] = []
    si = 0
    for i in range(7):
        d = week_start + timedelta(days=i)
        if d in blocked:
            continue
        if d in lesson_set:
            out.append((d, "coach"))
        elif si < len(shoot):
            out.append((d, shoot[si]))
            si += 1
    # Athlete-pinned dates the generated week didn't reach still get a (generated) day
    used = {d for d, _ in out}
    for d, t in sorted(FIXED_DAY_TYPES.items()):
        if (
            week_start <= d <= week_start + timedelta(days=6)
            and d not in used
            and d not in blocked
            and len(out) < MAX_SESSIONS_PER_WEEK
        ):
            out.append((d, t))
    out.sort(key=lambda x: x[0])
    return out


def _apply_return_and_lesson_recovery(
    schedule: list[tuple[date, str]],
    *,
    lesson_end: date,
) -> list[tuple[date, str]]:
    """Athlete-fixed days first (Jan 5–8 mid); day after lesson = easy."""
    post_lesson = lesson_end + timedelta(days=1)
    out: list[tuple[date, str]] = []
    for d, t in schedule:
        if t == "coach":
            out.append((d, t))
            continue
        if d in FIXED_DAY_TYPES:
            out.append((d, FIXED_DAY_TYPES[d]))
            continue
        if d == RETURN_DAY:
            out.append((d, "low"))
            continue
        if d == post_lesson and t in ("high", "match", "qual_125", "dress", "dual_peak"):
            out.append((d, "low"))
            continue
        if d == post_lesson and t == "mid":
            out.append((d, "low"))  # forced easy after multi-day lesson
            continue
        out.append((d, t))
    return out



def estimate_path_shot_targets(
    *,
    today: date,
    target: date,
    lesson_start: date,
    lesson_end: date,
) -> dict[str, Any]:
    """Sum planned shot targets for home training through arrival.

    Excludes coach/lesson days and on-site weeks — those use separate ammo.
    """
    peak = effective_peak_date(target)
    site_start = on_site_start_date(target)
    cur = monday_of(today)
    total = 0
    weeks: list[dict[str, Any]] = []
    # Home training only — stop once the week touches on-site (separate ammo)
    while cur <= peak:
        week_end = cur + timedelta(days=6)
        if week_end >= site_start:
            break
        mid = cur + timedelta(days=3)
        wl = weeks_until(mid, peak)
        phase = phase_for_weeks(wl)
        idx = _stable_week_index(cur)
        types = _week_day_types(
            phase, wl, has_lesson=False, on_site=False, week_index=idx
        )
        types = _post_break_ramp_types(
            types,
            week_start=cur,
            phase=phase,
            weeks_left=wl,
            has_lesson=False,
            on_site=False,
            week_index=idx,
        )
        comp_extra, _, _ = _compensation_for_week(cur)
        if comp_extra > 0:
            types = _add_compensation_days(types, comp_extra)
        arrival = arrival_date(target)
        if (arrival - week_end).days <= LAST_HARD_BEFORE_ARRIVAL_DAYS or (
            arrival - cur
        ).days <= LAST_HARD_BEFORE_ARRIVAL_DAYS:
            types = [("mid" if d == "high" else d) for d in types]
        sched = _schedule_week_days(types, cur, lesson_start, lesson_end)
        sched = _apply_return_and_lesson_recovery(sched, lesson_end=lesson_end)
        types = [t for _, t in sched]
        counted = [t for t in types if t not in ("coach", "on_site")]
        lesson_scale, _ = lesson_home_scale(cur, lesson_start, lesson_end)
        peak_scale, _ = _peak_load_scale(phase, wl)
        return_scale, _ = _return_from_break_scale(cur)
        path_scale = min(lesson_scale, peak_scale, return_scale)
        week_shots = sum(
            shot_target_for(
                t, scale=peak_scale if d in FIXED_DAY_TYPES else path_scale
            )
            for d, t in sched
            if t not in ("coach", "on_site")
        )
        total += week_shots
        weeks.append(
            {
                "week_start": cur.isoformat(),
                "phase": phase,
                "day_types": counted,
                "shot_targets": week_shots,
                "lesson_scale": lesson_scale,
                "peak_scale": peak_scale,
            }
        )
        cur += timedelta(days=7)
    return {"total": int(total), "weeks": weeks}


def weeks_until(today: date, target: date) -> float:
    return (target - today).days / 7.0


def phase_for_weeks(weeks_left: float) -> str:
    """Phase boundaries measured from effective peak date (qualification).

    Taper:   ≤2 wk — daily but short; progressive volume cut; dress then go short.
    Sharpen: 2–5 wk — early = volume crest; late = pressure/sims, fewer shells.
    Build:   5–9 wk — frequency rises 4–6×, volume builds.
    Base:    >9 wk — 3× technical foundation.
    """
    if weeks_left <= 2:
        return "taper"
    if weeks_left <= 5:
        return "sharpen"
    if weeks_left <= 9:
        return "build"
    return "base"


def monday_of(day: date) -> date:
    return day - timedelta(days=day.weekday())


def qualification_date(target: date) -> date:
    """Meet target_date = start of qualification."""
    return target


def pet_date(target: date) -> date:
    """PET is the day before qualification."""
    return target - timedelta(days=1)


def arrival_date(target: date) -> date:
    """Arrive this many days before qualification for OT/PET."""
    return target - timedelta(days=TRAVEL_PREP_DAYS)


def on_site_start_date(target: date) -> date:
    """First day available for on-site training (day after night arrival)."""
    arrived = arrival_date(target)
    return arrived + timedelta(days=1) if ARRIVE_AT_NIGHT else arrived


def _availability_for_week(week_start: date) -> tuple[int | None, str | None]:
    """Return (max_sessions or None if uncapped, note) for athlete calendar limits.

    Zero-session blackouts union across overlapping rules, then free days outside
    the combined blackout. Soft caps (e.g. Thanksgiving max 2) still apply as mins.
    """
    week_end = week_start + timedelta(days=6)
    note_parts: list[str] = []
    blocked_days: set[date] = set()
    soft_cap: int | None = None
    for rule in AVAILABILITY_CAPS:
        rs, re_ = rule["start"], rule["end"]
        if re_ < week_start or rs > week_end:
            continue
        note_parts.append(str(rule["label"]))
        max_s = int(rule["max_sessions"])
        if max_s == 0:
            for i in range(7):
                d = week_start + timedelta(days=i)
                if rs <= d <= re_:
                    blocked_days.add(d)
        else:
            soft_cap = max_s if soft_cap is None else min(soft_cap, max_s)
    if not note_parts:
        return None, None
    free_days = 7 - len(blocked_days)
    capped = free_days
    if soft_cap is not None:
        capped = min(capped, soft_cap)
    return capped, " · ".join(note_parts)


def _flank_week_starts(rule: dict[str, Any]) -> list[date]:
    """Mondays immediately before and after a constrained span."""
    first = monday_of(rule["start"])
    last = monday_of(rule["end"])
    return [first - timedelta(days=7), last + timedelta(days=7)]


def _compensation_for_week(week_start: date) -> tuple[int, float, str | None]:
    """Extra sessions + volume multiplier for weeks flanking blackouts/short weeks."""
    extra = 0
    vol = 1.0
    notes: list[str] = []
    for rule in AVAILABILITY_CAPS:
        if week_start not in _flank_week_starts(rule):
            continue
        if not int(rule.get("compensate_extra_sessions") or 0) and float(
            rule.get("compensate_volume") or 1.0
        ) <= 1.0:
            continue
        extra = max(extra, int(rule.get("compensate_extra_sessions") or 0))
        vol = max(vol, float(rule.get("compensate_volume") or 1.0))
        side = "before" if week_start < monday_of(rule["start"]) else "after"
        notes.append(f"Catch-up {side} {rule['label']}")
    if not notes:
        return 0, 1.0, None
    return extra, vol, " · ".join(notes)


def _stable_week_index(week_start: date) -> int:
    """Calendar-stable week index (not relative to 'today').

    Next-week preview must use the same index the week will have on that
    Monday — otherwise focus rotation (soft vs openers) and match placement
    flip when you roll into the week.
    """
    # Fixed Monday epoch — only the delta matters for % 2 / % 3 rotation.
    anchor = date(2026, 1, 5)
    return max(0, (monday_of(week_start) - anchor).days // 7)


def _add_compensation_days(types: list[str], extra: int) -> list[str]:
    """Insert catch-up days before the weekend heavy — waved, not all mid."""
    if extra <= 0 or not types:
        return types
    out = list(types)
    room = MAX_SESSIONS_PER_WEEK - len(out)
    heavies = ("high", "qual_125", "dress", "dual_peak")
    for _ in range(min(extra, max(0, room))):
        n_mid = sum(1 for t in out if t == "mid")
        n_low = sum(1 for t in out if t == "low")
        n_match = sum(1 for t in out if t == "match")
        # Keep a real intensity wave: match or low trough, not a third mid
        if n_mid >= 2 and n_match == 0:
            insert = "match"
        elif n_mid >= 2 and n_low < 2:
            insert = "low"
        else:
            insert = "mid"
        if out[-1] in heavies:
            out.insert(-1, insert)
        else:
            out.append(insert)
    return out


def effective_peak_date(target: date) -> date:
    """Peak for the start of qualification (day after PET), not arrival."""
    return qualification_date(target)


def clean_streak_needed(*, phase: str, days_to_peak: int) -> int:
    """Consecutive clean passes for Start/Finish Strong (miss = restart whole drill).

    Progressive pressure (ESSA / pressure-training guidance): ramp gradually.
    Taper keeps intensity while volume drops — peak streak in the last ~2 weeks
    home, ease slightly in the final travel/arrival window.
      · base / early build: 3
      · late build + sharpen: 4
      · last 14 days before arrival (except final 4): 5
      · final 4 days / on-site feel: 4 (still hard, less shell grind)
    """
    if days_to_peak <= 4:
        return 4
    if days_to_peak <= 14:
        return 5
    if phase == "sharpen" or (phase == "build" and days_to_peak <= 49):
        return 4
    return 3


def _is_start_or_finish_strong(drill: dict[str, Any] | str) -> bool:
    name = (drill if isinstance(drill, str) else (drill.get("name") or "")).lower()
    has_strong = "strong" in name
    return has_strong and ("start" in name or "finish" in name)


def shot_target_for(day_type: str, *, scale: float = 1.0) -> int:
    if day_type == "high":
        base = HIGH_SHOTS_MID
    elif day_type == "mid":
        base = MID_SHOTS
    elif day_type == "match":
        base = MATCH_SHOTS
    elif day_type == "dual_peak":
        base = DUAL_PEAK_SHOTS
    elif day_type == "dress":
        base = DRESS_SHOTS
    elif day_type == "qual_125":
        base = QUAL_125_SHOTS
    elif day_type == "taper":
        base = TAPER_SHOTS
    elif day_type == "on_site":
        base = ON_SITE_SHOTS
    elif day_type == "coach":
        return 0
    else:
        base = LOW_SHOTS
    if scale >= 0.999:
        return base
    # Fixed-structure sims never shrink — session builds the real shell count
    if day_type == "match":
        return MATCH_SHOTS
    if day_type == "qual_125":
        return QUAL_125_SHOTS
    if day_type == "dual_peak":
        return DUAL_PEAK_SHOTS
    if day_type == "dress":
        return DRESS_SHOTS
    raw = int(round(base * scale))
    # Progressive peaking cuts must be allowed below the normal training floor
    if scale < 0.85:
        if day_type == "taper":
            return max(75, raw)
        return max(90, raw)
    if day_type == "taper":
        floor = TAPER_SHOTS_MIN
    else:
        floor = MIN_TRAINING_SHOTS
    return max(floor, raw)


def shot_label_for(day_type: str) -> str:
    return SHOT_LABELS.get(day_type, "150")


def _soft_target_key(t: dict[str, Any]) -> tuple[Any, ...]:
    return (
        int(t.get("station") or 0),
        (t.get("house") or "").lower(),
        t.get("kind"),
        t.get("bird"),
        t.get("order"),
    )


def _recovered_soft_keys(shots: list[dict[str, Any]]) -> set[tuple[Any, ...]]:
    """Targets that look fixed in the recent window — drop from soft focus."""
    if not shots:
        return set()
    latest: date | None = None
    for s in shots:
        d = _shot_date(s)
        if d is not None and (latest is None or d > latest):
            latest = d
    if latest is None:
        return set()
    since = latest - timedelta(days=SOFT_RECOVERED_LOOKBACK_DAYS - 1)
    recent = _shots_since(shots, since)
    if len(recent) < SOFT_RECOVERED_MIN_N:
        return set()
    recovered: set[tuple[Any, ...]] = set()
    for t in target_breakdown(recent)["targets"]:
        n = int(t.get("n") or 0)
        hr = t.get("hit_rate")
        if (
            n >= SOFT_RECOVERED_MIN_N
            and hr is not None
            and float(hr) >= SOFT_RECOVERED_MIN_HR
        ):
            recovered.add(_soft_target_key(t))
    return recovered


def _wilson_upper(hits: int, n: int, z: float = SOFT_WILSON_Z) -> float:
    """Upper end of the 95% Wilson interval for a hit rate."""
    if n <= 0:
        return 1.0
    p = hits / n
    denom = 1 + z * z / n
    centre = p + z * z / (2 * n)
    margin = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5)
    return min(1.0, (centre + margin) / denom)


def _target_key_of_slot(slot: Any) -> tuple[int, str, str, int | None]:
    if slot.is_double and slot.pair_position in (1, 2):
        return (int(slot.station), slot.target_house, "double", int(slot.pair_position))
    return (int(slot.station), slot.target_house, "single", None)


def _appearances() -> tuple[dict[tuple, int], dict[tuple, int]]:
    """How often each target shows up per 125 qualification and per 36 final."""
    qual: dict[tuple, int] = {}
    for slot in ISSF_SEQUENCE:
        k = _target_key_of_slot(slot)
        qual[k] = qual.get(k, 0) + QUAL_ROUNDS
    final: dict[tuple, int] = {}
    for slot in ISSF_FINAL_36:
        k = _target_key_of_slot(slot)
        final[k] = final.get(k, 0) + 1
    return qual, final


def _target_impact(t: dict[str, Any], average: float, rate: float) -> dict[str, float]:
    """Expected targets lost vs your average, per qualification and per final."""
    qual, final = _appearances()
    key = (int(t["station"]), (t.get("house") or "").lower(), t.get("kind"), t.get("bird"))
    gap = max(0.0, average - rate)
    lost_q = gap * qual.get(key, 0)
    lost_f = gap * final.get(key, 0)
    return {
        "qual_appearances": qual.get(key, 0),
        "final_appearances": final.get(key, 0),
        "lost_per_qual": round(lost_q, 2),
        "lost_per_final": round(lost_f, 2),
        "impact": round(lost_q + FINAL_IMPACT_WEIGHT * lost_f, 3),
    }


def _soft_targets(shots: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Soft = relatively weak vs peers (not raw miss count alone).

    Hit rates are shrunk toward the field mean so small samples (more soft reps)
    don't over-rank a target just because it was shot more. Pairs rank ahead of
    singles when similarly soft — they carry more qualification weight.
    Targets fixed in the recent window (e.g. Station 4 low after a clean week)
    drop off so the plan doesn't keep grinding recovered work.
    """
    import statistics

    breakdown = target_breakdown(shots)
    targets = [
        t for t in breakdown["targets"] if (t.get("n") or 0) >= 4 and t.get("hit_rate") is not None
    ]
    defaults = [
        {
            "station": 4,
            "house": "low",
            "kind": "single",
            "bird": None,
            "order": None,
            "hits": 0,
            "n": 0,
            "misses": 0,
            "hit_rate": None,
        },
        {
            "station": 5,
            "house": "low",
            "kind": "single",
            "bird": None,
            "order": None,
            "hits": 0,
            "n": 0,
            "misses": 0,
            "hit_rate": None,
        },
    ]
    if not targets:
        return list(breakdown.get("focus") or defaults)

    rates = [float(t["hit_rate"]) for t in targets]
    mean_r = statistics.fmean(rates)
    median_r = statistics.median(rates)

    def adj_hr(t: dict[str, Any]) -> float:
        n = int(t["n"])
        hits = int(t["hits"])
        # Shrink toward mean — small n (often soft-focus volume) less dramatic
        return (hits + SOFT_SHRINK_PRIOR * mean_r) / (n + SOFT_SHRINK_PRIOR)

    # Pooled field average (every shot counts once), not mean of per-target rates
    total_n = sum(int(t["n"]) for t in targets)
    pooled = sum(int(t["hits"]) for t in targets) / total_n if total_n else mean_r
    _ = median_r
    soft: list[dict[str, Any]] = []
    for t in targets:
        # Weak only when even the optimistic end of its rate is below average:
        # a 2-miss blip on 77 tries isn't weak; 25/30 is.
        if _wilson_upper(int(t["hits"]), int(t["n"])) < pooled:
            soft.append(t)
    if not soft:
        soft = sorted(targets, key=adj_hr)[:3]

    # Score = targets lost per qualification + half of targets lost per final,
    # using the shrunk rate so small samples aren't over-ranked.
    for t in soft:
        t.update(_target_impact(t, pooled, adj_hr(t)))
    # Targets that never appear in a qualification or final (drill-only) drop out
    scored = [t for t in soft if t["impact"] > 0]
    soft = scored or soft
    soft.sort(key=lambda t: (-t["impact"], adj_hr(t)))
    # Keep pairs primary, but always reserve a slot for the softest single so
    # foundation work isn't crowded out by pair misses.
    pairs = [t for t in soft if t.get("kind") == "double"]
    singles = [t for t in soft if t.get("kind") == "single"]
    mixed: list[dict[str, Any]] = []
    mixed.extend(pairs[:3])
    if singles:
        mixed.append(singles[0])
    for t in soft:
        if len(mixed) >= 4:
            break
        if t not in mixed:
            mixed.append(t)

    # Drop targets fixed in the recent window after ranking (keep peer comparison intact).
    recovered = _recovered_soft_keys(shots)
    if recovered:
        mixed = [t for t in mixed if _soft_target_key(t) not in recovered]
        if not mixed:
            refill = [
                t
                for t in sorted(targets, key=adj_hr)
                if _soft_target_key(t) not in recovered
            ]
            mixed = refill[:3]
    return mixed[:4]


def _related_soft_single(
    soft: list[dict[str, Any]], pair_target: dict[str, Any]
) -> dict[str, Any] | None:
    """Soft single on the same station (prefer matching house) as a pair soft."""
    if not soft or not pair_target:
        return None
    st = int(pair_target.get("station") or 0)
    house = (pair_target.get("house") or "").lower()
    same_house = None
    same_st = None
    for t in soft:
        if t.get("kind") != "single":
            continue
        if int(t.get("station") or 0) != st:
            continue
        if house and (t.get("house") or "").lower() == house:
            same_house = t
            break
        if same_st is None:
            same_st = t
    return same_house or same_st


def _station_hints_from_notes(notes: list[str]) -> list[tuple[int, str | None]]:
    """Extract (station, optional house) mentions from session notes."""
    pat = re.compile(
        r"(?:\bstation\s*|\bst\.?\s*)?([1-8])(?:\s*(low|high))?",
        re.IGNORECASE,
    )
    hints: list[tuple[int, str | None]] = []
    seen: set[tuple[int, str | None]] = set()
    for raw in notes:
        if not raw:
            continue
        for m in pat.finditer(raw):
            st = int(m.group(1))
            house = (m.group(2) or "").lower() or None
            key = (st, house)
            if key in seen:
                continue
            seen.add(key)
            hints.append(key)
    return hints


def _bias_soft_from_notes(
    soft: list[dict[str, Any]], notes: list[str]
) -> list[dict[str, Any]]:
    """Pull note-mentioned stations to the front (coach notes only — not daily logs)."""
    hints = _station_hints_from_notes(notes)
    if not hints or not soft:
        return soft

    def sid(t: dict[str, Any]) -> str:
        return f"soft-{t['station']}-{t.get('house')}-{t.get('kind')}-{t.get('bird')}"

    ranked: list[dict[str, Any]] = []
    used: set[str] = set()
    for st, house in hints:
        for t in soft:
            key = sid(t)
            if key in used:
                continue
            if int(t.get("station") or 0) != st:
                continue
            if house and (t.get("house") or "").lower() != house:
                continue
            ranked.append(t)
            used.add(key)
    for t in soft:
        key = sid(t)
        if key not in used:
            ranked.append(t)
    return ranked


def _reverse_is_soft(shots: list[dict[str, Any]]) -> bool:
    from skeet_tracker.analytics.markov import pair_details_from_shots

    details = pair_details_from_shots(shots)
    reverse = [p for p in details if p.get("order") == "reverse"]
    if not reverse:
        return True
    both = sum(1 for p in reverse if p["t1_hit"] and p["t2_hit"])
    return both / len(reverse) < 0.85


def _target_to_kind(target: dict[str, Any]) -> tuple[int, str]:
    station = int(target["station"])
    house = target.get("house") or "low"
    kind = target.get("kind") or "single"
    order = target.get("order")
    if kind == "single":
        return station, "low_single" if house == "low" else "high_single"
    if order == "reverse":
        if station == 5:
            return station, "high_pair"
        return station, "low_pair"
    bird = target.get("bird")
    if bird == 2:
        first = "low" if house == "high" else "high"
    else:
        first = house
    return station, "high_pair" if first == "high" else "low_pair"


def _why_target(t: dict[str, Any]) -> str:
    n = t.get("n") or 0
    hits = t.get("hits") or 0
    house = t.get("house") or "?"
    if t.get("kind") == "single":
        label = f"Station {t['station']} {house} single"
    else:
        bird = "first" if t.get("bird") == 1 else "second"
        order = "reverse " if t.get("order") == "reverse" else ""
        label = f"Station {t['station']} {order}{house}, {bird} bird"
    if n:
        out = f"{label} is {hits}/{n}"
        if t.get("impact") is not None:
            bits = []
            if t.get("lost_per_qual"):
                bits.append(f"~{t['lost_per_qual']:.2f} targets per 125 qual")
            if t.get("lost_per_final"):
                bits.append(f"~{t['lost_per_final']:.2f} per final")
            if bits:
                out += " · costs " + " and ".join(bits)
        return out
    return f"{label} needs work"


def _focus_title(t: dict[str, Any]) -> str:
    house = t.get("house") or "low"
    if t.get("kind") == "single":
        return f"Station {t['station']} {house}"
    order = "reverse " if t.get("order") == "reverse" else ""
    return f"Station {t['station']} {order}pairs"



def _soft_id(t: dict[str, Any]) -> str:
    return f"soft-{t['station']}-{t.get('house')}-{t.get('kind')}-{t.get('bird')}"


def _same_pair_focus_family(
    a: dict[str, Any] | None, b: dict[str, Any] | None
) -> bool:
    """True when both softs are pair birds on the same station.

    St4 high-2nd vs St4 low-2nd share one Focus · Station 4 pairs block
    (balanced high+low) — stacking a 'second soft' is just the same drill twice.
    """
    if not a or not b:
        return False
    if int(a.get("station") or 0) != int(b.get("station") or 0):
        return False
    if (a.get("kind") or "single") == "single":
        return False
    if (b.get("kind") or "single") == "single":
        return False
    return True


def _soft_miss_profile(target: dict[str, Any] | None) -> str:
    """Dose soft from miss *type*: pair-second / opener / single / none."""
    if not target:
        return "none"
    kind = (target.get("kind") or "single").lower()
    bird = target.get("bird")
    station = int(target.get("station") or 0)
    if kind != "single" and (bird == 2 or bird == "2"):
        return "pair_second"
    if kind != "single":
        return "pair"
    if station in (1, 2) or (target.get("house") or "") == "high" and station <= 3:
        return "opener"
    return "single"


def _miss_type_prefer(profile: str) -> tuple[str, ...]:
    """Name needles for settle/glue so soft miss type steers saved drills."""
    if profile == "pair_second":
        return ("pair", "pairs", "double", "3-5", "second")
    if profile == "pair":
        return ("pair", "pairs", "double", "3-5")
    if profile == "opener":
        return ("start", "first half", "baseline", "walk")
    if profile == "single":
        return ("baseline", "walk", "single", "first")
    return ()


def _block_pair_ratio(blocks: list[dict[str, Any]] | None) -> float:
    if not blocks:
        return 0.0
    pair_shots = 0
    total = 0
    for b in blocks:
        kind = b.get("kind") or ""
        per = int(BLOCK_KINDS.get(kind, {}).get("targets_per_rep") or 1)
        shots = int(b.get("reps") or 0) * per
        total += shots
        if "pair" in kind or kind in ("double", "high_pair", "low_pair"):
            pair_shots += shots
    if total <= 0:
        return 0.0
    return pair_shots / total


def _is_pair_heavy(drill_or_step: dict[str, Any] | None) -> bool:
    if not drill_or_step:
        return False
    blocks = drill_or_step.get("blocks")
    if blocks:
        return _block_pair_ratio(blocks) >= PAIR_HEAVY_RATIO
    name = (
        drill_or_step.get("name")
        or drill_or_step.get("title")
        or drill_or_step.get("template_name")
        or ""
    ).lower()
    return any(x in name for x in ("pair", "pairs", "double", "3-5", "3–5"))


def _clean_multiplier_count(steps: list[dict[str, Any]]) -> int:
    """Count Clean×N≥2 blocks (transfer/close/Strong) — family-cap input."""
    n = 0
    for s in steps:
        if not s.get("clean_run"):
            continue
        if int(s.get("clean_needed") or 1) >= 2:
            n += 1
    return n


def _violates_family_caps(
    steps: list[dict[str, Any]],
    drill: dict[str, Any] | None,
    *,
    day_type: str,
    role: str = "glue",
) -> bool:
    """Cap same-family stacking: no glue→glue pair stack; ≤2 Clean×N/day.

    Soft/transfer are often pair-heavy on purpose — do not block the first
    field-glue pad just because soft was pairs (that collapsed day volume).
    """
    if not drill:
        return False
    if role == "glue" and steps:
        last_glue = next(
            (s for s in reversed(steps) if (s.get("role") or "") == "glue"),
            None,
        )
        # Only block near-duplicate pair glue (same template or same lone station) —
        # not every pair pad after another (that gutted day volume).
        if last_glue and _is_pair_heavy(last_glue) and _is_pair_heavy(drill):
            tid = str(drill.get("template_id") or "")
            last_tid = str(last_glue.get("template_id") or "")
            same_tid = bool(tid and last_tid and tid == last_tid)
            last_sts = _stations_in_blocks(last_glue.get("blocks"))
            drill_sts = _stations_in_blocks(drill.get("blocks"))
            same_lone = (
                len(last_sts) == 1
                and last_sts == drill_sts
            )
            if same_tid or same_lone:
                return True
    # Probe whether this pick would be a Clean multiplier
    name = (drill.get("name") or "").lower()
    would_clean = _is_start_or_finish_strong(drill) or "pressure" in name
    if (
        would_clean
        and day_type not in ("match", "dress", "qual_125", "dual_peak")
        and _clean_multiplier_count(steps) >= MAX_CLEAN_MULTIPLIERS_PER_DAY
    ):
        return True
    return False


def _soft_persists(t: dict[str, Any] | None) -> bool:
    """Soft focus continues while the miss pattern persists in cold + drills.

    Hit rate uses all logged presentations (not one cold round). Reassess after
    day 3 each week; keep blocked work only while still soft (<0.90).
    Old cumulative misses alone don't pin a recovered target (e.g. 30/30 week
    after a few early misses).
    """
    if not t:
        return False
    hr = t.get("hit_rate")
    misses = int(t.get("misses") or 0)
    if hr is None:
        return misses > 0
    return hr < SOFT_PERSIST_HIT_RATE


def _shot_date(shot: dict[str, Any]) -> date | None:
    ts = shot.get("timestamp")
    if not ts:
        return None
    try:
        return date.fromisoformat(str(ts)[:10])
    except ValueError:
        return None


def _shots_since(shots: list[dict[str, Any]], since: date) -> list[dict[str, Any]]:
    """Shots logged on/after since (inclusive) — used for mid-week soft pivot."""
    out: list[dict[str, Any]] = []
    for s in shots:
        d = _shot_date(s)
        if d is not None and d >= since:
            out.append(s)
    return out


def _soft_for_phase(soft: list[dict[str, Any]], phase: str) -> list[dict[str, Any]]:
    """Base/build ignore reverse-order soft — reverse focus starts in sharpen."""
    if phase in ("sharpen", "taper"):
        return soft
    return [t for t in soft if t.get("order") != "reverse"]


def week_focus_for(
    soft: list[dict[str, Any]],
    *,
    phase: str,
    week_index: int,
    reverse_soft: bool,
    soft_freeze: bool = False,
) -> dict[str, str]:
    """One clear idea for the week.

    Soft targets get one blocked week; odd weeks always rotate to the next soft
    (or openers) so work has to transfer — even if the primary still looks soft.
    Soft-gap mesocycle: early Jan closes the gap with full focus volume.
    After the Jan lesson (soft_freeze), hold the primary and maintain under
    pressure — do not grind more soft shells into late sharpen.
    """
    soft = _soft_for_phase(soft, phase)
    primary = soft[0] if soft else None
    secondary = soft[1] if len(soft) > 1 else None
    varied_week = week_index % 2 == 1 and not soft_freeze

    if phase == "taper":
        return {
            "id": "taper-sharp",
            "title": "Stay sharp, stay light",
            "idea": "Cold scored round, pressure, full rounds or a final — no junk volume.",
        }

    # Even weeks (or post-lesson freeze): block on primary soft.
    if primary and not varied_week:
        why = _why_target(primary)
        freeze_note = (
            " Soft-gap mesocycle closed after lesson — maintain under pressure "
            "(don't grind volume); soft freeze through late sharpen."
            if soft_freeze
            else " Soft-gap mesocycle — own it this week · next week rotates even if still soft."
        )
        return {
            "id": _soft_id(primary),
            "title": _focus_title(primary),
            "idea": (
                f"Own {why.split(' is ')[0].lower()} before the week ends."
                + freeze_note
            ),
        }

    if secondary:
        return {
            "id": _soft_id(secondary),
            "title": _focus_title(secondary),
            "idea": (
                f"Varied week — rotate to {_why_target(secondary).split(' is ')[0].lower()} "
                "so last week's work has to transfer."
            ),
        }
    # Reverse as a week theme only in sharpen (and taper if somehow reached here)
    if reverse_soft and phase in ("sharpen", "taper"):
        return {
            "id": "reverse-3-5",
            "title": "Reverse on 3 & 5",
            "idea": "Varied week — reverse pairs under score pressure after the cold round.",
        }
    return {
        "id": "openers",
        "title": "Open the round strong",
        "idea": (
            "Varied week — cold round quality + whole-field integration; "
            "keep a short soft cue on the weak presentation (don't drop it entirely)."
        ),
    }


def _blocks(station: int, kind: str, reps: int) -> list[dict[str, Any]]:
    reps = max(1, reps)
    out: list[dict[str, Any]] = []
    remaining = reps
    while remaining > 0:
        chunk = min(40, remaining)
        out.append({"station": station, "kind": kind, "reps": chunk})
        remaining -= chunk
    return out


def _estimate_blocks(blocks: list[dict[str, Any]] | None) -> int:
    if not blocks:
        return 0
    total = 0
    for b in blocks:
        total += b["reps"] * int(BLOCK_KINDS[b["kind"]]["targets_per_rep"])
    return total


def _detail_for_blocks(blocks: list[dict[str, Any]], *, sets: int | None = None) -> str:
    """Human prescription like 'Station 4 low · 5 singles × 4'."""
    parts: list[str] = []
    for b in blocks:
        station = b["station"]
        kind = b["kind"]
        reps = b["reps"]
        name = BLOCK_KINDS[kind]["name"].lower()
        if kind.endswith("_single"):
            if sets and sets > 1 and reps % sets == 0:
                per = reps // sets
                parts.append(f"Station {station} {name} · {per} in a row × {sets}")
            else:
                parts.append(f"Station {station} {name} · {reps}")
        else:
            parts.append(f"Station {station} {name} · {reps} pairs ({reps * 2} shots)")
    return " · ".join(parts)


def _soft_gap_mode(
    *,
    soft_maintain: bool,
    late_pressure: bool,
    day_type: str,
    day_slot: int,
    phase: str,
) -> str:
    """How today's soft block should behave inside the soft-gap mesocycle.

    own       — full soft focus (close the gap)
    constrain — same soft, harder constraint / second-bird emphasis
    transfer  — small soft cue + scored/Clean transfer
    maintain  — post-lesson / late sharpen: cue only, no grind
    none      — match/taper/on-site paths without soft focus
    """
    if day_type in (
        "dual_peak",
        "dress",
        "qual_125",
        "taper",
        "on_site",
        "coach",
    ):
        return "none"
    if day_type == "match":
        return "transfer"
    if soft_maintain or late_pressure:
        return "maintain"
    if day_type == "low":
        return "own"
    cycle = ("own", "constrain", "transfer")
    return cycle[int(day_slot) % 3]


def _role_label(role: str | None) -> str | None:
    if not role:
        return None
    return ROLE_LABELS.get(role, role.replace("_", " ").title())


def _with_role(step: dict[str, Any], role: str) -> dict[str, Any]:
    step = dict(step)
    step["role"] = role
    step["role_label"] = _role_label(role)
    return step


def _step(
    *,
    kind: str,
    title: str,
    detail: str,
    why: str,
    blocks: list[dict[str, Any]] | None = None,
    template_id: str | None = None,
    template_name: str | None = None,
    source: str = "plan",
    clean_run: bool = False,
    clean_needed: int = 1,
    role: str | None = None,
) -> dict[str, Any]:
    if kind in ("mobility", "coach", "break"):
        shots = 0
    elif kind in ("full_round", "warm_up") and not blocks:
        shots = 25
    elif kind == "final":
        shots = 36
    elif kind == "final_seg":
        shots = _estimate_blocks(blocks) if blocks else 0
    else:
        shots = _estimate_blocks(blocks)
    if role is None:
        role = {
            "mobility": "mobility",
            "setup": "setup",
            "warm_up": "cold",
            "full_round": "cold",
            "focus_drill": "soft",
            "reverse": "soft",
            "pressure": "close",
            "saved_drill": "glue",
            "final": "finals",
            "final_seg": "finals",
            "coach": "coach",
            "break": "break",
        }.get(kind)
    return {
        "kind": kind,
        "title": title,
        "detail": detail,
        "why": why,
        "estimated_shots": shots,
        "blocks": blocks,
        "template_id": template_id,
        "template_name": template_name or title,
        "source": source,
        "clean_run": clean_run,
        "clean_needed": clean_needed,
        "role": role,
        "role_label": _role_label(role),
    }


def _user_drills(templates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [t for t in templates if not str(t.get("template_id", "")).startswith(PLAN_PREFIX)]


def _standing_middle_walk_active(session_date: date | None) -> bool:
    """True when Middle Walk is a standing session drill (through Dec break)."""
    if session_date is None:
        return False
    return session_date <= MIDDLE_WALK_STANDING_END


def _is_middle_walk_drill(drill: dict[str, Any] | str) -> bool:
    """True for full Middle Walk or High/Low side variants."""
    if isinstance(drill, str):
        name = drill.lower()
        tid = ""
    else:
        name = (drill.get("name") or "").lower()
        tid = str(drill.get("template_id") or "")
    if tid in MIDDLE_WALK_TEMPLATE_IDS or tid.startswith("builtin-middle-walk"):
        return True
    return name == "middle walk" or name.startswith("middle walk")


def _find_middle_walk_drill(
    drills: list[dict[str, Any]], session_date: date | None = None
) -> dict[str, Any] | None:
    """Middle Walk for the day: 36 low / 36 high halves, alternating by date.

    Falls back to the full 72-target walk when the halves aren't saved.
    """
    if session_date is not None:
        side = "low" if session_date.toordinal() % 2 == 0 else "high"
        half = next(
            (
                drill for drill in drills
                if str(drill.get("template_id") or "") == f"builtin-middle-walk-72-{side}"
            ),
            None,
        )
        if half is not None:
            return half
    return next(
        (
            drill for drill in drills
            if _is_middle_walk_drill(drill)
            and _estimate_blocks(drill.get("blocks")) == 72
        ),
        None,
    )


def _is_round_like_drill(drill: dict[str, Any] | str) -> bool:
    """Full-field round templates — save these for closer to competition."""
    name = (drill if isinstance(drill, str) else (drill.get("name") or "")).lower()
    return any(
        needle in name
        for needle in (
            "double round",
            "reverse round",
            "reverse · double",
            "full round",
            "scored round",
        )
    )


def _is_half_field_drill(drill: dict[str, Any] | str) -> bool:
    name = (drill if isinstance(drill, str) else (drill.get("name") or "")).lower()
    return "first half" in name or "second half" in name


def _pick_user_drill(
    drills: list[dict[str, Any]],
    *,
    prefer: tuple[str, ...],
    used: set[str],
    fallback: bool = True,
) -> dict[str, Any] | None:
    lowered = [(d, (d.get("name") or "").lower()) for d in drills]
    for needle in prefer:
        for d, name in lowered:
            tid = d["template_id"]
            if tid in used:
                continue
            if needle in name:
                return d
    if not fallback:
        return None
    for d, _ in lowered:
        if d["template_id"] not in used:
            return d
    return None


def _user_drill_step(
    drill: dict[str, Any],
    why: str,
    *,
    clean_run: bool = False,
    clean_needed: int | None = None,
    streak_default: int = 3,
    role: str | None = None,
) -> dict[str, Any]:
    """Build a saved-drill step.

    Start/Finish Strong are always Clean ≥3× (can't-miss). Other Clean is opt-in
    (session-end closer, match/dress). Full-field round templates stay Clean 1×.
    """
    blocks = drill.get("blocks") or []
    count = int(drill.get("target_count") or _estimate_blocks(blocks) or 0)
    if _is_start_or_finish_strong(drill):
        clean_run = True
        # Always at least 3; phase streak can be higher
        streak_default = max(3, int(streak_default))
        if clean_needed is not None:
            clean_needed = max(3, int(clean_needed))
    needed = 0
    if clean_run:
        needed = int(clean_needed) if clean_needed is not None else int(streak_default)
        needed = max(1, needed)
        if _is_start_or_finish_strong(drill):
            needed = max(3, needed)
        elif _is_round_like_drill(drill) or count >= 25:
            # Double round / full-field: one clean pass max — 3× unbroken is fantasy
            needed = 1
    # Premade/saved drills: title + shot count in the UI is enough — no block dump.
    detail = ""
    if role is None:
        name = (drill.get("name") or "").lower()
        if _is_start_or_finish_strong(drill) or "pressure" in name:
            role = "close"
        elif any(x in name for x in ("baseline", "first half", "walk")):
            role = "settle"
        else:
            role = "glue"
    step = _step(
        kind="saved_drill",
        title=drill["name"],
        detail=detail,
        why=why or "",
        blocks=blocks,
        template_id=drill["template_id"],
        template_name=drill["name"],
        source="user",
        clean_run=clean_run,
        clean_needed=needed,
        role=role,
    )
    # Count minimum perfect-day shells toward session volume
    if clean_run and needed > 1:
        step["estimated_shots"] = count * needed
        step["shots_per_pass"] = count
    return step




def _trim_glue_to_budget(
    steps: list[dict[str, Any]], budget: int
) -> tuple[list[dict[str, Any]], int]:
    used = sum(step["estimated_shots"] for step in steps)
    for index in range(len(steps) - 1, -1, -1):
        if used <= budget:
            break
        if steps[index].get("role") == "glue":
            used -= steps.pop(index)["estimated_shots"]
    return steps, used


def _issf25_station_shots() -> dict[int, int]:
    counts: dict[int, int] = {i: 0 for i in range(1, 9)}
    for slot in ISSF_SEQUENCE:
        counts[int(slot.station)] = counts.get(int(slot.station), 0) + 1
    return counts


def _add_blocks_to_station_shots(
    station_shots: dict[int, int], blocks: list[dict[str, Any]] | None
) -> None:
    if not blocks:
        return
    for b in blocks:
        st = int(b["station"])
        add = int(b["reps"]) * int(BLOCK_KINDS[b["kind"]]["targets_per_rep"])
        station_shots[st] = station_shots.get(st, 0) + add


def _drill_station_shots(drill: dict[str, Any]) -> dict[int, int]:
    out: dict[int, int] = {}
    _add_blocks_to_station_shots(out, drill.get("blocks") or [])
    return out


def _stations_in_blocks(blocks: list[dict[str, Any]] | None) -> set[int]:
    out: set[int] = set()
    for b in blocks or []:
        if b.get("station") is None:
            continue
        out.add(int(b["station"]))
    return out


def _is_single_station_drill(drill_or_step: dict[str, Any] | None) -> bool:
    """True when every block lives on one station (e.g. 8 walk-ups)."""
    if not drill_or_step:
        return False
    return len(_stations_in_blocks(drill_or_step.get("blocks"))) == 1


def _same_single_station_drill_back_to_back(
    steps: list[dict[str, Any]], drill: dict[str, Any] | None
) -> bool:
    """Block same drill twice in a row only when it keeps you on one station.

    Multi-station drills (Pairs, 3-5, Baseline) may still repeat back-to-back.
    """
    if not steps or not drill or not _is_single_station_drill(drill):
        return False
    last = steps[-1]
    if not _is_single_station_drill(last):
        return False
    tid = str(drill.get("template_id") or "")
    last_tid = str(last.get("template_id") or "")
    if tid and last_tid and tid == last_tid:
        return True
    name = (drill.get("name") or drill.get("title") or "").strip().lower()
    last_name = (last.get("title") or last.get("template_name") or "").strip().lower()
    return bool(name and last_name and name == last_name)


def _pick_coverage_drill(
    drills: list[dict[str, Any]],
    *,
    prefer: tuple[str, ...],
    used: set[str],
    station_shots: dict[int, int],
    soft_stations: set[int],
    allow_reuse: bool = False,
    week_used: set[str] | None = None,
    consider_names: tuple[str, ...] = (),
    diversity_salt: int = 0,
    ban_round_like: bool = False,
    ban_half_field: bool = False,
    role: str = "glue",
    ban_strong: bool = True,
    late_pressure: bool = False,
    soft_key: dict[str, Any] | None = None,
    miss_prefer: tuple[str, ...] = (),
    remaining_budget: int | None = None,
) -> dict[str, Any] | None:
    """Pick a saved drill for a job (usually field glue) — not just shell fill.

    Scores by performance job: needy stations outside soft, miss-type name bias,
    soft-key hit when role wants it, freshness, and cost vs remaining budget.
    late_pressure prefers shorter, match-like names over grind pads.
    """
    week_used = week_used or set()
    cold = _issf25_station_shots()
    soft_st = int(soft_key["station"]) if soft_key and soft_key.get("station") else None
    needy = []
    for st in range(1, 9):
        have = station_shots.get(st, 0)
        baseline = cold.get(st, 0)
        # Glue: don't treat soft stations as needy (Focus already owns them)
        if st in soft_stations and role == "glue":
            continue
        if have <= baseline + (0 if st in soft_stations else 2):
            needy.append(st)
    candidates: list[tuple[float, dict[str, Any]]] = []
    for d in drills:
        tid = d["template_id"]
        if not allow_reuse and tid in used:
            continue
        if ban_round_like and _is_round_like_drill(d):
            continue
        if ban_half_field and _is_half_field_drill(d):
            continue
        name = (d.get("name") or "").lower()
        if ban_strong and (
            _is_start_or_finish_strong(d) or "pressure" in name or "clean" in name
        ):
            continue
        cover = _drill_station_shots(d)
        if not cover:
            continue
        # Glue that only re-hits soft stations scores poorly
        soft_only = soft_stations and all(st in soft_stations for st in cover)
        if role == "glue" and soft_only:
            continue
        hit_needy = sum(1 for st in needy if cover.get(st, 0) > 0)
        soft_overlap = sum(1 for st in soft_stations if cover.get(st, 0) > 0)
        pref_boost = 0.0
        for i, needle in enumerate(prefer):
            if needle in name:
                pref_boost = (len(prefer) - i) * 0.02
                break
        miss_boost = 0.0
        for i, needle in enumerate(miss_prefer):
            if needle and needle in name:
                miss_boost = 0.55 - i * 0.08
                break
        # Soft-key hit: soft/transfer roles want the weak presentation covered
        soft_key_boost = 0.0
        if soft_st is not None and role in ("soft", "transfer", "settle"):
            if cover.get(soft_st, 0) > 0:
                soft_key_boost = 0.9 if role in ("soft", "transfer") else 0.35
        elif soft_st is not None and role == "glue" and cover.get(soft_st, 0) > 0:
            soft_key_boost = -0.25  # glue should leave soft alone
        consider_boost = 0.0
        for i, needle in enumerate(consider_names):
            if needle and needle in name:
                consider_boost = 0.4 - i * 0.05
                break
        week_pen = 0.7 if tid in week_used else 0.0
        # Same-day family: heavy soft overlap is for soft/transfer, not glue
        soft_pen = 0.35 * soft_overlap if role == "glue" else 0.0
        size = int(d.get("target_count") or _estimate_blocks(d.get("blocks") or []) or 0)
        size_pen = 0.0
        if late_pressure and size > 28:
            size_pen = 0.45
        # Cost vs remaining budget (Clean×N must fit without cutting soft)
        cost_pen = 0.0
        if remaining_budget is not None and size > 0:
            if size > remaining_budget + 10:
                cost_pen = 1.2
            elif size > remaining_budget:
                cost_pen = 0.4
        match_boost = 0.0
        if late_pressure and any(
            x in name for x in ("match", "scored", "final", "pressure", "strong")
        ):
            match_boost = 0.3
        score = (
            hit_needy
            + pref_boost
            + miss_boost
            + soft_key_boost
            + consider_boost
            + match_boost
            + 0.08 * len(cover)
            - week_pen
            - soft_pen
            - size_pen
            - cost_pen
        )
        score += ((hash(tid) + diversity_salt) % 7) * 0.01
        candidates.append((score, d))
    if not candidates:
        if allow_reuse:
            return None
        fallback = _pick_user_drill(drills, prefer=prefer, used=used)
        if fallback and ban_round_like and _is_round_like_drill(fallback):
            return None
        if fallback and ban_half_field and _is_half_field_drill(fallback):
            return None
        if fallback and ban_strong and _is_start_or_finish_strong(fallback):
            return None
        return fallback
    candidates.sort(key=lambda x: -x[0])
    best_score = candidates[0][0]
    near = [c for c in candidates if c[0] >= best_score - 0.35]
    near.sort(key=lambda x: (0 if x[1]["template_id"] not in week_used else 1, -x[0]))
    best = near[0][1]
    if best_score < 1 and needy:
        multi = [c for c in near if len(_drill_station_shots(c[1])) >= 3]
        if multi:
            return multi[0][1]
    return best


def _stations_in_steps(steps: list[dict[str, Any]]) -> set[int]:
    seen: set[int] = set()
    for s in steps:
        for b in s.get("blocks") or []:
            seen.add(int(b["station"]))
    return seen


def _pair_kind_for_station(station: int, house_hint: str | None = None) -> str:
    """ISSF-ish pair first-bird default by station."""
    if station in (1, 2):
        return "high_pair"
    if station in (6, 7):
        return "low_pair"
    if station == 4:
        return "high_pair"  # station 4 is always regular high-then-low
    if house_hint == "low":
        return "low_pair"
    return "high_pair"


def _st4_balanced_pair_blocks(total_pairs: int) -> list[dict[str, Any]]:
    """Station 4 soft pairs: keep high-then-low and low-then-high roughly even.

    Soft may be the low/second bird, but multi-week St4 focus shouldn't become
    all one order — split the block ~1:1 (odd extra goes to low if soft needs it).
    """
    total = max(1, int(total_pairs))
    high = total // 2
    low = total - high  # odd leftover → low (agreed soft side)
    blocks: list[dict[str, Any]] = []
    if high:
        blocks += _blocks(4, "high_pair", high)
    if low:
        blocks += _blocks(4, "low_pair", low)
    return blocks


def _reg_rev_blocks(station: int) -> list[dict[str, Any]]:
    """One regular + one reverse double on a station (4 targets)."""
    return _blocks(station, "high_pair", 1) + _blocks(station, "low_pair", 1)


def _finals_ladder_steps() -> list[dict[str, Any]]:
    """ISSF skeet finals progressive elimination (starts from zero)."""
    segs: list[tuple[str, list[dict[str, Any]], str, int]] = [
        (
            "Finals · after 12 — cut 7th & 8th",
            _reg_rev_blocks(3) + _reg_rev_blocks(4) + _reg_rev_blocks(5),
            "Regular + reverse on stations 3, 4, 5 · pause and reset as if cut",
            12,
        ),
        (
            "Finals · after 24 — cut 5th & 6th",
            _reg_rev_blocks(3) + _reg_rev_blocks(4) + _reg_rev_blocks(5),
            "Same sequence · standings pressure · cut 5th & 6th",
            12,
        ),
        (
            "Finals · after 28 — cut 4th",
            _reg_rev_blocks(3),
            "Station 3 regular + reverse only · cut 4th place",
            4,
        ),
        (
            "Finals · after 32 — bronze",
            _reg_rev_blocks(4),
            "Station 4 regular + reverse · 3rd place decided",
            4,
        ),
        (
            "Finals · after 36 — gold/silver",
            _reg_rev_blocks(5),
            "Station 5 regular + reverse · gold/silver (shoot-off if tied)",
            4,
        ),
    ]
    out: list[dict[str, Any]] = []
    for title, blocks, detail, n in segs:
        step = _step(
            kind="final_seg",
            title=title,
            detail=f"{n} targets · {detail}",
            why="Real finals shape — progressive elimination, not a continuous 36",
            blocks=blocks,
            template_id=f"{PLAN_PREFIX}finals-{n}",
            template_name=title,
        )
        step["estimated_shots"] = n
        out.append(step)
    return out


def _qual_final_break_step() -> dict[str, Any]:
    hrs = QUAL_FINAL_BREAK_MINUTES / 60
    hrs_label = "2 hours" if QUAL_FINAL_BREAK_MINUTES == 120 else f"~{hrs:g} hours"
    step = _step(
        kind="break",
        title="Qual → Final break",
        detail=(
            f"~{hrs_label} like meet day · hydrate · familiar snack · "
            "eyes off scores · reset arousal — no new technique"
        ),
        why="Dual-peak / dress: rehearse the real gap between qualification and finals",
        template_id=f"{PLAN_PREFIX}qual-final-break",
        template_name="Plan · Qual–Final break",
    )
    step["duration_minutes"] = QUAL_FINAL_BREAK_MINUTES
    return step


ATTENTION_CUE = (
    "Between stations: let attention drift on purpose, then switch on as your turn nears "
    "(OSK — you cannot stay 100% on for a full round)."
)


def _round_step(title: str, why: str, *, kind: str = "full_round") -> dict[str, Any]:
    return _step(
        kind=kind if kind != "cold" else "warm_up",
        title=title,
        detail=(
            "25-target ISSF round · score it · "
            + ATTENTION_CUE
        ),
        why=why,
    )


# Solo pressure rules (no squad needed) — rotate week to week.
SOLO_PRESSURE_RULES: tuple[tuple[str, str], ...] = (
    (
        "First miss ends it",
        "Shoot until the first miss, then stop and log how far you got. "
        "Beat that number next week.",
    ),
    (
        "Restart on a miss",
        "Any miss → restart from Station 1 (max 2 restarts, then shoot it out). "
        "Score the last full attempt.",
    ),
)
FIFTY_ROUND_FROM = date(2027, 1, 5)  # weekly 50-target round starts in January


def _fifty_round_steps(rule_index: int) -> list[dict[str, Any]]:
    """Two back-to-back scored 25s with one solo pressure rule."""
    name, rule = SOLO_PRESSURE_RULES[rule_index % len(SOLO_PRESSURE_RULES)]
    out = []
    for i in (1, 2):
        step = _step(
            kind="full_round",
            title=f"50-target round · {i} of 2 · {name}",
            detail=(
                "25-target ISSF round · straight into the next one, no break · "
                f"{rule}"
            ),
            why=(
                "Weekly 50: holds focus across two rounds like a meet day. "
                "You shoot alone, so the rule supplies the pressure."
            ),
            role="match",
        )
        out.append(step)
    return out


def _reverse_pairs_block_steps(
    *, day_type: str, skip_stations: set[int], tight: bool
) -> list[dict[str, Any]]:
    """Reverse doubles on 3 → 4 → 5 in sequence (your weakest pairs)."""
    reps = 4 if tight else 6 if day_type == "high" else 5
    blocks: list[dict[str, Any]] = []
    stations = [st for st in (3, 4, 5) if st not in skip_stations]
    for st in stations:
        if st == 4:
            # Station 4: half regular, half reverse — keeps 4 in the week
            blocks += _blocks(4, "high_pair", reps // 2)
            blocks += _blocks(4, "low_pair", reps - reps // 2)
        else:
            blocks += _blocks(st, "high_pair" if st == 5 else "low_pair", reps)
    if not blocks:
        return []
    return [
        _step(
            kind="reverse",
            title="Reverse pairs · Station " + " → ".join(str(st) for st in stations),
            detail=(
                _detail_for_blocks(blocks)
                + " · shoot the stations in order · miss the 2nd bird → repeat that pair"
            ),
            why=(
                "Reverse 2nd birds on 3 and 5 are your lowest hit rates (~80%); "
                "Station 4 (regular + reverse) keeps the same timing in between."
            ),
            blocks=blocks,
            template_id=f"{PLAN_PREFIX}reverse-3-4-5",
            role="soft",
        )
    ]


def _scored_round_count(steps: list[dict[str, Any]]) -> int:
    return sum(1 for s in steps if s.get("kind") in ("warm_up", "full_round"))


def build_day_session(
    shots: list[dict[str, Any]],
    templates: list[dict[str, Any]],
    *,
    phase: str,
    day_type: str,
    is_lesson: bool,
    week_focus: dict[str, str],
    soft: list[dict[str, Any]],
    reverse_soft: bool,
    day_slot: int = 0,
    volume_scale: float = 1.0,
    days_to_peak: int | None = None,
    tech_freeze: bool = False,
    soft_maintain: bool = False,
    week_used_ids: set[str] | None = None,
    consider_names: tuple[str, ...] = (),
    session_date: date | None = None,
    short_high: bool = False,
    fifty_rule: int | None = None,
) -> dict[str, Any]:
    """Build one session.

    Structure (user preference):
      1. Ba Duan Jin mobility
      2. Cold scored round (counts)
      3. Settling saved drill(s) — Baseline, then standing Middle Walk (through Dec 14)
      4. Soft focus → pairs → high: 2nd soft → dedicated reverse touch (sharpen+ only)
      5. More saved drills for volume (3-5 w/ reverse, finals OK anytime; not as week theme early)
      6. Sharpen: reverse focus + drills (cold only); taper: mostly rounds + finals
      7. Mental clean-run pressure at end (every mid/high) — miss restarts whole drill
      8. Max 3 scored rounds on normal days; drop extra rounds first under load cut

    Lesson / coach days: empty — coach decides, athlete logs after.
    On-site (OT / PET): full rounds only after mobility.
    soft_maintain: post-lesson soft-gap close — smaller focus, no volume grind.
    short_high: trim glue/pad on high days (~72% budget) when time/weather is tight.
    Roles: cold → settle → soft → transfer → glue → close (phase-gated).
    """
    budget = shot_target_for(day_type, scale=volume_scale)
    if short_high and day_type == "high":
        budget = max(
            shot_target_for("mid", scale=volume_scale),
            int(round(budget * 0.72)),
        )
    streak = clean_streak_needed(
        phase=phase,
        days_to_peak=999 if days_to_peak is None else max(0, int(days_to_peak)),
    )
    steps: list[dict[str, Any]] = []
    used = 0
    user = _user_drills(templates)
    used_ids: set[str] = set()
    week_used = set(week_used_ids or ())
    load_cut = volume_scale < 0.999
    # Late sharpen / soft maintain: pressure over shell stacks
    late_pressure = (
        phase == "sharpen"
        and days_to_peak is not None
        and int(days_to_peak) <= 21
    )
    # Late low/mid stay under a full 125 match so match day stands out
    # Mid days always land 180–200 (athlete's definition of a mid day)
    if day_type == "mid":
        budget = max(budget, MID_SHOTS_MIN + 5)
    gap_mode = _soft_gap_mode(
        soft_maintain=soft_maintain,
        late_pressure=late_pressure,
        day_type=day_type,
        day_slot=day_slot,
        phase=phase,
    )
    # Treat maintain-mode like soft_maintain for dosing
    soft_maintain_eff = soft_maintain or gap_mode == "maintain"
    pick_kwargs = {
        "week_used": week_used,
        "consider_names": consider_names,
        "diversity_salt": day_slot * 3,
        "late_pressure": late_pressure or soft_maintain_eff,
    }

    if is_lesson or day_type == "coach":
        return {
            "day_type": "coach",
            "shot_target": 0,
            "shot_label": "—",
            "is_lesson": True,
            "estimated_shots": 0,
            "reason": (
                "Coach lesson (~500 shells, ~20 boxes) — no prescribed plan. After: log shells + "
                "what you worked on + what coach wants next (not shot-by-shot)."
            ),
            "steps": [
                _step(
                    kind="coach",
                    title="Coach lesson",
                    detail=(
                        "Coach runs the day. When done, note in session notes: "
                        "(1) approx shells shot  (2) stations / themes worked  "
                        "(3) coach takeaways / what to do next. "
                        "No shot-by-shot log needed — summary is enough to steer the plan."
                    ),
                    why="Lesson ammo is separate · notes feed soft focus + coach_notes",
                )
            ],
        }

    # Soft work follows week_focus (force-rotate / openers), not raw soft[0] every day.
    # Base/build: skip reverse-order soft — that work waits for sharpen.
    soft = _soft_for_phase(soft, phase)
    focus_id = (week_focus or {}).get("id") or ""
    primary = secondary = None
    openers_cue = False
    if focus_id.startswith("soft-") and soft:
        matched = next((t for t in soft if _soft_id(t) == focus_id), None)
        primary = matched or soft[day_slot % len(soft)]
        others = [t for t in soft if _soft_id(t) != _soft_id(primary)]
        secondary = others[0] if others else None
    elif focus_id == "openers":
        # Varied week theme — keep a SHORT soft cue so soft-gap isn't fiction
        if soft:
            primary = soft[0]
            secondary = None
            openers_cue = True
        else:
            primary = secondary = None
    elif focus_id in ("taper-sharp", "reverse-3-5"):
        # Taper / reverse-theme — no blocked soft-target focus block
        primary = secondary = None
    elif soft:
        primary = soft[day_slot % len(soft)]
        secondary = soft[(day_slot + 1) % len(soft)] if len(soft) > 1 else soft[0]

    # Openers week: short soft cue (don't advertise full soft-gap own with soft×0)
    if openers_cue and primary and gap_mode == "own":
        gap_mode = "maintain"
    if openers_cue:
        soft_maintain_eff = True
        pick_kwargs["late_pressure"] = True

    # Mid flavor: consecutive mids shouldn't clone — settle vs transfer *shape*
    # (does not override soft-gap cycle mode)
    mid_flavor: str | None = None
    if day_type == "mid" and not soft_maintain and not late_pressure:
        mid_flavor = "settle" if int(day_slot) % 2 == 0 else "transfer"

    # Pre-round stretch is memorized — not listed on the session.
    # On-site OT / PET: full rounds only
    if day_type == "on_site":
        rounds = 4
        for i in range(rounds):
            steps.append(
                _step(
                    kind="full_round",
                    title="Cold round" if i == 0 else f"Full round {i + 1}",
                    detail="25-target ISSF round · score it",
                    why=(
                        "On-site · open training / PET — full rounds only, match rhythm"
                        if i == 0
                        else "Keep the field moving — same as competition days"
                    ),
                )
            )
            used += 25
        return {
            "day_type": day_type,
            "shot_target": used,
            "shot_label": shot_label_for(day_type),
            "is_lesson": False,
            "estimated_shots": used,
            "reason": f"On-site · {used} shots · full rounds only",
            "steps": steps,
        }

    if day_type in ("match", "qual_125"):
        for i in range(5):
            steps.append(
                _with_role(
                    _round_step(
                        "Cold round" if i == 0 else f"Qual round {i + 1}",
                        "Scored qualification round",
                        kind="cold" if i == 0 else "full_round",
                    ),
                    "match",
                )
            )
        is_match = day_type == "match"
        if is_match:
            steps.append(_qual_final_break_step())
            steps.extend(_finals_ladder_steps())
        used = sum(step["estimated_shots"] for step in steps)
        return {
            "day_type": day_type,
            "shot_target": used,
            "shot_label": shot_label_for(day_type),
            "is_lesson": False,
            "is_match_day": is_match,
            "is_qual_125": not is_match,
            "estimated_shots": used,
            "reason": "125 qualification + finals" if is_match else "125 qualification",
            "soft_gap_mode": "none",
            "steps": steps,
        }

    # --- Dual-peak: real qual block → break → Finals ladder (not a 2-round tease) ---
    if day_type == "dual_peak":
        used = 0
        for i in range(DUAL_PEAK_QUAL_ROUNDS):
            title = "Qual round 1 (cold)" if i == 0 else f"Qual round {i + 1}"
            why = (
                "Dual-peak · qualification block — first live shell counts"
                if i == 0
                else "Dual-peak · stay in qual mode before the finals break"
            )
            steps.append(
                _round_step(title, why, kind="cold" if i == 0 else "full_round")
            )
            used += 25
        steps.append(_qual_final_break_step())
        for seg in _finals_ladder_steps():
            steps.append(seg)
            used += seg["estimated_shots"]
        return {
            "day_type": "dual_peak",
            "shot_target": used,
            "shot_label": shot_label_for("dual_peak"),
            "is_lesson": False,
            "is_dual_peak": True,
            "estimated_shots": used,
            "reason": (
                f"Dual-peak · {DUAL_PEAK_QUAL_ROUNDS}×25 qual → break → Finals ladder"
            ),
            "soft_gap_mode": "none",
            "job_line": f"dual-peak · {DUAL_PEAK_QUAL_ROUNDS} qual + finals",
            "steps": steps,
        }

    # --- Dress rehearsal: full 125 qual + ~2h break + finals ladder ---
    if day_type == "dress":
        used = 0
        for i in range(5):
            title = "Qual round 1 (cold)" if i == 0 else f"Qual round {i + 1}"
            why = (
                "Dress rehearsal · full 125 qualification like meet day"
                if i == 0
                else "Dress rehearsal · stay in qual mode through all five rounds"
            )
            steps.append(
                _round_step(title, why, kind="cold" if i == 0 else "full_round")
            )
            used += 25
        steps.append(_qual_final_break_step())
        for seg in _finals_ladder_steps():
            steps.append(seg)
            used += seg["estimated_shots"]
        # Fixed structure = 125 + 36; no optional Finish pad (keeps target honest)
        return {
            "day_type": "dress",
            "shot_target": used,
            "shot_label": shot_label_for("dress"),
            "is_lesson": False,
            "is_dress_rehearsal": True,
            "estimated_shots": used,
            "reason": "Dress rehearsal · 125 qual → ~2h break → Finals ladder",
            "soft_gap_mode": "none",
            "job_line": "dress · 5 qual + finals",
            "steps": steps,
        }
    # --- Warm-up: cold scored round (counts as one pass on every station) ---
    steps.append(
        _step(
            kind="warm_up",
            title="Cold round",
            detail=(
                "25-target ISSF round · score it — no live warm-up first · "
                + ATTENTION_CUE
            ),
            why=(
                "Truth block: you don't get a warm-up in a meet. "
                "This round counts as one pass on the whole field. "
                + ATTENTION_CUE
            ),
            role="cold",
        )
    )
    used += 25
    if fifty_rule is not None and not tech_freeze:
        for step in _fifty_round_steps(fifty_rule):
            steps.append(step)
            used += step["estimated_shots"]
    station_shots = _issf25_station_shots()
    soft_stations: set[int] = set()
    is_taper = phase == "taper" or day_type == "taper"
    early_phase = phase in ("base", "build")

    baseline = next(
        (drill for drill in user if drill["name"].strip().casefold() == "baseline"),
        None,
    )
    middle_walk = (
        _find_middle_walk_drill(user, session_date)
        if _standing_middle_walk_active(session_date)
        else None
    )
    if is_taper:
        baseline = None  # taper days = rounds + finals (+ a short touch)
    for opener, why in (
        (baseline, "Baseline settle — first drill after the cold round"),
        (middle_walk, "Standing Middle Walk (36 · low and high alternate by day)"),
    ):
        if opener is None:
            continue
        step = _user_drill_step(opener, why, role="settle")
        steps.append(step)
        used_ids.add(opener["template_id"])
        used += step["estimated_shots"]
        _add_blocks_to_station_shots(station_shots, step["blocks"])

    volume_prefer_high = ("pairs", "3-5", "reverse", "first")
    volume_prefer_mid = ("pairs", "3-5", "first", "reverse")
    volume_prefer_low = ("pairs", "first")
    pressure_prefer = ("finish", "strong", "clean", "pressure")
    if day_type == "high":
        prefer_base = volume_prefer_high
        max_saved = 2 if early_phase else 3
    elif day_type == "mid":
        prefer_base = volume_prefer_mid
        max_saved = 2
    else:
        prefer_base = volume_prefer_low
        max_saved = 1
    rot = day_slot % len(prefer_base)
    prefer = prefer_base[rot:] + prefer_base[:rot]
    miss_profile = _soft_miss_profile(primary)
    miss_prefer = _miss_type_prefer(miss_profile)
    pad_cap = 8
    if late_pressure and day_type in ("mid", "high"):
        max_saved = max(2, max_saved)  # last week before taper is a full week
    elif late_pressure or (soft_maintain_eff and not openers_cue):
        max_saved = max(2, max_saved - 1) if day_type == "high" else 0
    elif openers_cue:
        pad_cap = 6 if day_type == "high" else 5
    elif gap_mode in ("transfer", "constrain"):
        pad_cap = 7 if day_type == "high" else 6
    elif load_cut:
        max_saved = max(1, max_saved - 1)
    if short_high and day_type == "high":
        pad_cap = min(pad_cap, 3)

    if is_taper or tech_freeze:
        finals = _finals_ladder_steps()
        finals_shots = sum(step["estimated_shots"] for step in finals)
        target = budget if tech_freeze else max(TAPER_SHOTS_MIN, budget - 15)
        touch_target = primary or (soft[0] if soft else None)
        touch_step = None
        if touch_target:
            st, kind = _target_to_kind(touch_target)
            touch = _blocks(st, kind, 3 if kind.endswith("_pair") else 6)
            touch_step = (
                _step(
                    kind="focus_drill",
                    title=f"Station touch · {_focus_title(touch_target)}",
                    detail=_detail_for_blocks(touch)
                    + " · after finals, only if it felt off in the rounds — skip if fine",
                    why="Taper: a short touch on a target you already know, not new technique",
                    blocks=touch,
                    template_id=f"{PLAN_PREFIX}taper-touch-{st}-{kind}",
                    role="soft",
                )
            )
        touch_shots = touch_step["estimated_shots"] if touch_step else 0
        while used + finals_shots + touch_shots < target:
            steps.append(_round_step("Scored round", "Match rhythm before finals"))
            used += 25
        steps.extend(finals)
        used += finals_shots
        if touch_step:
            steps.append(touch_step)
            used += touch_shots
    elif primary:
        related = None
        if primary.get("kind") != "single":
            related = _related_soft_single(soft, primary) or next(
                (item for item in soft if item.get("kind") == "single"), None
            )
        focus_targets = [primary]
        if related:
            focus_targets.insert(0, related)
        if (
            day_type == "high"
            and gap_mode == "own"
            and secondary
            and _soft_id(secondary) not in {_soft_id(item) for item in focus_targets}
            and not _same_pair_focus_family(primary, secondary)
        ):
            focus_targets.append(secondary)
        scale = {
            "maintain": SOFT_MAINTAIN_FOCUS_SCALE,
            "constrain": SOFT_CONSTRAIN_FOCUS_SCALE,
            "transfer": SOFT_MAINTAIN_FOCUS_SCALE,
        }.get(gap_mode, 1.0)
        for focus_target in focus_targets:
            station, kind = _target_to_kind(focus_target)
            single = kind.endswith("_single")
            if single:
                reps = max(5, round(FOCUS_SINGLE_TARGET_VOLUME * scale))
            else:
                pair_dose = 10 if day_type == "high" else 8 if day_type == "mid" else 6
                reps = max(2, round(pair_dose * scale))
            if focus_target is related:
                reps = min(reps, FOCUS_SINGLE_MAX)
            elif focus_target is primary:
                minimum_reps = FOCUS_PRIMARY_MIN_TARGETS if single else FOCUS_PRIMARY_MIN_TARGETS // 2
                reps = max(reps, minimum_reps)
            reverse = focus_target.get("order") == "reverse"
            if single:
                single_reps = min(FOCUS_SINGLE_MAX, reps)
                pair_reps = (reps - single_reps) // 2 if station != 8 else 0
                blocks = _blocks(station, kind, single_reps)
                if pair_reps:
                    pair_kind = _pair_kind_for_station(station, focus_target.get("house"))
                    blocks.extend(_blocks(station, pair_kind, pair_reps))
            elif station == 4 and not reverse:
                blocks = _st4_balanced_pair_blocks(reps)
            else:
                blocks = _blocks(station, kind, reps)
            step = _step(
                kind="reverse" if reverse else "focus_drill",
                title=(
                    f"Singles touch · {_focus_title(focus_target)}"
                    if focus_target is related
                    else f"Focus · {_focus_title(focus_target)}"
                ),
                detail=_detail_for_blocks(blocks) + " · Miss → repeat",
                why=_why_target(focus_target),
                blocks=blocks,
                template_id=f"{PLAN_PREFIX}focus-{station}-{kind}",
                role="soft",
            )
            steps.append(step)
            used += step["estimated_shots"]
            soft_stations.add(station)
            _add_blocks_to_station_shots(station_shots, blocks)

    if (
        not is_taper
        and not tech_freeze
        and phase == "sharpen"
        and (day_type in ("mid", "high") or reverse_soft)
    ):
        # Stations already getting a reverse focus block today are skipped here
        done = {
            st
            for step in steps
            if step["kind"] == "reverse"
            for st in _stations_in_blocks(step.get("blocks") or [])
        }
        for step in _reverse_pairs_block_steps(
            day_type=day_type,
            skip_stations=done,
            tight=late_pressure or day_type not in ("mid", "high"),
        ):
            steps.append(step)
            used += step["estimated_shots"]
            soft_stations.update(_stations_in_blocks(step["blocks"]))
            _add_blocks_to_station_shots(station_shots, step["blocks"])

    light_low_pressure = day_type == "low" and phase in ("base", "build")
    late_light = late_pressure and day_type == "low"
    want_pressure = (
        not tech_freeze
        and (is_taper or phase == "sharpen" or day_type in ("high", "mid") or light_low_pressure)
    )
    pressure_streak = 3 if (light_low_pressure or late_light) else streak
    pressure = (
        _pick_user_drill(
            user,
            prefer=("finish strong", "finish", "start strong") + pressure_prefer,
            used=used_ids,
            fallback=False,
        )
        if want_pressure
        else None
    )
    glue_budget = budget
    if pressure:
        glue_budget -= _estimate_blocks(pressure.get("blocks")) * pressure_streak

    glue_drills = []
    if not is_taper and not tech_freeze:
        glue_drills = [
            drill for drill in user
            if not _is_middle_walk_drill(drill)
            and not _is_round_like_drill(drill)
            and not _is_start_or_finish_strong(drill)
            and not any(word in drill["name"].casefold() for word in ("pressure", "clean"))
        ]
        if max_saved and (
            not (late_pressure or soft_maintain_eff)
            or (late_pressure and day_type in ("mid", "high"))
        ):
            max_saved = min(pad_cap, max_saved + 2)
        for _ in range(max_saved):
            remaining = glue_budget - used
            half_used = any(_is_half_field_drill(step["title"]) for step in steps)
            eligible = [
                drill for drill in glue_drills
                if drill["template_id"] not in used_ids
                and not (half_used and _is_half_field_drill(drill))
                and 0 < _estimate_blocks(drill.get("blocks")) <= remaining
            ]
            drill = _pick_coverage_drill(
                eligible,
                prefer=prefer,
                used=used_ids,
                station_shots=station_shots,
                soft_stations=soft_stations,
                soft_key=primary,
                miss_prefer=miss_prefer,
                remaining_budget=remaining,
                **pick_kwargs,
            )
            if drill is None:
                break
            step = _user_drill_step(drill, "Saved drill · field coverage", role="glue")
            steps.append(step)
            used_ids.add(drill["template_id"])
            used += step["estimated_shots"]
            _add_blocks_to_station_shots(station_shots, step["blocks"])

    # With saved coverage drills available, a shortfall is preferable to stacking filler.
    if glue_drills:
        pad_cap = min(pad_cap, 1)
    pad_n = 0
    struggling_stations = {
        int(target["station"]) for target in soft if (target.get("misses") or 0) > 0
    }
    vol_stations = sorted(
        range(1, 8),
        key=lambda station: (
            station not in struggling_stations,
            station_shots.get(station, 0),
        ),
    )
    while used < glue_budget - 5 and pad_n < pad_cap and not (is_taper or tech_freeze):
        pad_n += 1
        need = glue_budget - used
        if need < 8:
            break
        vst = vol_stations[(pad_n - 1) % len(vol_stations)]
        pair_kind = _pair_kind_for_station(vst, None)
        pair_cap = 6 if glue_drills else FOCUS_PAIR_MAX
        pairs = min(pair_cap, need // 2)
        # Alternate pair order so family-cap doesn't block consecutive pads
        if pad_n % 2 == 0 and pair_kind == "high_pair":
            pair_kind = "low_pair"
        elif pad_n % 2 == 0:
            pair_kind = "high_pair"
        vol_blocks = _blocks(vst, pair_kind, pairs)
        vol_step = _step(
            kind="focus_drill",
            title=f"Volume pairs · Station {vst}",
            detail=_detail_for_blocks(vol_blocks)
            + " · field glue — not soft focus · Miss → repeat",
            why=(
                "Recent misses flagged this station"
                if vst in struggling_stations
                else "This station has less coverage in the session"
            ),
            blocks=vol_blocks,
            template_id=f"{PLAN_PREFIX}volume-pairs-{vst}-{pair_kind}-{pad_n}",
            template_name=f"Plan · Volume pairs St {vst}",
            role="glue",
        )
        steps.append(vol_step)
        used += vol_step["estimated_shots"]
        _add_blocks_to_station_shots(station_shots, vol_blocks)

    if want_pressure:
        if pressure:
            used_ids.add(pressure["template_id"])
            label = (
                f"Pressure close — Clean {pressure_streak}×"
                if (light_low_pressure or late_light)
                else f"Pressure close — Clean {pressure_streak}×; miss restarts the WHOLE drill"
            )
            step = _user_drill_step(
                pressure,
                label,
                clean_run=True,
                clean_needed=pressure_streak,
                streak_default=pressure_streak,
                role="close",
            )
            # Late light days: shrink Clean multiplier if it would blow past match
            if late_light and used + step["estimated_shots"] > budget + 5:
                while (
                    int(step.get("clean_needed") or 1) > 1
                    and used + step["estimated_shots"] > budget + 5
                ):
                    step["clean_needed"] = int(step["clean_needed"]) - 1
                    per = int(step.get("shots_per_pass") or 0)
                    if per <= 0:
                        raw = next(
                            (
                                d
                                for d in user
                                if str(d.get("template_id")) == str(pressure["template_id"])
                            ),
                            None,
                        )
                        per = int(
                            (raw or {}).get("target_count")
                            or _estimate_blocks((raw or {}).get("blocks") or [])
                            or 0
                        )
                    step["estimated_shots"] = per * int(step["clean_needed"])
                    step["shots_per_pass"] = per
            steps.append(step)
            used += step["estimated_shots"]
        elif primary:
            st, kind = _target_to_kind(primary)
            # Cap synthetic closer under the day ceiling — don't pile shells after a full pad.
            day_cap = (
                HIGH_SHOTS_MAX
                if day_type == "high"
                else budget
                if late_light
                else budget + 20
                if day_type == "mid" or is_taper
                else budget + 15
            )
            room = max(0, day_cap - used)
            if light_low_pressure or late_light:
                reps = 5
            elif is_taper:
                reps = 5
            elif day_type == "high":
                reps = 10
            else:
                reps = 8
            # Shrink pairs/singles so Clean×streak fits remaining room (min 1 meaningful pass).
            while reps > 0:
                blocks = _blocks(st, kind, reps)
                per = _estimate_blocks(blocks)
                if per * pressure_streak <= room or reps <= 4:
                    break
                reps -= 1
            blocks = _blocks(st, kind, max(1, reps))
            per = _estimate_blocks(blocks)
            if per * pressure_streak > 0 and (room >= per or used < day_cap):
                steps.append(
                    _step(
                        kind="pressure",
                        title=f"Pressure · {_focus_title(primary)}",
                        detail=(
                            f"{BLOCK_KINDS[kind]['name']} · {reps}/pass · "
                            f"Clean {pressure_streak}× — miss restarts the WHOLE block "
                            f"(~{per * pressure_streak} if perfect)"
                        ),
                        why=(
                            "Light pressure on a low day — habit without frying the week"
                            if light_low_pressure
                            else "Pressure close — total restart on a miss builds match nerves"
                        ),
                        blocks=blocks,
                        template_id=f"{PLAN_PREFIX}pressure-{st}-{kind}",
                        template_name=f"Plan · Pressure St {st}",
                        clean_run=True,
                        clean_needed=pressure_streak,
                        role="close",
                    )
                )
                steps[-1]["estimated_shots"] = per * pressure_streak
                steps[-1]["shots_per_pass"] = per
                used += per * pressure_streak

    # Final glue trim if closer still pushed late light days past the match contrast band
    if late_pressure and day_type == "low" and used > budget:
        steps, used = _trim_glue_to_budget(steps, budget)

    # Mid days always 180–200 (athlete's rule beats "shortfall over filler").
    floor = MID_SHOTS_MIN
    if day_type == "mid" and not is_taper and not tech_freeze:
        if day_type == "mid" and used > MID_SHOTS_MAX:
            steps, used = _trim_glue_to_budget(steps, MID_SHOTS_MAX)
        top_n = 0
        while used < floor and top_n < 3:
            top_n += 1
            vst = min(range(1, 8), key=lambda st: station_shots.get(st, 0))
            pairs = min(FOCUS_PAIR_MAX, -(-(floor + 4 - used) // 2))
            top_blocks = _blocks(vst, _pair_kind_for_station(vst, None), pairs)
            top_step = _step(
                kind="focus_drill",
                title=f"Volume pairs · Station {vst}",
                detail=_detail_for_blocks(top_blocks)
                + " · field glue — fills the day to its planned size · Miss → repeat",
                why="This station has the least coverage today",
                blocks=top_blocks,
                template_id=f"{PLAN_PREFIX}mid-topup-{vst}-{top_n}",
                template_name=f"Plan · Volume pairs St {vst}",
                role="glue",
            )
            close_i = next(
                (i for i, st in enumerate(steps) if st.get("role") == "close"),
                len(steps),
            )
            steps.insert(close_i, top_step)
            used += top_step["estimated_shots"]
            _add_blocks_to_station_shots(station_shots, top_blocks)

    role_counts: dict[str, int] = {}
    for s in steps:
        r = s.get("role") or "other"
        role_counts[r] = role_counts.get(r, 0) + 1
    # Honest job line — don't claim soft-gap when no soft block landed
    if role_counts.get("soft"):
        if openers_cue:
            job_bits = [f"openers · soft cue ({gap_mode})"]
        else:
            job_bits = [f"soft-gap {gap_mode}"]
        if miss_profile and miss_profile != "none":
            job_bits.append(f"miss {miss_profile.replace('_', '-')}")
    elif openers_cue:
        job_bits = ["openers · no soft list"]
    elif gap_mode == "none":
        job_bits = ["no soft-gap"]
    else:
        job_bits = [f"no soft block ({gap_mode})"]
    if mid_flavor:
        job_bits.append(f"mid-{mid_flavor}")
    if middle_walk is not None:
        job_bits.append("Middle Walk")
    for key in ("soft", "transfer", "glue", "close"):
        if role_counts.get(key):
            job_bits.append(f"{key}×{role_counts[key]}")
    job_line = " · ".join(job_bits)

    return {
        "day_type": day_type,
        # Keep target honest with what the session actually builds
        "shot_target": used,
        "shot_label": shot_label_for(day_type),
        "is_lesson": False,
        "estimated_shots": used,
        "soft_gap_mode": gap_mode if role_counts.get("soft") or gap_mode == "none" else "none",
        "miss_profile": miss_profile,
        "mid_flavor": mid_flavor,
        "job_line": job_line,
        "role_counts": role_counts,
        "reason": (
            f"{day_type.capitalize()} · {shot_label_for(day_type)} shots"
            + f" · Week focus: {week_focus['title']}"
            + f" · {job_line}"
        ),
        "steps": steps,
    }



def _week_day_types(
    phase: str,
    weeks_left: float,
    *,
    has_lesson: bool,
    on_site: bool = False,
    week_index: int = 0,
) -> list[str]:
    """Sessions/week and intensity by phase.  High day is last (weekends).

    Frequency / intensity model:
    • base  4×/wk · skill density · mini-match every 3rd week
    • build 4× early → 5× late · station drills, not rounds/finals theme
    • sharpen 6×/wk · early = volume crest · late = pressure/sims (fewer shells)
    • taper   6× → 5×/wk · mostly rounds + finals + 125/dress · progressive cut
    • on-site arrive→PET: full rounds only
    • lesson days: one coach slot (empty) — coach decides
    """
    if on_site:
        # Arrive / OT / PET — full rounds only, no drill blocks
        return ["on_site", "on_site", "on_site", "on_site"]
    if phase == "taper":
        types = ["taper"] * (5 if weeks_left <= 1 else 6)
    elif phase == "sharpen":
        # Waved 6×: early = volume crest; late = pressure over shells
        if weeks_left > 3.0:
            types = ["mid", "mid", "high", "low", "match", "high"]
        else:
            # Last week before taper: still a full week (athlete can shoot more)
            types = ["mid", "mid", "low", "match", "mid", "high"]
    elif phase == "build" and weeks_left <= 7:
        types = ["low", "mid", "mid", "mid", "high"]
    elif phase == "build":
        types = ["low", "mid", "mid", "high"]
    else:
        # Base: 4× — enough density for soft focus without daily grind
        types = ["low", "mid", "mid", "high"]
    # Multi-day lessons merged by calendar in build_week_plan / _path_weeks.
    _ = has_lesson
    # Match / mini-match: every week in build+; every 3rd week in base
    want_match = phase in ("build", "sharpen", "taper") or (
        phase == "base" and week_index % 3 == 2
    )
    if want_match and "match" not in types and "dual_peak" not in types:
        placed = False
        for i, t in enumerate(types):
            if t == "mid":
                types[i] = "match"
                placed = True
                break
        if not placed and phase == "taper" and len(types) >= 2:
            types[min(1, len(types) - 1)] = "match"
    # Taper only: upgrade match → Qual→Final dual-peak (sharpen keeps scored match)
    if phase == "taper":
        for i, t in enumerate(types):
            if t == "match":
                types[i] = "dual_peak"
                break
    return types


def build_week_plan(
    shots: list[dict[str, Any]],
    templates: list[dict[str, Any]],
    *,
    week_start: date,
    today: date,
    target: date,
    lesson_start: date,
    lesson_end: date,
    week_index: int,
    volume_scale: float = 1.0,
    completed_count: int = 0,
    coach_notes: str = "",
    week_used_ids: set[str] | None = None,
    consider_names: tuple[str, ...] = (),
    makeup_shots: int = 0,
    makeup_exclude_slots: set[int] | None = None,
    short_high: bool = False,
) -> dict[str, Any]:
    week_end = week_start + timedelta(days=6)
    mid = week_start + timedelta(days=3)
    peak = effective_peak_date(target)  # qualification morning
    arrival = arrival_date(target)
    site_start = on_site_start_date(target)
    pet = pet_date(target)
    wl = weeks_until(mid, peak)
    wl_display = weeks_until(mid, target)
    phase = phase_for_weeks(wl)
    has_lesson = not (week_end < lesson_start or week_start > lesson_end)
    # On-site training starts the morning after night arrival, through PET
    on_site = week_end >= site_start and week_start < peak
    # Soft from shots; coach notes (not daily session notes) can steer
    soft = _bias_soft_from_notes(_soft_targets(shots), [coach_notes] if coach_notes else [])
    soft = _soft_for_phase(soft, phase)
    reverse_soft = _reverse_is_soft(shots)
    # Hold soft focus from lesson week through late sharpen (no force-rotate)
    soft_freeze = (
        phase == "sharpen"
        and week_end >= lesson_end
        and wl > 2.0
    )
    focus = week_focus_for(
        soft,
        phase=phase,
        week_index=week_index,
        reverse_soft=reverse_soft,
        soft_freeze=soft_freeze,
    )
    if coach_notes.strip() and phase != "taper":
        focus = {
            **focus,
            "idea": (
                f"{focus.get('idea', '')} "
                "Coach notes in play — soft list biased toward what coach flagged."
            ).strip(),
            "coach_notes_applied": True,
        }
    # After 3 completed days: rebuild soft + week focus from THIS week's shots only.
    soft_pivoted = False
    if completed_count >= 3 and phase != "taper":
        week_shots = _shots_since(shots, week_start)
        if len(week_shots) >= 25:
            soft = _bias_soft_from_notes(
                _soft_targets(week_shots), [coach_notes] if coach_notes else []
            )
            soft = _soft_for_phase(soft, phase)
            reverse_soft = _reverse_is_soft(week_shots)
            focus = week_focus_for(
                soft,
                phase=phase,
                week_index=week_index,
                reverse_soft=reverse_soft,
                soft_freeze=soft_freeze,
            )
            soft_pivoted = True
            focus = {
                **focus,
                "idea": (
                    f"{focus.get('idea', '')} "
                    "Pivoted after day 3 — soft list rebuilt from this week's cold + drills; "
                    "remaining days follow the new focus."
                ).strip(),
                "reassessed": True,
                "pivoted": True,
            }
        else:
            focus = {
                **focus,
                "idea": (
                    f"{focus.get('idea', '')} "
                    "Day 3 done — not enough this-week shots yet to pivot soft; "
                    "keeping prior focus until more cold/drills land."
                ).strip(),
                "reassessed": True,
                "pivoted": False,
            }
    day_types = _week_day_types(
        phase,
        wl,
        has_lesson=has_lesson,
        on_site=on_site,
        week_index=week_index,
    )
    day_types = _post_break_ramp_types(
        day_types,
        week_start=week_start,
        phase=phase,
        weeks_left=wl,
        has_lesson=False,
        on_site=on_site,
        week_index=week_index,
    )
    avail_cap, avail_note = _availability_for_week(week_start)
    # Flanking weeks: add sessions + shell volume to balance short/blackout weeks
    comp_extra, comp_vol, comp_note = _compensation_for_week(week_start)
    if not on_site and comp_extra > 0:
        day_types = _add_compensation_days(day_types, comp_extra)
    # No high-volume days inside the final ~72h before arrival (travel).
    if not on_site and (
        (arrival - week_end).days <= LAST_HARD_BEFORE_ARRIVAL_DAYS
        or (arrival - week_start).days <= LAST_HARD_BEFORE_ARRIVAL_DAYS
    ):
        day_types = [
            ("mid" if d == "high" else d) for d in day_types
        ]
    # Calendar map: free days + lesson coaches, then return-day / post-lesson easy
    if on_site:
        schedule = [
            (week_start + timedelta(days=i), t) for i, t in enumerate(day_types)
        ]
    else:
        schedule = _schedule_week_days(
            day_types, week_start, lesson_start, lesson_end
        )
        schedule = _apply_return_and_lesson_recovery(
            schedule, lesson_end=lesson_end
        )
    day_types = [t for _, t in schedule]

    lesson_scale, lesson_note = lesson_home_scale(
        week_start, lesson_start, lesson_end
    )
    return_scale, return_note = _return_from_break_scale(week_start)
    peak_scale, peak_note = _peak_load_scale(phase, wl)
    scale = min(volume_scale, lesson_scale, return_scale, peak_scale)
    # Only bump volume when we're not already in an RPE / ammo / lesson / return / peak cut
    if (
        comp_vol > 1.0
        and volume_scale >= 0.999
        and lesson_scale >= 0.999
        and return_scale >= 0.999
        and peak_scale >= 0.999
    ):
        scale = scale * comp_vol
    if lesson_note:
        avail_note = f"{avail_note} · {lesson_note}" if avail_note else lesson_note
    if return_note:
        avail_note = f"{avail_note} · {return_note}" if avail_note else return_note
    if peak_note:
        avail_note = f"{avail_note} · {peak_note}" if avail_note else peak_note
    if comp_note:
        avail_note = f"{avail_note} · {comp_note}" if avail_note else comp_note
    days_to_peak = max(0, (peak - mid).days)
    days_to_arrival = max(0, (arrival - mid).days)
    # Full 125 qual sim — taper week only (not during sharpen drill block)
    if (
        not on_site
        and phase == "taper"
        and QUAL_125_ARRIVAL_MIN_DAYS
        <= days_to_arrival
        <= QUAL_125_ARRIVAL_MAX_DAYS
    ):
        placed_qual = False
        for i in range(len(day_types) - 1, -1, -1):
            if day_types[i] == "high":
                day_types[i] = "qual_125"
                placed_qual = True
                break
        if not placed_qual:
            for prefer in ("match", "dual_peak", "mid", "taper"):
                for i, t in enumerate(day_types):
                    if t == prefer:
                        day_types[i] = "qual_125"
                        placed_qual = True
                        break
                if placed_qual:
                    break
        if len(schedule) == len(day_types):
            schedule = [(d, t) for (d, _), t in zip(schedule, day_types)]
    # Dress rehearsal ~5 days before PET, then remaining days stay short
    dress_date: date | None = None
    if not on_site and phase == "taper":
        dress_target = pet - timedelta(days=DRESS_BEFORE_PET_DAYS)
        best_i: int | None = None
        best_dist = 999
        for i, (d, t) in enumerate(schedule):
            if t in ("coach", "qual_125"):
                continue
            # Window: 3–7 days before PET
            if d > pet - timedelta(days=3) or d < pet - timedelta(days=7):
                continue
            dist = abs((d - dress_target).days)
            # Prefer later in week (closer to meet) when tied
            score = dist * 10 - i
            if best_i is None or score < best_dist:
                best_dist = score
                best_i = i
        if best_i is not None:
            day_types = [t for _, t in schedule]
            day_types[best_i] = "dress"
            schedule = [(d, t) for (d, _), t in zip(schedule, day_types)]
            dress_date = schedule[best_i][0]
    # Keep schedule dates aligned after qual/dress type swaps
    if len(schedule) == len(day_types):
        schedule = [(d, t) for (d, _), t in zip(schedule, day_types)]
    else:
        schedule = [
            (week_start + timedelta(days=min(i, 6)), t)
            for i, t in enumerate(day_types)
        ]
        if dress_date is None:
            dress_date = next((d for d, t in schedule if t == "dress"), None)
    # Last home days before travel/qual — on-site usually starts at arrival, so freeze
    # covers the final home window (≈ arrival prep + last 5d before qual).
    tech_freeze_week = (not on_site) and days_to_peak <= (
        TRAVEL_PREP_DAYS + TECH_FREEZE_DAYS
    )

    # Makeup → mid/low only (never pile onto high / match / qual / dress)
    makeup_by_slot: dict[int, int] = {}
    exclude = set(makeup_exclude_slots or ())
    if int(makeup_shots or 0) > 0:
        recipients = [
            i + 1
            for i, t in enumerate(day_types)
            if t in ("low", "mid") and (i + 1) not in exclude
        ][:3]
        if recipients:
            each = int(makeup_shots) // len(recipients)
            rem = int(makeup_shots) % len(recipients)
            for j, slot_n in enumerate(recipients):
                makeup_by_slot[slot_n] = each + (1 if j < rem else 0)

    # One 50-target round a week from January: the high day, else a mid that
    # isn't the day before a lesson.
    fifty_slot: int | None = None
    if not on_site and phase in ("build", "sharpen") and week_end >= FIFTY_ROUND_FROM:
        coach_days = {d for d, t in schedule if t == "coach"}
        cands = [
            (i, d, t)
            for i, (d, t) in enumerate(schedule)
            if d >= FIFTY_ROUND_FROM and d != RETURN_DAY and t in ("high", "mid")
        ]
        for want in ("high", "mid"):
            pick = next(
                (
                    i
                    for i, d, t in cands
                    if t == want and (d + timedelta(days=1)) not in coach_days
                ),
                None,
            )
            if pick is not None:
                fifty_slot = pick
                break

    this_monday = monday_of(today)
    days: list[dict[str, Any]] = []
    for i, (day_date, dtype) in enumerate(schedule):
        is_lesson = dtype == "coach"
        day_scale = 1.0 if is_lesson or dtype == "on_site" else scale
        if day_date in FIXED_DAY_TYPES and not is_lesson:
            # Athlete-set full days: no lesson-week / return-week trim
            day_scale = min(volume_scale, peak_scale)
        elif day_date == RETURN_DAY and not is_lesson:
            day_scale = day_scale * RETURN_DAY_SCALE
        # After dress rehearsal: go short (research: sim then light)
        if (
            dress_date is not None
            and day_date > dress_date
            and dtype in ("taper", "match", "dual_peak")
            and not is_lesson
        ):
            day_scale = day_scale * POST_DRESS_VOLUME_SCALE
        slot_n = i + 1
        extra = int(makeup_by_slot.get(slot_n) or 0)
        makeup_note = None
        if extra > 0 and not is_lesson and dtype != "on_site":
            base_tgt = max(1, shot_target_for(dtype, scale=1.0))
            day_scale = day_scale * ((base_tgt + extra) / base_tgt)
            makeup_note = (
                f"+{extra} makeup shells (mid/low only — never on high/match)"
            )
        freeze = tech_freeze_week and dtype not in (
            "coach",
            "on_site",
            "dual_peak",
            "dress",
            "match",
            "qual_125",
        )
        session = build_day_session(
            shots,
            templates,
            phase=phase,
            day_type=dtype,
            is_lesson=is_lesson,
            week_focus=focus,
            soft=soft,
            reverse_soft=reverse_soft,
            day_slot=i,
            volume_scale=day_scale,
            days_to_peak=days_to_peak,
            tech_freeze=freeze,
            soft_maintain=soft_freeze,
            week_used_ids=week_used_ids,
            consider_names=consider_names,
            session_date=day_date,
            short_high=bool(short_high),
            fifty_rule=week_index if i == fifty_slot else None,
        )
        # Track picks so later days in the same build stay diverse
        if week_used_ids is not None:
            for s in session.get("steps") or []:
                tid = s.get("template_id")
                if tid and not str(tid).startswith(PLAN_PREFIX):
                    week_used_ids.add(str(tid))
        day_hint = (
            "Coach lesson — log shells + themes + takeaways (not shot-by-shot)"
            if dtype == "coach"
            else "On-site · open training / PET — full rounds only"
            if dtype == "on_site"
            else (
                f"Dress rehearsal (~{DRESS_BEFORE_PET_DAYS}d before PET) — "
                "125 qual → ~2h break → finals ladder · then go short"
            )
            if dtype == "dress"
            else "Full qualification — 5 scored rounds (125 targets)"
            if dtype == "qual_125"
            else "Dual-peak — Qual rounds → break → Finals ladder"
            if dtype == "dual_peak"
            else (
                "Match day — solo · 5 rounds (125) → break → finals · "
                "no re-shoots · no soft focus · say your target score before round 1"
                + (
                    f" · {session.get('job_line')}"
                    if session.get("job_line")
                    else ""
                )
            )
            if dtype == "match"
            else "Taper — mostly rounds + finals ladder"
            if dtype == "taper"
            else "Heavy day — plan this for the weekend"
            if dtype == "high"
            else "Moderate — settle, soft focus, mental end"
            if dtype == "mid"
            else "Light — settle, soft focus, light Clean end"
        )
        if session.get("job_line") and dtype not in ("match", "coach", "on_site"):
            day_hint += f" · {session['job_line']}"
        if freeze:
            day_hint += " · TECH FREEZE (no new technique)"
        if day_date == RETURN_DAY and dtype != "coach":
            day_hint = (
                "RETURN DAY — short · competition choke · ISSF targets only "
                "(no variation experiments) · " + day_hint
            )
        elif day_date == lesson_end + timedelta(days=1) and dtype == "low":
            day_hint = "Post-lesson easy day — " + day_hint
        if dtype not in ("coach", "on_site") and avail_note:
            day_hint += f" · {avail_note}"
        if makeup_note:
            day_hint += f" · {makeup_note}"
        if short_high and dtype == "high":
            day_hint += " · Short high (glue trimmed)"
        setup = _day_range_setup(
            week_start,
            week_index=week_index,
            day_slot=i,
            day_type=dtype,
            on_site=on_site,
            day_date=day_date,
            phase=phase,
            weeks_left=wl,
        )
        if dtype not in ("coach", "on_site"):
            day_hint = f"{setup['summary']} · {day_hint}"
            setup_step = _step(
                kind="setup",
                title="Range SETUP — set once",
                detail=(
                    f"Choke: {setup['choke']['title']} — {setup['choke']['detail']} "
                    f"Targets: {setup['targets']['title']} — {setup['targets']['detail']}"
                ),
                why="Whole-day setup. Do not change chokes or target machines mid-session.",
            )
            steps = list(session.get("steps") or [])
            if steps and "ba duan" in (steps[0].get("title") or "").lower():
                session["steps"] = [steps[0], setup_step, *steps[1:]]
            elif steps and steps[0].get("kind") == "mobility":
                session["steps"] = [steps[0], setup_step, *steps[1:]]
            else:
                session["steps"] = [setup_step, *steps]
        label = f"Day {i + 1}"
        days.append(
            {
                "slot": i + 1,
                "label": label,
                "date": day_date.isoformat(),
                "note": day_hint,
                "setup": setup if dtype not in ("coach", "on_site") else None,
                "day_type": dtype,
                "shot_label": session["shot_label"],
                "shot_target": session["shot_target"],
                "is_lesson": is_lesson,
                "session": session,
            }
        )

    weekly_volume = sum(d["session"]["estimated_shots"] for d in days)
    day_labels = " / ".join(str(i + 1) for i in range(len(day_types)))

    display_phase = "on_site" if on_site else phase
    if on_site:
        phase_goal = (
            f"On-site · arrive {arrival.isoformat()} night → train from "
            f"{site_start.isoformat()} → PET {pet.isoformat()} — "
            "full rounds only. "
            f"Qualification {peak.isoformat()}: stretch, then first live shell is the scored round."
        )
    else:
        phase_goal = PHASE_GOALS[phase]
    week_choke = _choke_for_week(week_start, on_site=on_site)
    rest_bits = [
        f"Day {day_labels} — Complete a day to rebuild remaining days",
        "after each completed day, tomorrow's card shows a one-line evidence note (observation only)",
        "after day 3 soft focus can pivot from this week's shots",
        f"Choke for upcoming sessions: {week_choke['title']}",
        "6× weeks are waved (easy day inside the week) · makeup → mid/low only",
    ]
    if soft_freeze:
        rest_bits.append(
            "Soft-gap maintain after lesson — hold primary under pressure (no grind)"
        )
    if phase == "sharpen" and wl <= ISSF_LOCK_WEEKS_LEFT:
        rest_bits.append("ISSF targets locked all week (pre-taper)")
    if avail_note:
        rest_bits.append(avail_note)
    return {
        "week_start": week_start.isoformat(),
        "week_end": week_end.isoformat(),
        "label": f"{week_start.month}/{week_start.day}–{week_end.month}/{week_end.day}",
        "is_current": week_start <= today <= week_end,
        "phase": display_phase,
        "phase_goal": phase_goal,
        "weeks_left": round(max(0.0, wl_display), 1),
        "has_lesson": has_lesson,
        "on_site": on_site,
        "focus": focus,
        "soft": soft,
        "days": days,
        "shoot_days": len(days),
        "weekly_volume": weekly_volume,
        "rest_note": "; ".join(rest_bits),
        "availability_note": avail_note,
        "soft_reassessed": bool(completed_count >= 3 and phase != "taper"),
        "soft_pivoted": soft_pivoted,
        "qualification_date": peak.isoformat(),
        "pet_date": pet.isoformat(),
        "arrival_date": arrival.isoformat(),
        "on_site_start": site_start.isoformat(),
        "tech_freeze": tech_freeze_week,
        "choke_week": week_choke,
    }


def _path_weeks(
    today: date,
    target: date,
    lesson_start: date,
    lesson_end: date,
) -> list[dict[str, Any]]:
    peak = effective_peak_date(target)
    arrival = arrival_date(target)
    start = monday_of(today)
    end = monday_of(target)
    weeks: list[dict[str, Any]] = []
    cur = start
    while cur <= end:
        week_end = cur + timedelta(days=6)
        mid = cur + timedelta(days=3)
        wl = weeks_until(mid, peak)
        wl_display = weeks_until(mid, target)
        phase = phase_for_weeks(wl)
        has_lesson = not (week_end < lesson_start or cur > lesson_end)
        site_start = on_site_start_date(target)
        on_site = week_end >= site_start and cur < peak
        idx = _stable_week_index(cur)
        day_types = _week_day_types(
            phase, wl, has_lesson=has_lesson, on_site=on_site, week_index=idx
        )
        day_types = _post_break_ramp_types(
            day_types,
            week_start=cur,
            phase=phase,
            weeks_left=wl,
            has_lesson=False,
            on_site=on_site,
            week_index=idx,
        )
        comp_extra, comp_vol, comp_note = _compensation_for_week(cur)
        if not on_site and comp_extra > 0:
            day_types = _add_compensation_days(day_types, comp_extra)
        if on_site:
            n_sessions = len(day_types)
        else:
            sched = _schedule_week_days(
                day_types, cur, lesson_start, lesson_end
            )
            sched = _apply_return_and_lesson_recovery(
                sched, lesson_end=lesson_end
            )
            n_sessions = len(sched)
        weeks.append(
            {
                "week_start": cur.isoformat(),
                "week_end": week_end.isoformat(),
                "label": f"{cur.month}/{cur.day}",
                "phase": "on_site" if on_site else phase,
                "is_current": cur <= today <= week_end,
                "is_next": cur == start + timedelta(days=7),
                "has_lesson": has_lesson,
                "on_site": on_site,
                "weeks_left": round(wl_display, 1),
                "week_index": idx,
                "sessions": n_sessions,
            }
        )
        cur += timedelta(days=7)
    return weeks


SAVED_SCHEDULE_KINDS = ("training", "mid", "match", "low", "high", "taper", "coach", "on_site", "dual_peak", "dress", "qual_125")


def _append_saved_schedule_slots(
    days: list[dict[str, Any]], saved: dict[int, dict[str, Any]],
) -> None:
    """Show explicitly saved calendar slots beyond the generated week."""
    existing_slots = {day["slot"] for day in days}
    for slot, status in sorted(saved.items()):
        if slot in existing_slots or status.get("skipped") or not status.get("session_json"):
            continue
        try:
            session = json.loads(status["session_json"])
        except (TypeError, json.JSONDecodeError):
            continue
        if (
            isinstance(session, dict)
            and session.get("schedule_kind") in SAVED_SCHEDULE_KINDS
            and session.get("steps")
        ):
            days.append({
                "slot": slot,
                "label": f"Day {slot}",
                "day_type": session["schedule_kind"],
                "shot_target": session.get("shot_target", 0),
                "session": session,
            })


def build_training_plan(
    conn: sqlite3.Connection,
    today: date | None = None,
) -> dict[str, Any]:
    from skeet_tracker.api_data import readiness_payload
    from skeet_tracker.planner_flow import attach_planner_flow, build_weekly_recap

    settings = get_plan_settings(conn)
    ammo_remaining = settings["ammo_remaining"]
    today = today or date.today()
    target = date.fromisoformat(settings["target_date"])
    lesson_start = date.fromisoformat(settings["lesson_start"])
    lesson_end = date.fromisoformat(settings["lesson_end"])
    shots = _rows(fetch_all_shots(conn))
    templates = list_templates(conn)

    peak = effective_peak_date(target)
    # Peak #1 done → real break → plan May later (no auto rebuild in this plan).
    if today > peak:
        monday = monday_of(today)
        recap = build_weekly_recap(
            {
                "week_start": monday.isoformat(),
                "week_end": (monday + timedelta(days=6)).isoformat(),
            },
            shots,
            today=today,
            skipped_slots=set(),
        )
        next_comp_start = settings.get("next_comp_start") or DEFAULT_NEXT_COMP_START
        next_comp_end = settings.get("next_comp_end") or DEFAULT_NEXT_COMP_END
        break_note_until = peak + timedelta(days=POST_PEAK_BREAK_NOTE_DAYS)
        early_break = today <= break_note_until
        phase_goal = (
            "Peak #1 (Feb) done — take a real break. "
            f"May window on the calendar ({next_comp_start}–{next_comp_end}) — "
            "plan that block later when you're ready; no sessions prescribed now."
        )
        focus_idea = (
            "Time off after Peak #1. No shell stacks, no May rebuild yet. "
            "Come back and set the next target when you want to plan May."
            if early_break
            else (
                "Break after Peak #1. When you're ready for May, set the next "
                f"target ({next_comp_start}–{next_comp_end}) and rebuild from there."
            )
        )
        return {
            "target_date": settings["target_date"],
            "lesson_start": settings["lesson_start"],
            "lesson_end": settings["lesson_end"],
            "coach_notes": settings.get("coach_notes") or "",
            "ammo_remaining": ammo_remaining,
            "ammo_projected_spend": 0,
            "planner_prefs": prefs,
            "coach_question": prefs.get("open_coach_question"),
            "approved_block": approved,
            "block_approved": bool(approved),
            "next_comp_start": next_comp_start,
            "next_comp_end": next_comp_end,
            "today": today.isoformat(),
            "weeks_left": 0,
            "phase": "break",
            "phase_goal": phase_goal,
            "weeks": [],
            "sessions_per_week": 0,
            "weekly_volume": 0,
            "volume_scale": 1.0,
            "load_alert": None,
            "weekly_recap": recap,
            "peaking_model": (
                f"Peak #1 complete ({peak.isoformat()}). "
                "Real break — plan May later. "
                f"Calendar note only: {next_comp_start}–{next_comp_end}."
            ),
            "this_week": {
                "week_start": monday_of(today).isoformat(),
                "week_end": (monday_of(today) + timedelta(days=6)).isoformat(),
                "label": "Break",
                "is_current": True,
                "phase": "break",
                "phase_goal": phase_goal,
                "focus": {
                    "id": "break",
                    "title": "Break after Peak #1",
                    "idea": focus_idea,
                },
                "days": [],
                "shoot_days": 0,
                "weekly_volume": 0,
                "rest_note": "Break — plan May later",
            },
            "active_week": None,
            "user_drills": [],
        }

    path_est = estimate_path_shot_targets(
        today=today,
        target=target,
        lesson_start=lesson_start,
        lesson_end=lesson_end,
    )
    path_need = int(path_est.get("total") or 0)
    # Budget against expected fill (sessions often land a bit over target).
    path_budget_need = int(round(path_need * AMMO_FILL_BUFFER))
    ammo_scale = 1.0
    if path_budget_need > 0 and ammo_remaining < path_budget_need:
        ammo_scale = max(0.5, ammo_remaining / path_budget_need)
    volume_scale = ammo_scale
    load_alert = None
    ammo_alert = None
    projected_spend = (
        int(round(path_budget_need * ammo_scale)) if path_budget_need else 0
    )
    if ammo_scale < 0.999:
        ammo_alert = (
            f"Home training sized to your {ammo_remaining:,} shells "
            f"(~{projected_spend:,} planned · {ammo_scale:.0%} of full volume). "
            "Lesson + on-site ammo is separate and not counted."
        )
        load_alert = ammo_alert
    try:
        ready = readiness_payload(conn, today=today)
        acwr = ready.get("acwr")
        if isinstance(acwr, (int, float)) and (acwr < 0.8 or acwr > 1.5):
            tip = f"ACWR {acwr:.2f} · Review recent load and recovery with your coach."
            load_alert = f"{load_alert} {tip}".strip() if load_alert else tip
    except Exception:
        pass

    this_monday = monday_of(today)
    path = _path_weeks(today, target, lesson_start, lesson_end)
    # Merge shell targets onto path weeks for the Plan chart (#19)
    est_by_week = {
        w.get("week_start"): w for w in (path_est.get("weeks") or []) if w.get("week_start")
    }
    for w in path:
        est = est_by_week.get(w.get("week_start"))
        if est:
            shells = int(round(int(est.get("shot_targets") or 0) * ammo_scale))
            w["shot_targets"] = shells
            w["day_types"] = list(est.get("day_types") or [])
        else:
            w["shot_targets"] = 0 if w.get("on_site") else None
        avail_cap, avail_note = _availability_for_week(
            date.fromisoformat(w["week_start"])
        )
        w["availability_cap"] = avail_cap
        w["availability_note"] = avail_note
        w["is_blackout"] = avail_cap == 0
    this_idx = next(
        (w["week_index"] for w in path if w["week_start"] == this_monday.isoformat()),
        0,
    )
    prefs_early = settings.get("planner_prefs") or dict(DEFAULT_PLANNER_PREFS)
    short_high_days = bool(prefs_early.get("short_high_days"))

    logged = fetch_plan_sessions(conn, this_monday.isoformat())
    # Session RPE (how hard days felt) — softens volume if recent days were cooked
    recent_rpe = [
        int(s["rpe"])
        for s in logged.values()
        if s.get("completed") and isinstance(s.get("rpe"), int)
    ]
    if len(recent_rpe) >= 2:
        avg_rpe = sum(recent_rpe) / len(recent_rpe)
        if avg_rpe >= 8.0 and volume_scale > HIGH_RPE_VOLUME_SCALE:
            volume_scale = HIGH_RPE_VOLUME_SCALE
            tip = (
                f"Recent session RPE avg {avg_rpe:.1f}/10 — volumes eased "
                "(hard days count even when shell count looks normal)."
            )
            load_alert = f"{load_alert} {tip}".strip() if load_alert else tip
    completed_count = sum(
        1 for s in logged.values() if s.get("completed") and not s.get("skipped")
    )
    # Diversity: templates already used on completed/edited days this week
    week_used_ids: set[str] = set()
    for status in logged.values():
        if status.get("skipped"):
            continue
        snap = status.get("session_json")
        if not snap:
            continue
        try:
            frozen = json.loads(snap)
        except (TypeError, json.JSONDecodeError):
            continue
        for s in (frozen or {}).get("steps") or []:
            tid = s.get("template_id")
            if tid and not str(tid).startswith(PLAN_PREFIX):
                week_used_ids.add(str(tid))
    # Drills you logged this week — plan should consider them
    consider: list[str] = []
    seen_c: set[str] = set()
    for s in _shots_since(shots, this_monday):
        name = (s.get("drill_name") or "").strip().lower()
        if name and name not in seen_c and name not in ("issf 25", "issf final"):
            seen_c.add(name)
            consider.append(name)
    consider_names = tuple(consider[:8])

    makeup_shots = 0
    makeup_exclude: set[int] = set()
    if (settings.get("makeup_week_start") or "") == this_monday.isoformat():
        makeup_shots = max(0, int(settings.get("makeup_shots") or 0))
    for slot, st in logged.items():
        if st.get("completed") or st.get("skipped"):
            makeup_exclude.add(int(slot))
        # Cut-short day already pinned — don't pour makeup back onto it
        elif st.get("session_json"):
            makeup_exclude.add(int(slot))

    this_week = build_week_plan(
        shots,
        templates,
        week_start=this_monday,
        today=today,
        target=target,
        lesson_start=lesson_start,
        lesson_end=lesson_end,
        week_index=this_idx,
        volume_scale=volume_scale,
        completed_count=completed_count,
        coach_notes=settings.get("coach_notes") or "",
        week_used_ids=week_used_ids,
        consider_names=consider_names,
        makeup_shots=makeup_shots,
        makeup_exclude_slots=makeup_exclude,
        short_high=short_high_days,
    )

    _append_saved_schedule_slots(this_week["days"], logged)
    for day in this_week["days"]:
        status = logged.get(day["slot"], {})
        day["skipped"] = bool(status.get("skipped"))
        day["completed"] = bool(status.get("completed")) and not day["skipped"]
        day["session_notes"] = status.get("notes") or ""
        day["review"] = status.get("review") or {}
        day["completed_at"] = status.get("completed_at")
        day["rpe"] = status.get("rpe")
        day["frozen"] = False
        day["edited"] = False
        day["locked"] = False
        day["date_override"] = None
        # Week queue: ignore legacy date_override for display / ordering
        # Completed = freeze; incomplete + session_json = pinned (edits or auto-lock)
        snap = status.get("session_json")
        if snap and not day["skipped"]:
            try:
                frozen = json.loads(snap)
                if isinstance(frozen, dict) and frozen.get("steps"):
                    day["session"] = frozen
                    day["shot_target"] = frozen.get("shot_target", day["shot_target"])
                    if day["completed"]:
                        day["frozen"] = True
                    else:
                        day["edited"] = True
                        day["locked"] = True
            except (TypeError, json.JSONDecodeError):
                pass

    # Drop skipped days (off / travel) — remaining slots keep their labels (e.g. Day 4).
    this_week["days"] = [d for d in this_week["days"] if not d.get("skipped")]
    # Week queue order by slot — not calendar date
    this_week["days"].sort(key=lambda d: int(d.get("slot") or 0))
    this_week["shoot_days"] = len(this_week["days"])

    from skeet_tracker.ingest import count_rounds_for_plan_week

    linked_this = count_rounds_for_plan_week(conn, this_monday.isoformat())
    for day in this_week["days"]:
        day["linked_rounds"] = int(linked_this.get(int(day.get("slot") or 0), 0))

    # Upcoming days stay open until Start (UI pins a draft) or you edit steps.
    # Do not auto-lock on Plan load — that froze Day 3 before it was begun.

    this_week["weekly_volume"] = sum(
        d["session"]["estimated_shots"] for d in this_week["days"]
    )

    # Next week preview (drafts + generated) — read-only in UI until that Monday
    next_monday = this_monday + timedelta(days=7)
    next_idx = next(
        (w["week_index"] for w in path if w["week_start"] == next_monday.isoformat()),
        this_idx + 1,
    )
    next_week: dict[str, Any] | None = None
    if next_monday <= target:
        next_week = build_week_plan(
            shots,
            templates,
            week_start=next_monday,
            today=next_monday,
            target=target,
            lesson_start=lesson_start,
            lesson_end=lesson_end,
            week_index=next_idx,
            volume_scale=volume_scale,
            completed_count=0,
            coach_notes=settings.get("coach_notes") or "",
            week_used_ids=set(),
            consider_names=(),
            short_high=short_high_days,
        )
        next_logged = fetch_plan_sessions(conn, next_monday.isoformat())
        _append_saved_schedule_slots(next_week["days"], next_logged)
        for day in next_week["days"]:
            status = next_logged.get(day["slot"], {})
            day["completed"] = bool(status.get("completed"))
            day["session_notes"] = status.get("notes") or ""
            day["review"] = status.get("review") or {}
            day["completed_at"] = status.get("completed_at")
            day["rpe"] = status.get("rpe")
            day["skipped"] = bool(status.get("skipped"))
            day["frozen"] = False
            day["edited"] = False
            day["locked"] = False
            day["preview"] = True
            snap = status.get("session_json")
            if snap:
                try:
                    frozen = json.loads(snap)
                    if isinstance(frozen, dict) and frozen.get("steps"):
                        day["session"] = frozen
                        day["shot_target"] = frozen.get("shot_target", day["shot_target"])
                        day["edited"] = not day["completed"]
                        day["locked"] = not day["completed"]
                        day["frozen"] = bool(day["completed"])
                except (TypeError, json.JSONDecodeError):
                    pass
        next_week["shoot_days"] = sum(not day.get("skipped") for day in next_week["days"])
        next_week["weekly_volume"] = sum(
            d["session"]["estimated_shots"] for d in next_week["days"]
        )
        next_week["is_preview"] = True
        linked_next = count_rounds_for_plan_week(conn, next_monday.isoformat())
        for day in next_week["days"]:
            day["linked_rounds"] = int(
                linked_next.get(int(day.get("slot") or 0), 0)
            )

    from skeet_tracker.session_evidence import attach_evidence_to_days, primary_template_id

    # Include completed sessions from earlier weeks in the effort comparison.
    evidence_days = []
    rpe_history = []
    previous_week = (this_monday - timedelta(days=7)).isoformat()
    rows = conn.execute(
        """
        SELECT week_start, day_slot, completed_at, session_json, rpe
        FROM plan_sessions
        WHERE completed = 1 AND skipped = 0 AND week_start <= ?
          AND (rpe IS NOT NULL OR week_start = ?)
        ORDER BY completed_at, week_start, day_slot
        """,
        (next_monday.isoformat(), previous_week),
    )
    for row in rows:
        try:
            snapshot = json.loads(row["session_json"] or "{}")
        except (TypeError, json.JSONDecodeError):
            snapshot = {}
        if not isinstance(snapshot, dict):
            snapshot = {}
        entry = {
            "week_start": row["week_start"],
            "slot": row["day_slot"],
            "completed_at": row["completed_at"],
            "completed": True,
            "rpe": row["rpe"],
            "session": snapshot,
        }
        if row["rpe"] is not None:
            rpe_history.append({**entry, "template_id": primary_template_id(snapshot)})
        if row["week_start"] == previous_week:
            evidence_days.append(entry)

    for week in (this_week, next_week):
        if week:
            for day in week["days"]:
                day["week_start"] = week["week_start"]
                schedule_kind = day["session"].get("schedule_kind")
                if schedule_kind in SAVED_SCHEDULE_KINDS:
                    display = day["session"].get("schedule_display")
                    if not isinstance(display, dict):
                        display = {}
                    day.update(
                        day_type=schedule_kind,
                        shot_label=day["session"].get("shot_label", ""),
                        setup=display.get("setup"),
                        note=display.get("note") or "",
                    )
                evidence_days.append(day)

    attach_evidence_to_days(evidence_days, shots, today=today, rpe_history=rpe_history)

    next_comp_start = settings.get("next_comp_start") or DEFAULT_NEXT_COMP_START
    next_comp_end = settings.get("next_comp_end") or DEFAULT_NEXT_COMP_END
    prefs = dict(settings.get("planner_prefs") or dict(DEFAULT_PLANNER_PREFS))
    soft_for_snap = list(this_week.get("soft") or []) or _soft_targets(shots)
    snaps_before = {
        s.get("id")
        for s in (prefs.get("meet_snapshots") or [])
        if isinstance(s, dict) and s.get("id")
    }
    meet_snap = ensure_meet_form_snapshot(
        prefs,
        this_week=this_week,
        soft=soft_for_snap,
        today=today,
    )
    meet_review = meet_snapshot_review(
        prefs, this_week=this_week, soft=soft_for_snap
    )
    # Persist new form photo if we just locked one
    if meet_snap and meet_snap.get("id") not in snaps_before:
        save_planner_prefs(conn, {"meet_snapshots": prefs.get("meet_snapshots")})
    return_check = return_checklist_payload(today)
    from skeet_tracker.plan_block import apply_approved_block_to_week, block_for_week

    approved = block_for_week(prefs, this_week.get("week_start") or "")
    apply_approved_block_to_week(this_week, approved)
    plan_out = {
        "target_date": settings["target_date"],
        "lesson_start": settings["lesson_start"],
        "lesson_end": settings["lesson_end"],
        "coach_notes": settings.get("coach_notes") or "",
        "planner_prefs": prefs,
        "coach_question": prefs.get("open_coach_question"),
        "approved_block": approved,
        "block_approved": bool(approved),
        "next_comp_start": next_comp_start,
        "next_comp_end": next_comp_end,
        "today": today.isoformat(),
        "weeks_left": round(max(0.0, weeks_until(today, target)), 1),
        "phase": this_week["phase"],
        "phase_goal": this_week["phase_goal"],
        "weeks": path,
        "sessions_per_week": this_week["shoot_days"],
        "weekly_volume": this_week.get("weekly_volume", 0),
        "volume_scale": volume_scale,
        "ammo_remaining": ammo_remaining,
        "ammo_projected_spend": projected_spend,
        "load_alert": load_alert,
        "rpe_help": (
            "How hard the whole day felt (focus + fatigue), not shell count. "
            "5–6 steady · 7–8 hard · 9–10 cooked."
        ),
        "peaking_model": (
            f"Peak #1 Qual {qualification_date(target).isoformat()} · "
            f"PET {pet_date(target).isoformat()} · "
            f"arrive {arrival_date(target).isoformat()} · "
            f"on-site from {on_site_start_date(target).isoformat()}. "
            f"After Feb: real break, then plan May later "
            f"(calendar note {next_comp_start}–{next_comp_end}). "
            "Standing Middle Walk on every non-match training day through Dec 14. "
            "Competition chokes from Dec 9. Trip break Dec 15–Jan 3 ZERO live fire "
            "(no dry-fire days in the app), "
            "Jan 4 off → Jan 5–8 four mid days → lesson Jan 9–12 (~500/day) → "
            "volume crest early–mid Jan → late sharpen shells down/pressure up → "
            f"ISSF lock → progressive taper · dress ~{DRESS_BEFORE_PET_DAYS}d before PET → go short. "
            "Soft-gap maintain after lesson · makeup mid/low only · "
            "home match = solo 125 + finals ladder · weekly 50-target round from Jan. "
            f"Lesson ~{LESSON_EXPECTED_SHELLS_MIN}–{LESSON_EXPECTED_SHELLS_MAX} shells "
            "(separate ammo). "
            f"Tech freeze last {TECH_FREEZE_DAYS}d."
        ),
        "this_week": this_week,
        "weekly_recap": build_weekly_recap(
            this_week,
            shots,
            today=today,
            skipped_slots={slot for slot, status in logged.items() if status.get("skipped")},
            coach_question=(prefs.get("open_coach_question") or {}).get("text"),
        ),
        "next_week": next_week,
        "recent_reviews": (recent_reviews := fetch_recent_reviews(conn)),
        # Last "one thing next time" — shown on your next session
        "carry_over": next(
            (
                {"date": r["date"], "text": r["next_time"]}
                for r in recent_reviews
                if r.get("next_time")
            ),
            None,
        ),
        "active_week": this_week,
        "path_chart": {
            "weeks": [
                {
                    "week_start": w.get("week_start"),
                    "label": w.get("label"),
                    "phase": w.get("phase"),
                    "sessions": w.get("sessions"),
                    "shot_targets": w.get("shot_targets"),
                    "is_current": w.get("is_current"),
                    "is_next": w.get("is_next"),
                    "has_lesson": w.get("has_lesson"),
                    "on_site": w.get("on_site"),
                    "is_blackout": w.get("is_blackout"),
                    "availability_note": w.get("availability_note"),
                }
                for w in path
            ],
            "max_shells": max(
                (int(w.get("shot_targets") or 0) for w in path),
                default=0,
            ),
            "total_home": path_need,
        },
        "meet_snapshot": meet_snap,
        "meet_review": meet_review,
        "return_checklist": return_check,
        "short_high_days": short_high_days,
        "user_drills": [
            {
                "template_id": t["template_id"],
                "name": t["name"],
                "target_count": t.get("target_count"),
            }
            for t in _user_drills(templates)
        ],
    }
    return attach_planner_flow(plan_out, today=today)


# Back-compat alias used by older tests
def build_today_session(
    shots: list[dict[str, Any]],
    *,
    today: date,
    phase: str,
    day_type: str,
    is_lesson: bool,
) -> dict[str, Any]:
    soft = _soft_targets(shots)
    reverse_soft = _reverse_is_soft(shots)
    focus = week_focus_for(soft, phase=phase, week_index=0, reverse_soft=reverse_soft)
    return build_day_session(
        shots,
        [],
        phase=phase,
        day_type=day_type,
        is_lesson=is_lesson,
        week_focus=focus,
        soft=soft,
        reverse_soft=reverse_soft,
    )


def day_type_for(
    today: date,
    *,
    phase: str,
    lesson_start: date,
    lesson_end: date,
) -> str:
    """Legacy helper: lesson → coach (empty), taper → taper, else weekday cadence."""
    if lesson_start <= today <= lesson_end:
        return "coach"
    if phase == "taper":
        return "taper"
    return "high" if today.weekday() in (0, 2, 4) else "mid"


def save_plan_drills(
    conn: sqlite3.Connection,
    today: date | None = None,
    *,
    which: str = "this",
) -> dict[str, Any]:
    plan = build_training_plan(conn, today=today)
    week = plan["this_week"]
    saved: list[dict[str, Any]] = []
    seen: set[str] = set()
    for day in week["days"]:
        for step in day["session"]["steps"]:
            tid = step.get("template_id")
            blocks = step.get("blocks")
            if not tid or not blocks:
                continue
            if not str(tid).startswith(PLAN_PREFIX):
                continue
            if tid in seen:
                continue
            seen.add(tid)
            tpl = save_template(
                conn,
                name=step.get("template_name") or step["title"],
                blocks=blocks,
                description=step.get("detail") or step.get("why"),
                template_id=tid,
            )
            saved.append(
                {
                    "template_id": tpl["template_id"],
                    "name": tpl["name"],
                    "target_count": tpl["target_count"],
                }
            )
    return {"templates": saved, "plan": plan, "week": week}


def add_extra_drill_to_plan(
    conn: sqlite3.Connection,
    *,
    drill_name: str,
    template_id: str | None = None,
    week_start: str | None = None,
    day_slot: int | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    """Append one drill block to an open scheduled day without removing existing blocks."""
    name = (drill_name or "").strip() or "Custom drill"
    plan = build_training_plan(conn, today=today)

    target_week = None
    target_day = None
    for week_key in ("this_week", "next_week"):
        week = plan.get(week_key) or {}
        if week_start and week.get("week_start") != week_start:
            continue
        for day in sorted(week.get("days") or [], key=lambda d: int(d.get("slot") or 0)):
            if day_slot is not None and int(day.get("slot") or 0) != int(day_slot):
                continue
            if day.get("completed") or day.get("skipped"):
                continue
            if day.get("day_type") == "match":
                continue
            if (day.get("session") or {}).get("started_at"):
                continue
            target_week = week
            target_day = day
            break
        if target_day is not None:
            break

    if target_week is None or target_day is None:
        raise ValueError("No open scheduled training day is available")

    template = None
    if template_id:
        template = next(
            (item for item in list_templates(conn) if item.get("template_id") == template_id),
            None,
        )
    blocks = template.get("blocks") if template else None

    session = dict(target_day.get("session") or {})
    steps = [dict(step) for step in (session.get("steps") or [])]
    step = _step(
        kind="saved_drill",
        title=name,
        detail=_detail_for_blocks(blocks) if blocks else f"{name} · manual append",
        why="Added manually to this scheduled day",
        blocks=blocks,
        template_id=template_id,
        template_name=name,
        source="user",
    )

    steps.append(step)
    prior_edits = dict(session.get("planner_edits") or {})
    baseline = prior_edits.get("baseline") or session.get("steps") or []
    session["steps"] = steps
    session["planner_edits"] = {**prior_edits, "baseline": baseline}
    session["estimated_shots"] = sum(
        int(item.get("estimated_shots") or 0) for item in steps
    )

    save_plan_session(
        conn,
        week_start=str(target_week["week_start"]),
        day_slot=int(target_day["slot"]),
        session_json=json.dumps(session),
    )
    return {
        "week_start": target_week["week_start"],
        "day_slot": int(target_day["slot"]),
        "day_date": target_day.get("date"),
        "drill_name": name,
        "estimated_shots": int(step["estimated_shots"] or 0),
        "session": session,
    }
