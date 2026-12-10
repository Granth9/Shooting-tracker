"""Readiness inputs: automatic daily load, daily check-in, and practice-vs-meet contrasts.

Load comes from shots you already log (plus any manual training_loads rows for
shooting that wasn't logged shot-by-shot, e.g. lessons). Check-ins follow the
athlete self-report literature (Saw et al. 2016): short subjective ratings track
the response to training better than most objective markers.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import date, timedelta
from typing import Any

CHECKIN_SCALES: tuple[str, ...] = ("sleep_quality", "energy", "stress", "soreness")
# All scales are 1–5 with 5 = best (well rested, full energy, calm, fresh).
CHECKIN_LABELS = {
    "sleep_quality": "Sleep quality",
    "energy": "Energy",
    "stress": "Calm (low stress)",
    "soreness": "Fresh (low soreness)",
}
LOW_SLEEP_HOURS = 7.0
BELOW_NORMAL_MARGIN = 0.5  # points below your own 28-day average on the 1–5 scale
MIN_DAYS_FOR_SLEEP_LINK = 4
PRACTICE_LOOKBACK_DAYS = 120
MEET_LOOKBACK_YEARS = 1  # this year and last
MIN_FULL_ROUNDS = 4


# ---------- Daily check-in ----------


def ensure_checkins_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS wellness_checkins (
            checkin_date TEXT PRIMARY KEY,
            sleep_hours REAL CHECK(sleep_hours IS NULL OR sleep_hours BETWEEN 0 AND 16),
            sleep_quality INTEGER CHECK(sleep_quality IS NULL OR sleep_quality BETWEEN 1 AND 5),
            energy INTEGER CHECK(energy IS NULL OR energy BETWEEN 1 AND 5),
            stress INTEGER CHECK(stress IS NULL OR stress BETWEEN 1 AND 5),
            soreness INTEGER CHECK(soreness IS NULL OR soreness BETWEEN 1 AND 5),
            notes TEXT NOT NULL DEFAULT '',
            updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
        """
    )


def save_checkin(conn: sqlite3.Connection, payload: dict[str, Any]) -> dict[str, Any]:
    ensure_checkins_table(conn)
    day = date.fromisoformat(str(payload["checkin_date"])[:10]).isoformat()
    values: dict[str, Any] = {"sleep_hours": payload.get("sleep_hours")}
    if values["sleep_hours"] is not None:
        hours = float(values["sleep_hours"])
        if not 0 <= hours <= 16:
            raise ValueError("sleep_hours must be 0–16")
        values["sleep_hours"] = round(hours, 1)
    for key in CHECKIN_SCALES:
        val = payload.get(key)
        if val is not None:
            val = int(val)
            if not 1 <= val <= 5:
                raise ValueError(f"{key} must be 1–5")
        values[key] = val
    notes = str(payload.get("notes") or "").strip()[:280]
    conn.execute(
        """
        INSERT INTO wellness_checkins
            (checkin_date, sleep_hours, sleep_quality, energy, stress, soreness, notes, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(checkin_date) DO UPDATE SET
            sleep_hours = excluded.sleep_hours,
            sleep_quality = excluded.sleep_quality,
            energy = excluded.energy,
            stress = excluded.stress,
            soreness = excluded.soreness,
            notes = excluded.notes,
            updated_at = excluded.updated_at
        """,
        (
            day,
            values["sleep_hours"],
            values["sleep_quality"],
            values["energy"],
            values["stress"],
            values["soreness"],
            notes,
        ),
    )
    conn.commit()
    return {"checkin_date": day, **values, "notes": notes}


def fetch_checkins(conn: sqlite3.Connection, *, since: date | None = None) -> list[dict[str, Any]]:
    ensure_checkins_table(conn)
    rows = conn.execute(
        "SELECT * FROM wellness_checkins WHERE checkin_date >= ? ORDER BY checkin_date",
        ((since or date(2000, 1, 1)).isoformat(),),
    ).fetchall()
    return [dict(r) for r in rows]


def _score(row: dict[str, Any]) -> float | None:
    vals = [row.get(k) for k in CHECKIN_SCALES if row.get(k) is not None]
    return sum(vals) / len(vals) if vals else None


def _daily_hit_rates(conn: sqlite3.Connection) -> dict[str, tuple[int, int]]:
    rows = conn.execute(
        """
        SELECT substr(r.timestamp, 1, 10) AS d, SUM(s.is_hit) AS hits, COUNT(*) AS n
        FROM shots s JOIN rounds r USING (round_id)
        GROUP BY d
        """
    ).fetchall()
    return {r["d"]: (int(r["hits"] or 0), int(r["n"] or 0)) for r in rows}


def wellness_summary(conn: sqlite3.Connection, today: date) -> dict[str, Any]:
    """Today's check-in vs your own 28-day normal, plus your personal sleep link."""
    rows = fetch_checkins(conn, since=today - timedelta(days=27))
    by_day = {r["checkin_date"]: r for r in rows}
    today_row = by_day.get(today.isoformat())
    prior = [r for r in rows if r["checkin_date"] < today.isoformat()]
    normal: dict[str, float | None] = {}
    for key in (*CHECKIN_SCALES, "sleep_hours"):
        vals = [r[key] for r in prior if r.get(key) is not None]
        normal[key] = round(sum(vals) / len(vals), 2) if vals else None
    prior_scores = [s for s in (_score(r) for r in prior) if s is not None]
    normal_score = sum(prior_scores) / len(prior_scores) if prior_scores else None

    flags: list[str] = []
    status = "none"
    if today_row:
        status = "normal"
        score = _score(today_row)
        if score is not None and normal_score is not None and len(prior_scores) >= 5:
            if score <= normal_score - BELOW_NORMAL_MARGIN:
                status = "below"
        for key in CHECKIN_SCALES:
            val, base = today_row.get(key), normal.get(key)
            if val is not None and base is not None and val <= base - 1:
                flags.append(CHECKIN_LABELS[key].split(" (")[0].lower())
            elif val is not None and val <= 2:
                flags.append(CHECKIN_LABELS[key].split(" (")[0].lower())
        hours = today_row.get("sleep_hours")
        if hours is not None and hours < LOW_SLEEP_HOURS:
            flags.append(f"{hours:g}h sleep")
        if flags and status == "normal":
            status = "watch"

    # Your own data: hit rate on days after short vs normal sleep (all checked-in days)
    all_rows = fetch_checkins(conn)
    rates = _daily_hit_rates(conn)
    short_h = short_n = long_h = long_n = 0
    short_days = long_days = 0
    for r in all_rows:
        hours = r.get("sleep_hours")
        day = rates.get(r["checkin_date"])
        if hours is None or not day or not day[1]:
            continue
        if hours < LOW_SLEEP_HOURS:
            short_h, short_n, short_days = short_h + day[0], short_n + day[1], short_days + 1
        else:
            long_h, long_n, long_days = long_h + day[0], long_n + day[1], long_days + 1
    sleep_link = None
    if short_days >= MIN_DAYS_FOR_SLEEP_LINK and long_days >= MIN_DAYS_FOR_SLEEP_LINK:
        sleep_link = {
            "short_rate": short_h / short_n,
            "normal_rate": long_h / long_n,
            "short_days": short_days,
            "normal_days": long_days,
        }
    else:
        sleep_link = {
            "short_days": short_days,
            "normal_days": long_days,
            "needed": MIN_DAYS_FOR_SLEEP_LINK,
        }

    return {
        "today": today_row,
        "status": status,
        "flags": flags,
        "normal": normal,
        "normal_days": len(prior),
        "recent": rows[-14:],
        "sleep_link": sleep_link,
        "labels": CHECKIN_LABELS,
    }


# ---------- Automatic daily load ----------


def daily_loads(conn: sqlite3.Connection, today: date) -> list[dict[str, Any]]:
    """Shells per day from logged shots; manual rows fill days you didn't log shot-by-shot."""
    logged = {
        r["d"]: int(r["n"])
        for r in conn.execute(
            """
            SELECT substr(r.timestamp, 1, 10) AS d, COUNT(*) AS n
            FROM shots s JOIN rounds r USING (round_id)
            GROUP BY d
            """
        ).fetchall()
        if r["d"]
    }
    manual = {
        str(r["load_date"])[:10]: float(r["workload"])
        for r in conn.execute("SELECT load_date, workload FROM training_loads").fetchall()
    }
    out = []
    for d in sorted(set(logged) | set(manual)):
        if date.fromisoformat(d) > today:
            continue
        auto = logged.get(d, 0)
        extra = manual.get(d, 0.0)
        out.append(
            {
                "load_date": d,
                "workload": float(max(auto, extra)),
                "logged": auto,
                "manual": extra,
            }
        )
    return out


def load_history(conn: sqlite3.Connection, today: date) -> dict[str, Any]:
    """Contiguous daily series from first shooting day to today (rest days = 0)."""
    rows = daily_loads(conn, today)
    if not rows:
        return {"days": [], "loads": [], "sufficient": False, "first": None, "last": None}
    first = date.fromisoformat(rows[0]["load_date"])
    by_day = {r["load_date"]: r["workload"] for r in rows}
    days: list[date] = []
    loads: list[float] = []
    d = first
    while d <= today:
        days.append(d)
        loads.append(float(by_day.get(d.isoformat(), 0.0)))
        d += timedelta(days=1)
    week = sum(loads[-7:])
    four_week = sum(loads[-28:]) / 4.0 if loads else 0.0
    return {
        "days": days,
        "loads": loads,
        "sufficient": len(days) >= 28,
        "first": first.isoformat(),
        "last": rows[-1]["load_date"],
        "week_shells": int(week),
        "four_week_avg": round(four_week, 1),
        "week_ratio": round(week / four_week, 2) if four_week else None,
    }


# ---------- Practice vs meet contrasts ----------


def _practice_rounds(conn: sqlite3.Connection, today: date) -> list[dict[str, Any]]:
    since = (today - timedelta(days=PRACTICE_LOOKBACK_DAYS)).isoformat()
    rows = conn.execute(
        """
        SELECT r.round_id, r.timestamp, r.wind_speed_mph,
               SUM(s.is_hit) AS hits, COUNT(*) AS n
        FROM rounds r JOIN shots s USING (round_id)
        WHERE r.format = 'issf_25' AND r.event_type != 'drill'
          AND substr(r.timestamp, 1, 10) >= ?
        GROUP BY r.round_id
        HAVING n = 25
        ORDER BY r.timestamp
        """,
        (since,),
    ).fetchall()
    return [dict(r) for r in rows]


def _meet_rounds(conn: sqlite3.Connection, today: date) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT name, year, rounds_json FROM competition_meets "
        "WHERE rounds_json IS NOT NULL AND year >= ?",
        (today.year - MEET_LOOKBACK_YEARS,),
    ).fetchall()
    out = []
    for r in rows:
        try:
            scores = [int(x) for x in json.loads(r["rounds_json"] or "[]")]
        except (TypeError, ValueError, json.JSONDecodeError):
            continue
        if scores:
            out.append({"name": r["name"], "year": r["year"], "rounds": scores})
    return out


def _per25(hits: int, n: int) -> float:
    return 25.0 * hits / n if n else 0.0


def contrasts(conn: sqlite3.Connection, today: date) -> list[dict[str, Any]]:
    """Plain-language comparisons; each says what it needs when data is missing."""
    practice = _practice_rounds(conn, today)
    meets = _meet_rounds(conn, today)
    out: list[dict[str, Any]] = []

    # 1. Practice vs meets (pressure)
    p_h = sum(int(r["hits"]) for r in practice)
    p_n = sum(int(r["n"]) for r in practice)
    m_scores = [s for m in meets for s in m["rounds"]]
    if len(practice) >= MIN_FULL_ROUNDS and len(m_scores) >= MIN_FULL_ROUNDS:
        a = _per25(p_h, p_n)
        b = sum(m_scores) / len(m_scores)
        out.append(
            {
                "id": "pressure",
                "label": "Practice vs meets",
                "a_label": f"Practice rounds ({len(practice)})",
                "a": round(a, 2),
                "b_label": f"Meet rounds ({len(m_scores)}, {len(meets)} meets)",
                "b": round(b, 2),
                "diff": round(b - a, 2),
                "takeaway": (
                    f"You score about {a - b:.1f} fewer per round at meets than in practice. "
                    "Pressure rounds (50-target, Finish Strong, solo match) are aimed at this gap."
                    if a - b >= 0.5
                    else "Your meet rounds are close to practice — pressure isn't costing much."
                ),
                "ready": True,
            }
        )
    else:
        out.append(
            {
                "id": "pressure",
                "label": "Practice vs meets",
                "ready": False,
                "need": f"Needs {MIN_FULL_ROUNDS}+ full practice rounds and meet round scores in Results.",
            }
        )

    # 2. Early vs late rounds in a meet day (each 5-round course: rounds 1–2 vs 4–5)
    early: list[int] = []
    late: list[int] = []
    for m in meets:
        for start in range(0, len(m["rounds"]) - 4, 5):
            course = m["rounds"][start:start + 5]
            if len(course) == 5:
                early += course[:2]
                late += course[3:]
    if len(early) >= 4:
        a = sum(early) / len(early)
        b = sum(late) / len(late)
        out.append(
            {
                "id": "fatigue",
                "label": "Early vs late meet rounds",
                "a_label": "Rounds 1–2 of each 125",
                "a": round(a, 2),
                "b_label": "Rounds 4–5",
                "b": round(b, 2),
                "diff": round(b - a, 2),
                "takeaway": (
                    f"You lose about {a - b:.1f} per round late in a 125 — train full 125s and the 50-target rounds."
                    if a - b >= 0.4
                    else (
                        f"You finish stronger than you start (+{b - a:.1f}) — the first two rounds are the ones to sharpen (cold round)."
                        if b - a >= 0.4
                        else "Steady across a 125 — no clear late fade."
                    )
                ),
                "ready": True,
            }
        )
    else:
        out.append(
            {
                "id": "fatigue",
                "label": "Early vs late meet rounds",
                "ready": False,
                "need": "Needs a meet with all five round scores in Results.",
            }
        )

    # 3. Calm vs windy practice
    calm = [r for r in practice if r["wind_speed_mph"] is not None and r["wind_speed_mph"] <= 5]
    windy = [r for r in practice if r["wind_speed_mph"] is not None and r["wind_speed_mph"] > 12]
    if len(calm) >= 2 and len(windy) >= 2:
        a = _per25(sum(int(r["hits"]) for r in calm), sum(int(r["n"]) for r in calm))
        b = _per25(sum(int(r["hits"]) for r in windy), sum(int(r["n"]) for r in windy))
        out.append(
            {
                "id": "wind",
                "label": "Calm vs windy",
                "a_label": f"Wind ≤5 mph ({len(calm)} rounds)",
                "a": round(a, 2),
                "b_label": f"Wind >12 mph ({len(windy)} rounds)",
                "b": round(b, 2),
                "diff": round(b - a, 2),
                "takeaway": (
                    f"Wind costs about {a - b:.1f} per round — shoot some sessions in it on purpose."
                    if a - b >= 0.5
                    else "Wind isn't costing you much."
                ),
                "ready": True,
            }
        )
    else:
        logged = sum(1 for r in practice if r["wind_speed_mph"] is not None)
        out.append(
            {
                "id": "wind",
                "label": "Calm vs windy",
                "ready": False,
                "need": (
                    f"Add wind speed when you log a round ({logged} logged so far) — "
                    "needs 2 calm (≤5 mph) and 2 windy (>12 mph) rounds."
                ),
            }
        )
    return out


def planned_break_note(today: date) -> str | None:
    """Calendar break (no live fire) — load will read low on purpose."""
    from skeet_tracker.plan import AVAILABILITY_CAPS

    for rule in AVAILABILITY_CAPS:
        if int(rule.get("max_sessions") or 0) == 0 and rule["start"] <= today <= rule["end"]:
            return str(rule["label"])
    return None
