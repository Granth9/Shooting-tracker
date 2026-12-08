"""Exception-only planner helpers: week-queue next session + conflict decisions.

Runs the schedule you've already set. Sessions are ordered work for the week
(Day 1 → Day N) — not calendar pins. Bookkeeping, next-up, and one interrupt
when something needs a decision.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from skeet_tracker.plan import AVAILABILITY_CAPS
from skeet_tracker.sequence import FORMAT_ISSF_25


def _parse_day(d: str | None) -> date | None:
    if not d:
        return None
    try:
        return date.fromisoformat(str(d)[:10])
    except ValueError:
        return None


def build_weekly_recap(
    week: dict[str, Any],
    shots: list[dict[str, Any]],
    *,
    today: date,
    skipped_slots: set[int],
    coach_question: str | None = None,
) -> dict[str, Any]:
    """Summarize the active schedule and observed results through today."""
    start = date.fromisoformat(week["week_start"])
    prior_start = start - timedelta(days=7)
    through = min(date.fromisoformat(week["week_end"]), today)
    days = [day for day in week.get("days", []) if not day.get("skipped")]
    completed = {day["slot"] for day in days if day.get("completed")}
    rounds: dict[str, dict[str, Any]] = {}
    linked_slots: set[int] = set()
    for shot in shots:
        logged_day = _parse_day(shot.get("timestamp"))
        if logged_day is None or logged_day > through:
            continue
        linked_week = shot.get("plan_week_start")
        linked_slot = shot.get("plan_day_slot")
        if linked_week == week["week_start"] and linked_slot is not None:
            linked_slots.add(linked_slot)
        if logged_day < prior_start:
            continue
        row = rounds.setdefault(shot["round_id"], {
            "round_id": shot["round_id"],
            "date": logged_day, "event": shot.get("event_type"),
            "format": shot.get("format"), "linked": bool(linked_week and linked_slot is not None),
            "hits": 0, "attempts": 0,
        })
        row["hits"] += bool(shot.get("is_hit"))
        row["attempts"] += 1

    def practice(rows: list[dict[str, Any]]) -> dict[str, Any]:
        by_date: dict[str, list[int]] = {}
        for row in rows:
            if row["event"] == "practice" and row["format"] == FORMAT_ISSF_25 and row["attempts"] == 25:
                by_date.setdefault(row["date"].isoformat(), []).append(row["hits"])
        scores = [score for day in by_date.values() for score in day]
        return {
            "average": sum(scores) / len(scores) if scores else None,
            "rounds": len(scores),
            "days": len(by_date),
            "daily": [{"date": day, "scores": by_date[day]} for day in sorted(by_date)],
        }

    current_rows = [row for row in rounds.values() if row["date"] >= start]
    current = practice(current_rows)
    prior = practice([row for row in rounds.values() if row["date"] < start])
    return {
        "start": start.isoformat(),
        "through": through.isoformat(),
        "scheduled": len(days),
        "completed": len(completed),
        "skipped": len(skipped_slots),
        "logged_days": len({row["date"] for row in current_rows}),
        "logged_entries": len(current_rows),
        "practice": current,
        "prior_practice": prior,
        "practice_change": (
            current["average"] - prior["average"]
            if min(current["days"], prior["days"]) >= 2 else None
        ),
        "completed_without_links": len(completed - linked_slots),
        "unlinked_entries": sum(not row["linked"] for row in current_rows),
        "unlinked_logs": [
            {"round_id": row["round_id"], "date": row["date"].isoformat(),
             "event": row["event"], "hits": row["hits"], "attempts": row["attempts"]}
            for row in current_rows if not row["linked"]
        ],
        "completed_slots": sorted(completed),
        "coach_question": coach_question,
    }


def _week_blackout_label(week_start: str | None) -> str | None:
    """If this Monday’s week is a hard blackout (max_sessions=0), return label."""
    monday = _parse_day(week_start)
    if monday is None:
        return None
    week_end = monday + timedelta(days=6)
    for rule in AVAILABILITY_CAPS:
        if rule.get("max_sessions") != 0:
            continue
        start = rule.get("start")
        end = rule.get("end")
        if not isinstance(start, date) or not isinstance(end, date):
            continue
        if start <= monday and end >= week_end:
            return str(rule.get("label") or "Blackout")
    return None


def _first_startable_step(session: dict[str, Any] | None) -> dict[str, Any] | None:
    if not session:
        return None
    for i, s in enumerate(session.get("steps") or []):
        kind = s.get("kind")
        if kind in ("mobility", "setup", "break", "coach"):
            continue
        if s.get("template_id") or kind in (
            "warm_up",
            "full_round",
            "final",
            "final_seg",
            "focus_drill",
            "pressure",
            "reverse",
            "saved_drill",
        ):
            return {"index": i, "step": s}
    return None


def _session_fingerprint(session: dict[str, Any] | None) -> str | None:
    """Identity of the saved live-fire block — ignores mobility / cold / setup."""
    if not session:
        return None
    steps = session.get("steps") or []
    ids = [
        str(s.get("template_id") or s.get("title") or "")
        for s in steps
        if s.get("kind")
        not in ("mobility", "setup", "break", "warm_up", "coach")
    ]
    ids = [x for x in ids if x]
    if len(ids) < 2:
        # Single shared focus drill is common across days — not a conflict
        return None
    return "|".join(ids)


def _suggested_start_label(
    day: dict[str, Any],
    *,
    week: dict[str, Any] | None,
    week_key: str,
) -> str:
    """Week-relative hint only — never a calendar date."""
    days = [d for d in (week or {}).get("days") or [] if not d.get("skipped")]
    total = len(days)
    remaining = sum(1 for d in days if not d.get("completed"))
    # Queue index among remaining open days (1 = next up)
    open_days = [d for d in days if not d.get("completed")]
    queue_pos = next(
        (
            i + 1
            for i, d in enumerate(open_days)
            if int(d.get("slot") or 0) == int(day.get("slot") or -1)
        ),
        1,
    )
    label = day.get("label") or "Session"
    done_before = sum(
        1
        for d in days
        if d.get("completed")
        and int(d.get("slot") or 0) < int(day.get("slot") or 0)
    )
    scope = "Next week" if week_key == "next_week" else "This week"
    if total:
        base = f"{scope} · {label} · {queue_pos} of {remaining} left"
    else:
        base = f"{scope} · {label}"
    dtype = day.get("day_type") or ""
    if dtype == "high":
        window = "heavier block"
    elif dtype == "match":
        window = "full 125"
    elif dtype == "coach":
        window = "coach day"
    elif dtype == "low":
        window = "lighter"
    else:
        window = "ready when you are"
    if done_before:
        return f"{base} · after Day {done_before} · {window}"
    return f"{base} · {window}"


def find_next_session(
    this_week: dict[str, Any] | None,
    next_week: dict[str, Any] | None,
    *,
    today: date | None = None,
) -> dict[str, Any] | None:
    """First incomplete shoot day in week slot order (this week, then next)."""
    del today  # week queue — calendar "today" does not reorder
    for key, week in (("this_week", this_week), ("next_week", next_week)):
        if not week:
            continue
        days = list(week.get("days") or [])
        # Stable slot order
        days_sorted = sorted(
            enumerate(days),
            key=lambda pair: int(pair[1].get("slot") or pair[0] + 1),
        )
        for di, day in days_sorted:
            if day.get("completed") or day.get("skipped"):
                continue
            session = day.get("session") or {}
            startable = _first_startable_step(session)
            steps = session.get("steps") or []
            live_steps = [
                s
                for s in steps
                if s.get("kind") not in ("mobility", "setup", "break")
                and (s.get("estimated_shots") or 0) > 0
            ]
            open_count = sum(
                1 for d in days if not d.get("completed") and not d.get("skipped")
            )
            total = sum(1 for d in days if not d.get("skipped"))
            return {
                "week_key": key,
                "day_index": di,
                "week_start": week.get("week_start"),
                "day_slot": day.get("slot"),
                "label": day.get("label"),
                "day_type": day.get("day_type"),
                "shot_label": day.get("shot_label"),
                "estimated_shots": session.get("estimated_shots"),
                "job_line": session.get("job_line"),
                "note": day.get("note"),
                "evidence": day.get("evidence"),
                "queue_position": total - open_count + 1,
                "queue_total": total,
                "start_hint": _suggested_start_label(day, week=week, week_key=key),
                "is_preview": bool(day.get("preview") or key == "next_week"),
                "is_lesson": bool(day.get("is_lesson") or day.get("day_type") == "coach"),
                "block_approved": bool(day.get("block_approved")),
                "has_backup": bool(day.get("has_backup")),
                "using_backup": bool(day.get("using_backup")),
                "startable_step_index": startable["index"] if startable else None,
                "startable_step": startable["step"] if startable else None,
                "session_summary": [
                    {
                        "title": s.get("title"),
                        "role_label": s.get("role_label") or s.get("role"),
                        "estimated_shots": s.get("estimated_shots"),
                        "kind": s.get("kind"),
                    }
                    for s in live_steps[:6]
                ],
                "session": session,
            }
    return None


def find_planner_decision(
    this_week: dict[str, Any] | None,
    next_week: dict[str, Any] | None,
    next_session: dict[str, Any] | None,
    *,
    today: date | None = None,
) -> dict[str, Any] | None:
    """One interrupt when the schedule needs a human decision. Else None."""
    del today
    if not next_session:
        open_days = []
        for week in (this_week, next_week):
            if not week:
                continue
            open_days.extend(
                d
                for d in week.get("days") or []
                if not d.get("completed") and not d.get("skipped")
            )
        if not open_days:
            return None
        return {
            "id": "missing_session",
            "title": "Next session is missing a prescription",
            "detail": "A scheduled day has no usable steps. Rebuild or skip it.",
            "actions": ["skip", "undo"],
        }

    # Preview next-week days are fine on the next card — not a conflict.
    if next_session.get("is_preview"):
        return None

    blackout = _week_blackout_label(next_session.get("week_start"))
    if blackout:
        return {
            "id": "day_unavailable",
            "title": f"This week hits a blackout ({blackout})",
            "detail": "Skip this day or reorder the queue — no calendar dates to juggle.",
            "week_start": next_session.get("week_start"),
            "day_slot": next_session.get("day_slot"),
            "actions": ["skip", "move"],
        }

    session = next_session.get("session") or {}
    steps = session.get("steps") or []
    if not steps and not next_session.get("is_lesson"):
        return {
            "id": "missing_session",
            "title": f"{next_session.get('label') or 'Session'} has no steps",
            "detail": "Skip this day or undo a bad edit so the plan can rebuild.",
            "week_start": next_session.get("week_start"),
            "day_slot": next_session.get("day_slot"),
            "actions": ["skip", "undo"],
        }

    # Duplicate saved session claimed by two open slots
    fps: dict[str, list[str]] = {}
    for week in (this_week, next_week):
        if not week:
            continue
        for day in week.get("days") or []:
            if day.get("completed") or day.get("skipped"):
                continue
            fp = _session_fingerprint(day.get("session"))
            if not fp:
                continue
            fps.setdefault(fp, []).append(day.get("label") or f"slot {day.get('slot')}")
    for _fp, labels in fps.items():
        if len(labels) >= 2:
            return {
                "id": "overlap",
                "title": "Two open days share the same saved session",
                "detail": " · ".join(labels)
                + ". Move or skip one so the queue stays clear.",
                "actions": ["move", "skip"],
                "week_start": next_session.get("week_start"),
                "day_slot": next_session.get("day_slot"),
            }

    return None


def attach_planner_flow(
    plan: dict[str, Any],
    *,
    today: date | None = None,
) -> dict[str, Any]:
    today = today or date.today()
    nxt = find_next_session(plan.get("this_week"), plan.get("next_week"), today=today)
    decision = find_planner_decision(
        plan.get("this_week"), plan.get("next_week"), nxt, today=today
    )
    # Block review day — only when no harder conflict already surfaces
    if decision is None:
        from skeet_tracker.plan_block import block_review_due, get_approved_block

        decision = block_review_due(
            get_approved_block(plan.get("planner_prefs")),
            today=today,
            this_week=plan.get("this_week"),
        )
    plan["next_session"] = nxt
    plan["planner_decision"] = decision
    plan["planner_mode"] = "exception_only"
    if plan.get("block_approved"):
        plan["planner_mode"] = "approved_block"
    return plan
