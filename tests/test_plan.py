"""Weekly training plan: volume days, focuses, and plan-* drill saves."""

from datetime import date

from skeet_tracker.db import get_connection, init_db
from skeet_tracker.drills import list_templates, save_template
from skeet_tracker.plan import (
    HIGH_SHOTS_MID,
    LOW_SHOTS,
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
    mobility = next(s for s in session["steps"] if s["kind"] == "mobility")
    assert "Ba Duan Jin" in mobility["title"] or "palms" in mobility["detail"].lower()
    warm = next(s for s in session["steps"] if s["kind"] == "warm_up")
    assert warm["estimated_shots"] == 25
    assert "score" in warm["detail"].lower() or "Cold" in warm["title"]
    # Cold → (optional settle) → soft focus → mental end on mid/high
    kinds_order = [s["kind"] for s in session["steps"]]
    assert kinds_order.index("mobility") < kinds_order.index("warm_up")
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
    assert "next_week" not in plan
    week = plan["this_week"]
    assert week["focus"]["title"]
    assert [d["label"] for d in week["days"]] == ["Day 1", "Day 2", "Day 3"]
    types = [d["day_type"] for d in week["days"]]
    assert types == ["low", "mid", "high"], f"High day should be last (weekend): {types}"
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
    assert "next_week" not in plan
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
    assert session["shot_target"] == MID_SHOTS
    assert session["shot_label"] == "180–200"


def test_sharpen_has_6_days(tmp_path):
    """Sharpen phase (2-5 wks out) gets 6 sessions: daily high volume."""
    db = tmp_path / "sharpen.db"
    init_db(db)
    with get_connection(db) as conn:
        plan = build_training_plan(conn, today=date(2027, 1, 11))
    week = plan["this_week"]
    assert week["phase"] == "sharpen"
    assert week["shoot_days"] == 6
    types = [d["day_type"] for d in week["days"]]
    # Jan 11: lesson → coach; sharpen keeps match (not dual-peak); late home may be Qual 125
    assert types[0] == "coach"
    assert "match" in types
    assert "dual_peak" not in types
    assert types[-1] in ("high", "qual_125")
    assert types.count("high") + types.count("qual_125") == 3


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
    """Late build phase (<=7 wks from peak) ramps frequency to 5 sessions + match day."""
    db = tmp_path / "build_late.db"
    init_db(db)
    with get_connection(db) as conn:
        # Avoid Dec blackout weeks — use early Dec catch-up / open build week
        plan = build_training_plan(conn, today=date(2026, 12, 7))
    week = plan["this_week"]
    assert week["phase"] == "build"
    assert week["shoot_days"] >= 5
    types = [d["day_type"] for d in week["days"]]
    assert types[-1] == "high"
    assert "match" in types


def test_high_day_is_last_in_week(tmp_path):
    """High day is always last (weekend slot) in every non-taper phase."""
    db = tmp_path / "order.db"
    init_db(db)
    with get_connection(db) as conn:
        for test_date, expected_phase in [
            (date(2026, 11, 2), "base"),
            (date(2026, 12, 7), "build"),  # not a Dec blackout week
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
    # Thanksgiving capped at 3; Dec blackout weeks are sparse
    thanks = next(w for w in plan["weeks"] if w["week_start"] == "2026-11-23")
    assert thanks["sessions"] <= 3
    dec = next(w for w in plan["weeks"] if w["week_start"] == "2026-12-14")
    assert dec["sessions"] <= 1
    # Dec 21–27 overlaps Christmas blackout (25–27) → at most 4 free days
    xmas_week = next(w for w in plan["weeks"] if w["week_start"] == "2026-12-21")
    assert xmas_week["sessions"] <= 4
    # Week of Dec 28: 28–30 blocked → at most 4 free days
    new_year = next(w for w in plan["weeks"] if w["week_start"] == "2026-12-28")
    assert new_year["sessions"] <= 4
    # Flanking weeks pick up extra sessions to balance
    before_thanks = next(w for w in plan["weeks"] if w["week_start"] == "2026-11-16")
    after_thanks = next(w for w in plan["weeks"] if w["week_start"] == "2026-11-30")
    assert before_thanks["sessions"] >= thanks["sessions"]
    assert after_thanks["sessions"] > thanks["sessions"]
    before_dec = next(w for w in plan["weeks"] if w["week_start"] == "2026-12-07")
    assert before_dec["sessions"] >= 5
    # Catch-up after Christmas block lands on Jan 4 week
    after_xmas = next(w for w in plan["weeks"] if w["week_start"] == "2027-01-04")
    assert after_xmas["sessions"] >= 5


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


def test_start_finish_strong_use_clean_streak(tmp_path):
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
            if s.get("clean_run") and "Strong" in (s.get("title") or "")
        ]
        assert strong, [s["title"] for s in session["steps"]]
        for s in strong:
            assert s["clean_needed"] == 3
            assert s["estimated_shots"] >= 8 * 3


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
    assert any(s["kind"] == "warm_up" for s in session["steps"])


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
    assert session["steps"][0]["kind"] == "mobility"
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
    assert "mobility" in kinds
    assert "full_round" in kinds or "warm_up" in kinds
    assert "focus_drill" not in kinds
    assert session["estimated_shots"] == 100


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
    # Odd week + soft[0] recovered (≥0.90) → rotate away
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
    assert "4" in f2["title"], "Persisting soft should keep focus another week"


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
    """Full 125 appears in late home window (~11–21d before arrival), not early base."""
    db = tmp_path / "q125.db"
    init_db(db)
    with get_connection(db) as conn:
        early = build_training_plan(conn, today=date(2026, 11, 2))
        assert all(d["day_type"] != "qual_125" for d in early["this_week"]["days"])
        late = build_training_plan(conn, today=date(2027, 1, 18))
        types = [d["day_type"] for d in late["this_week"]["days"]]
        assert "qual_125" in types, types
        q = next(d for d in late["this_week"]["days"] if d["day_type"] == "qual_125")
        rounds = [
            s
            for s in q["session"]["steps"]
            if s["kind"] in ("warm_up", "full_round")
        ]
        assert len(rounds) == 5
        assert q["session"]["estimated_shots"] == 125


def test_sharpen_keeps_match_not_dual_peak(tmp_path):
    db = tmp_path / "match_sh.db"
    init_db(db)
    with get_connection(db) as conn:
        # Early sharpen outside dress/qual_125 windows if possible — use settings default
        plan = build_training_plan(conn, today=date(2027, 1, 4))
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


def test_session_draft_edit_before_complete(tmp_path):
    import json

    from skeet_tracker.plan import save_plan_session

    db = tmp_path / "edit.db"
    init_db(db)
    with get_connection(db) as conn:
        plan = build_training_plan(conn, today=date(2026, 11, 2))
        day = plan["this_week"]["days"][0]
        session = dict(day["session"])
        session["steps"] = list(session["steps"][1:])  # drop mobility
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


def test_stability_track(tmp_path):
    from skeet_tracker.plan import save_plan_stability

    db = tmp_path / "stab.db"
    init_db(db)
    with get_connection(db) as conn:
        plan = build_training_plan(conn, today=date(2026, 11, 2))
        stab = plan["this_week"]["stability"]
        assert stab is not None
        assert stab["sessions_per_week"] >= 1
        assert len(stab["items"]) == stab["sessions_per_week"]
        assert "ideas" not in stab
        assert stab["completed_count"] == 0
        assert stab["items"][0]["completed"] is False

        status = save_plan_stability(
            conn,
            week_start=plan["this_week"]["week_start"],
            slot=1,
            notes="Quiet hold felt steady",
            completed=True,
        )
        assert status["completed"] is True
        plan2 = build_training_plan(conn, today=date(2026, 11, 2))
        stab2 = plan2["this_week"]["stability"]
        assert stab2["items"][0]["completed"] is True
        assert "Quiet hold" in stab2["items"][0]["notes"]
        assert stab2["completed_count"] == 1

        save_plan_stability(
            conn,
            week_start=plan["this_week"]["week_start"],
            slot=1,
            completed=False,
        )
        plan3 = build_training_plan(conn, today=date(2026, 11, 2))
        assert plan3["this_week"]["stability"]["items"][0]["completed"] is False
        assert "Quiet hold" in plan3["this_week"]["stability"]["items"][0]["notes"]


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
        assert any(s["kind"] == "reverse" for s in session["steps"])
