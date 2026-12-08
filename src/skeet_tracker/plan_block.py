"""Approved training blocks — coach/athlete chooses the drills; Planner runs them.

Does not invent live-fire prescriptions from station misses or auto-adjust dose.
You approve a sequence once; the app schedules it and serves the next session.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Literal

import json
import sqlite3

from skeet_tracker.plan import (
    fetch_plan_sessions,
    get_plan_settings,
    monday_of,
    save_plan_session,
    save_planner_prefs,
)


ReplaceScope = Literal["this_day", "future"]


def _now() -> str:
    return datetime.now().isoformat(sep=" ", timespec="seconds")


def _session_summary(session: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not session:
        return []
    out = []
    for s in session.get("steps") or []:
        if s.get("kind") in ("mobility", "setup", "break"):
            continue
        if not (s.get("estimated_shots") or 0) and s.get("kind") != "coach":
            continue
        out.append(
            {
                "title": s.get("title"),
                "role_label": s.get("role_label") or s.get("role"),
                "estimated_shots": s.get("estimated_shots"),
                "kind": s.get("kind"),
                "template_id": s.get("template_id"),
            }
        )
    return out[:8]


def get_approved_block(prefs: dict[str, Any] | None) -> dict[str, Any] | None:
    block = (prefs or {}).get("approved_block")
    if not isinstance(block, dict) or not block.get("week_start"):
        return None
    if not isinstance(block.get("sessions"), list):
        return None
    return block


def block_for_week(
    prefs: dict[str, Any] | None, week_start: str
) -> dict[str, Any] | None:
    block = get_approved_block(prefs)
    if not block or block.get("week_start") != week_start:
        return None
    return block


def _snapshot_day(day: dict[str, Any]) -> dict[str, Any]:
    session = day.get("session") or {}
    return {
        "slot": int(day.get("slot") or 0),
        "label": day.get("label") or f"Day {day.get('slot')}",
        "day_type": day.get("day_type"),
        "shot_label": day.get("shot_label"),
        "primary": session,
        "backup": None,
        "use_backup": False,
        "drill_list": _session_summary(session),
    }


def approve_week_block(
    conn: sqlite3.Connection,
    *,
    today: date | None = None,
    review_date: str | None = None,
    sessions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Approve this week's sequence and pin each open day.

    If ``sessions`` is omitted, snapshots the live plan for this week.
    Does not change volume/intensity rules — only freezes the chosen drills/order.
    """
    from skeet_tracker.plan import build_training_plan

    today = today or date.today()
    plan = build_training_plan(conn, today=today)
    week = plan["this_week"]
    week_start = week["week_start"]
    live_days = [d for d in week.get("days") or [] if not d.get("skipped")]

    if sessions is not None:
        snap: list[dict[str, Any]] = []
        by_slot = {int(d.get("slot") or 0): d for d in live_days}
        for raw in sessions:
            slot = int(raw.get("slot") or 0)
            day = by_slot.get(slot) or {}
            primary = raw.get("primary") or raw.get("session") or day.get("session") or {}
            backup = raw.get("backup")
            entry = {
                "slot": slot,
                "label": raw.get("label") or day.get("label") or f"Day {slot}",
                "day_type": raw.get("day_type") or day.get("day_type"),
                "shot_label": raw.get("shot_label") or day.get("shot_label"),
                "primary": primary,
                "backup": backup if isinstance(backup, dict) else None,
                "use_backup": bool(raw.get("use_backup")),
                "drill_list": _session_summary(primary),
            }
            snap.append(entry)
    else:
        snap = [_snapshot_day(d) for d in live_days if int(d.get("slot") or 0)]

    if not snap:
        raise ValueError("No sessions to approve this week")

    # Default review day: last calendar day of the week (Sunday)
    monday = monday_of(date.fromisoformat(week_start))
    default_review = (monday + timedelta(days=6)).isoformat()
    rev = review_date or default_review
    date.fromisoformat(rev)  # validate

    block = {
        "week_start": week_start,
        "approved_at": _now(),
        "review_date": rev,
        "sessions": snap,
    }
    save_planner_prefs(conn, {"approved_block": block})

    # Pin primary (or active backup) onto each incomplete slot
    logged = fetch_plan_sessions(conn, week_start)
    for entry in snap:
        slot = int(entry["slot"])
        prior = logged.get(slot, {})
        if prior.get("completed"):
            continue
        active = (
            entry["backup"]
            if entry.get("use_backup") and entry.get("backup")
            else entry.get("primary")
        )
        if not isinstance(active, dict) or not active.get("steps"):
            continue
        save_plan_session(
            conn,
            week_start=week_start,
            day_slot=slot,
            session_json=json.dumps(active),
            notes=prior.get("notes"),
            clear_date_override=True,
        )

    rebuilt = build_training_plan(conn, today=today)
    return {
        "ok": True,
        "approved_block": block,
        "this_week": rebuilt["this_week"],
        "next_week": rebuilt.get("next_week"),
        "next_session": rebuilt.get("next_session"),
        "planner_decision": rebuilt.get("planner_decision"),
    }


def clear_week_block(conn: sqlite3.Connection, *, today: date | None = None) -> dict[str, Any]:
    """Drop the approved block (days stay pinned until you Undo / rebuild)."""
    from skeet_tracker.plan import build_training_plan

    save_planner_prefs(conn, {"approved_block": None})
    rebuilt = build_training_plan(conn, today=today)
    return {
        "ok": True,
        "approved_block": None,
        "this_week": rebuilt["this_week"],
        "next_session": rebuilt.get("next_session"),
    }


def replace_block_session(
    conn: sqlite3.Connection,
    *,
    week_start: str,
    day_slot: int,
    session: dict[str, Any],
    scope: ReplaceScope = "this_day",
    as_backup: bool = False,
    today: date | None = None,
) -> dict[str, Any]:
    """Replace one approved session.

    scope=this_day — only that slot.
    scope=future — that slot and later incomplete slots in the block
                   (same template update for the rest of the block).
    as_backup — store as backup instead of primary.
    """
    from skeet_tracker.plan import build_training_plan

    if not isinstance(session, dict) or not session.get("steps"):
        raise ValueError("session must include steps")
    settings = get_plan_settings(conn)
    block = block_for_week(settings.get("planner_prefs"), week_start)
    if not block:
        raise ValueError("No approved block for this week — approve the block first")

    sessions = list(block.get("sessions") or [])
    idx = next(
        (i for i, s in enumerate(sessions) if int(s.get("slot") or 0) == day_slot),
        None,
    )
    if idx is None:
        raise ValueError("day_slot not in the approved block")

    logged = fetch_plan_sessions(conn, week_start)
    targets: list[int] = []
    if scope == "this_day":
        targets = [idx]
    else:
        for i in range(idx, len(sessions)):
            slot = int(sessions[i].get("slot") or 0)
            if logged.get(slot, {}).get("completed"):
                continue
            targets.append(i)

    summary = _session_summary(session)
    for i in targets:
        entry = dict(sessions[i])
        slot = int(entry["slot"])
        if as_backup:
            entry["backup"] = session
            entry["use_backup"] = False
        else:
            entry["primary"] = session
            entry["drill_list"] = summary
            entry["use_backup"] = False
            save_plan_session(
                conn,
                week_start=week_start,
                day_slot=slot,
                session_json=json.dumps(session),
                notes=logged.get(slot, {}).get("notes"),
            )
        sessions[i] = entry

    block = {**block, "sessions": sessions, "updated_at": _now()}
    save_planner_prefs(conn, {"approved_block": block})
    rebuilt = build_training_plan(conn, today=today)
    return {
        "ok": True,
        "approved_block": block,
        "scope": scope,
        "as_backup": as_backup,
        "this_week": rebuilt["this_week"],
        "next_session": rebuilt.get("next_session"),
        "planner_decision": rebuilt.get("planner_decision"),
    }


def use_block_backup(
    conn: sqlite3.Connection,
    *,
    week_start: str,
    day_slot: int,
    today: date | None = None,
) -> dict[str, Any]:
    """Load the preassigned backup for one slot (reservation canceled / short time)."""
    from skeet_tracker.plan import build_training_plan

    settings = get_plan_settings(conn)
    block = block_for_week(settings.get("planner_prefs"), week_start)
    if not block:
        raise ValueError("No approved block for this week")
    sessions = list(block.get("sessions") or [])
    idx = next(
        (i for i, s in enumerate(sessions) if int(s.get("slot") or 0) == day_slot),
        None,
    )
    if idx is None:
        raise ValueError("day_slot not in the approved block")
    entry = dict(sessions[idx])
    backup = entry.get("backup")
    if not isinstance(backup, dict) or not backup.get("steps"):
        raise ValueError("No backup assigned for this session")
    entry["use_backup"] = True
    sessions[idx] = entry
    block = {**block, "sessions": sessions, "updated_at": _now()}
    save_planner_prefs(conn, {"approved_block": block})
    save_plan_session(
        conn,
        week_start=week_start,
        day_slot=day_slot,
        session_json=json.dumps(backup),
    )
    rebuilt = build_training_plan(conn, today=today)
    return {
        "ok": True,
        "approved_block": block,
        "this_week": rebuilt["this_week"],
        "next_session": rebuilt.get("next_session"),
        "planner_decision": rebuilt.get("planner_decision"),
    }


def apply_approved_block_to_week(
    week: dict[str, Any],
    block: dict[str, Any] | None,
) -> None:
    """Annotate week days from the approved block (pins already applied via session_json)."""
    if not week or not block:
        week["block_approved"] = False
        return
    if block.get("week_start") != week.get("week_start"):
        week["block_approved"] = False
        return
    week["block_approved"] = True
    week["block_review_date"] = block.get("review_date")
    week["block_approved_at"] = block.get("approved_at")
    by_slot = {int(s.get("slot") or 0): s for s in block.get("sessions") or []}
    for day in week.get("days") or []:
        entry = by_slot.get(int(day.get("slot") or 0))
        if not entry:
            continue
        day["block_approved"] = True
        day["has_backup"] = bool(
            isinstance(entry.get("backup"), dict)
            and (entry.get("backup") or {}).get("steps")
        )
        day["using_backup"] = bool(entry.get("use_backup") and day["has_backup"])
        day["block_drill_list"] = entry.get("drill_list") or _session_summary(
            entry.get("primary")
        )


def block_review_due(
    block: dict[str, Any] | None,
    *,
    today: date,
    this_week: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Decision when the chosen review day arrives and work remains."""
    if not block or not this_week:
        return None
    if block.get("week_start") != this_week.get("week_start"):
        return None
    rev = block.get("review_date")
    if not rev:
        return None
    try:
        review = date.fromisoformat(str(rev)[:10])
    except ValueError:
        return None
    if today < review:
        return None
    open_days = [
        d
        for d in this_week.get("days") or []
        if not d.get("completed") and not d.get("skipped")
    ]
    if not open_days:
        return None
    return {
        "id": "block_review",
        "title": "Block review day — evidence beside the remaining sessions",
        "detail": (
            "Replace a session with This day only, or Update remaining days in the block. "
            "Approved drills stay until you change them."
        ),
        "actions": ["ok"],
        "week_start": block.get("week_start"),
        "review_date": rev,
    }
