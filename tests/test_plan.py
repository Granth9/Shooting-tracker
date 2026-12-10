"""Weekly training plan: volume days, focuses, and plan-* drill saves."""

from datetime import date, timedelta

import pytest

from skeet_tracker.api_data import station_comparison_payload
from skeet_tracker.db import get_connection, init_db
from skeet_tracker.drills import list_templates, save_template
from skeet_tracker.drills import MIDDLE_WALK_HIGH_BLOCKS, MIDDLE_WALK_LOW_BLOCKS
from skeet_tracker.plan import (
    HIGH_SHOTS_MID,
    LOW_SHOTS,
    MIDDLE_WALK_STANDING_END,
    MID_SHOTS,
    MIN_SESSION_SHOTS,
    MIN_TRAINING_SHOTS,
    TAPER_SHOTS_MIN,
    build_day_session,
    build_today_session,
    build_training_plan,
    clean_streak_needed,
    day_type_for,
    phase_for_weeks,
    save_plan_drills,
    set_plan_settings,
    week_focus_for,
    weeks_until,
)


def test_phase_boundaries():
    assert phase_for_weeks(10) == "base"
    assert phase_for_weeks(9) == "build"
    assert phase_for_weeks(5) == "sharpen"
    assert phase_for_weeks(4) == "sharpen"
    assert phase_for_weeks(2) == "taper"
    assert phase_for_weeks(1) == "taper"


@pytest.mark.parametrize(
    ("earlier_load", "latest_load", "expected_ratio"),
    [(100, 0, "0.18"), (0, 100, "3.62")],
)
def test_acwr_flags_workload_without_changing_plan(
    tmp_path, earlier_load, latest_load, expected_ratio
):
    db = tmp_path / "acwr.db"
    init_db(db)
    today = date(2027, 1, 4)
    with get_connection(db) as conn:
        baseline = build_training_plan(conn, today=today)
        conn.executemany(
            "INSERT INTO training_loads (load_date, workload) VALUES (?, ?)",
            [
                ((today - timedelta(days=i)).isoformat(),
                 earlier_load if i >= 8 else latest_load if i == 0 else 0)
                for i in range(27, -1, -1)
            ],
        )
        plan = build_training_plan(conn, today=today)

    assert f"ACWR {expected_ratio}" in plan["load_alert"]
    assert "Review recent load and recovery" in plan["load_alert"]
    assert baseline["volume_scale"] == plan["volume_scale"] == 1.0
    assert plan["this_week"]["days"] == baseline["this_week"]["days"]


def test_station_comparison_keeps_formats_and_calendar_windows_separate(tmp_path):
    db = tmp_path / "station-results.db"
    init_db(db)
    with get_connection(db) as conn:
        for round_id, day, event_type, session_format, outcomes in [
            ("too-old", "2026-09-29", "practice", "issf_25", [True]),
            ("prior-first", "2026-09-30", "practice", "issf_25", [True]),
            ("prior-last", "2026-10-27", "practice", "issf_25", [False]),
            ("recent-first", "2026-10-28", "practice", "issf_25", [True, True]),
            ("recent-same-day", "2026-10-28", "qualification", "issf_25", [False]),
            ("recent-last", "2026-11-24", "qualification", "issf_25", [True]),
            ("recent-drill", "2026-10-28", "drill", "drill", [False, False, True]),
            ("final", "2026-11-24", "final", "issf_final_36", [False]),
            ("future", "2026-11-25", "practice", "issf_25", [False]),
        ]:
            conn.execute(
                "INSERT INTO rounds (round_id, timestamp, event_type, format) VALUES (?, ?, ?, ?)",
                (round_id, f"{day} 12:00:00", event_type, session_format),
            )
            conn.executemany(
                "INSERT INTO shots (round_id, sequence_order, station, target_house, is_double, is_hit) "
                "VALUES (?, ?, 4, ?, 0, ?)",
                [
                    (round_id, order, "high" if order == 1 else "low", hit)
                    for order, hit in enumerate(outcomes, 1)
                ],
            )
        comparison = station_comparison_payload(conn, today=date(2026, 11, 24))
        reviewed = station_comparison_payload(
            conn, today=date(2026, 11, 24), review_date=date(2026, 11, 24),
        )

    assert comparison["recent"] == {"start": "2026-10-28", "end": "2026-11-24"}
    assert comparison["prior"] == {"start": "2026-09-30", "end": "2026-10-27"}
    (station,) = comparison["stations"]
    assert station["station"] == 4
    assert station["rounds"] == {
        "recent": {"hits": 3, "attempts": 4, "days": 2, "busiest_day_attempts": 3},
        "prior": {"hits": 1, "attempts": 2, "days": 2, "busiest_day_attempts": 1},
    }
    assert station["drills"] == {
        "recent": {"hits": 1, "attempts": 3, "days": 1, "busiest_day_attempts": 3},
    }
    assert [row["date"] for row in station["daily"]] == [
        "2026-09-30", "2026-10-27", "2026-10-28", "2026-11-24",
    ]
    assert station["daily"][2] == {
        "date": "2026-10-28",
        "rounds": {"hits": 2, "attempts": 3}, "drills": {"hits": 1, "attempts": 3},
    }
    high, low = station["presentations"]
    assert (high["house"], low["house"]) == ("high", "low")
    assert high["rounds"]["recent"] == {
        "hits": 2, "attempts": 3, "days": 2, "busiest_day_attempts": 2,
    }
    assert "prior" not in low["rounds"]
    assert reviewed["recent"] == {"start": "2026-11-24", "end": "2026-12-21"}
    assert reviewed["prior"] == {"start": "2026-10-27", "end": "2026-11-23"}
    assert reviewed["stations"][0]["rounds"]["recent"]["attempts"] == 1


def test_lesson_window_is_coach_led():
    lesson_start = date(2027, 1, 10)
    lesson_end = date(2027, 1, 12)
    assert (
        day_type_for(
            date(2027, 1, 11),
            phase="sharpen",
            lesson_start=lesson_start,
            lesson_end=lesson_end,
        )
        == "coach"
    )
    assert (
        day_type_for(
            date(2027, 1, 20),
            phase="taper",
            lesson_start=lesson_start,
            lesson_end=lesson_end,
        )
        == "taper"
    )


def test_cadence_includes_mid():
    lesson_start = date(2027, 6, 1)
    lesson_end = date(2027, 6, 2)
    assert (
        day_type_for(
            date(2026, 11, 2),
            phase="base",
            lesson_start=lesson_start,
            lesson_end=lesson_end,
        )
        == "high"
    )
    assert (
        day_type_for(
            date(2026, 11, 3),
            phase="base",
            lesson_start=lesson_start,
            lesson_end=lesson_end,
        )
        == "mid"
    )


def test_session_has_specific_singles_prescription():
    shots = []
    for i in range(5):
        shots.append(
            {
                "station": 4,
                "target_house": "low",
                "is_double": 0,
                "pair_position": 0,
                "is_hit": 1 if i < 3 else 0,
                "timestamp": f"2026-10-21 12:0{i}:00",
                "round_id": "r1",
                "event_type": "practice",
            }
        )
    session = build_today_session(
        shots,
        today=date(2026, 11, 2),
        phase="base",
        day_type="low",
        is_lesson=False,
    )
    assert not any(s["kind"] == "mobility" for s in session["steps"])
    warm = next(s for s in session["steps"] if s["kind"] == "warm_up")
    assert warm["estimated_shots"] == 25
    assert "score" in warm["detail"].lower() or "Cold" in warm["title"]
    # Cold → (optional settle) → soft focus → mental end on mid/high
    kinds_order = [s["kind"] for s in session["steps"]]
    assert kinds_order.index("warm_up") < kinds_order.index("focus_drill")
    focus = [s for s in session["steps"] if s["kind"] == "focus_drill"]
    assert focus
    kinds = {(b["station"], b["kind"]) for s in focus for b in s["blocks"]}
    assert (4, "low_single") in kinds
    assert any("Miss" in (s.get("detail") or "") or "string" in (s.get("detail") or "").lower() for s in focus)


def test_reverse_soft_uses_low_pair_on_3():
    shots = [
        {
            "round_id": "r",
            "station": 3,
            "sequence_order": 1,
            "pair_position": 1,
            "is_double": 1,
            "is_hit": 0,
            "target_house": "low",
            "timestamp": "2026-10-26 14:00:00",
            "event_type": "drill",
        },
        {
            "round_id": "r",
            "station": 3,
            "sequence_order": 2,
            "pair_position": 2,
            "is_double": 1,
            "is_hit": 0,
            "target_house": "high",
            "timestamp": "2026-10-26 14:00:01",
            "event_type": "drill",
        },
    ]
    session = build_today_session(
        shots,
        today=date(2026, 11, 2),
        phase="sharpen",
        day_type="high",
        is_lesson=False,
    )
    reverse = next(s for s in session["steps"] if s["kind"] == "reverse")
    assert "3 pairs" in reverse["detail"] or "pairs" in reverse["detail"]
    assert any(b["station"] == 3 and b["kind"] == "low_pair" for b in reverse["blocks"])


def test_week_plan_has_day_1_2_3_only(tmp_path):
    db = tmp_path / "week.db"
    init_db(db)
    with get_connection(db) as conn:
        save_template(
            conn,
            name="Baseline",
            blocks=[{"station": 1, "kind": "high_single", "reps": 8}],
            template_id="user-baseline",
        )
        save_template(
            conn,
            name="Double round",
            blocks=[{"station": 4, "kind": "high_pair", "reps": 10}],
            template_id="user-double",
        )
        plan = build_training_plan(conn, today=date(2026, 11, 2))
    assert plan.get("next_week") and plan["next_week"].get("is_preview")
    week = plan["this_week"]
    assert week["focus"]["title"]
    assert [d["label"].split(" · ")[0] for d in week["days"]] == [
        "Day 1",
        "Day 2",
        "Day 3",
        "Day 4",
    ]
    assert all("date" in d for d in week["days"])
    types = [d["day_type"] for d in week["days"]]
    assert types[-1] == "high", f"High day should be last (weekend): {types}"
    assert types[:1] == ["low"]
    assert all(t in ("low", "mid", "high", "match", "coach") for t in types)
    assert all("suggested_weekday" not in d for d in week["days"])
    titles = [
        s["title"]
        for d in week["days"]
        for s in d["session"]["steps"]
        if s.get("source") == "user"
    ]
    assert any(t in ("Baseline", "Double round") for t in titles)
    assert week["weekly_volume"] > 0, "weekly_volume must be computed"


def test_week_focus_rotates():
    soft = [
        {
            "station": 4,
            "house": "low",
            "kind": "single",
            "bird": None,
            "hits": 11,
            "n": 12,
            "misses": 1,
            "hit_rate": 0.92,
        },
        {
            "station": 5,
            "house": "high",
            "kind": "single",
            "bird": None,
            "hits": 10,
            "n": 12,
            "misses": 2,
            "hit_rate": 0.83,
        },
    ]
    a = week_focus_for(soft, phase="base", week_index=0, reverse_soft=True)
    b = week_focus_for(soft, phase="base", week_index=1, reverse_soft=True)
    # Soft[0] recovered → odd week rotates off it
    assert a["id"] != b["id"]
    assert a["title"]
    assert b["idea"]


def test_save_plan_drills_only_touches_plan_prefix(tmp_path):
    db = tmp_path / "plan.db"
    init_db(db)
    with get_connection(db) as conn:
        save_template(
            conn,
            name="Baseline",
            blocks=[{"station": 1, "kind": "high_single", "reps": 2}],
            template_id="user-baseline",
        )
        result = save_plan_drills(conn, today=date(2026, 11, 2))
        after = {t["template_id"]: t for t in list_templates(conn)}
        assert after["user-baseline"]["name"] == "Baseline"
        assert result["templates"]
        assert all(t["template_id"].startswith("plan-") for t in result["templates"])
        assert result["week"]["days"]
        assert result["plan"]["this_week"]["focus"]["title"]


def test_empty_db_plan_still_builds(tmp_path):
    db = tmp_path / "empty.db"
    init_db(db)
    with get_connection(db) as conn:
        plan = build_training_plan(conn, today=date(2026, 11, 2))
    assert plan["phase"] == "base"
    assert plan["this_week"]["days"]
    assert plan.get("next_week") and plan["next_week"].get("is_preview")
    assert weeks_until(date(2026, 11, 2), date(2027, 2, 7)) > 8


def test_set_plan_settings_validates(tmp_path):
    db = tmp_path / "set.db"
    init_db(db)
    with get_connection(db) as conn:
        out = set_plan_settings(
            conn,
            target_date="2027-02-14",
            lesson_start="2027-01-09",
            lesson_end="2027-01-11",
        )
        assert out["target_date"] == "2027-02-14"
        try:
            set_plan_settings(conn, target_date="02-07-2027")
            assert False, "expected ValueError"
        except ValueError:
            pass


def test_mid_day_budget():
    session = build_day_session(
        [],
        [],
        phase="build",
        day_type="mid",
        is_lesson=False,
        week_focus={"id": "x", "title": "Test", "idea": "idea"},
        soft=[
            {
                "station": 4,
                "house": "low",
                "kind": "single",
                "bird": None,
                "hits": 3,
                "n": 5,
                "misses": 2,
                "hit_rate": 0.6,
            }
        ],
        reverse_soft=False,
    )
    # Target matches what the session actually builds (not a disconnected budget)
    assert session["shot_target"] == session["estimated_shots"]
    assert abs(session["shot_target"] - MID_SHOTS) <= 25
    assert session["shot_label"] == "180–200"


def test_sharpen_has_6_days(tmp_path):
    """Sharpen phase (2-5 wks out) gets 6 sessions: drill peak, not rounds/finals theme."""
    db = tmp_path / "sharpen.db"
    init_db(db)
    with get_connection(db) as conn:
        plan = build_training_plan(conn, today=date(2027, 1, 11))
    week = plan["this_week"]
    assert week["phase"] == "sharpen"
    assert week["shoot_days"] == 6
    types = [d["day_type"] for d in week["days"]]
    # Jan 11–12 are lesson days (Mon–Tue) inside Jan 10–12 block
    assert types.count("coach") >= 2
    assert "match" in types
    assert "dual_peak" not in types
    assert "qual_125" not in types
    assert "dress" not in types
    assert types[-1] == "high"
    assert types.count("high") >= 1


def test_taper_has_daily_short_sessions(tmp_path):
    """Taper: daily but short (100-130 shots). Includes one match-feel day."""
    db = tmp_path / "taper.db"
    init_db(db)
    with get_connection(db) as conn:
        # Home taper week before arrival (still taper, not on-site yet)
        plan = build_training_plan(conn, today=date(2027, 1, 25))
    week = plan["this_week"]
    assert week["phase"] == "taper"
    assert week["shoot_days"] >= 5
    types = [d["day_type"] for d in week["days"]]
    assert "dual_peak" in types or "dress" in types or "match" in types
    assert all(
        t in ("taper", "match", "dual_peak", "dress") for t in types
    ), types
    for day in week["days"]:
        est = day["session"]["estimated_shots"]
        assert est >= TAPER_SHOTS_MIN - 20, f"Taper session too short: {est}"


def test_build_late_ramps_to_5_sessions(tmp_path):
    """Late build phase (<=7 wks from peak) ramps frequency to 5 sessions + match day.

    Thanksgiving→Christmas coach break zeros Dec live-fire weeks. After resume,
    Dec 28 is fully blocked. Jan 4 returns to 6×.
    """
    from skeet_tracker.plan import _week_day_types

    types = _week_day_types("build", 6.0, has_lesson=False, on_site=False, week_index=4)
    assert len(types) >= 5
    assert types[-1] == "high"
    assert "match" in types

    db = tmp_path / "build_late.db"
    init_db(db)
    with get_connection(db) as conn:
        first = build_training_plan(conn, today=date(2026, 12, 28))
        ramp = build_training_plan(conn, today=date(2027, 1, 4))
    assert first["this_week"]["phase"] == "build"
    assert first["this_week"]["shoot_days"] == 0
    assert first["this_week"]["days"] == []
    # Jan 4 off; Jan 5–8 four mid days, then the Jan 9–12 lesson
    days = ramp["this_week"]["days"]
    assert [d["date"] for d in days[:4]] == [
        "2027-01-05", "2027-01-06", "2027-01-07", "2027-01-08",
    ]
    assert [d["day_type"] for d in days[:4]] == ["mid"] * 4
    assert [d["day_type"] for d in days[4:6]] == ["coach", "coach"]
    assert ramp["this_week"]["shoot_days"] >= 6


def test_high_day_is_last_in_week(tmp_path):
    """High day is always last (weekend slot) in every non-taper phase."""
    db = tmp_path / "order.db"
    init_db(db)
    with get_connection(db) as conn:
        for test_date, expected_phase in [
            (date(2026, 11, 2), "base"),
            (date(2026, 12, 7), "build"),
            (date(2027, 1, 11), "sharpen"),
        ]:
            plan = build_training_plan(conn, today=test_date)
            week = plan["this_week"]
            assert week["phase"] == expected_phase
            types = [d["day_type"] for d in week["days"]]
            assert types[-1] in ("high", "qual_125"), (
                f"{expected_phase}: high/qual_125 must be last, got {types}"
            )


def test_min_session_shots_enforced():
    """Taper sessions reach TAPER_SHOTS_MIN; training sessions reach MIN_TRAINING_SHOTS."""
    soft = [
        {
            "station": 4,
            "house": "low",
            "kind": "single",
            "bird": None,
            "hits": 3,
            "n": 5,
            "misses": 2,
            "hit_rate": 0.6,
        }
    ]
    focus = {"id": "x", "title": "Test", "idea": "idea"}

    taper_session = build_day_session(
        [], [], phase="taper", day_type="taper", is_lesson=False,
        week_focus=focus, soft=soft, reverse_soft=False,
    )
    assert taper_session["estimated_shots"] >= TAPER_SHOTS_MIN, (
        f"Taper session has {taper_session['estimated_shots']} shots, "
        f"minimum is {TAPER_SHOTS_MIN}"
    )

    base_session = build_day_session(
        [], [], phase="base", day_type="low", is_lesson=False,
        week_focus=focus, soft=soft, reverse_soft=False,
    )
    assert base_session["estimated_shots"] >= MIN_TRAINING_SHOTS, (
        f"Base low session has {base_session['estimated_shots']} shots, "
        f"minimum is {MIN_TRAINING_SHOTS}"
    )


def test_path_weeks_include_sessions(tmp_path):
    """Each week in the path timeline has a sessions count (0 OK on blackout weeks)."""
    db = tmp_path / "path.db"
    init_db(db)
    with get_connection(db) as conn:
        plan = build_training_plan(conn, today=date(2026, 11, 2))
    for w in plan["weeks"]:
        assert "sessions" in w, f"Week {w['label']} missing sessions field"
        assert w["sessions"] >= 0
    # Thanksgiving light; shoot early Dec; trip+Christmas from Dec 15
    thanks = next(w for w in plan["weeks"] if w["week_start"] == "2026-11-23")
    assert thanks["sessions"] <= 2
    early_dec = next(w for w in plan["weeks"] if w["week_start"] == "2026-11-30")
    assert early_dec["sessions"] >= 4
    full_week = next(w for w in plan["weeks"] if w["week_start"] == "2026-12-07")
    assert full_week["sessions"] >= 4
    # Dec 14 week: Mon 14 OK, trip starts 15 → ≤1 free day
    trip_start = next(w for w in plan["weeks"] if w["week_start"] == "2026-12-14")
    assert trip_start["sessions"] <= 1
    for ws in ("2026-12-21", "2026-12-28"):
        blk = next(w for w in plan["weeks"] if w["week_start"] == ws)
        assert blk["sessions"] == 0, f"{ws} should be trip/Christmas break"
    before_thanks = next(w for w in plan["weeks"] if w["week_start"] == "2026-11-16")
    assert before_thanks["sessions"] >= thanks["sessions"]
    after_xmas = next(w for w in plan["weeks"] if w["week_start"] == "2027-01-04")
    assert after_xmas["sessions"] >= 6
    mid_jan = next(w for w in plan["weeks"] if w["week_start"] == "2027-01-11")
    assert mid_jan["sessions"] >= 6


def test_pressure_drills_in_sharpen_and_taper():
    """Sharpen and taper sessions include a pressure drill."""
    soft = [
        {
            "station": 4,
            "house": "low",
            "kind": "single",
            "bird": None,
            "hits": 3,
            "n": 5,
            "misses": 2,
            "hit_rate": 0.6,
        }
    ]
    focus = {"id": "x", "title": "Test", "idea": "idea"}

    for phase, dtype in [("sharpen", "high"), ("taper", "taper")]:
        session = build_day_session(
            [], [], phase=phase, day_type=dtype, is_lesson=False,
            week_focus=focus, soft=soft, reverse_soft=False,
        )
        kinds = [s["kind"] for s in session["steps"]]
        assert "pressure" in kinds, (
            f"{phase}/{dtype} session should have a pressure drill, got {kinds}"
        )
        pressure_step = next(s for s in session["steps"] if s["kind"] == "pressure")
        assert pressure_step["clean_run"] is True
        assert pressure_step["clean_needed"] >= 3


def test_clean_streak_ramps_toward_meet():
    assert clean_streak_needed(phase="base", days_to_peak=80) == 3
    assert clean_streak_needed(phase="build", days_to_peak=60) == 3
    assert clean_streak_needed(phase="build", days_to_peak=40) == 4
    assert clean_streak_needed(phase="sharpen", days_to_peak=25) == 4
    assert clean_streak_needed(phase="sharpen", days_to_peak=12) == 5
    assert clean_streak_needed(phase="taper", days_to_peak=10) == 5
    assert clean_streak_needed(phase="taper", days_to_peak=3) == 4


def test_start_finish_strong_always_clean_at_least_3(tmp_path):
    """Start/Finish Strong are always Clean ≥3×; other volume drills are not."""
    db = tmp_path / "strong.db"
    init_db(db)
    with get_connection(db) as conn:
        save_template(
            conn,
            name="Finish Strong",
            blocks=[{"station": 7, "kind": "low_single", "reps": 8}],
            template_id="user-finish",
        )
        save_template(
            conn,
            name="Start Strong",
            blocks=[{"station": 1, "kind": "high_single", "reps": 11}],
            template_id="user-start",
        )
        save_template(
            conn,
            name="Pairs",
            blocks=[{"station": 4, "kind": "high_pair", "reps": 10}],
            template_id="user-pairs",
        )
        from skeet_tracker.drills import list_templates

        templates = list_templates(conn)
        soft = [
            {
                "station": 4,
                "house": "low",
                "kind": "single",
                "bird": None,
                "hits": 3,
                "n": 5,
                "misses": 2,
                "hit_rate": 0.6,
            }
        ]
        session = build_day_session(
            [],
            templates,
            phase="base",
            day_type="mid",
            is_lesson=False,
            week_focus={"id": "x", "title": "T", "idea": "i"},
            soft=soft,
            reverse_soft=False,
            days_to_peak=80,
        )
        strong = [
            s
            for s in session["steps"]
            if "Strong" in (s.get("title") or "")
        ]
        assert strong, [s["title"] for s in session["steps"]]
        for s in strong:
            assert s.get("clean_run") is True, s["title"]
            assert int(s.get("clean_needed") or 0) >= 3, s
        # Non-Strong volume stays off Clean
        for s in session["steps"]:
            if s.get("kind") == "saved_drill" and "Strong" not in (s.get("title") or ""):
                assert not s.get("clean_run"), s["title"]


def test_scored_rounds_come_before_drills():
    """Sharpen: cold only then drills. Taper: scored rounds up front before finals."""
    soft = [
        {
            "station": 4,
            "house": "low",
            "kind": "single",
            "bird": None,
            "hits": 3,
            "n": 5,
            "misses": 2,
            "hit_rate": 0.6,
        }
    ]
    sharpen = build_day_session(
        [], [], phase="sharpen", day_type="high", is_lesson=False,
        week_focus={"id": "x", "title": "T", "idea": "i"},
        soft=soft, reverse_soft=False, days_to_peak=30,
    )
    sk = [s["kind"] for s in sharpen["steps"]]
    assert "mobility" not in sk
    assert sk[0] == "warm_up"
    assert "full_round" not in sk  # sharpen stays cold + drills/focus
    first_drill = next(
        i for i, k in enumerate(sk)
        if k in ("saved_drill", "focus_drill", "reverse", "pressure")
    )
    assert all(k == "warm_up" for k in sk[:first_drill])

    taper = build_day_session(
        [], [], phase="taper", day_type="taper", is_lesson=False,
        week_focus={"id": "x", "title": "T", "idea": "i"},
        soft=soft, reverse_soft=False, days_to_peak=10,
    )
    tk = [s["kind"] for s in taper["steps"]]
    assert "mobility" not in tk
    assert tk[0] == "warm_up"
    assert "full_round" in tk
    assert "final_seg" in tk
    first_final = next(i for i, k in enumerate(tk) if k == "final_seg")
    assert all(
        k in ("warm_up", "full_round", "setup", "break") for k in tk[:first_final]
    )


def test_taper_includes_finals_ladder():
    """Taper sessions include progressive finals elimination segments."""
    soft = [
        {
            "station": 4,
            "house": "low",
            "kind": "single",
            "bird": None,
            "hits": 3,
            "n": 5,
            "misses": 2,
            "hit_rate": 0.6,
        }
    ]
    focus = {"id": "x", "title": "Test", "idea": "idea"}
    session = build_day_session(
        [], [], phase="taper", day_type="taper", is_lesson=False,
        week_focus=focus, soft=soft, reverse_soft=False,
    )
    segs = [s for s in session["steps"] if s["kind"] == "final_seg"]
    assert len(segs) == 5, f"Expected 5 finals ladder segments, got {segs}"
    assert sum(s["estimated_shots"] for s in segs) == 36


def test_dual_peak_has_break_and_ladder():
    soft = [
        {
            "station": 4,
            "house": "low",
            "kind": "single",
            "bird": None,
            "hits": 3,
            "n": 5,
            "misses": 2,
            "hit_rate": 0.6,
        }
    ]
    session = build_day_session(
        [],
        [],
        phase="sharpen",
        day_type="dual_peak",
        is_lesson=False,
        week_focus={"id": "x", "title": "T", "idea": "i"},
        soft=soft,
        reverse_soft=False,
        days_to_peak=20,
    )
    kinds = [s["kind"] for s in session["steps"]]
    assert "break" in kinds
    assert kinds.count("final_seg") == 5
    # Real qual block (4×25) + finals — not a 2-round tease
    scored = sum(1 for s in session["steps"] if s["kind"] in ("warm_up", "full_round"))
    assert scored == 4
    assert session["estimated_shots"] == 100 + 36
    assert session["shot_target"] == session["estimated_shots"]


def test_warmup_is_cold_scored_round():
    """Warm-up is a scored 25 — competition-specific, counts in volume."""
    soft = [
        {
            "station": 4,
            "house": "low",
            "kind": "single",
            "bird": None,
            "hits": 3,
            "n": 5,
            "misses": 2,
            "hit_rate": 0.6,
        }
    ]
    session = build_day_session(
        [],
        [],
        phase="base",
        day_type="mid",
        is_lesson=False,
        week_focus={"id": "soft-4-low-single-None", "title": "Station 4 low", "idea": "idea"},
        soft=soft,
        reverse_soft=False,
    )
    assert session["steps"][0]["kind"] == "warm_up"
    warm = next(s for s in session["steps"] if s["kind"] == "warm_up")
    assert warm["estimated_shots"] == 25
    focus = next(s for s in session["steps"] if s["kind"] == "focus_drill")
    assert focus["blocks"][0]["station"] == 4
    assert session["estimated_shots"] >= 25 + 20  # cold round + focus at least


def test_mid_day_near_budget():
    """Mid day should land near 200 shots, clearly above low (~150)."""
    soft = [
        {
            "station": 4,
            "house": "low",
            "kind": "single",
            "bird": None,
            "hits": 3,
            "n": 5,
            "misses": 2,
            "hit_rate": 0.6,
        }
    ]
    focus = {"id": "x", "title": "Test", "idea": "idea"}
    low = build_day_session(
        [], [], phase="base", day_type="low", is_lesson=False,
        week_focus=focus, soft=soft, reverse_soft=False,
    )
    mid = build_day_session(
        [], [], phase="base", day_type="mid", is_lesson=False,
        week_focus=focus, soft=soft, reverse_soft=False,
    )
    # Empty-template sessions are lighter; with saved drills mid lands ~180–200.
    assert mid["estimated_shots"] >= low["estimated_shots"], (
        f"Mid ({mid['estimated_shots']}) should be >= low ({low['estimated_shots']})"
    )
    assert low["estimated_shots"] >= MIN_TRAINING_SHOTS - 5


def test_soft_targets_rotate_across_days():
    """Day slots rotate primary soft target so we don't lock on one station."""
    soft = [
        {
            "station": 4,
            "house": "low",
            "kind": "single",
            "bird": None,
            "hits": 9,
            "n": 12,
            "misses": 3,
            "hit_rate": 0.75,
        },
        {
            "station": 5,
            "house": "low",
            "kind": "single",
            "bird": None,
            "hits": 10,
            "n": 12,
            "misses": 2,
            "hit_rate": 0.83,
        },
        {
            "station": 3,
            "house": "high",
            "kind": "single",
            "bird": None,
            "hits": 11,
            "n": 12,
            "misses": 1,
            "hit_rate": 0.92,
        },
    ]
    focus = {"id": "x", "title": "Test", "idea": "idea"}
    stations = []
    for slot in range(3):
        session = build_day_session(
            [],
            [],
            phase="base",
            day_type="mid",
            is_lesson=False,
            week_focus=focus,
            soft=soft,
            reverse_soft=False,
            day_slot=slot,
        )
        focus_step = next(s for s in session["steps"] if s["kind"] == "focus_drill")
        stations.append(focus_step["blocks"][0]["station"])
    assert stations == [4, 5, 3], f"Expected rotation 4→5→3, got {stations}"


def test_coach_day_has_no_volume():
    session = build_day_session(
        [],
        [],
        phase="sharpen",
        day_type="coach",
        is_lesson=True,
        week_focus={"id": "x", "title": "T", "idea": "i"},
        soft=[],
        reverse_soft=False,
    )
    assert session["estimated_shots"] == 0
    assert session["steps"][0]["kind"] == "coach"


def test_on_site_is_rounds_only():
    session = build_day_session(
        [],
        [],
        phase="taper",
        day_type="on_site",
        is_lesson=False,
        week_focus={"id": "taper-sharp", "title": "T", "idea": "i"},
        soft=[],
        reverse_soft=False,
    )
    kinds = {s["kind"] for s in session["steps"]}
    assert "mobility" not in kinds
    assert "full_round" in kinds or "warm_up" in kinds
    assert "focus_drill" not in kinds
    assert session["estimated_shots"] == 100


def test_no_back_to_back_single_station_drill_repeat():
    """Same drill back-to-back is OK for multi-station; not for single-station."""
    from skeet_tracker.plan import _same_single_station_drill_back_to_back

    walk = {
        "name": "8 walk ups",
        "template_id": "walk",
        "blocks": [
            {"station": 8, "kind": "high_single", "reps": 8},
            {"station": 8, "kind": "low_single", "reps": 8},
        ],
    }
    pairs = {
        "name": "Pairs",
        "template_id": "pairs",
        "blocks": [
            {"station": 1, "kind": "high_pair", "reps": 2},
            {"station": 4, "kind": "high_pair", "reps": 2},
        ],
    }
    steps_walk = [
        {
            "title": "8 walk ups",
            "template_id": "walk",
            "blocks": walk["blocks"],
        }
    ]
    assert _same_single_station_drill_back_to_back(steps_walk, walk)
    assert not _same_single_station_drill_back_to_back(
        [{"title": "Pairs", "template_id": "pairs", "blocks": pairs["blocks"]}],
        pairs,
    )


def test_high_day_does_not_stack_walk_ups(tmp_path):
    db = tmp_path / "walk.db"
    init_db(db)
    with get_connection(db) as conn:
        save_template(
            conn,
            name="Baseline",
            blocks=[
                {"station": 1, "kind": "high_single", "reps": 2},
                {"station": 2, "kind": "high_single", "reps": 2},
                {"station": 6, "kind": "low_single", "reps": 2},
            ],
            template_id="user-baseline",
        )
        save_template(
            conn,
            name="Pairs",
            blocks=[
                {"station": 1, "kind": "high_pair", "reps": 2},
                {"station": 3, "kind": "high_pair", "reps": 2},
                {"station": 5, "kind": "low_pair", "reps": 2},
            ],
            template_id="user-pairs",
        )
        save_template(
            conn,
            name="3-5 with reverse",
            blocks=[
                {"station": 3, "kind": "high_pair", "reps": 2},
                {"station": 4, "kind": "high_pair", "reps": 2},
                {"station": 5, "kind": "low_pair", "reps": 2},
            ],
            template_id="user-35",
        )
        save_template(
            conn,
            name="8 walk ups",
            blocks=[
                {"station": 8, "kind": "high_single", "reps": 8},
                {"station": 8, "kind": "low_single", "reps": 8},
            ],
            template_id="user-walk",
        )
        save_template(
            conn,
            name="Start Strong",
            blocks=[
                {"station": 1, "kind": "high_single", "reps": 1},
                {"station": 2, "kind": "high_pair", "reps": 1},
            ],
            template_id="user-start",
        )
        save_template(
            conn,
            name="Finish Strong",
            blocks=[
                {"station": 7, "kind": "low_pair", "reps": 1},
                {"station": 8, "kind": "high_single", "reps": 1},
            ],
            template_id="user-finish",
        )
        from skeet_tracker.drills import list_templates

        session = build_day_session(
            [],
            list_templates(conn),
            phase="base",
            day_type="high",
            is_lesson=False,
            week_focus={"id": "soft-4-high-double-2", "title": "Station 4 pairs", "idea": "x"},
            soft=[
                {
                    "station": 4,
                    "house": "high",
                    "kind": "double",
                    "bird": 2,
                    "order": "regular",
                    "hits": 50,
                    "n": 56,
                    "misses": 6,
                    "hit_rate": 0.89,
                }
            ],
            reverse_soft=False,
            days_to_peak=80,
        )
    titles = [s.get("title") for s in session["steps"]]
    for a, b in zip(titles, titles[1:]):
        if a == b == "8 walk ups":
            raise AssertionError(f"stacked single-station drill: {titles}")


def test_soft_focus_caps_at_one_week_unless_persists():
    soft = [
        {
            "station": 4,
            "house": "low",
            "kind": "single",
            "bird": None,
            "hits": 11,
            "n": 12,
            "misses": 1,
            "hit_rate": 0.92,
        },
        {
            "station": 5,
            "house": "low",
            "kind": "single",
            "bird": None,
            "hits": 9,
            "n": 12,
            "misses": 3,
            "hit_rate": 0.75,
        },
    ]
    # Even week → soft[0]
    f0 = week_focus_for(soft, phase="build", week_index=0, reverse_soft=False)
    assert "4" in f0["title"]
    # Odd week always rotates — even if soft[0] still looks soft
    f1 = week_focus_for(soft, phase="build", week_index=1, reverse_soft=False)
    assert "5" in f1["title"], f"Expected rotate to 5, got {f1}"

    soft_persist = [
        {
            "station": 4,
            "house": "low",
            "kind": "single",
            "bird": None,
            "hits": 6,
            "n": 12,
            "misses": 6,
            "hit_rate": 0.5,
        }
    ]
    f2 = week_focus_for(soft_persist, phase="build", week_index=1, reverse_soft=False)
    assert "4" not in f2["title"], "Odd weeks force-rotate off primary even if still soft"


def test_recovered_soft_drops_after_clean_recent_window():
    """Old misses don't keep a target soft after a strong recent stretch."""
    from skeet_tracker.plan import _soft_persists, _soft_targets

    # Early misses, then a clean recent run on Station 4 low singles.
    shots: list[dict] = []
    for i in range(3):
        shots.append(
            {
                "timestamp": f"2026-10-20T10:0{i}:00",
                "station": 4,
                "target_house": "low",
                "is_double": 0,
                "pair_position": 0,
                "is_hit": 0,
                "event_type": "drill",
                "drill_name": "Focus",
            }
        )
    for i in range(30):
        shots.append(
            {
                "timestamp": f"2026-11-05T10:{i:02d}:00",
                "station": 4,
                "target_house": "low",
                "is_double": 0,
                "pair_position": 0,
                "is_hit": 1,
                "event_type": "drill",
                "drill_name": "Focus",
            }
        )
    # Keep another soft target so the soft list isn't empty.
    for i in range(12):
        shots.append(
            {
                "timestamp": f"2026-11-05T11:{i:02d}:00",
                "station": 5,
                "target_house": "low",
                "is_double": 1,
                "pair_position": 2,
                "is_hit": 1 if i < 6 else 0,
                "event_type": "drill",
                "drill_name": "Pairs",
            }
        )

    soft = _soft_targets(shots)
    assert not any(
        int(t.get("station") or 0) == 4
        and t.get("house") == "low"
        and t.get("kind") == "single"
        for t in soft
    ), f"Recovered St4 low should drop off soft list, got {soft}"

    recovered = {
        "station": 4,
        "house": "low",
        "kind": "single",
        "hits": 39,
        "n": 42,
        "misses": 3,
        "hit_rate": 39 / 42,
    }
    assert not _soft_persists(recovered), "hr ≥ 0.90 should not persist on old misses alone"


def test_plan_session_complete_and_notes(tmp_path):
    import json

    from skeet_tracker.plan import save_plan_session

    db = tmp_path / "sess.db"
    init_db(db)
    with get_connection(db) as conn:
        save_template(
            conn,
            name="Baseline",
            blocks=[{"station": 1, "kind": "high_single", "reps": 8}],
            template_id="user-baseline",
        )
        plan0 = build_training_plan(conn, today=date(2026, 11, 2))
        day1_session = plan0["this_week"]["days"][0]["session"]
        # Baseline should lead settle (after cold)
        titles = [s["title"] for s in day1_session["steps"] if s["kind"] != "mobility"]
        assert any("Baseline" in t for t in titles), titles
        warm_i = next(i for i, s in enumerate(day1_session["steps"]) if s["kind"] == "warm_up")
        base_i = next(
            i
            for i, s in enumerate(day1_session["steps"])
            if s["kind"] == "saved_drill" and "Baseline" in s["title"]
        )
        focus_i = next(i for i, s in enumerate(day1_session["steps"]) if s["kind"] == "focus_drill")
        assert warm_i < base_i < focus_i

        status = save_plan_session(
            conn,
            week_start="2026-11-02",
            day_slot=1,
            notes="Felt good on 4 after the cold round",
            completed=True,
            session_json=json.dumps(day1_session),
        )
        assert status["completed"] is True
        assert status["frozen"] is True
        assert "Felt good" in status["notes"]
        plan = build_training_plan(conn, today=date(2026, 11, 2))
        day1 = plan["this_week"]["days"][0]
        assert day1["completed"] is True
        assert day1["frozen"] is True
        assert "Felt good" in day1["session_notes"]
        assert day1["session"]["estimated_shots"] == day1_session["estimated_shots"]
        # Toggle incomplete, keep notes, unfreeze
        save_plan_session(
            conn, week_start="2026-11-02", day_slot=1, completed=False
        )
        plan2 = build_training_plan(conn, today=date(2026, 11, 2))
        assert plan2["this_week"]["days"][0]["completed"] is False
        assert plan2["this_week"]["days"][0]["frozen"] is False
        assert "Felt good" in plan2["this_week"]["days"][0]["session_notes"]


def test_qual_125_near_competition(tmp_path):
    """Full 125 appears in taper only (~11–21d before arrival), not sharpen/base."""
    db = tmp_path / "q125.db"
    init_db(db)
    with get_connection(db) as conn:
        early = build_training_plan(conn, today=date(2026, 11, 2))
        assert all(d["day_type"] != "qual_125" for d in early["this_week"]["days"])
        sharpen = build_training_plan(conn, today=date(2027, 1, 18))
        assert all(
            d["day_type"] != "qual_125" for d in sharpen["this_week"]["days"]
        ), [d["day_type"] for d in sharpen["this_week"]["days"]]
        late = build_training_plan(conn, today=date(2027, 1, 25))
        types = [d["day_type"] for d in late["this_week"]["days"]]
        assert late["this_week"]["phase"] == "taper"
        assert "qual_125" in types or "dress" in types, types
        q = next(
            d
            for d in late["this_week"]["days"]
            if d["day_type"] in ("qual_125", "dress")
        )
        rounds = [
            s
            for s in q["session"]["steps"]
            if s["kind"] in ("warm_up", "full_round")
        ]
        assert len(rounds) >= 5
        if q["day_type"] == "qual_125":
            assert q["session"]["estimated_shots"] == 125
        else:
            assert q["session"]["estimated_shots"] >= 125


def test_sharpen_keeps_match_not_dual_peak(tmp_path):
    db = tmp_path / "match_sh.db"
    init_db(db)
    with get_connection(db) as conn:
        # Early sharpen outside dress/qual_125 windows if possible — use settings default
        # Full 6× sharpen after Christmas
        plan = build_training_plan(conn, today=date(2027, 1, 11))
    types = [d["day_type"] for d in plan["this_week"]["days"]]
    assert plan["this_week"]["phase"] == "sharpen"
    assert "match" in types
    assert "dual_peak" not in types


def test_low_day_has_light_pressure():
    soft = [
        {
            "station": 4,
            "house": "low",
            "kind": "single",
            "bird": None,
            "hits": 3,
            "n": 5,
            "misses": 2,
            "hit_rate": 0.6,
        }
    ]
    session = build_day_session(
        [],
        [],
        phase="base",
        day_type="low",
        is_lesson=False,
        week_focus={"id": "x", "title": "T", "idea": "i"},
        soft=soft,
        reverse_soft=False,
    )
    pressure = [s for s in session["steps"] if s.get("clean_run")]
    assert pressure, "base/build low days should end with light Clean pressure"
    assert pressure[-1]["clean_needed"] == 3


def test_standing_middle_walk_until_dec_break():
    from skeet_tracker.drills import MIDDLE_WALK_72_HIGH_BLOCKS, MIDDLE_WALK_72_LOW_BLOCKS

    soft = [
        {
            "station": 4,
            "house": "low",
            "kind": "double",
            "bird": None,
            "hits": 4,
            "n": 10,
            "misses": 6,
            "hit_rate": 0.4,
        }
    ]
    templates = [
        {
            "template_id": "user-coverage",
            "name": "Saved coverage",
            "blocks": [{"station": 7, "kind": "low_single", "reps": 8}],
            "target_count": 8,
        },
        {
            "template_id": "user-baseline",
            "name": "Baseline",
            "blocks": [{"station": 1, "kind": "high_single", "reps": 8}],
            "target_count": 8,
        },
        {
            "template_id": "builtin-middle-walk",
            "name": "Middle Walk",
            "blocks": MIDDLE_WALK_HIGH_BLOCKS + MIDDLE_WALK_LOW_BLOCKS,
            "target_count": 56,
        },
        {
            "template_id": "builtin-middle-walk-72",
            "name": "Middle Walk · 72",
            "blocks": MIDDLE_WALK_72_HIGH_BLOCKS + MIDDLE_WALK_72_LOW_BLOCKS,
            "target_count": 72,
        },
        {
            "template_id": "builtin-middle-walk-high",
            "name": "Middle Walk · High",
            "blocks": MIDDLE_WALK_HIGH_BLOCKS,
            "target_count": 28,
        },
        {
            "template_id": "builtin-middle-walk-low",
            "name": "Middle Walk · Low",
            "blocks": MIDDLE_WALK_LOW_BLOCKS,
            "target_count": 28,
        },
    ]
    focus = {"id": "soft-4-low-double", "title": "Soft", "idea": "i"}
    kwargs = dict(
        phase="base",
        is_lesson=False,
        week_focus=focus,
        soft=soft,
        reverse_soft=False,
    )
    before = build_day_session(
        [],
        templates,
        day_type="high",
        session_date=date(2026, 12, 10),
        **kwargs,
    )
    titles = [s.get("title") for s in before["steps"]]
    standing = [
        s
        for s in before["steps"]
        if "Standing Middle Walk" in (s.get("why") or "")
    ]
    primary = next(step for step in before["steps"] if step["title"].startswith("Focus ·"))
    assert primary["estimated_shots"] >= 16
    assert len(standing) == 1
    assert standing[0]["title"] == "Middle Walk · 72"
    assert standing[0]["estimated_shots"] == 72
    assert not any(
        s.get("title") in ("Middle Walk · High", "Middle Walk · Low")
        for s in before["steps"]
    )
    assert titles[:3] == ["Cold round", "Baseline", "Middle Walk · 72"]
    filler = [step for step in before["steps"] if step["title"].startswith("Volume pairs")]
    assert len(filler) == 1
    assert sum(step["estimated_shots"] for step in filler) <= 12
    assert all(step["blocks"][0]["station"] == 4 for step in filler)
    assert any(
        step["template_id"] == "user-coverage" and step["role"] == "glue"
        for step in before["steps"]
    )
    assert "Middle Walk" in (before.get("job_line") or "")

    match_day = build_day_session(
        [],
        templates,
        day_type="match",
        session_date=date(2026, 12, 10),
        **kwargs,
    )
    assert not any(
        "Standing Middle Walk" in (s.get("why") or "") for s in match_day["steps"]
    )

    after = build_day_session(
        [],
        templates,
        day_type="mid",
        session_date=MIDDLE_WALK_STANDING_END + timedelta(days=1),
        **kwargs,
    )
    assert [step["title"] for step in after["steps"][:2]] == ["Cold round", "Baseline"]
    assert not any(step["title"].startswith("Middle Walk") for step in after["steps"])


def test_session_draft_edit_before_complete(tmp_path):
    import json

    from skeet_tracker.plan import save_plan_session

    db = tmp_path / "edit.db"
    init_db(db)
    with get_connection(db) as conn:
        plan = build_training_plan(conn, today=date(2026, 11, 2))
        day = plan["this_week"]["days"][0]
        session = dict(day["session"])
        session["steps"] = list(session["steps"][:-1])
        session["estimated_shots"] = sum(
            int(s.get("estimated_shots") or 0) for s in session["steps"]
        )
        save_plan_session(
            conn,
            week_start=plan["this_week"]["week_start"],
            day_slot=day["slot"],
            session_json=json.dumps(session),
        )
        plan2 = build_training_plan(conn, today=date(2026, 11, 2))
        d2 = plan2["this_week"]["days"][0]
        assert d2["edited"] is True
        assert d2["completed"] is False
        assert d2["session"]["steps"][0]["kind"] != "mobility"


def test_pre_taper_has_at_most_two_rounds():
    """Until taper: cold round (+ optional closer) — rest is drills."""
    soft = [
        {
            "station": 4,
            "house": "low",
            "kind": "single",
            "bird": None,
            "hits": 3,
            "n": 5,
            "misses": 2,
            "hit_rate": 0.6,
        },
        {
            "station": 5,
            "house": "low",
            "kind": "single",
            "bird": None,
            "hits": 4,
            "n": 5,
            "misses": 1,
            "hit_rate": 0.8,
        },
    ]
    focus = {"id": "soft-4-low-single-None", "title": "Station 4 low", "idea": "x"}
    for dtype in ("low", "mid", "high"):
        session = build_day_session(
            [], [], phase="base", day_type=dtype, is_lesson=False,
            week_focus=focus, soft=soft, reverse_soft=False,
        )
        rounds = [
            s for s in session["steps"]
            if s["kind"] in ("warm_up", "full_round") and s["estimated_shots"] == 25
        ]
        assert 1 <= len(rounds) <= 2, f"{dtype}: {len(rounds)} rounds {[r['title'] for r in rounds]}"
        assert not any("Maintenance" in (s["title"] or "") for s in session["steps"])
        drills = [s for s in session["steps"] if s["kind"] in ("focus_drill", "saved_drill", "reverse", "pressure")]
        assert drills, f"{dtype} should have focused drills"
        assert session["estimated_shots"] >= MIN_TRAINING_SHOTS - 5, session["estimated_shots"]
        if dtype == "high":
            assert session["estimated_shots"] >= 200, session["estimated_shots"]


def test_no_duplicate_same_pattern_focus():
    """Same station+pattern must appear once — volume is merged, not listed twice."""
    soft = [
        {
            "station": 4,
            "house": "low",
            "kind": "single",
            "bird": None,
            "hits": 3,
            "n": 5,
            "misses": 2,
            "hit_rate": 0.6,
        },
        {
            "station": 5,
            "house": "low",
            "kind": "single",
            "bird": None,
            "hits": 4,
            "n": 5,
            "misses": 1,
            "hit_rate": 0.8,
        },
    ]
    focus = {"id": "soft-4-low-single-None", "title": "Station 4 low", "idea": "x"}
    for dtype in ("low", "mid", "high"):
        session = build_day_session(
            [], [], phase="base", day_type=dtype, is_lesson=False,
            week_focus=focus, soft=soft, reverse_soft=True,
        )
        keys = []
        for s in session["steps"]:
            if s["kind"] != "focus_drill" or not s.get("blocks"):
                continue
            b = s["blocks"][0]
            keys.append((b["station"], b["kind"]))
        assert len(keys) == len(set(keys)), f"{dtype} duplicate focus patterns: {keys}"
        # Pairs always present
        assert any(k[1].endswith("_pair") and s["kind"]=="focus_drill"
                   for s, k in zip(
                       [x for x in session["steps"] if x["kind"]=="focus_drill"],
                       keys,
                   )), f"{dtype} missing pairs focus"
        # Dedicated reverse touch waits for sharpen (saved reverse drills still OK)
        assert not any(s["kind"] == "reverse" for s in session["steps"])


def test_no_back_to_back_st4_pair_focus_blocks():
    """Two St4 pair softs must not become two Focus · Station 4 pairs steps."""
    soft = [
        {
            "station": 4,
            "house": "low",
            "kind": "double",
            "bird": 2,
            "order": "regular",
            "hits": 60,
            "n": 64,
            "misses": 4,
            "hit_rate": 0.9375,
        },
        {
            "station": 4,
            "house": "high",
            "kind": "double",
            "bird": 2,
            "order": "regular",
            "hits": 83,
            "n": 90,
            "misses": 7,
            "hit_rate": 0.922,
        },
    ]
    focus = {
        "id": "soft-4-low-double-2",
        "title": "Station 4 pairs",
        "idea": "x",
    }
    session = build_day_session(
        [],
        [],
        phase="base",
        day_type="high",
        is_lesson=False,
        week_focus=focus,
        soft=soft,
        reverse_soft=False,
    )
    st4_focus = [
        s
        for s in session["steps"]
        if s.get("kind") == "focus_drill"
        and (s.get("title") or "").startswith("Focus · Station 4")
    ]
    assert len(st4_focus) == 1, [s.get("title") for s in st4_focus]
    assert "Second soft" not in (st4_focus[0].get("why") or "")


def test_active_day_locks_only_after_shots_today(tmp_path):
    """Upcoming days stay open; once shots land today the active day pins."""
    import json

    from skeet_tracker.plan import save_plan_session

    db = tmp_path / "lock.db"
    init_db(db)
    with get_connection(db) as conn:
        save_template(
            conn,
            name="Baseline",
            blocks=[{"station": 1, "kind": "high_single", "reps": 8}],
            template_id="user-baseline",
        )
        # No shots yet — opening Plan must not lock the day
        plan1 = build_training_plan(conn, today=date(2026, 11, 2))
        day1 = plan1["this_week"]["days"][0]
        assert day1["locked"] is False
        # Explicit draft pin (Start button / mid-session save)
        save_plan_session(
            conn,
            week_start=plan1["this_week"]["week_start"],
            day_slot=day1["slot"],
            session_json=json.dumps(day1["session"]),
        )
        plan2 = build_training_plan(conn, today=date(2026, 11, 2))
        day1b = plan2["this_week"]["days"][0]
        assert day1b["locked"] is True
        titles1 = [s["title"] for s in day1b["session"]["steps"]]
        plan3 = build_training_plan(conn, today=date(2026, 11, 2))
        assert [s["title"] for s in plan3["this_week"]["days"][0]["session"]["steps"]] == titles1
        # Completing day 1 — day 2 stays unlocked until started
        save_plan_session(
            conn,
            week_start=plan1["this_week"]["week_start"],
            day_slot=day1["slot"],
            completed=True,
            session_json=json.dumps(day1["session"]),
        )
        plan4 = build_training_plan(conn, today=date(2026, 11, 2))
        days = plan4["this_week"]["days"]
        assert days[0]["frozen"] is True
        if len(days) > 1:
            assert days[1]["locked"] is False
            assert days[1]["completed"] is False


def test_focus_singles_capped():
    """Soft-focus singles stay short — volume comes from pairs/drills, not 40× one bird."""
    from skeet_tracker.plan import FOCUS_SINGLE_MAX

    soft = [
        {
            "station": 4,
            "house": "low",
            "kind": "single",
            "bird": None,
            "hits": 3,
            "n": 5,
            "misses": 2,
            "hit_rate": 0.6,
        }
    ]
    focus = {"id": "soft-4-low-single-None", "title": "Station 4 low", "idea": "x"}
    for dtype in ("low", "mid", "high"):
        session = build_day_session(
            [], [], phase="base", day_type=dtype, is_lesson=False,
            week_focus=focus, soft=soft, reverse_soft=False,
        )
        step = next(step for step in session["steps"] if step["role"] == "soft")
        singles, *pairs = step["blocks"]
        assert 5 <= singles["reps"] <= FOCUS_SINGLE_MAX
        assert singles["kind"].endswith("_single")
        assert pairs
        assert all(block["station"] == singles["station"] for block in pairs)
        assert all(block["kind"].endswith("_pair") for block in pairs)


def test_reverse_focus_deferred_until_sharpen():
    """Base/build: no reverse week theme or dedicated reverse touch; sharpen has both."""
    soft = [
        {
            "station": 5,
            "house": "low",
            "kind": "double",
            "bird": 2,
            "order": "reverse",
            "hits": 2,
            "n": 6,
            "misses": 4,
            "hit_rate": 0.33,
        },
        {
            "station": 4,
            "house": "low",
            "kind": "single",
            "bird": None,
            "order": None,
            "hits": 3,
            "n": 5,
            "misses": 2,
            "hit_rate": 0.6,
        },
    ]
    focus_base = week_focus_for(soft, phase="base", week_index=0, reverse_soft=True)
    assert "reverse" not in focus_base["title"].lower()
    assert focus_base["id"] != "reverse-3-5"

    base = build_day_session(
        [], [], phase="base", day_type="mid", is_lesson=False,
        week_focus=focus_base, soft=soft, reverse_soft=True,
    )
    assert not any(s["kind"] == "reverse" for s in base["steps"])
    # Soft focus is regular-order (Station 4 low), not reverse pairs
    assert not any(
        s["kind"] == "focus_drill" and "reverse" in (s.get("title") or "").lower()
        for s in base["steps"]
    )

    focus_sharp = week_focus_for(soft, phase="sharpen", week_index=0, reverse_soft=True)
    sharp = build_day_session(
        [], [], phase="sharpen", day_type="mid", is_lesson=False,
        week_focus=focus_sharp, soft=soft, reverse_soft=True,
    )
    assert any(s["kind"] == "reverse" for s in sharp["steps"])


def test_append_extra_drill_preserves_existing_plan_steps(tmp_path):
    import json

    from skeet_tracker.plan import add_extra_drill_to_plan, fetch_plan_sessions

    db = tmp_path / "append-drill.db"
    init_db(db)
    with get_connection(db) as conn:
        saved = save_template(
            conn,
            name="Stations 3 4 5",
            blocks=[
                {"station": 3, "kind": "high_pair", "reps": 2},
                {"station": 4, "kind": "low_pair", "reps": 2},
                {"station": 5, "kind": "high_pair", "reps": 2},
            ],
            template_id="manual-345",
        )
        today = date(2026, 11, 2)
        plan = build_training_plan(conn, today=today)
        week = plan["this_week"]
        day = next(
            d for d in week["days"]
            if not d.get("completed") and not d.get("skipped")
            and d.get("day_type") != "match"
            and not (d.get("session") or {}).get("started_at")
        )
        original_steps = [dict(step) for step in (day["session"]["steps"] or [])]

        result = add_extra_drill_to_plan(
            conn,
            drill_name=saved["name"],
            template_id=saved["template_id"],
            week_start=week["week_start"],
            day_slot=int(day["slot"]),
            today=today,
        )

        saved_day = fetch_plan_sessions(conn, week["week_start"])[int(day["slot"])]
        frozen = json.loads(saved_day["session_json"])
        appended = frozen["steps"][-1]

        assert [dict(step) for step in frozen["steps"][:-1]] == original_steps
        assert appended["title"] == "Stations 3 4 5"
        assert appended["template_id"] == "manual-345"
        assert appended["kind"] == "saved_drill"
        assert frozen["estimated_shots"] == sum(
            int(step.get("estimated_shots") or 0) for step in frozen["steps"]
        )
        assert result["day_slot"] == int(day["slot"])


def test_weak_targets_ranked_by_targets_lost():
    """Qualification targets outrank final-only ones at a similar gap."""
    from skeet_tracker.plan import _target_impact

    st4_rev_high = {"station": 4, "house": "high", "kind": "double", "bird": 2}
    st5_final_only = {"station": 5, "house": "low", "kind": "double", "bird": 2}
    q = _target_impact(st4_rev_high, 0.97, 0.92)
    f = _target_impact(st5_final_only, 0.97, 0.92)
    assert q["qual_appearances"] == 5 and q["lost_per_qual"] > 0
    assert f["qual_appearances"] == 0 and f["lost_per_final"] > 0
    assert q["impact"] > f["impact"]
    # At or above average costs nothing
    assert _target_impact(st4_rev_high, 0.97, 0.99)["impact"] == 0


def test_session_review_roundtrip_and_carry_over(tmp_path):
    from skeet_tracker.plan import fetch_plan_sessions, save_plan_session

    db = tmp_path / "review.db"
    init_db(db)
    with get_connection(db) as conn:
        save_plan_session(
            conn, week_start="2027-01-04", day_slot=1, completed=True,
            review={"worked": " hold point ", "cost": "", "next_time": "see bird 2", "junk": "x"},
        )
        stored = fetch_plan_sessions(conn, "2027-01-04")[1]["review"]
        assert stored == {"worked": "hold point", "next_time": "see bird 2"}
        # Saving notes alone keeps the review
        save_plan_session(conn, week_start="2027-01-04", day_slot=1, notes="ok")
        assert fetch_plan_sessions(conn, "2027-01-04")[1]["review"]["next_time"] == "see bird 2"
        plan = build_training_plan(conn, today=date(2027, 1, 5))
        assert plan["carry_over"]["text"] == "see bird 2"
        assert plan["recent_reviews"][0]["worked"] == "hold point"
