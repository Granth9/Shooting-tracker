"""One-day session evidence for tomorrow's plan card."""

from datetime import date, timedelta

from skeet_tracker.session_evidence import (
    attach_evidence_to_days,
    build_session_evidence,
)


def _shot(day: str, *, hit: bool, event_type: str = "practice", drill_name=None, rid="r1"):
    return {
        "timestamp": f"{day} 12:00:00",
        "is_hit": hit,
        "event_type": event_type,
        "format": "drill" if event_type == "drill" else "issf_25",
        "drill_name": drill_name,
        "round_id": rid,
        "station": 4,
        "target_house": "high",
    }


def _round_day(day: str, hits: int, shots: int = 25, *, rid: str = "r"):
    out = []
    for i in range(shots):
        out.append(
            _shot(
                day,
                hit=i < hits,
                rid=f"{rid}-{day}-{i // 25}",
            )
        )
    return out


def test_evidence_outside_range_with_thin_prior():
    focus = date(2026, 11, 25)
    shots = []
    # One prior comparable day at 24/25
    shots += _round_day("2026-11-20", 24, rid="p")
    # Today much worse
    shots += _round_day("2026-11-25", 18, rid="t")
    ev = build_session_evidence(shots, focus_date=focus)
    assert ev is not None
    assert ev["prescribes"] is False
    assert ev["status"] == "outside"
    assert "only one comparable day" in ev["headline"]
    assert ev["rounds"]["today"]["attempts"] == 25
    assert ev["rounds"]["prior"]["comparable_days"] == 1
    assert any(s["kind"] == "rounds" and s["when"] == "prior" for s in ev["sources"])


def test_evidence_drill_day_does_not_dominate_round_compare():
    focus = date(2026, 11, 25)
    shots = []
    shots += _round_day("2026-11-18", 23, rid="a")
    shots += _round_day("2026-11-19", 24, rid="b")
    shots += _round_day("2026-11-25", 23, rid="t")
    # Huge drill volume same day — must not rewrite round status
    for i in range(80):
        shots.append(
            _shot(
                "2026-11-25",
                hit=True,
                event_type="drill",
                drill_name="Pairs",
                rid=f"d-{i}",
            )
        )
    ev = build_session_evidence(shots, focus_date=focus)
    assert ev["drills"]["today"]["attempts"] == 80
    assert ev["rounds"]["today"]["attempts"] == 25
    assert ev["status"] in ("within", "outside", "thin")
    assert ev["rounds"]["prior"]["n_days"] == 2


def test_attach_puts_evidence_on_next_day_only():
    shots = _round_day("2026-11-24", 20, rid="x") + _round_day("2026-11-20", 24, rid="p")
    days = [
        {
            "date": "2026-11-24",
            "label": "Day 1",
            "completed": True,
            "session": {"estimated_shots": 200},
        },
        {
            "date": "2026-11-25",
            "label": "Day 2",
            "completed": False,
            "session": {"estimated_shots": 200},
        },
    ]
    attach_evidence_to_days(days, shots, today=date(2026, 11, 25))
    assert days[0].get("evidence") is None
    assert days[1].get("evidence") is not None
    assert days[1]["evidence"]["focus_date"] == "2026-11-24"
    # Prescription untouched
    assert days[1]["session"]["estimated_shots"] == 200


def test_no_evidence_without_logs():
    assert build_session_evidence([], focus_date=date(2026, 11, 25)) is None
    days = [
        {"date": "2026-11-24", "completed": True, "session": {}},
        {"date": "2026-11-25", "completed": False, "session": {}},
    ]
    attach_evidence_to_days(days, [], today=date(2026, 11, 25))
    assert days[1].get("evidence") is None


def test_linked_evidence_crosses_weeks_and_excludes_same_date_logs():
    source = {
        "week_start": "2026-11-23", "slot": 5, "date": "2026-11-28",
        "completed": True, "completed_at": "2026-11-29 15:00:00",
    }
    skipped = {"week_start": "2026-11-23", "slot": 6, "skipped": True}
    upcoming = {"week_start": "2026-11-30", "slot": 1}
    linked = [
        {**shot, "plan_week_start": source["week_start"], "plan_day_slot": source["slot"]}
        for shot in _round_day("2026-11-29", 21, rid="linked")
    ]
    shots = linked + _round_day("2026-11-29", 25, rid="unlinked")

    attach_evidence_to_days([upcoming, source, skipped], shots, today=date(2026, 11, 30))

    evidence = upcoming["evidence"]
    assert evidence["focus_date"] == "2026-11-29"
    assert evidence["log_source"] == "linked"
    assert evidence["rounds"]["today"]["hits"] == 21
    assert evidence["rounds"]["today"]["attempts"] == 25
    assert "evidence" not in skipped


def test_same_date_unlinked_results_are_ambiguous():
    first = {"slot": 1, "completed": True, "date": "2026-11-24"}
    second = {"slot": 2, "completed": True, "date": "2026-11-24"}
    upcoming = {"slot": 3, "date": "2026-11-25"}
    attach_evidence_to_days(
        [first, second, upcoming], _round_day("2026-11-24", 22),
        today=date(2026, 11, 25),
    )
    assert upcoming["evidence"]["log_source"] == "ambiguous"
    assert "rounds" not in upcoming["evidence"]


def test_effort_baseline_excludes_current_and_later_sessions():
    source = {
        "week_start": "2026-11-23", "slot": 3, "completed": True,
        "completed_at": "2026-11-26 15:00:00", "rpe": 9,
        "session": {"steps": [{"template_id": "example"}]},
    }
    upcoming = {"week_start": "2026-11-23", "slot": 4}
    history = [
        {"week_start": week, "slot": slot, "completed_at": completed_at,
         "rpe": rpe, "template_id": "example"}
        for week, slot, completed_at, rpe in [
            ("2026-11-16", 4, "2026-11-20 15:00:00", 5),
            ("2026-11-23", 1, "2026-11-24 15:00:00", 6),
            ("2026-11-23", 3, "2026-11-26 15:00:00", 9),
            ("2026-11-23", 2, "2026-11-27 15:00:00", 10),
        ]
    ]
    attach_evidence_to_days(
        [source, upcoming], [], today=date(2026, 11, 27), rpe_history=history,
    )
    effort = upcoming["evidence"]["effort"]
    assert effort["prior_n"] == 2
    assert effort["prior_mean"] == 5.5


def test_low_rounds_and_within_day_spread():
    focus = date(2026, 11, 25)
    shots = []
    shots += _round_day("2026-11-18", 24, rid="p1")
    shots += _round_day("2026-11-19", 23, rid="p2")
    # Today: one strong round, one weak — same average can hide it
    for i in range(25):
        shots.append(_shot("2026-11-25", hit=i < 24, rid="hi"))
    for i in range(25):
        shots.append(_shot("2026-11-25", hit=i < 18, rid="lo"))
    ev = build_session_evidence(shots, focus_date=focus)
    assert ev["low_rounds"] is not None
    assert ev["low_rounds"]["low_count"] >= 1
    assert ev["within_day"] is not None
    assert ev["within_day"]["kind"] == "swung"
    assert len(ev["within_day"]["scores"]) == 2


def test_unusual_vs_trend_label():
    focus = date(2026, 11, 25)
    shots = []
    for d, h in [
        ("2026-11-10", 23),
        ("2026-11-12", 23),
        ("2026-11-14", 24),
        ("2026-11-16", 23),
        ("2026-11-18", 24),
    ]:
        shots += _round_day(d, h, rid=d)
    shots += _round_day("2026-11-25", 17, rid="t")
    ev = build_session_evidence(shots, focus_date=focus)
    assert ev["trend"] is not None
    assert ev["trend"]["unusual_low"] is True
    assert ev["trend"]["trend"] == "steady"


def test_competition_context_thin():
    focus = date(2026, 11, 25)
    shots = _round_day("2026-11-20", 24, rid="p")
    for i in range(25):
        shots.append(
            _shot(
                "2026-11-25",
                hit=i < 22,
                event_type="qualification",
                rid="q1",
            )
        )
    ev = build_session_evidence(shots, focus_date=focus)
    assert ev["contexts"] is not None
    assert "competition" in ev["contexts"]
    assert ev["contexts"]["competition"]["thin"] is True


def test_alert_gate_suppresses_non_persistent():
    focus = date(2026, 11, 25)
    shots = []
    # Steady high days, one historical false alarm that recovered, then another dip
    for d, h in [
        ("2026-11-01", 24),
        ("2026-11-03", 24),
        ("2026-11-05", 24),
        ("2026-11-07", 18),  # historical outside
        ("2026-11-09", 24),  # recovered immediately — did not persist below median
        ("2026-11-11", 24),
        ("2026-11-13", 24),
    ]:
        shots += _round_day(d, h, rid=d)
    shots += _round_day("2026-11-25", 17, rid="t")
    ev = build_session_evidence(shots, focus_date=focus)
    assert ev["alert_checked"] is True
    # Historical outside on 11/07 did not persist → gate should hold back
    assert ev["alert_allowed"] is False
    assert ev["status"] != "outside"
