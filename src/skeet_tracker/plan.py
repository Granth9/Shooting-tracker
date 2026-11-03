"""Weekly training plan toward a meet: volume days, soft targets, your drills."""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import date, datetime, timedelta
from typing import Any

from skeet_tracker.api_data import target_breakdown
from skeet_tracker.drills import BLOCK_KINDS, list_templates, save_template
from skeet_tracker.ingest import fetch_all_shots
from skeet_tracker.sequence import ISSF_SEQUENCE

DEFAULT_TARGET_DATE = "2027-02-06"
DEFAULT_LESSON_START = "2027-01-10"
DEFAULT_LESSON_END = "2027-01-12"

LOW_SHOTS = 150
MID_SHOTS = 190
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
LESSON_VOLUME_SCALE = 0.85
ACWR_DANGER_SCALE = 0.85
ACWR_LOW_SCALE = 1.10  # bump when acute:chronic is undertrained (<0.8)
MATCH_SHOTS = 120
DUAL_PEAK_SHOTS = 140
DRESS_SHOTS = 161  # 125 qual + 36 finals ladder
QUAL_125_SHOTS = 125
TECH_FREEZE_DAYS = 5  # no new technique installs before qualification
# Full 125-target qual sim in the home window before dress week
QUAL_125_ARRIVAL_MIN_DAYS = 11
QUAL_125_ARRIVAL_MAX_DAYS = 21
# Arrive night before first on-site training day
ARRIVE_AT_NIGHT = True
MAX_SCORED_ROUNDS_NORMAL = 3  # cold + up to 2 more on non-match/qual/dress days
QUAL_FINAL_BREAK_MINUTES = 120
SOFT_SHRINK_PRIOR = 8  # Bayesian shrink toward mean — small samples less dramatic
# Athlete calendar constraints (path to Feb 2027 meet)
AVAILABILITY_CAPS: list[dict[str, Any]] = [
    {
        "start": date(2026, 11, 23),
        "end": date(2026, 11, 29),
        "max_sessions": 3,
        "label": "Thanksgiving week — 3 free days",
        # Flanking weeks: +sessions / volume to balance the short week
        "compensate_extra_sessions": 1,
        "compensate_volume": 1.10,
    },
    {
        "start": date(2026, 12, 15),
        "end": date(2026, 12, 20),
        "max_sessions": 0,
        "label": "Unavailable Dec 15–20",
        "compensate_extra_sessions": 2,
        "compensate_volume": 1.15,
    },
    {
        "start": date(2026, 12, 25),
        "end": date(2026, 12, 30),
        "max_sessions": 0,
        "label": "Unavailable Dec 25–30",
        "compensate_extra_sessions": 2,
        "compensate_volume": 1.15,
    },
]
MAX_SESSIONS_PER_WEEK = 6  # never exceed sharpen-style frequency when compensating

SHOT_LABELS = {
    "high": "250–300",
    "mid": "180–200",
    "low": "150",
    "match": "100–130",
    "dual_peak": "120–150",
    "dress": "125+finals",
    "qual_125": "125",
    "taper": "100–130",
    "on_site": "75–100",
    "coach": "—",
}

PLAN_PREFIX = "plan-"

PHASE_GOALS = {
    "base": "Technical foundation · 3×/wk — cold, Baseline, soft focus, mental end · off-range stability separate.",
    "build": "Volume ramp · match day/week · pressure mid/high · off-range stability 2×.",
    "sharpen": "Peak volume · Qual→Final dual-peak days · finals elimination ladder · Clean 4–5×.",
    "taper": "Short + specific · dress rehearsal · tech freeze last 5d · peak for qualification.",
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


def ensure_plan_stability_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS plan_stability (
            week_start TEXT NOT NULL,
            slot INTEGER NOT NULL,
            completed INTEGER NOT NULL DEFAULT 0,
            notes TEXT NOT NULL DEFAULT '',
            completed_at TEXT,
            updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (week_start, slot)
        )
        """
    )


def fetch_plan_sessions(
    conn: sqlite3.Connection, week_start: str
) -> dict[int, dict[str, Any]]:
    ensure_plan_sessions_table(conn)
    rows = conn.execute(
        """
        SELECT day_slot, completed, notes, completed_at, session_json
        FROM plan_sessions
        WHERE week_start = ?
        """,
        (week_start,),
    ).fetchall()
    out: dict[int, dict[str, Any]] = {}
    for r in rows:
        out[int(r["day_slot"])] = {
            "completed": bool(r["completed"]),
            "notes": r["notes"] or "",
            "completed_at": r["completed_at"],
            "session_json": r["session_json"],
        }
    return out


def fetch_plan_stability(
    conn: sqlite3.Connection, week_start: str
) -> dict[int, dict[str, Any]]:
    ensure_plan_stability_table(conn)
    rows = conn.execute(
        """
        SELECT slot, completed, notes, completed_at
        FROM plan_stability
        WHERE week_start = ?
        """,
        (week_start,),
    ).fetchall()
    out: dict[int, dict[str, Any]] = {}
    for r in rows:
        out[int(r["slot"])] = {
            "completed": bool(r["completed"]),
            "notes": r["notes"] or "",
            "completed_at": r["completed_at"],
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
) -> dict[str, Any]:
    """Upsert notes and/or completion for a planned day slot.

    When completed, pass session_json to freeze that day's prescription.
    Marking incomplete clears the freeze so the day can rebuild.
    """
    ensure_plan_sessions_table(conn)
    _parse_date(week_start, "week_start")
    if day_slot < 1 or day_slot > 14:
        raise ValueError("day_slot must be 1–14")
    existing = fetch_plan_sessions(conn, week_start).get(day_slot, {})
    note_text = existing.get("notes", "") if notes is None else (notes or "").strip()
    is_done = existing.get("completed", False) if completed is None else bool(completed)
    now = datetime.now().isoformat(sep=" ", timespec="seconds")
    completed_at = existing.get("completed_at")
    if completed is True:
        completed_at = now
    elif completed is False:
        completed_at = None
    snap = existing.get("session_json")
    if clear_session or completed is False:
        snap = None
    elif session_json is not None:
        snap = session_json
    conn.execute(
        """
        INSERT INTO plan_sessions (
            week_start, day_slot, completed, notes, completed_at, session_json, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(week_start, day_slot) DO UPDATE SET
            completed = excluded.completed,
            notes = excluded.notes,
            completed_at = excluded.completed_at,
            session_json = excluded.session_json,
            updated_at = excluded.updated_at
        """,
        (week_start, day_slot, 1 if is_done else 0, note_text, completed_at, snap, now),
    )
    conn.commit()
    return {
        "week_start": week_start,
        "day_slot": day_slot,
        "completed": is_done,
        "notes": note_text,
        "completed_at": completed_at,
        "frozen": bool(snap),
    }


def save_plan_stability(
    conn: sqlite3.Connection,
    *,
    week_start: str,
    slot: int,
    notes: str | None = None,
    completed: bool | None = None,
) -> dict[str, Any]:
    """Upsert notes and/or completion for an off-range stability session."""
    ensure_plan_stability_table(conn)
    _parse_date(week_start, "week_start")
    if slot < 1 or slot > 4:
        raise ValueError("stability slot must be 1–4")
    existing = fetch_plan_stability(conn, week_start).get(slot, {})
    note_text = existing.get("notes", "") if notes is None else (notes or "").strip()
    is_done = existing.get("completed", False) if completed is None else bool(completed)
    now = datetime.now().isoformat(sep=" ", timespec="seconds")
    completed_at = existing.get("completed_at")
    if completed is True:
        completed_at = now
    elif completed is False:
        completed_at = None
    conn.execute(
        """
        INSERT INTO plan_stability (
            week_start, slot, completed, notes, completed_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(week_start, slot) DO UPDATE SET
            completed = excluded.completed,
            notes = excluded.notes,
            completed_at = excluded.completed_at,
            updated_at = excluded.updated_at
        """,
        (week_start, slot, 1 if is_done else 0, note_text, completed_at, now),
    )
    conn.commit()
    return {
        "week_start": week_start,
        "slot": slot,
        "completed": is_done,
        "notes": note_text,
        "completed_at": completed_at,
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


def get_plan_settings(conn: sqlite3.Connection) -> dict[str, str]:
    ensure_plan_defaults(conn)
    row = conn.execute(
        """
        SELECT target_date, lesson_start, lesson_end, coach_notes
        FROM plan_settings WHERE id = 1
        """
    ).fetchone()
    return {
        "target_date": row["target_date"],
        "lesson_start": row["lesson_start"],
        "lesson_end": row["lesson_end"],
        "coach_notes": row["coach_notes"] or "",
    }


def set_plan_settings(
    conn: sqlite3.Connection,
    target_date: str,
    lesson_start: str | None = None,
    lesson_end: str | None = None,
    coach_notes: str | None = None,
) -> dict[str, str]:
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
    now = datetime.now().isoformat(sep=" ", timespec="seconds")
    conn.execute(
        """
        UPDATE plan_settings
        SET target_date = ?, lesson_start = ?, lesson_end = ?,
            coach_notes = ?, updated_at = ?
        WHERE id = 1
        """,
        (t.isoformat(), ls.isoformat(), le.isoformat(), notes, now),
    )
    conn.commit()
    return get_plan_settings(conn)


def weeks_until(today: date, target: date) -> float:
    return (target - today).days / 7.0


def phase_for_weeks(weeks_left: float) -> str:
    """Phase boundaries measured from effective peak date (arrival).

    Taper:   ≤2 wk — daily but short, full rounds + finals + pressure.
    Sharpen: 2–5 wk — daily high volume, match sims, mental pressure ramps.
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

    Blackout ranges with max_sessions=0 count free weekdays outside the blackout.
    """
    week_end = week_start + timedelta(days=6)
    note_parts: list[str] = []
    free_days = 7
    capped: int | None = None
    for rule in AVAILABILITY_CAPS:
        rs, re_ = rule["start"], rule["end"]
        if re_ < week_start or rs > week_end:
            continue
        note_parts.append(str(rule["label"]))
        max_s = int(rule["max_sessions"])
        if max_s == 0:
            blocked = 0
            for i in range(7):
                d = week_start + timedelta(days=i)
                if rs <= d <= re_:
                    blocked += 1
            free_days = min(free_days, 7 - blocked)
            capped = free_days if capped is None else min(capped, free_days)
        else:
            capped = max_s if capped is None else min(capped, max_s)
    if not note_parts:
        return None, None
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
        extra = max(extra, int(rule.get("compensate_extra_sessions") or 0))
        vol = max(vol, float(rule.get("compensate_volume") or 1.0))
        side = "before" if week_start < monday_of(rule["start"]) else "after"
        notes.append(f"Catch-up {side} {rule['label']}")
    if not notes:
        return 0, 1.0, None
    return extra, vol, " · ".join(notes)


def _add_compensation_days(types: list[str], extra: int) -> list[str]:
    """Insert mid days before the weekend heavy slot; cap at MAX_SESSIONS_PER_WEEK."""
    if extra <= 0 or not types:
        return types
    out = list(types)
    room = MAX_SESSIONS_PER_WEEK - len(out)
    for _ in range(min(extra, max(0, room))):
        if out[-1] in ("high", "qual_125", "dress", "dual_peak"):
            out.insert(-1, "mid")
        else:
            out.append("mid")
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
    if day_type == "qual_125":
        return QUAL_125_SHOTS  # always full 125 — never shrink a qual sim
    if day_type in ("taper", "match", "dual_peak", "dress"):
        floor = TAPER_SHOTS_MIN if day_type == "taper" else 100
    else:
        floor = MIN_TRAINING_SHOTS
    return max(floor, int(round(base * scale)))


def shot_label_for(day_type: str) -> str:
    return SHOT_LABELS.get(day_type, "150")


def _soft_targets(shots: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Soft = relatively weak vs peers (not raw miss count alone).

    Hit rates are shrunk toward the field mean so small samples (more soft reps)
    don't over-rank a target just because it was shot more. Pairs rank ahead of
    singles when similarly soft — they carry more qualification weight.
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

    soft: list[dict[str, Any]] = []
    for t in targets:
        a = adj_hr(t)
        # Relatively low vs peers, or clearly below median with real misses
        if a <= median_r - 0.04 or (a < mean_r and int(t.get("misses") or 0) >= 2):
            soft.append(t)
    if not soft:
        soft = sorted(targets, key=adj_hr)[:3]

    soft.sort(
        key=lambda t: (
            0 if t.get("kind") == "double" else 1,  # pairs first
            adj_hr(t),
            -int(t.get("misses") or 0),
        )
    )
    # Keep pairs primary, but always reserve a slot for the softest single so
    # foundation work (e.g. Station 4 low single) isn't crowded out by pair misses.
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
        return f"{label} is {hits}/{n}"
    return f"{label} needs work"


def _focus_title(t: dict[str, Any]) -> str:
    house = t.get("house") or "low"
    if t.get("kind") == "single":
        return f"Station {t['station']} {house}"
    order = "reverse " if t.get("order") == "reverse" else ""
    return f"Station {t['station']} {order}pairs"



def _soft_id(t: dict[str, Any]) -> str:
    return f"soft-{t['station']}-{t.get('house')}-{t.get('kind')}-{t.get('bird')}"


def _soft_persists(t: dict[str, Any] | None) -> bool:
    """Soft focus continues while the miss pattern persists in cold + drills.

    Hit rate uses all logged presentations (not one cold round). Reassess after
    day 3 each week; keep blocked work only while still soft (<0.90 or ≥3 misses).
    """
    if not t:
        return False
    hr = t.get("hit_rate")
    misses = int(t.get("misses") or 0)
    if hr is None:
        return misses > 0
    return hr < SOFT_PERSIST_HIT_RATE or misses >= 3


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


def week_focus_for(
    soft: list[dict[str, Any]],
    *,
    phase: str,
    week_index: int,
    reverse_soft: bool,
) -> dict[str, str]:
    """One clear idea for the week.

    Soft targets get at most one blocked week unless the miss rate still persists;
    alternate weeks go to the next soft, reverse, or whole-field openers (varied practice).
    """
    primary = soft[0] if soft else None
    secondary = soft[1] if len(soft) > 1 else None
    varied_week = week_index % 2 == 1

    if phase == "taper":
        return {
            "id": "taper-sharp",
            "title": "Stay sharp, stay light",
            "idea": "Cold scored round, pressure, full rounds or a final — no junk volume.",
        }

    # Blocked soft week (even index), or continue if problem persists on odd weeks
    if primary and (not varied_week or _soft_persists(primary)):
        why = _why_target(primary)
        persist_note = (
            " Still soft in cold+drills — keep blocked focus."
            if varied_week and _soft_persists(primary)
            else " Soft from cold+drills · reassess after day 3 this week."
        )
        return {
            "id": _soft_id(primary),
            "title": _focus_title(primary),
            "idea": f"Own {why.split(' is ')[0].lower()} before the week ends.{persist_note}",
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
    if reverse_soft:
        return {
            "id": "reverse-3-5",
            "title": "Reverse on 3 & 5",
            "idea": "Varied week — reverse pairs under score pressure after the cold round.",
        }
    return {
        "id": "openers",
        "title": "Open the round strong",
        "idea": "Varied week — cold round quality, then whole-field integration.",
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
    }


def _user_drills(templates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [t for t in templates if not str(t.get("template_id", "")).startswith(PLAN_PREFIX)]


def _is_round_like_drill(drill: dict[str, Any] | str) -> bool:
    """Full-field round templates — save these for closer to competition."""
    name = (drill if isinstance(drill, str) else (drill.get("name") or "")).lower()
    return any(
        needle in name
        for needle in (
            "double round",
            "reverse round",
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
) -> dict[str, Any] | None:
    lowered = [(d, (d.get("name") or "").lower()) for d in drills]
    for needle in prefer:
        for d, name in lowered:
            tid = d["template_id"]
            if tid in used:
                continue
            if needle in name:
                return d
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
) -> dict[str, Any]:
    blocks = drill.get("blocks") or []
    count = int(drill.get("target_count") or _estimate_blocks(blocks) or 0)
    is_strong = _is_start_or_finish_strong(drill)
    if is_strong:
        clean_run = True
    needed = 0
    if clean_run:
        needed = int(clean_needed) if clean_needed is not None else int(streak_default)
        needed = max(1, needed)
        # Double round / full-field drills: one clean pass max — 3× unbroken is fantasy
        if _is_round_like_drill(drill) or count >= 25:
            needed = 1
    detail = f"Your drill · {count} shots as saved"
    if clean_run:
        if needed == 1 and (_is_round_like_drill(drill) or count >= 25):
            detail += " · Clean 1× — one clean pass (full-field / Double round)"
        else:
            detail += (
                f" · Clean {needed}× in a row — miss restarts the WHOLE drill "
                f"(budget ~{count * needed} if perfect)"
            )
    step = _step(
        kind="saved_drill",
        title=drill["name"],
        detail=detail,
        why=why,
        blocks=blocks,
        template_id=drill["template_id"],
        template_name=drill["name"],
        source="user",
        clean_run=clean_run,
        clean_needed=needed,
    )
    # Count minimum perfect-day shells toward session volume
    if clean_run and needed > 1:
        step["estimated_shots"] = count * needed
        step["shots_per_pass"] = count
    return step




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
) -> dict[str, Any] | None:
    """Prefer saved drills that lift light stations — with week diversity.

    Soft stations can already be high from Focus — we still want field coverage.
    week_used / diversity_salt rotate among near-tied drills so the week isn't
    the same 2–3 templates every day. consider_names boosts drills you logged.
    ban_round_like: skip Double/Reverse round templates (base/build).
    """
    week_used = week_used or set()
    cold = _issf25_station_shots()
    needy = []
    for st in range(1, 9):
        have = station_shots.get(st, 0)
        baseline = cold.get(st, 0)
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
        cover = _drill_station_shots(d)
        if not cover:
            continue
        hit_needy = sum(1 for st in needy if cover.get(st, 0) > 0)
        name = (d.get("name") or "").lower()
        pref_boost = 0.0
        for i, needle in enumerate(prefer):
            if needle in name:
                pref_boost = (len(prefer) - i) * 0.015
                break
        consider_boost = 0.0
        for i, needle in enumerate(consider_names):
            if needle and needle in name:
                consider_boost = 0.4 - i * 0.05
                break
        # Penalize drills already used earlier this week (diversity)
        week_pen = 0.55 if tid in week_used else 0.0
        score = hit_needy + pref_boost + consider_boost + 0.1 * len(cover) - week_pen
        # Tiny salt so near-ties rotate by day instead of always the same name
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
        return fallback
    candidates.sort(key=lambda x: -x[0])
    best_score = candidates[0][0]
    # Among near-ties, prefer not-yet-used-this-week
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


def _focus_singles_step(
    target: dict[str, Any],
    *,
    day_type: str,
    week_focus: dict[str, str],
    extra_reps: int = 0,
) -> dict[str, Any]:
    st, kind = _target_to_kind(target)
    miss_note = "Miss → repeat that presentation before moving on."
    if not kind.endswith("_single"):
        # Soft target is already a pair — keep as pairs focus
        pairs = (15 if day_type == "high" else 10 if day_type == "mid" else 6) + max(0, extra_reps // 2)
        blocks = _blocks(st, kind, pairs)
        return _step(
            kind="focus_drill",
            title=f"Focus · {_focus_title(target)}",
            detail=_detail_for_blocks(blocks) + f" · {miss_note}",
            why=f"Week focus: {week_focus['title']}. {_why_target(target)} Strings matter. {miss_note}",
            blocks=blocks,
            template_id=f"{PLAN_PREFIX}focus-{st}-{kind}",
            template_name=f"Plan · Focus St {st}",
        )
    if day_type == "high":
        sets, per = 6, 5
    elif day_type == "mid":
        sets, per = 5, 5
    else:
        sets, per = 4, 5
    reps = sets * per + max(0, extra_reps)
    # Keep multiples of 5 when we added extras
    if extra_reps and reps % 5:
        reps += 5 - (reps % 5)
    sets = max(1, reps // 5)
    blocks = _blocks(st, kind, reps)
    miss_note = "Miss → repeat that presentation before moving on."
    return _step(
        kind="focus_drill",
        title=f"Focus · {_focus_title(target)}",
        detail=_detail_for_blocks(blocks, sets=sets) + f" · strings of {per} · {miss_note}",
        why=(
            f"Week focus: {week_focus['title']}. {_why_target(target)} "
            f"Prioritize clean strings over raw count. {miss_note}"
        ),
        blocks=blocks,
        template_id=f"{PLAN_PREFIX}focus-{st}-{kind}",
        template_name=f"Plan · Focus St {st}",
    )



ATTENTION_CUE = (
    "Between stations: let attention drift on purpose, then switch on as your turn nears "
    "(OSK — you cannot stay 100% on for a full squad round)."
)


# Off-range menu — rotate prescriptions; full list shown as swap-ins.
STABILITY_IDEAS: list[dict[str, str]] = [
    {
        "title": "Balance · eyes-open + scap",
        "detail": (
            "Single-leg eyes-open 30s/side ×2 · scap wall slides ×8 · "
            "band external rotation ×8/side · heel-toe walk 10 steps"
        ),
        "why": "Base quiet-gun stack: ankle/hip balance + scapular control.",
    },
    {
        "title": "Balance · eyes-closed short",
        "detail": (
            "Single-leg eyes-closed 15–20s/side ×2 (spotter or wall nearby) · "
            "scap squeezes ×10 · neck nods ×5"
        ),
        "why": "Removes visual crutches — closer to hold wobble under pressure.",
    },
    {
        "title": "Quiet hold · empty gun / stick",
        "detail": (
            "Mount empty gun or broom · single-leg or narrow stance 20–30s · "
            "quiet muzzle · soft eyes on a far mark · switch sides"
        ),
        "why": "Transfers balance into the mount without live fire fatigue.",
    },
    {
        "title": "Anti-rotation · Pallof",
        "detail": (
            "Band Pallof press 8/side · hold 3s at full extension · "
            "rib cage quiet · then heel-toe walk 8 steps"
        ),
        "why": "Core stiffness so swing doesn't leak into the torso.",
    },
    {
        "title": "Floor core · bird dog / dead bug",
        "detail": (
            "Bird dog 6/side slow · dead bug 6/side · "
            "exhale on reach · no low-back arch"
        ),
        "why": "Deep stability for long finals without taxing legs.",
    },
    {
        "title": "Ankle / proprioception",
        "detail": (
            "Ankle alphabet each foot · single-leg on towel or foam 20s/side · "
            "slow weight-shift in skeet stance 10/side"
        ),
        "why": "Foot quiet under the gun — less sway on stations 3–5.",
    },
    {
        "title": "Scap + posture · YTW / wall angels",
        "detail": (
            "Wall angels ×8 · prone or standing Y-T-W ×6 each · "
            "light band face pulls ×10"
        ),
        "why": "Upper-back endurance for long holds and finals blocks.",
    },
    {
        "title": "Quiet feet · stance mimic",
        "detail": (
            "Skeet stance · slow weight rock heel↔toe 8/side · "
            "pause mid · then 20s hold eyes soft on a far edge"
        ),
        "why": "Rehearses platform calm between stations.",
    },
    {
        "title": "Carry · posture",
        "detail": (
            "Light farmer carry 20–30m (or suitcase one side then switch) · "
            "tall ribs · soft jaw · then 30s single-leg hold"
        ),
        "why": "Upright carriage without gym fatigue.",
    },
    {
        "title": "Light mobility finisher",
        "detail": (
            "Hip openers 30s/side · thoracic rotations ×6/side · "
            "gentle neck side-bends ×5 — stop before stretch fatigue"
        ),
        "why": "Recovery day option when legs are cooked from volume.",
    },
]


def _week_stability_plan(
    *,
    phase: str,
    on_site: bool,
    tech_freeze: bool,
    week_index: int = 0,
) -> dict[str, Any] | None:
    """Off-range stability/balance — separate from shooting sessions.

    ISSF physical-prep guidance: balance and scap work support gun quiet.
    Scheduled beside range days, not inside them. Tracked per slot.
    """
    if on_site or (phase == "taper" and tech_freeze):
        return None
    if phase == "base":
        sessions = 2
        light = False
        note = "2× this week · off-range · Complete each when done · not part of a shoot day"
    elif phase == "build":
        sessions = 2
        light = False
        note = (
            "2× this week · off-range · keep away from heavy shoot days if legs "
            "are cooked · Complete to track"
        )
    elif phase == "sharpen" and not tech_freeze:
        sessions = 1
        light = True
        note = "1× light this week · off-range · stop before fatigue · Complete to track"
    else:
        return None

    pool = STABILITY_IDEAS
    light_pool = [
        pool[1],  # eyes-closed short
        pool[4],  # bird dog
        pool[9],  # light mobility
        pool[7],  # quiet feet
    ]
    items: list[dict[str, Any]] = []
    for i in range(sessions):
        if light:
            pick = light_pool[(week_index + i) % len(light_pool)]
            title = f"{pick['title']} (light)"
            detail = pick["detail"] + " — stop before fatigue"
        else:
            pick = pool[(week_index + i) % len(pool)]
            title = pick["title"]
            detail = pick["detail"]
        items.append(
            {
                "slot": i + 1,
                "label": f"Session {i + 1}",
                "title": title,
                "detail": detail,
                "why": pick["why"],
                "completed": False,
                "notes": "",
                "completed_at": None,
            }
        )

    return {
        "title": "Off-range · stability & balance",
        "note": note,
        "sessions_per_week": sessions,
        "completed_count": 0,
        "items": items,
    }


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
    week_used_ids: set[str] | None = None,
    consider_names: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Build one session.

    Structure (user preference):
      1. Ba Duan Jin mobility
      2. Cold scored round (counts)
      3. Settling saved drill(s) — get settled before soft work
      4. Soft focus → pairs → high: 2nd soft → regular reverse
      5. More saved drills for volume (varied — not only Double round)
      6. Sharpen: extra scored rounds; taper: mostly rounds + finals
      7. Mental clean-run pressure at end (every mid/high) — miss restarts whole drill
      8. Max 3 scored rounds on normal days; drop extra rounds first under load cut

    Lesson / coach days: empty — coach decides, athlete logs after.
    On-site (OT / PET): full rounds only after mobility.
    """
    budget = shot_target_for(day_type, scale=volume_scale)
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
    pick_kwargs = {
        "week_used": week_used,
        "consider_names": consider_names,
        "diversity_salt": day_slot * 3,
    }

    if is_lesson or day_type == "coach":
        return {
            "day_type": "coach",
            "shot_target": 0,
            "shot_label": "—",
            "is_lesson": True,
            "estimated_shots": 0,
            "reason": "Coach lesson — no prescribed session; log what you shoot afterward",
            "steps": [
                _step(
                    kind="coach",
                    title="Coach lesson",
                    detail="No plan today — your coach runs the session",
                    why="Lesson window · manually log rounds and drills after",
                )
            ],
        }

    # Rotate soft targets across days; week_focus is the week's theme (≤1 wk unless persists)
    if soft:
        primary = soft[day_slot % len(soft)]
        secondary = soft[(day_slot + 1) % len(soft)] if len(soft) > 1 else soft[0]
    else:
        primary = secondary = None

    # --- Pre-round stretch (expanded) — before any live fire ---
    steps.append(
        _step(
            kind="mobility",
            title="Pre-round stretch · Ba Duan Jin + shooter mobility",
            detail=(
                "Ba Duan Jin: both palms to sky ×8 · draw the bow L/R ×4 each · "
                "separate heaven & earth ×6 · look back over each shoulder ×4 · "
                "sway head/tail (gentle) ×6 · touch toes with soft knees ×6 · "
                "stand on toes ×8. "
                "Then shooter extras: open hands / cross-body shoulder ×20s each · "
                "thoracic openers (hands behind head, gentle rotate) ×5/side · "
                "wrist circles ×10 each way · neck side-bends ×4/side — "
                "slow, soft, no strain · finish before you feel worked"
            ),
            why=(
                "Longer warm stretch before the cold round — shoulders, neck, spine, wrists. "
                "Comp morning: this is still all you do before the first scored shell. "
                "Balance work stays off-range in the Stability section."
            ),
        )
    )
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
            "shot_target": budget,
            "shot_label": shot_label_for(day_type),
            "is_lesson": False,
            "estimated_shots": used,
            "reason": f"On-site · {used} shots · full rounds only",
            "steps": steps,
        }

    # --- Full qualification (125): five scored rounds, late home window ---
    if day_type == "qual_125":
        used = 0
        for i in range(5):
            title = "Qual round 1 (cold)" if i == 0 else f"Qual round {i + 1}"
            why = (
                "Full 125 · first live shell counts — meet qualification shape"
                if i == 0
                else "Full 125 · stay in qualification mode through all five rounds"
            )
            steps.append(
                _round_step(title, why, kind="cold" if i == 0 else "full_round")
            )
            used += 25
        return {
            "day_type": "qual_125",
            "shot_target": budget,
            "shot_label": shot_label_for("qual_125"),
            "is_lesson": False,
            "is_qual_125": True,
            "estimated_shots": used,
            "reason": "Full qualification · 5 × 25 = 125 scored targets",
            "steps": steps,
        }

    # --- Match day (build+): cold + scored rounds + Finish Strong — no soft focus ---
    if day_type == "match":
        streak = clean_streak_needed(
            phase=phase,
            days_to_peak=999 if days_to_peak is None else max(0, int(days_to_peak)),
        )
        steps.append(
            _step(
                kind="warm_up",
                title="Cold round",
                detail=(
                    "25-target ISSF round · score it — no live warm-up first · "
                    + ATTENTION_CUE
                ),
                why="Match day — first live shell is the scored round. " + ATTENTION_CUE,
            )
        )
        used = 25
        # One or two more scored rounds (transfer blocked work into the game)
        extra = 2 if phase in ("sharpen", "taper") else 1
        for i in range(extra):
            steps.append(
                _step(
                    kind="full_round",
                    title=f"Match round {i + 1}" if extra > 1 else "Match round",
                    detail="25-target ISSF round · score it · " + ATTENTION_CUE,
                    why="Match-day transfer — shoot the game, not more soft focus",
                )
            )
            used += 25
        finish = _pick_user_drill(
            user, prefer=("finish strong", "finish", "strong"), used=used_ids
        )
        if finish:
            step = _user_drill_step(
                finish,
                f"Match close — Clean {streak}× Finish Strong",
                clean_run=True,
                clean_needed=streak,
                streak_default=streak,
            )
            steps.append(step)
            used += step["estimated_shots"]
        elif primary:
            st, kind = _target_to_kind(primary)
            reps = 8
            blocks = _blocks(st, kind, reps)
            per = _estimate_blocks(blocks)
            steps.append(
                _step(
                    kind="pressure",
                    title=f"Pressure · {_focus_title(primary)}",
                    detail=f"Clean {streak}× — miss restarts (~{per * streak})",
                    why="Match-day mental close",
                    blocks=blocks,
                    template_id=f"{PLAN_PREFIX}match-pressure-{st}",
                    template_name="Plan · Match pressure",
                    clean_run=True,
                    clean_needed=streak,
                )
            )
            steps[-1]["estimated_shots"] = per * streak
            used += per * streak
        return {
            "day_type": "match",
            "shot_target": budget,
            "shot_label": shot_label_for("match"),
            "is_lesson": False,
            "is_match_day": True,
            "estimated_shots": used,
            "reason": f"Match day · cold + rounds + Clean {streak}× close",
            "steps": steps,
        }


    # --- Dual-peak: Qual block → break → Finals ladder (sharpen/taper) ---
    if day_type == "dual_peak":
        steps.append(
            _round_step(
                "Qual round 1 (cold)",
                "Dual-peak · qualification block — first live shell counts",
                kind="cold",
            )
        )
        used = 25
        steps.append(
            _round_step(
                "Qual round 2",
                "Dual-peak · stay in qual mode before the break",
            )
        )
        used += 25
        steps.append(_qual_final_break_step())
        for seg in _finals_ladder_steps():
            steps.append(seg)
            used += seg["estimated_shots"]
        return {
            "day_type": "dual_peak",
            "shot_target": budget,
            "shot_label": shot_label_for("dual_peak"),
            "is_lesson": False,
            "is_dual_peak": True,
            "estimated_shots": used,
            "reason": "Dual-peak · Qual rounds → break → Finals elimination ladder",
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
        finish = _pick_user_drill(
            user, prefer=("finish strong", "finish", "strong"), used=used_ids
        )
        if finish:
            step = _user_drill_step(
                finish,
                f"Dress close — Clean {streak}× (optional if shells allow)",
                clean_run=True,
                clean_needed=streak,
                streak_default=streak,
            )
            steps.append(step)
            used += step["estimated_shots"]
        return {
            "day_type": "dress",
            "shot_target": budget,
            "shot_label": shot_label_for("dress"),
            "is_lesson": False,
            "is_dress_rehearsal": True,
            "estimated_shots": used,
            "reason": "Dress rehearsal · 125 qual → ~2h break → Finals ladder",
            "steps": steps,
        }

    # --- Tech freeze (≤5 days to qual): rounds + finals only — no soft installs ---
    if tech_freeze and day_type not in (
        "coach",
        "on_site",
        "dual_peak",
        "dress",
        "match",
        "qual_125",
    ):
        steps.append(
            _round_step(
                "Cold round",
                "Tech freeze · shoot what you own — no new technique",
                kind="cold",
            )
        )
        used = 25
        while used + 25 <= budget - 36:
            steps.append(
                _round_step(
                    "Scored round",
                    "Tech freeze · match rhythm only",
                )
            )
            used += 25
        for seg in _finals_ladder_steps():
            if used + seg["estimated_shots"] > budget + 20:
                break
            steps.append(seg)
            used += seg["estimated_shots"]
        return {
            "day_type": day_type,
            "shot_target": budget,
            "shot_label": shot_label_for(day_type),
            "is_lesson": False,
            "tech_freeze": True,
            "estimated_shots": used,
            "reason": "Tech freeze · rounds + finals ladder — no soft/technique installs",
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
                "Competition-specific: you don't get a warm-up in a meet. "
                "This round counts as one pass on the whole field. "
                + ATTENTION_CUE
            ),
        )
    )
    used += 25
    station_shots = _issf25_station_shots()
    soft_stations: set[int] = set()
    is_taper = phase == "taper" or day_type == "taper"

    # --- Settle: always Baseline first (core drill), then optional First half on high ---
    # Base/build: prefer station work over full-field round templates (dull rounds later).
    early_phase = phase in ("base", "build")
    if early_phase:
        volume_prefer_high = ("pairs", "3-5", "first", "walk", "baseline")
        volume_prefer_mid = ("pairs", "3-5", "first", "baseline", "walk")
        volume_prefer_low = ("pairs", "walk", "baseline", "first")
    else:
        volume_prefer_high = ("first", "pairs", "3-5", "double", "reverse", "walk", "baseline")
        volume_prefer_mid = ("first", "3-5", "pairs", "double", "reverse", "baseline")
        volume_prefer_low = ("first", "walk", "pairs", "baseline")
    pressure_prefer = ("finish", "strong", "clean", "pressure")
    if day_type == "high":
        prefer_base = volume_prefer_high
        max_saved = 2 if early_phase else 3
        extra_settle = True
    elif day_type == "mid":
        prefer_base = volume_prefer_mid
        max_saved = 2
        extra_settle = False
    else:
        prefer_base = volume_prefer_low
        max_saved = 1
        extra_settle = False
    # Rotate prefer order by day for diversity; under ACWR cut, fewer volume drills first
    rot = day_slot % max(1, len(prefer_base))
    prefer = prefer_base[rot:] + prefer_base[:rot]
    if load_cut:
        max_saved = max(1, max_saved - 1)
    # Ban Double/Reverse round fillers until sharpen; one First half settle only on high
    ban_rounds = early_phase
    half_already = False

    if not is_taper and user:
        baseline = next(
            (d for d in user if "baseline" in (d.get("name") or "").lower()),
            None,
        )
        if baseline:
            count = baseline.get("target_count") or _estimate_blocks(baseline.get("blocks") or [])
            if used + count <= budget + 15:
                used_ids.add(baseline["template_id"])
                step = _user_drill_step(
                    baseline, "Baseline settle — get locked in before soft focus",
                    streak_default=streak,
                )
                steps.append(step)
                used += step["estimated_shots"]
                _add_blocks_to_station_shots(station_shots, baseline.get("blocks"))
        if extra_settle:
            second = _pick_user_drill(
                user, prefer=("first", "walk", "8"), used=used_ids
            )
            if second:
                name = (second.get("name") or "").lower()
                if _is_round_like_drill(second):
                    second = None
                elif any(x in name for x in ("finish", "strong", "pressure")):
                    second = None
            if second:
                count = second.get("target_count") or _estimate_blocks(
                    second.get("blocks") or []
                )
                if used + count <= budget + 10:
                    used_ids.add(second["template_id"])
                    if _is_half_field_drill(second):
                        half_already = True
                    step = _user_drill_step(
                        second, "Settle — second opener before soft focus",
                        streak_default=streak,
                    )
                    steps.append(step)
                    used += step["estimated_shots"]
                    _add_blocks_to_station_shots(station_shots, second.get("blocks"))

    # --- Soft focus → pairs → high 2nd soft → reverse ---
    singles_touch_id: str | None = None
    if primary and not is_taper:
        soft_stations.add(int(primary["station"]))
        _, pkind = _target_to_kind(primary)
        # When soft is a pair, add a light singles foundation first (same-station
        # soft single if any, else the week's softest single — e.g. Station 4 low).
        if not pkind.endswith("_single"):
            related = _related_soft_single(soft, primary) or next(
                (t for t in soft if t.get("kind") == "single"),
                None,
            )
            if related:
                soft_stations.add(int(related["station"]))
                singles_touch_id = _soft_id(related)
                singles_reps = 10 if day_type == "high" else 8 if day_type == "mid" else 5
                rst, rkind = _target_to_kind(related)
                if rkind.endswith("_single"):
                    single_blocks = _blocks(rst, rkind, singles_reps)
                    single_step = _step(
                        kind="focus_drill",
                        title=f"Singles touch · {_focus_title(related)}",
                        detail=(
                            _detail_for_blocks(single_blocks, sets=max(1, singles_reps // 5))
                            + " · light foundation before pairs · Miss → repeat"
                        ),
                        why=(
                            f"Small singles dose — {_why_target(related)} "
                            "so pair work isn't built on a shaky single."
                        ),
                        blocks=single_blocks,
                        template_id=f"{PLAN_PREFIX}singles-touch-{rst}-{rkind}",
                        template_name=f"Plan · Singles touch St {rst}",
                    )
                    steps.append(single_step)
                    used += single_step["estimated_shots"]
                    _add_blocks_to_station_shots(station_shots, single_blocks)
        focus_step = _focus_singles_step(primary, day_type=day_type, week_focus=week_focus)
        steps.append(focus_step)
        used += focus_step["estimated_shots"]
        _add_blocks_to_station_shots(station_shots, focus_step.get("blocks"))

        pst = int(primary["station"])
        if pkind.endswith("_single"):
            pair_kind = _pair_kind_for_station(pst, primary.get("house"))
            pairs = 10 if day_type == "high" else 6 if day_type == "mid" else 4
            pair_blocks = _blocks(pst, pair_kind, pairs)
            pair_step = _step(
                kind="focus_drill",
                title=f"Pairs · Station {pst}",
                detail=_detail_for_blocks(pair_blocks)
                + " · Miss → repeat that presentation",
                why=f"Competition pairs (regular ISSF order) on the soft station — {_why_target(primary)}",
                blocks=pair_blocks,
                template_id=f"{PLAN_PREFIX}pairs-{pst}-{pair_kind}",
                template_name=f"Plan · Pairs St {pst}",
            )
            steps.append(pair_step)
            used += pair_step["estimated_shots"]
            _add_blocks_to_station_shots(station_shots, pair_blocks)

    if (
        not is_taper
        and day_type == "high"
        and secondary
        and primary
        and _soft_id(secondary) != _soft_id(primary)
        # Don't full-drill a single we already gave a light touch today
        and _soft_id(secondary) != singles_touch_id
    ):
        soft_stations.add(int(secondary["station"]))
        second = _focus_singles_step(secondary, day_type="mid", week_focus=week_focus)
        second = _step(
            kind="focus_drill",
            title=f"Focus · {_focus_title(secondary)}",
            detail=second["detail"],
            why=f"Second soft target. {_why_target(secondary)}",
            blocks=second["blocks"],
            template_id=second["template_id"],
            template_name=second["template_name"],
        )
        steps.append(second)
        used += second["estimated_shots"]
        _add_blocks_to_station_shots(station_shots, second.get("blocks"))

    if not is_taper:
        pairs_each = 5 if day_type == "high" else 3 if day_type == "mid" else 2
        rev_blocks = _blocks(3, "low_pair", pairs_each) + _blocks(5, "high_pair", pairs_each)
        rev_step = _step(
            kind="reverse",
            title="Reverse · Station 3 then 5",
            detail=(
                f"Station 3 low pair · {pairs_each} pairs · "
                f"Station 5 high pair · {pairs_each} pairs"
            ),
            why="Regular reverse touch — also appears inside your saved reverse drills",
            blocks=rev_blocks,
            template_id=f"{PLAN_PREFIX}reverse-3-5",
            template_name="Plan · Reverse 3 & 5",
        )
        steps.append(rev_step)
        used += rev_step["estimated_shots"]
        _add_blocks_to_station_shots(station_shots, rev_blocks)

    # --- Soft-station drill repeat (same session) when soft still persists ---
    if primary and not is_taper and _soft_persists(primary):
        soft_st = int(primary["station"])
        # Prefer repeating a drill already used that covers the soft station
        repeat_candidates = []
        for d in user:
            cover = _drill_station_shots(d)
            if cover.get(soft_st, 0) <= 0:
                continue
            name = (d.get("name") or "").lower()
            if any(x in name for x in ("finish", "pressure", "clean")):
                continue
            if ban_rounds and (_is_round_like_drill(d) or _is_half_field_drill(d)):
                continue
            already = d["template_id"] in used_ids
            repeat_candidates.append((0 if already else 1, d))
        repeat_candidates.sort(key=lambda x: x[0])
        for already, drill in repeat_candidates[:1]:
            count = drill.get("target_count") or _estimate_blocks(drill.get("blocks") or [])
            if used + count > budget + 15:
                continue
            why = (
                "Repeat — soft station still needs work (same-session)"
                if already == 0
                else "Soft-station extra — keep pressure on the weak presentation"
            )
            step = _user_drill_step(drill, why, streak_default=streak)
            steps.append(step)
            used += step["estimated_shots"]
            used_ids.add(drill["template_id"])
            _add_blocks_to_station_shots(station_shots, drill.get("blocks"))
            break

    pick_kwargs = {
        **pick_kwargs,
        "ban_round_like": ban_rounds,
        "ban_half_field": ban_rounds and half_already,
    }

    # --- More saved drills for volume (station work — not full-field rounds early) ---
    if not is_taper:
        for _ in range(max_saved):
            drill = _pick_coverage_drill(
                user,
                prefer=prefer,
                used=used_ids,
                station_shots=station_shots,
                soft_stations=soft_stations,
                **pick_kwargs,
            )
            if not drill:
                break
            count = drill.get("target_count") or _estimate_blocks(drill.get("blocks") or [])
            if used + count > budget + 10:
                used_ids.add(drill["template_id"])
                continue
            used_ids.add(drill["template_id"])
            week_used.add(drill["template_id"])
            if _is_half_field_drill(drill):
                half_already = True
                pick_kwargs["ban_half_field"] = ban_rounds
            step = _user_drill_step(drill, "Your drill — volume", streak_default=streak)
            steps.append(step)
            used += step["estimated_shots"]
            _add_blocks_to_station_shots(station_shots, drill.get("blocks"))

    # --- Pad with saved drills only (pressure reserved for the end) ---
    pad_n = 0
    while used < budget - 5 and pad_n < 8 and not is_taper:
        pad_n += 1
        remaining = budget - used
        if remaining < 5:
            break
        pick_kwargs["ban_half_field"] = ban_rounds and half_already
        drill = _pick_coverage_drill(
            user,
            prefer=prefer,
            used=used_ids,
            station_shots=station_shots,
            soft_stations=soft_stations,
            **pick_kwargs,
        )
        if drill:
            count = drill.get("target_count") or _estimate_blocks(drill.get("blocks") or [])
            if 0 < count <= remaining + 10:
                used_ids.add(drill["template_id"])
                week_used.add(drill["template_id"])
                if _is_half_field_drill(drill):
                    half_already = True
                step = _user_drill_step(drill, "Your drill — volume", streak_default=streak)
                steps.append(step)
                used += step["estimated_shots"]
                _add_blocks_to_station_shots(station_shots, drill.get("blocks"))
                continue
        reused = _pick_coverage_drill(
            user,
            prefer=prefer,
            used=set(used_ids),  # still avoid already-used when ban_rounds
            station_shots=station_shots,
            soft_stations=soft_stations,
            allow_reuse=not ban_rounds,
            **pick_kwargs,
        )
        if reused and ban_rounds and (
            _is_round_like_drill(reused) or (half_already and _is_half_field_drill(reused))
        ):
            reused = None
        if reused:
            name = (reused.get("name") or "").lower()
            if "double" in name and pad_n < 3:
                alt = _pick_user_drill(
                    user, prefer=("baseline", "pairs", "3-5", "walk", "first"), used=used_ids
                )
                if alt and not _is_round_like_drill(alt):
                    reused = alt
            if ban_rounds and _is_round_like_drill(reused):
                break
            count = reused.get("target_count") or _estimate_blocks(reused.get("blocks") or [])
            if 0 < count <= remaining + 10:
                step = _user_drill_step(
                    reused,
                    "Repeat — volume from a drill you know",
                    streak_default=streak,
                )
                steps.append(step)
                used += step["estimated_shots"]
                _add_blocks_to_station_shots(station_shots, reused.get("blocks"))
                continue
        # Grow soft focus slightly if still short
        if primary and remaining >= 10:
            st, kind = _target_to_kind(primary)
            for i, s in enumerate(steps):
                if s["kind"] != "focus_drill" or not s.get("blocks"):
                    continue
                if s["blocks"][0]["station"] != st or s["blocks"][0]["kind"] != kind:
                    continue
                if not kind.endswith("_single"):
                    break
                cur = int(s["blocks"][0]["reps"])
                room = max(0, 40 - cur)
                add_reps = min(room, max(5, (min(remaining, 20) // 5) * 5))
                if add_reps < 5:
                    break
                new_reps = cur + add_reps
                new_blocks = _blocks(st, kind, new_reps)
                sets = new_reps // 5
                grown = _step(
                    kind="focus_drill",
                    title=s["title"],
                    detail=_detail_for_blocks(new_blocks, sets=sets)
                    + " · Miss → repeat that presentation",
                    why=s["why"],
                    blocks=new_blocks,
                    template_id=s["template_id"],
                    template_name=s["template_name"],
                )
                used += grown["estimated_shots"] - s["estimated_shots"]
                steps[i] = grown
                break
            else:
                break
            continue
        break

    # --- Sharpen: more scored rounds (cap total scored rounds on normal days) ---
    if phase == "sharpen" and not is_taper and day_type in ("mid", "high"):
        if (
            not load_cut
            and _scored_round_count(steps) < MAX_SCORED_ROUNDS_NORMAL
            and used + 25 <= budget + 20
        ):
            steps.append(
                _step(
                    kind="full_round",
                    title="Scored round",
                    detail="25-target ISSF round · score it",
                    why="Sharpen · more match-like rounds this phase",
                )
            )
            used += 25

    # --- Taper: mostly rounds + finals (reserve room for a final) ---
    if is_taper:
        final_reserve = 36
        full_rounds = 2
        session_floor = TAPER_SHOTS_MIN
        while used + full_rounds * 25 + final_reserve < session_floor:
            full_rounds += 1
        while used + full_rounds * 25 + final_reserve < budget:
            full_rounds += 1
        while (
            full_rounds > 1
            and used + full_rounds * 25 + final_reserve > budget + 25
            and used + (full_rounds - 1) * 25 + final_reserve >= session_floor
        ):
            full_rounds -= 1
        for i in range(full_rounds):
            steps.append(
                _step(
                    kind="full_round",
                    title=f"Full round {i + 1}" if full_rounds > 1 else "Full round",
                    detail="25-target ISSF round · score it",
                    why="Taper · match-like reps — stay sharp",
                )
            )
            used += 25
        for seg in _finals_ladder_steps():
            steps.append(seg)
            used += seg["estimated_shots"]
    elif (
        not early_phase  # base/build: cold only — full rounds wait until closer to comp
        and not load_cut
        and _scored_round_count(steps) < MAX_SCORED_ROUNDS_NORMAL
        and used + 25 <= budget + 15
        and used < max(MIN_TRAINING_SHOTS, budget - 15)
    ):
        # Extra rounds are first to go when short on time / under load cut
        steps.append(
            _step(
                kind="full_round",
                title="Closing round",
                detail="25-target ISSF round · score it",
                why=(
                    f"Closing round — max {MAX_SCORED_ROUNDS_NORMAL} scored rounds "
                    "on a normal day; drop this first if short on time"
                ),
            )
        )
        used += 25

    # --- Mental pressure LAST — mid/high + taper/sharpen; light Clean on base/build lows ---
    light_low_pressure = day_type == "low" and phase in ("base", "build")
    want_pressure = (
        is_taper
        or phase == "sharpen"
        or day_type in ("high", "mid")
        or light_low_pressure
    )
    if want_pressure:
        pressure_streak = 3 if light_low_pressure else streak
        # Prefer Finish Strong for the end; Start Strong OK if Finish already used mid-session.
        # Always attach mental end even if slightly over budget — finish the planned day.
        pressure = _pick_user_drill(
            user, prefer=("finish strong", "finish", "start strong") + pressure_prefer,
            used=used_ids,
        )
        if pressure:
            used_ids.add(pressure["template_id"])
            label = (
                f"Light mental end — Clean {pressure_streak}×"
                if light_low_pressure
                else f"Mental end — Clean {pressure_streak}×; miss restarts the WHOLE drill"
            )
            step = _user_drill_step(
                pressure,
                label,
                clean_run=True,
                clean_needed=pressure_streak,
                streak_default=pressure_streak,
            )
            steps.append(step)
            used += step["estimated_shots"]
        elif primary:
            st, kind = _target_to_kind(primary)
            if light_low_pressure:
                reps = 5
            elif is_taper:
                reps = 5
            elif day_type == "high":
                reps = 10
            else:
                reps = 8
            blocks = _blocks(st, kind, reps)
            per = _estimate_blocks(blocks)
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
                        else "Mental end — total restart on a miss builds match nerves"
                    ),
                    blocks=blocks,
                    template_id=f"{PLAN_PREFIX}pressure-{st}-{kind}",
                    template_name=f"Plan · Pressure St {st}",
                    clean_run=True,
                    clean_needed=pressure_streak,
                )
            )
            # Override estimated for streak budget
            steps[-1]["estimated_shots"] = per * pressure_streak
            steps[-1]["shots_per_pass"] = per
            used += per * pressure_streak

    # Floor fill when few/no saved drills — grow soft focus/pairs, never invent Maintenance.
    # Aim for day floor (low≥130, mid≥180, high≥250) within budget.
    floor = (
        HIGH_SHOTS_MIN
        if day_type == "high"
        else 180
        if day_type == "mid"
        else MIN_TRAINING_SHOTS
    )
    if not is_taper and primary and used < floor:
        st, kind = _target_to_kind(primary)
        for i, s in enumerate(steps):
            if s["kind"] != "focus_drill" or not s.get("blocks"):
                continue
            if s["blocks"][0]["station"] != st or s["blocks"][0]["kind"] != kind:
                continue
            if not kind.endswith("_single"):
                break
            cur = int(s["blocks"][0]["reps"])
            need = min(floor, budget) - used
            add_reps = min(max(0, 40 - cur), max(5, ((need + 4) // 5) * 5))
            if add_reps < 5:
                break
            new_reps = cur + add_reps
            new_blocks = _blocks(st, kind, new_reps)
            sets = new_reps // 5
            grown = _step(
                kind="focus_drill",
                title=s["title"],
                detail=_detail_for_blocks(new_blocks, sets=sets)
                + " · Miss → repeat that presentation",
                why=s["why"],
                blocks=new_blocks,
                template_id=s["template_id"],
                template_name=s["template_name"],
            )
            used += grown["estimated_shots"] - s["estimated_shots"]
            steps[i] = grown
            break
        if used < floor:
            for i, s in enumerate(steps):
                if s["kind"] != "focus_drill" or not s.get("blocks"):
                    continue
                b0 = s["blocks"][0]
                if b0["station"] != st or not str(b0["kind"]).endswith("_pair"):
                    continue
                cur = int(b0["reps"])
                need = min(floor, budget) - used
                add_pairs = min(20, max(2, (need + 1) // 2))
                new_reps = cur + add_pairs
                new_blocks = _blocks(st, b0["kind"], new_reps)
                grown = _step(
                    kind="focus_drill",
                    title=s["title"],
                    detail=_detail_for_blocks(new_blocks)
                    + " · Miss → repeat that presentation",
                    why=s["why"],
                    blocks=new_blocks,
                    template_id=s["template_id"],
                    template_name=s["template_name"],
                )
                used += grown["estimated_shots"] - s["estimated_shots"]
                steps[i] = grown
                break
        # Grow reverse if still short (high days without your drills)
        if used < floor:
            for i, s in enumerate(steps):
                if s["kind"] != "reverse" or not s.get("blocks"):
                    continue
                need = min(floor, budget) - used
                add_each = min(10, max(2, (need // 4)))  # 2 stations × 2 targets
                new_blocks = _blocks(3, "low_pair", add_each) + _blocks(5, "high_pair", add_each)
                # Replace with larger reverse rather than stacking
                pairs_each = max(int(s["blocks"][0]["reps"]), add_each)
                new_blocks = _blocks(3, "low_pair", pairs_each) + _blocks(
                    5, "high_pair", pairs_each
                )
                grown = _step(
                    kind="reverse",
                    title=s["title"],
                    detail=(
                        f"Station 3 low pair · {pairs_each} pairs · "
                        f"Station 5 high pair · {pairs_each} pairs"
                    ),
                    why=s["why"],
                    blocks=new_blocks,
                    template_id=s["template_id"],
                    template_name=s["template_name"],
                )
                used += grown["estimated_shots"] - s["estimated_shots"]
                steps[i] = grown
                break

    return {
        "day_type": day_type,
        "shot_target": budget,
        "shot_label": shot_label_for(day_type),
        "is_lesson": False,
        "estimated_shots": used,
        "reason": (
            f"{day_type.capitalize()} · {shot_label_for(day_type)} shots"
            + f" · Week focus: {week_focus['title']}"
        ),
        "steps": steps,
    }



def _week_day_types(
    phase: str,
    weeks_left: float,
    *,
    has_lesson: bool,
    on_site: bool = False,
) -> list[str]:
    """Sessions/week and intensity by phase.  High day is last (weekends).

    Frequency model (user preference + Mujika 2003):
    • base  3×/wk
    • build 4× early → 5× late
    • sharpen 6×/wk  (200–250/day, peak volume)
    • taper   6× → 5×/wk (100–130/day, full rounds + finals + pressure)
    • on-site arrive→PET: full rounds only
    • lesson days: one coach slot (empty) — coach decides
    """
    if on_site:
        # Arrive / OT / PET — full rounds only, no drill blocks
        return ["on_site", "on_site", "on_site", "on_site"]
    if phase == "taper":
        types = ["taper"] * (5 if weeks_left <= 1 else 6)
    elif phase == "sharpen":
        types = ["mid", "mid", "mid", "high", "high", "high"]
    elif phase == "build" and weeks_left <= 7:
        types = ["low", "mid", "mid", "mid", "high"]
    elif phase == "build":
        types = ["low", "mid", "mid", "high"]
    else:
        types = ["low", "mid", "high"]
    if has_lesson:
        # Replace a mid (not the weekend high) — coach decides that day
        for i, t in enumerate(types):
            if t == "mid":
                types[i] = "coach"
                break
        else:
            types.insert(max(0, len(types) - 1), "coach")
    # One match day per week from build onward (not base) — after coach slot
    if phase in ("build", "sharpen", "taper"):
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
    reverse_soft = _reverse_is_soft(shots)
    focus = week_focus_for(
        soft, phase=phase, week_index=week_index, reverse_soft=reverse_soft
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
            reverse_soft = _reverse_is_soft(week_shots)
            focus = week_focus_for(
                soft, phase=phase, week_index=week_index, reverse_soft=reverse_soft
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
        phase, wl, has_lesson=has_lesson, on_site=on_site
    )
    avail_cap, avail_note = _availability_for_week(week_start)
    if avail_cap is not None and len(day_types) > avail_cap:
        # Keep coach + later/heavier slots when clipping a short week
        if avail_cap <= 0:
            day_types = []
        else:
            keep: list[str] = []
            # Prefer keeping coach if present
            coach = [t for t in day_types if t == "coach"]
            rest = [t for t in day_types if t != "coach"]
            keep.extend(coach[:1])
            need = avail_cap - len(keep)
            # Take from the end (heavier / weekend) first for quality sessions
            keep.extend(rest[-need:] if need > 0 else [])
            day_types = keep[:avail_cap]
    # Flanking weeks: add sessions + shell volume to balance short/blackout weeks
    comp_extra, comp_vol, comp_note = _compensation_for_week(week_start)
    if not on_site and comp_extra > 0:
        day_types = _add_compensation_days(day_types, comp_extra)
        # Never exceed free days if this flank week also overlaps another blackout
        if avail_cap is not None and len(day_types) > avail_cap:
            day_types = day_types[:avail_cap] if avail_cap > 0 else []
    # No high-volume days inside the final ~72h before arrival (travel).
    if not on_site and (
        (arrival - week_end).days <= LAST_HARD_BEFORE_ARRIVAL_DAYS
        or (arrival - week_start).days <= LAST_HARD_BEFORE_ARRIVAL_DAYS
    ):
        day_types = [
            ("mid" if d == "high" else d) for d in day_types
        ]

    lesson_scale = LESSON_VOLUME_SCALE if has_lesson else 1.0
    scale = min(volume_scale, lesson_scale)
    # Only bump volume when we're not already in an ACWR danger cut
    if comp_vol > 1.0 and volume_scale >= 0.999:
        scale = scale * comp_vol
    if comp_note:
        avail_note = f"{avail_note} · {comp_note}" if avail_note else comp_note
    days_to_peak = (peak - mid).days
    days_to_arrival = (arrival - mid).days
    # Full 125 qual sim ~11–21d before arrival (before dress week) — prefer weekend high
    if (
        not on_site
        and phase in ("sharpen", "taper")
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
    # Dress rehearsal: heaviest home sim ~4–10 days before arrival (prefer dual-peak slot)
    if (
        not on_site
        and phase in ("sharpen", "taper")
        and 4 <= days_to_arrival <= 10
    ):
        placed_dress = False
        for prefer in ("dual_peak", "match", "high", "taper"):
            for i, t in enumerate(day_types):
                if t == prefer:
                    day_types[i] = "dress"
                    placed_dress = True
                    break
            if placed_dress:
                break
    # Last home days before travel/qual — on-site usually starts at arrival, so freeze
    # covers the final home window (≈ arrival prep + last 5d before qual).
    tech_freeze_week = (not on_site) and days_to_peak <= (
        TRAVEL_PREP_DAYS + TECH_FREEZE_DAYS
    )

    days: list[dict[str, Any]] = []
    for i, dtype in enumerate(day_types):
        is_lesson = dtype == "coach"
        day_scale = 1.0 if is_lesson or dtype == "on_site" else scale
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
            week_used_ids=week_used_ids,
            consider_names=consider_names,
        )
        # Track picks so later days in the same build stay diverse
        if week_used_ids is not None:
            for s in session.get("steps") or []:
                tid = s.get("template_id")
                if tid and not str(tid).startswith(PLAN_PREFIX):
                    week_used_ids.add(str(tid))
        day_hint = (
            "Coach lesson — no prescribed plan; log after"
            if dtype == "coach"
            else "On-site · open training / PET — full rounds only"
            if dtype == "on_site"
            else "Dress rehearsal — 125 qual → ~2h break → finals ladder"
            if dtype == "dress"
            else "Full qualification — 5 scored rounds (125 targets)"
            if dtype == "qual_125"
            else "Dual-peak — Qual rounds → break → Finals ladder"
            if dtype == "dual_peak"
            else "Match day — cold + scored rounds + Finish Strong (no soft focus)"
            if dtype == "match"
            else "Taper — mostly rounds + finals ladder"
            if dtype == "taper"
            else "Heavy day — plan this for the weekend"
            if dtype == "high"
            else "Moderate — settle, soft focus, mental end"
            if dtype == "mid"
            else "Light — settle, soft focus, light Clean end"
        )
        if freeze:
            day_hint += " · TECH FREEZE (no new technique)"
        if has_lesson and dtype not in ("coach", "on_site") and scale < 0.999:
            day_hint += " · lighter around lesson"
        if avail_note:
            day_hint += f" · {avail_note}"
        days.append(
            {
                "slot": i + 1,
                "label": f"Day {i + 1}",
                "note": day_hint,
                "day_type": dtype,
                "shot_label": shot_label_for(dtype),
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
            "full rounds only after Ba Duan Jin. "
            f"Qualification {peak.isoformat()}: stretch, then first live shell is the scored round."
        )
    else:
        phase_goal = PHASE_GOALS[phase]
    rest_bits = [
        f"Day {day_labels} — Complete a day to rebuild remaining days",
        "after day 3 soft focus pivots from this week's shots",
    ]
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
        "stability": _week_stability_plan(
            phase=phase,
            on_site=on_site,
            tech_freeze=tech_freeze_week,
            week_index=week_index,
        ),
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
    idx = 0
    while cur <= end:
        week_end = cur + timedelta(days=6)
        mid = cur + timedelta(days=3)
        wl = weeks_until(mid, peak)
        wl_display = weeks_until(mid, target)
        phase = phase_for_weeks(wl)
        has_lesson = not (week_end < lesson_start or cur > lesson_end)
        site_start = on_site_start_date(target)
        on_site = week_end >= site_start and cur < peak
        day_types = _week_day_types(
            phase, wl, has_lesson=has_lesson, on_site=on_site
        )
        avail_cap, _ = _availability_for_week(cur)
        if avail_cap is not None and len(day_types) > avail_cap:
            day_types = day_types[:avail_cap] if avail_cap > 0 else []
        comp_extra, _, _ = _compensation_for_week(cur)
        if not on_site and comp_extra > 0:
            day_types = _add_compensation_days(day_types, comp_extra)
            if avail_cap is not None and len(day_types) > avail_cap:
                day_types = day_types[:avail_cap] if avail_cap > 0 else []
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
                "sessions": len(day_types),
            }
        )
        cur += timedelta(days=7)
        idx += 1
    return weeks


def build_training_plan(
    conn: sqlite3.Connection,
    today: date | None = None,
) -> dict[str, Any]:
    from skeet_tracker.api_data import readiness_payload

    settings = get_plan_settings(conn)
    today = today or date.today()
    target = date.fromisoformat(settings["target_date"])
    lesson_start = date.fromisoformat(settings["lesson_start"])
    lesson_end = date.fromisoformat(settings["lesson_end"])
    shots = _rows(fetch_all_shots(conn))
    templates = list_templates(conn)

    peak = effective_peak_date(target)
    # Post-meet: take a break — no training prescription
    if today > peak:
        return {
            "target_date": settings["target_date"],
            "lesson_start": settings["lesson_start"],
            "lesson_end": settings["lesson_end"],
            "coach_notes": settings.get("coach_notes") or "",
            "today": today.isoformat(),
            "weeks_left": 0,
            "phase": "break",
            "phase_goal": (
                "Post-meet break — take a few weeks off. "
                "No plan until you set the next target."
            ),
            "weeks": [],
            "sessions_per_week": 0,
            "weekly_volume": 0,
            "volume_scale": 1.0,
            "load_alert": None,
            "peaking_model": "Meet complete — recovery transition.",
            "this_week": {
                "week_start": monday_of(today).isoformat(),
                "week_end": (monday_of(today) + timedelta(days=6)).isoformat(),
                "label": "Break",
                "is_current": True,
                "phase": "break",
                "phase_goal": (
                    "Post-meet break — rest and reset. "
                    "Come back when you're ready for the next block."
                ),
                "focus": {
                    "id": "break",
                    "title": "Time off",
                    "idea": "No sessions prescribed — recover.",
                },
                "days": [],
                "shoot_days": 0,
                "weekly_volume": 0,
                "rest_note": "Break after competition",
                "stability": None,
            },
            "active_week": None,
            "user_drills": [],
        }

    volume_scale = 1.0
    load_alert = None
    try:
        ready = readiness_payload(conn)
        zone = ready.get("acwr_zone")
        acwr = ready.get("acwr")
        # Advisory with trust: still auto-adjusts, framed as guidance you can feel out.
        if zone == "danger" or (isinstance(acwr, (int, float)) and acwr > 1.5):
            volume_scale = ACWR_DANGER_SCALE
            load_alert = (
                f"ACWR high ({acwr:.2f} · advisory) — volumes auto-shrunk "
                f"~{int(round((1 - ACWR_DANGER_SCALE) * 100))}% "
                "(extra rounds dropped first). Feel free to override if you know better."
            )
        elif isinstance(acwr, (int, float)) and acwr < 0.8:
            volume_scale = ACWR_LOW_SCALE
            load_alert = (
                f"ACWR low ({acwr:.2f} · advisory) — volumes bumped "
                f"~{int(round((ACWR_LOW_SCALE - 1) * 100))}%. "
                "Feel it out — keep if the week still feels good."
            )
    except Exception:
        pass

    this_monday = monday_of(today)
    path = _path_weeks(today, target, lesson_start, lesson_end)
    this_idx = next(
        (w["week_index"] for w in path if w["week_start"] == this_monday.isoformat()),
        0,
    )

    logged = fetch_plan_sessions(conn, this_monday.isoformat())
    completed_count = sum(1 for s in logged.values() if s.get("completed"))
    # Diversity: templates already used on completed/edited days this week
    week_used_ids: set[str] = set()
    for status in logged.values():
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
    )

    for day in this_week["days"]:
        status = logged.get(day["slot"], {})
        day["completed"] = bool(status.get("completed"))
        day["session_notes"] = status.get("notes") or ""
        day["completed_at"] = status.get("completed_at")
        day["frozen"] = False
        day["edited"] = False
        # Completed = freeze; incomplete + session_json = athlete edits before Complete
        snap = status.get("session_json")
        if snap:
            try:
                frozen = json.loads(snap)
                if isinstance(frozen, dict) and frozen.get("steps"):
                    day["session"] = frozen
                    day["shot_target"] = frozen.get("shot_target", day["shot_target"])
                    if day["completed"]:
                        day["frozen"] = True
                    else:
                        day["edited"] = True
            except (TypeError, json.JSONDecodeError):
                pass
    this_week["weekly_volume"] = sum(
        d["session"]["estimated_shots"] for d in this_week["days"]
    )

    stab = this_week.get("stability")
    if stab and stab.get("items"):
        stab_logged = fetch_plan_stability(conn, this_monday.isoformat())
        done_n = 0
        for it in stab["items"]:
            st = stab_logged.get(int(it["slot"]), {})
            it["completed"] = bool(st.get("completed"))
            it["notes"] = st.get("notes") or ""
            it["completed_at"] = st.get("completed_at")
            if it["completed"]:
                done_n += 1
        stab["completed_count"] = done_n

    # Only this week. Next week is rebuilt after these sessions are logged.
    return {
        "target_date": settings["target_date"],
        "lesson_start": settings["lesson_start"],
        "lesson_end": settings["lesson_end"],
        "coach_notes": settings.get("coach_notes") or "",
        "today": today.isoformat(),
        "weeks_left": round(max(0.0, weeks_until(today, target)), 1),
        "phase": this_week["phase"],
        "phase_goal": this_week["phase_goal"],
        "weeks": path,
        "sessions_per_week": this_week["shoot_days"],
        "weekly_volume": this_week.get("weekly_volume", 0),
        "volume_scale": volume_scale,
        "load_alert": load_alert,
        "peaking_model": (
            "Peak = qualification morning (day after PET). "
            f"Qual {qualification_date(target).isoformat()} · PET {pet_date(target).isoformat()} · "
            f"arrive {arrival_date(target).isoformat()} night "
            f"(train from {on_site_start_date(target).isoformat()}). "
            "Sharpen: scored match day; taper: dual-peak + finals ladder. "
            "Dress = full 125 + ~2h break + finals. "
            f"Tech freeze last {TECH_FREEZE_DAYS}d. "
            "Soft = relatively weak vs peers (pairs favored). "
            "Post-meet: break. Thanksgiving 3 days; Dec 15–20 & 25–30 off."
        ),
        "this_week": this_week,
        "active_week": this_week,
        "user_drills": [
            {
                "template_id": t["template_id"],
                "name": t["name"],
                "target_count": t.get("target_count"),
            }
            for t in _user_drills(templates)
        ],
    }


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
