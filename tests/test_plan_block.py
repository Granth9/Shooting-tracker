"""Approved training block — coach chooses drills; Planner runs the sequence."""

from __future__ import annotations

from datetime import date

from skeet_tracker.plan_block import (
    apply_approved_block_to_week,
    block_review_due,
    get_approved_block,
)


def _session(*titles: str) -> dict:
    return {
        "estimated_shots": 25 * len(titles),
        "steps": [
            {
                "kind": "focus_drill",
                "title": t,
                "estimated_shots": 25,
                "template_id": f"t-{t}",
            }
            for t in titles
        ],
    }


def test_apply_approved_block_annotates_days():
    week = {
        "week_start": "2026-11-24",
        "days": [
            {"slot": 1, "label": "Day 1", "session": _session("A")},
            {"slot": 2, "label": "Day 2", "session": _session("B")},
        ],
    }
    block = {
        "week_start": "2026-11-24",
        "approved_at": "2026-11-24 10:00:00",
        "review_date": "2026-11-30",
        "sessions": [
            {
                "slot": 1,
                "label": "Day 1",
                "primary": _session("A"),
                "backup": _session("Backup"),
                "drill_list": [{"title": "A"}],
            },
            {
                "slot": 2,
                "label": "Day 2",
                "primary": _session("B"),
                "backup": None,
                "drill_list": [{"title": "B"}],
            },
        ],
    }
    apply_approved_block_to_week(week, block)
    assert week["block_approved"] is True
    assert week["days"][0]["has_backup"] is True
    assert week["days"][1]["has_backup"] is False
    assert week["days"][0]["block_drill_list"][0]["title"] == "A"


def test_block_review_due_only_on_or_after_review_with_open_work():
    block = {
        "week_start": "2026-11-24",
        "review_date": "2026-11-27",
        "sessions": [],
    }
    week = {
        "week_start": "2026-11-24",
        "days": [{"slot": 1, "completed": False}],
    }
    assert block_review_due(block, today=date(2026, 11, 26), this_week=week) is None
    due = block_review_due(block, today=date(2026, 11, 27), this_week=week)
    assert due is not None
    assert due["id"] == "block_review"
    week_done = {
        "week_start": "2026-11-24",
        "days": [{"slot": 1, "completed": True}],
    }
    assert block_review_due(block, today=date(2026, 11, 28), this_week=week_done) is None


def test_get_approved_block_rejects_empty():
    assert get_approved_block({}) is None
    assert get_approved_block({"approved_block": {"week_start": "x"}}) is None
    assert (
        get_approved_block(
            {"approved_block": {"week_start": "2026-11-24", "sessions": []}}
        )
        is not None
    )
