"""Exception-only planner: week-queue next session + conflict decisions."""

from __future__ import annotations

from datetime import date

from skeet_tracker.planner_flow import (
    attach_planner_flow,
    build_weekly_recap,
    find_next_session,
    find_planner_decision,
)


def test_weekly_recap_counts_schedule_and_separates_comparable_scores():
    week = {
        "week_start": "2026-11-30",
        "week_end": "2026-12-06",
        "days": [
            {"slot": 1, "completed": True},
            {"slot": 2, "completed": True},
            {"slot": 3},
        ],
    }
    shots = [
        {
            "round_id": rid,
            "timestamp": f"{day} 12:00:00",
            "event_type": event,
            "format": "drill" if event == "drill" else "issf_25",
            "is_hit": index < hits,
            "plan_week_start": week["week_start"] if slot else None,
            "plan_day_slot": slot,
        }
        for rid, day, event, attempts, hits, slot in [
            ("prior-1", "2026-11-24", "practice", 25, 20, None),
            ("prior-2", "2026-11-29", "practice", 25, 22, None),
            ("current-1", "2026-11-30", "practice", 25, 23, 1),
            ("current-2", "2026-12-01", "practice", 25, 25, None),
            ("partial", "2026-12-01", "practice", 24, 24, None),
            ("qual", "2026-12-01", "qualification", 25, 25, None),
            ("drill", "2026-12-01", "drill", 25, 25, None),
            ("future", "2026-12-02", "practice", 25, 25, 2),
        ]
        for index in range(attempts)
    ]
    recap = build_weekly_recap(
        week, shots, today=date(2026, 12, 1), skipped_slots={4}, coach_question="Review notes?",
    )
    assert (recap["scheduled"], recap["completed"], recap["skipped"]) == (3, 2, 1)
    assert (recap["logged_days"], recap["logged_entries"]) == (2, 5)
    assert (recap["completed_without_links"], recap["unlinked_entries"]) == (1, 4)
    assert recap["practice"] == {
        "average": 24.0,
        "rounds": 2,
        "days": 2,
        "daily": [
            {"date": "2026-11-30", "scores": [23]},
            {"date": "2026-12-01", "scores": [25]},
        ],
    }
    assert recap["practice_change"] == 3.0
    assert recap["coach_question"] == "Review notes?"
    thin = build_weekly_recap(week, shots, today=date(2026, 11, 30), skipped_slots=set())
    assert thin["practice_change"] is None


def _day(
    *,
    label: str,
    slot: int,
    d: str = "2026-11-25",
    completed: bool = False,
    skipped: bool = False,
    steps: list | None = None,
    day_type: str = "mid",
    preview: bool = False,
    template_id: str = "t1",
) -> dict:
    live = steps if steps is not None else [
        {
            "kind": "warm_up",
            "title": "Cold",
            "estimated_shots": 25,
            "template_id": template_id,
        }
    ]
    return {
        "label": label,
        "date": d,
        "slot": slot,
        "completed": completed,
        "skipped": skipped,
        "day_type": day_type,
        "shot_label": "mid",
        "preview": preview,
        "session": {
            "estimated_shots": sum(s.get("estimated_shots") or 0 for s in live),
            "steps": live,
            "job_line": "Settle → soft",
        },
    }


def test_find_next_is_slot_order_not_calendar():
    this = {
        "week_start": "2026-11-23",
        "days": [
            _day(label="Day 1", slot=1, d="2026-11-26", completed=True),
            _day(label="Day 2", slot=2, d="2026-11-24"),  # earlier calendar date
            _day(label="Day 3", slot=3, d="2026-11-25"),
        ],
    }
    nxt = find_next_session(this, None, today=date(2026, 11, 25))
    assert nxt is not None
    assert nxt["label"] == "Day 2"
    assert nxt["day_slot"] == 2
    assert "This week" in nxt["start_hint"]
    assert "left" in nxt["start_hint"]
    assert "11/" not in nxt["start_hint"]
    assert "Tue" not in nxt["start_hint"]
    assert "Today" not in nxt["start_hint"]
    assert "Tomorrow" not in nxt["start_hint"]


def test_find_next_advances_after_complete():
    this = {
        "week_start": "2026-11-23",
        "days": [
            _day(label="Day 1", slot=1, completed=True),
            _day(label="Day 2", slot=2),
        ],
    }
    nxt = find_next_session(this, None, today=date(2026, 11, 25))
    assert nxt["label"] == "Day 2"
    assert "after Day 1" in nxt["start_hint"]


def test_no_past_due_or_date_overlap_decision():
    this = {
        "week_start": "2026-11-16",
        "days": [
            _day(label="Day 1", slot=1, d="2026-11-18", template_id="a"),
            _day(label="Day 2", slot=2, d="2026-11-18", template_id="b"),
        ],
    }
    nxt = find_next_session(this, None, today=date(2026, 11, 25))
    decision = find_planner_decision(this, None, nxt, today=date(2026, 11, 25))
    # Same calendar date is fine in week-queue mode; different sessions
    assert decision is None or decision["id"] != "past_due"
    assert decision is None or decision.get("id") != "overlap" or "share" not in (
        decision.get("title") or ""
    ).lower() or "saved session" in (decision.get("title") or "")


def test_duplicate_session_is_overlap():
    shared = [
        {"kind": "warm_up", "title": "Cold", "estimated_shots": 25, "template_id": "cold"},
        {"kind": "focus_drill", "title": "A", "estimated_shots": 20, "template_id": "a"},
        {"kind": "focus_drill", "title": "B", "estimated_shots": 20, "template_id": "b"},
    ]
    this = {
        "week_start": "2026-11-23",
        "days": [
            _day(label="Day 1", slot=1, steps=shared),
            _day(label="Day 2", slot=2, steps=list(shared)),
        ],
    }
    nxt = find_next_session(this, None, today=date(2026, 11, 25))
    decision = find_planner_decision(this, None, nxt, today=date(2026, 11, 25))
    assert decision is not None
    assert decision["id"] == "overlap"


def test_preview_is_not_a_conflict():
    this = {"week_start": "2026-11-23", "days": []}
    nxt_week = {
        "week_start": "2026-11-30",
        "days": [_day(label="Day 1", slot=1, d="2026-11-30", preview=True)],
    }
    nxt = find_next_session(this, nxt_week, today=date(2026, 11, 25))
    assert nxt is not None
    assert nxt["is_preview"]
    assert "Next week" in nxt["start_hint"]
    assert find_planner_decision(this, nxt_week, nxt, today=date(2026, 11, 25)) is None


def test_attach_planner_flow_on_plan_shape():
    plan = {
        "this_week": {
            "week_start": "2026-11-23",
            "days": [_day(label="Day 1", slot=1)],
        },
        "next_week": None,
    }
    out = attach_planner_flow(plan, today=date(2026, 11, 25))
    assert out["planner_mode"] == "exception_only"
    assert out["next_session"]["label"] == "Day 1"
    assert out["planner_decision"] is None
    assert "This week" in out["next_session"]["start_hint"]
