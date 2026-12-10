"""Structured JSON payloads for the web UI (wraps existing analytics)."""

from __future__ import annotations

import re
import sqlite3
from datetime import date, datetime, timedelta
from typing import Any

from skeet_tracker.analytics.diagnostics import compute_diagnostics
from skeet_tracker.analytics.markov import (
    compute_markov,
    pair_details_from_shots,
    pairs_from_shots,
)
from skeet_tracker.analytics.periodization import (
    BanisterParams,
    acwr_series,
    banister_performance,
    compute_prs,
    daily_workload_series,
    round_hit_rates,
)
from skeet_tracker.analytics.stations import compute_sdi
from skeet_tracker.competitions import competition_timeline, results_payload
from skeet_tracker.drills import (
    build_payload,
    compose_payload,
    list_block_kinds,
    list_patterns,
    list_presets,
    list_templates,
)
from skeet_tracker.ingest import fetch_all_shots, fetch_rounds, fetch_training_loads
from skeet_tracker.sequence import (
    FORMAT_ISSF_25,
    FORMAT_ISSF_FINAL_36,
    FINAL_ELIMINATION_TARGETS,
    get_sequence,
    order_for_shot,
)


def _rows(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    return [dict(r) for r in rows]


def _slot_label(s) -> str:
    house = s.target_house.capitalize()
    if s.pair_position == 0:
        kind = "Single"
    else:
        order = order_for_shot(s.station, s.target_house, s.pair_position)
        bird = "1st" if s.pair_position == 1 else "2nd"
        kind = f"Reverse · {bird}" if order == "reverse" else bird
    label = f"St {s.station} · {house} · {kind}"
    if getattr(s, "stage", 0):
        label += f" · stage {s.stage}"
    return label


def sequence_payload(format_id: str = FORMAT_ISSF_25) -> dict[str, Any]:
    slots = get_sequence(format_id)
    return {
        "format": format_id,
        "target_count": len(slots),
        "elimination_targets": (
            list(FINAL_ELIMINATION_TARGETS)
            if format_id == FORMAT_ISSF_FINAL_36
            else None
        ),
        "slots": [
            {
                "sequence_order": s.sequence_order,
                "station": s.station,
                "target_house": s.target_house,
                "is_double": s.is_double,
                "pair_position": s.pair_position,
                "stage": s.stage,
                "label": _slot_label(s),
            }
            for s in slots
        ],
    }


def drills_payload(conn: sqlite3.Connection | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "presets": list_presets(),
        "patterns": list_patterns(),
        "block_kinds": list_block_kinds(),
        "stations": list(range(1, 9)),
        "max_targets": 100,
        "templates": [],
    }
    if conn is not None:
        payload["templates"] = list_templates(conn)
    return payload


def build_drill_payload(station: int, target_count: int, pattern: str) -> dict[str, Any]:
    return build_payload(station, target_count, pattern)


def compose_drill_payload(
    blocks: list[dict[str, Any]], name: str | None = None
) -> dict[str, Any]:
    return compose_payload(blocks, name=name)


def shot_volume(shots: list[dict[str, Any]]) -> dict[str, Any]:
    """Lifetime and today shot counts across every logged session."""
    today = date.today().isoformat()

    def pack(rows: list[dict[str, Any]]) -> dict[str, Any]:
        n = len(rows)
        hits = sum(1 for s in rows if s["is_hit"])
        return {"shots": n, "hits": hits, "rate": (hits / n) if n else None}

    by_day: dict[str, dict[str, Any]] = {}
    by_station: dict[int, dict[str, Any]] = {}
    today_rows: list[dict[str, Any]] = []
    for s in shots:
        day = str(s.get("timestamp") or "")[:10] or "unknown"
        if day == today:
            today_rows.append(s)
        bucket = by_day.setdefault(
            day, {"date": day, "shots": 0, "hits": 0, "round_shots": 0, "drill_shots": 0}
        )
        bucket["shots"] += 1
        bucket["hits"] += 1 if s["is_hit"] else 0
        if s.get("event_type") == "drill":
            bucket["drill_shots"] += 1
        else:
            bucket["round_shots"] += 1
        st = int(s["station"])
        sb = by_station.setdefault(st, {"station": st, "n": 0, "hits": 0})
        sb["n"] += 1
        sb["hits"] += 1 if s["is_hit"] else 0

    stations = []
    for sb in by_station.values():
        n = sb["n"]
        stations.append(
            {
                **sb,
                "misses": n - sb["hits"],
                "hit_rate": (sb["hits"] / n) if n else None,
            }
        )
    candidates = [s for s in stations if s["n"] >= 8 and s["misses"] > 0]
    weakest = (
        min(candidates, key=lambda s: (s["hit_rate"], -s["misses"], s["station"]))
        if candidates
        else None
    )
    days = sorted(by_day.values(), key=lambda d: d["date"])
    return {
        "lifetime": pack(shots),
        "today": pack(today_rows),
        "by_day": days[-14:],
        "weakest_station": weakest,
    }


def fetch_day_notes(conn: sqlite3.Connection) -> dict[str, str]:
    rows = conn.execute("SELECT note_date, notes FROM day_notes").fetchall()
    return {str(r["note_date"]): r["notes"] or "" for r in rows}


def save_day_note(conn: sqlite3.Connection, note_date: str, notes: str) -> dict[str, str]:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", note_date or ""):
        raise ValueError("date must be YYYY-MM-DD")
    text = (notes or "").strip()
    now = datetime.now().isoformat(sep=" ", timespec="seconds")
    conn.execute(
        """
        INSERT INTO day_notes (note_date, notes, updated_at)
        VALUES (?, ?, ?)
        ON CONFLICT(note_date) DO UPDATE SET
            notes = excluded.notes,
            updated_at = excluded.updated_at
        """,
        (note_date, text, now),
    )
    conn.commit()
    return {"note_date": note_date, "notes": text}


def _workload_history(loads: list[sqlite3.Row], today: date) -> dict[str, Any]:
    recent = [dict(row) for row in loads if date.fromisoformat(row["load_date"]) <= today]
    last = max((date.fromisoformat(row["load_date"]) for row in recent), default=None)
    end = min(last, today) if last else today
    first = end - timedelta(days=27)
    window = [row for row in recent if date.fromisoformat(row["load_date"]) >= first]
    return {
        "rows": window,
        "last_logged": last.isoformat() if last else None,
        "logged_days": len(window),
        "sufficient": bool(last and today - last <= timedelta(days=1) and len(window) == 28),
    }


def _contrasts(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    from skeet_tracker.readiness import contrasts

    return contrasts(conn, date.today())


def dashboard_payload(conn: sqlite3.Connection) -> dict[str, Any]:
    rounds = fetch_rounds(conn)
    shots = _rows(fetch_all_shots(conn))
    loads = fetch_training_loads(conn)

    if not rounds:
        return {
            "empty": True,
            "rounds": 0,
            "overall": None,
            "recent_form": None,
            "by_event": {},
            "diagnostics": None,
            "readiness": None,
            "recent_rounds": [],
            "full_rounds": [],
            "combined": None,
            "combined_hits": 0,
            "combined_shots": 0,
            "full_round_rate": None,
            "full_round_hits": 0,
            "full_round_shots": 0,
            "full_round_rate_all": None,
            "full_round_hits_all": 0,
            "full_round_shots_all": 0,
            "full_round_rate_last5": None,
            "full_round_hits_last5": 0,
            "full_round_shots_last5": 0,
            "full_round_rate_last10": None,
            "full_round_hits_last10": 0,
            "full_round_shots_last10": 0,
            "competition_timeline": competition_timeline(conn),
            "volume": shot_volume([]),
            "day_notes": fetch_day_notes(conn),
            "watch_targets": [],
        }

    # Overall excludes drills so competition form stays clean; include all for volume
    comp = [r for r in rounds if r["event_type"] != "drill"]
    drill_rounds = [r for r in rounds if r["event_type"] == "drill"]

    def _rate(rows: list) -> tuple[int, int, float | None]:
        h = sum(int(r["hits"]) for r in rows)
        s = sum(int(r["shots"]) for r in rows)
        return h, s, (h / s if s else None)

    combined_hits, combined_shots, combined = _rate(list(rounds))
    full_hits, full_shots, full_rate = _rate(comp)
    # Form % from recent full rounds only — early/lifetime rounds don't drag it down.
    last5_hits, last5_shots, last5_rate = _rate(list(comp)[-5:])
    last10_hits, last10_shots, last10_rate = _rate(list(comp)[-10:])
    # Keep `overall` aligned with the headline full-round form (last 10).
    total_hits, total_shots, overall = last10_hits, last10_shots, last10_rate
    drill_hits, drill_shots, drill_rate = _rate(drill_rounds)

    by_event: dict[str, dict[str, Any]] = {}
    for r in rounds:
        et = r["event_type"]
        bucket = by_event.setdefault(et, {"hits": 0, "shots": 0, "n": 0})
        bucket["hits"] += int(r["hits"])
        bucket["shots"] += int(r["shots"])
        bucket["n"] += 1
    for et, b in by_event.items():
        b["rate"] = b["hits"] / b["shots"] if b["shots"] else None

    # Full-round form stays on practice / qual / final, even when drills exist the same day.
    rates = round_hit_rates(comp)
    recent = rates[-5:] if rates else []
    recent_form = sum(recent) / len(recent) if recent else None

    # Diagnostics from competition shots only
    comp_shots = [s for s in shots if s.get("event_type") != "drill"]
    diag = compute_diagnostics(comp_shots)

    from skeet_tracker.readiness import load_history

    history = load_history(conn, date.today())
    days, workloads = history["days"], history["loads"]
    last_acwr = None
    last_p = None
    if history["sufficient"]:
        last_acwr = acwr_series(workloads)[-1]
        last_p = banister_performance(workloads, BanisterParams())[-1]
    prs = compute_prs(rates, acwr=last_acwr, banister_p=last_p)

    def _session(r) -> dict[str, Any]:
        shots_n = int(r["shots"])
        hits = int(r["hits"])
        return {
            "round_id": r["round_id"],
            "event_type": r["event_type"],
            "format": r["format"] if "format" in r.keys() else "issf_25",
            "drill_name": r["drill_name"] if "drill_name" in r.keys() else None,
            "timestamp": r["timestamp"],
            "hits": hits,
            "shots": shots_n,
            "rate": hits / shots_n if shots_n else None,
            "location": r["location"],
            "round_number": r["round_number"],
            "wind_speed_mph": r["wind_speed_mph"],
            "notes": r["notes"] if "notes" in r.keys() else None,
        }

    sessions = [_session(r) for r in list(rounds)[::-1]]
    recent_rounds = sessions[:40]
    full_rounds = [_session(r) for r in comp]

    return {
        "empty": False,
        "rounds": len(rounds),
        "competition_sessions": len(comp),
        "drill_sessions": len(drill_rounds),
        "overall": overall,
        "overall_hits": total_hits,
        "overall_shots": total_shots,
        "combined": combined,
        "combined_hits": combined_hits,
        "combined_shots": combined_shots,
        "full_round_rate": last10_rate if last10_shots else full_rate,
        "full_round_hits": last10_hits if last10_shots else full_hits,
        "full_round_shots": last10_shots if last10_shots else full_shots,
        "full_round_rate_all": full_rate,
        "full_round_hits_all": full_hits,
        "full_round_shots_all": full_shots,
        "full_round_rate_last5": last5_rate,
        "full_round_hits_last5": last5_hits,
        "full_round_shots_last5": last5_shots,
        "full_round_rate_last10": last10_rate,
        "full_round_hits_last10": last10_hits,
        "full_round_shots_last10": last10_shots,
        "full_rounds": full_rounds,
        "drill_rate": drill_rate,
        "drill_hits": drill_hits,
        "drill_shots": drill_shots,
        "recent_form": recent_form,
        "by_event": by_event,
        "diagnostics": {
            "delta_p": diag.delta_p,
            "delta_fatigue": diag.delta_fatigue,
            "delta_wind": diag.delta_wind,
            "practice_rate": diag.practice_rate,
            "qualification_rate": diag.qualification_rate,
            "early_rate": diag.early_rate,
            "late_rate": diag.late_rate,
            "calm_rate": diag.calm_rate,
            "windy_rate": diag.windy_rate,
        },
        "contrasts": _contrasts(conn),
        "readiness": {
            "prs": prs.prs,
            "status": prs.status,
            "status_label": prs.status_label,
            "status_detail": prs.status_detail,
            "form_signal": prs.form_signal,
            "load_signal": prs.load_signal,
            "rfr": prs.rfr,
            "slope_form": prs.slope_form,
            "phi_taper": prs.phi_taper,
            "acwr": prs.acwr,
            "acwr_zone": prs.acwr_zone,
            "short_term_rate": prs.short_term_rate,
            "long_term_rate": prs.long_term_rate,
            "banister_p": prs.banister_p,
            "load_days": len(days),
        },
        "recent_rounds": recent_rounds,
        "competition_timeline": competition_timeline(conn),
        "volume": shot_volume(shots),
        "day_notes": fetch_day_notes(conn),
        "watch_targets": target_breakdown(shots)["focus"],
    }


def competitions_payload(conn: sqlite3.Connection) -> dict[str, Any]:
    return results_payload(conn)


def _add_comparison_day(
    periods: dict[str, Any], period: str, counts: dict[str, int]
) -> None:
    totals = periods.setdefault(period, {
        "hits": 0, "attempts": 0, "days": 0, "busiest_day_attempts": 0,
    })
    totals["hits"] += counts["hits"]
    totals["attempts"] += counts["attempts"]
    totals["days"] += 1
    totals["busiest_day_attempts"] = max(totals["busiest_day_attempts"], counts["attempts"])


def station_comparison_payload(
    conn: sqlite3.Connection, today: date | None = None, *, review_date: date | None = None,
) -> dict[str, Any]:
    """Compare logged outcomes in two equal calendar windows."""
    today = today or date.today()
    recent_start = review_date or (today - timedelta(days=27))
    recent_end = recent_start + timedelta(days=27)
    prior_end = recent_start - timedelta(days=1)
    prior_start = prior_end - timedelta(days=27)
    rows = conn.execute(
        """
        WITH observations AS (
            SELECT s.station, s.is_hit, lower(s.target_house) AS house,
                   CASE WHEN s.is_double THEN NULLIF(s.pair_position, 0) ELSE 0 END AS position,
                   substr(r.timestamp, 1, 10) AS logged_day,
                   CASE WHEN r.event_type = 'drill' THEN 'drills' ELSE 'rounds' END AS source
            FROM shots AS s
            JOIN rounds AS r USING (round_id)
            WHERE s.station BETWEEN 1 AND 8
              AND ((r.event_type = 'drill' AND r.format = 'drill')
                OR (r.event_type IN ('practice', 'qualification') AND r.format = ?))
        )
        SELECT station, source, logged_day, house, position, SUM(is_hit) AS hits,
               COUNT(*) AS attempts
        FROM observations
        WHERE logged_day BETWEEN ? AND ?
        GROUP BY station, source, logged_day, house, position
        ORDER BY station, logged_day, source, position, house
        """,
        (FORMAT_ISSF_25, prior_start.isoformat(), min(today, recent_end).isoformat()),
    )
    split = recent_start.isoformat()
    stations: dict[int, dict[str, Any]] = {}
    for row in rows:
        station, day, source = row["station"], row["logged_day"], row["source"]
        entry = stations.setdefault(station, {
            "station": station, "rounds": {}, "drills": {}, "daily": {}, "presentations": {},
        })
        day_entry = entry["daily"].setdefault(day, {"date": day})
        day_counts = day_entry.setdefault(source, {"hits": 0, "attempts": 0})
        counts = {"hits": row["hits"], "attempts": row["attempts"]}
        day_counts["hits"] += counts["hits"]
        day_counts["attempts"] += counts["attempts"]
        house, position = row["house"], row["position"]
        if house in ("high", "low") and position in (0, 1, 2):
            presentation = entry["presentations"].setdefault((house, position), {
                "house": house, "position": position, "rounds": {}, "drills": {},
            })
            period = "recent" if day >= split else "prior"
            _add_comparison_day(presentation[source], period, counts)

    for entry in stations.values():
        entry["daily"] = list(entry["daily"].values())
        for row in entry["daily"]:
            period = "recent" if row["date"] >= split else "prior"
            for source in ("rounds", "drills"):
                if source in row:
                    _add_comparison_day(entry[source], period, row[source])
        presentations = entry["presentations"]
        entry["presentations"] = [
            presentations[key] for key in sorted(presentations, key=lambda key: (key[1], key[0]))
        ]
    return {
        "recent": {"start": split, "end": recent_end.isoformat()},
        "prior": {"start": prior_start.isoformat(), "end": prior_end.isoformat()},
        "stations": list(stations.values()),
    }


def target_breakdown(shots: list[dict[str, Any]]) -> dict[str, Any]:
    """Split each station into high/low and, for pairs, first bird vs second bird."""
    buckets: dict[tuple, dict[str, Any]] = {}
    misses: list[dict[str, Any]] = []
    for shot in shots:
        house = str(shot.get("target_house") or "").lower()
        if house not in ("high", "low") or shot.get("station") is None:
            continue
        station = int(shot["station"])
        is_double = bool(shot.get("is_double"))
        position = int(shot.get("pair_position") or 0)
        if is_double and position in (1, 2):
            kind = "double"
            bird: int | None = position
        else:
            kind = "single"
            bird = None
        key = (station, house, kind, bird)
        bucket = buckets.get(key)
        if bucket is None:
            bucket = {
                "station": station,
                "house": house,
                "kind": kind,
                "bird": bird,
                "order": order_for_shot(station, house, position) if kind == "double" else None,
                "hits": 0,
                "n": 0,
            }
            buckets[key] = bucket
        bucket["n"] += 1
        if shot.get("is_hit"):
            bucket["hits"] += 1
        else:
            misses.append(
                {
                    "timestamp": shot.get("timestamp"),
                    "station": station,
                    "house": house,
                    "kind": kind,
                    "bird": bird,
                    "order": order_for_shot(station, house, position) if kind == "double" else None,
                    "event_type": shot.get("event_type"),
                    "drill_name": shot.get("drill_name"),
                }
            )
    targets = []
    for bucket in buckets.values():
        n = bucket["n"]
        bucket["misses"] = n - bucket["hits"]
        bucket["hit_rate"] = bucket["hits"] / n if n else None
        targets.append(bucket)
    targets.sort(
        key=lambda t: (
            t["station"],
            0 if t["kind"] == "single" else 1,
            0 if t.get("order") != "reverse" else 1,
            t["bird"] or 0,
            t["house"],
        )
    )
    focus = [t for t in targets if t["n"] >= 4 and t["misses"] > 0]
    focus.sort(key=lambda t: (t["hit_rate"], -t["misses"], t["station"]))
    misses.sort(key=lambda m: str(m.get("timestamp") or ""), reverse=True)
    return {"targets": targets, "focus": focus[:3], "recent_misses": misses[:20]}


def stations_payload(conn: sqlite3.Connection) -> dict[str, Any]:
    shots = _rows(fetch_all_shots(conn))
    if not shots:
        return {
            "stations": [],
            "by_volume": [],
            "most_shot": None,
            "least_shot": None,
            "total_shots": 0,
            "targets": [],
            "focus": [],
            "recent_misses": [],
        }

    results = compute_sdi(shots)
    # Hit counts per station from raw shots
    hits_by_st: dict[int, int] = {i: 0 for i in range(1, 9)}
    n_by_st: dict[int, int] = {i: 0 for i in range(1, 9)}
    for s in shots:
        st = int(s["station"])
        n_by_st[st] = n_by_st.get(st, 0) + 1
        if s["is_hit"]:
            hits_by_st[st] = hits_by_st.get(st, 0) + 1

    stations = []
    for s in results:
        n = s.n_single + s.n_double_1 + s.n_double_2
        hits = hits_by_st.get(s.station, 0)
        stations.append(
            {
                "station": s.station,
                "sdi": s.sdi,
                "hit_rate_single": s.hit_rate_single,
                "hit_rate_double_1": s.hit_rate_double_1,
                "hit_rate_double_2": s.hit_rate_double_2,
                "n_single": s.n_single,
                "n_double_1": s.n_double_1,
                "n_double_2": s.n_double_2,
                "n": n,
                "hits": hits,
                "hit_rate": (hits / n) if n else None,
            }
        )

    total = sum(s["n"] for s in stations)
    by_volume = sorted(stations, key=lambda s: (-s["n"], s["station"]))
    with_shots = [s for s in by_volume if s["n"] > 0]
    most = with_shots[0] if with_shots else None
    # Least among stations that have been shot at least once; if some never shot, those are least
    never = [s for s in stations if s["n"] == 0]
    if never:
        least = min(never, key=lambda s: s["station"])
        least = {**least, "never_shot": True}
    elif with_shots:
        least = min(with_shots, key=lambda s: (s["n"], s["station"]))
        least = {**least, "never_shot": False}
    else:
        least = None

    ranked_sdi = sorted(stations, key=lambda s: s["sdi"], reverse=True)
    breakdown = target_breakdown(shots)
    return {
        "stations": ranked_sdi,
        "by_volume": by_volume,
        "most_shot": most,
        "least_shot": least,
        "total_shots": total,
        "targets": breakdown["targets"],
        "focus": breakdown["focus"],
        "recent_misses": breakdown["recent_misses"],
    }


def _pair_group(details: list[dict[str, Any]]) -> dict[str, Any]:
    counts = {"hh": 0, "hm": 0, "mh": 0, "mm": 0}
    by_station: dict[int, dict[str, int]] = {}
    for pair in details:
        if pair["t1_hit"] and pair["t2_hit"]:
            counts["hh"] += 1
        elif pair["t1_hit"] and not pair["t2_hit"]:
            counts["hm"] += 1
        elif not pair["t1_hit"] and pair["t2_hit"]:
            counts["mh"] += 1
        else:
            counts["mm"] += 1
        bucket = by_station.setdefault(
            pair["station"],
            {"station": pair["station"], "pairs": 0, "second_hits": 0, "lost_second": 0, "both_hit": 0},
        )
        bucket["pairs"] += 1
        if pair["t2_hit"]:
            bucket["second_hits"] += 1
        if pair["t1_hit"] and pair["t2_hit"]:
            bucket["both_hit"] += 1
        if pair["t1_hit"] and not pair["t2_hit"]:
            bucket["lost_second"] += 1
    stations = []
    for bucket in by_station.values():
        n = bucket["pairs"]
        stations.append(
            {
                **bucket,
                "second_rate": bucket["second_hits"] / n if n else None,
                "both_rate": bucket["both_hit"] / n if n else None,
            }
        )
    stations.sort(key=lambda s: (s["both_rate"] if s["both_rate"] is not None else 1, -s["pairs"]))
    first_hits = counts["hh"] + counts["hm"]
    total = sum(counts.values())
    return {
        "total": total,
        "counts": counts,
        "first_hits": first_hits,
        "second_after_hit": counts["hh"],
        "second_after_hit_rate": (counts["hh"] / first_hits) if first_hits else None,
        "by_station": stations,
    }


def doubles_payload(conn: sqlite3.Connection) -> dict[str, Any]:
    shots = _rows(fetch_all_shots(conn))
    details = pair_details_from_shots(shots)
    if not details:
        return {"empty": True}
    pairs = pairs_from_shots(shots)
    m = compute_markov(pairs)
    regular = _pair_group([p for p in details if p.get("order") != "reverse"])
    reverse = _pair_group([p for p in details if p.get("order") == "reverse"])
    combined = _pair_group(details)
    after_hit = m.n_hh + m.n_hm
    return {
        "empty": False,
        "total_doubles": m.total_doubles,
        "counts": {"hh": m.n_hh, "hm": m.n_hm, "mh": m.n_mh, "mm": m.n_mm},
        "second_after_hit": m.n_hh,
        "first_hits": after_hit,
        "second_after_hit_rate": (m.n_hh / after_hit) if after_hit else None,
        "second_rate": m.e_t,
        "by_station": combined["by_station"],
        "regular": regular,
        "reverse": reverse,
        "p_h_given_h": m.p_h_given_h,
        "p_m_given_h": m.p_m_given_h,
        "p_h_given_m": m.p_h_given_m,
        "p_m_given_m": m.p_m_given_m,
        "e_t": m.e_t,
        "d_f": m.d_f,
        "or_double": m.or_double,
    }


def readiness_payload(conn: sqlite3.Connection, *, today: date | None = None) -> dict[str, Any]:
    """Peak shape from form (full rounds) + load (logged shells) + daily check-in."""
    from skeet_tracker.readiness import (
        load_history,
        planned_break_note,
        wellness_summary,
    )

    today = today or date.today()
    rounds = fetch_rounds(conn)
    comp = [r for r in rounds if r["event_type"] != "drill"]
    rates = round_hit_rates(comp)
    hist = load_history(conn, today)
    days, workloads = hist["days"], hist["loads"]
    last_acwr = None
    last_p = None
    series: list[dict[str, Any]] = []
    if workloads:
        p_series = banister_performance(workloads, BanisterParams())
        acwrs = acwr_series(workloads)
        if hist["sufficient"]:
            last_p = p_series[-1]
            last_acwr = acwrs[-1]
        for d, w, p, a in list(zip(days, workloads, p_series, acwrs))[-28:]:
            series.append(
                {"date": d.isoformat(), "workload": w, "banister_p": p, "acwr": a}
            )
    prs = compute_prs(rates, acwr=last_acwr, banister_p=last_p)
    wellness = wellness_summary(conn, today)
    break_note = planned_break_note(today)
    detail = prs.status_detail
    status, label = prs.status, prs.status_label
    if break_note and prs.load_signal == "low":
        status, label = "break", "On planned break"
        detail = f"{break_note} — low load is expected, not a problem."
    if wellness["status"] == "below":
        detail += (
            " Today's check-in is below your normal"
            + (f" ({', '.join(wellness['flags'])})" if wellness["flags"] else "")
            + " — keep the session, skip the extras."
        )
    elif wellness["status"] == "watch":
        detail += f" Check-in: watch {', '.join(wellness['flags'])}."
    return {
        "prs": prs.prs,
        "status": status,
        "status_label": label,
        "status_detail": detail,
        "form_signal": prs.form_signal,
        "load_signal": prs.load_signal,
        "rfr": prs.rfr,
        "slope_form": prs.slope_form,
        "phi_taper": prs.phi_taper,
        "acwr": prs.acwr,
        "acwr_zone": prs.acwr_zone,
        "short_term_rate": prs.short_term_rate,
        "long_term_rate": prs.long_term_rate,
        "banister_p": prs.banister_p,
        "series": series,
        "has_loads": bool(workloads),
        "workload_last_logged": hist["last"],
        "workload_logged_days": len(days),
        "workload_sufficient": hist["sufficient"],
        "week_shells": hist.get("week_shells"),
        "four_week_avg": hist.get("four_week_avg"),
        "week_ratio": hist.get("week_ratio"),
        "planned_break": break_note,
        "wellness": wellness,
    }