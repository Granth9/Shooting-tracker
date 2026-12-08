"""Tests for multi-station drill composer."""

from skeet_tracker.db import init_db, get_connection
from skeet_tracker.drills import compose_payload, list_templates, parse_blocks


def test_compose_user_style_12678():
    blocks = [
        {"station": 1, "kind": "high_single", "reps": 1},
        {"station": 1, "kind": "low_single", "reps": 1},
        {"station": 1, "kind": "regular_pair", "reps": 2},
        {"station": 2, "kind": "high_single", "reps": 1},
        {"station": 2, "kind": "low_single", "reps": 1},
        {"station": 2, "kind": "regular_pair", "reps": 2},
        {"station": 6, "kind": "high_single", "reps": 1},
        {"station": 6, "kind": "low_single", "reps": 1},
        {"station": 6, "kind": "regular_pair", "reps": 2},
        {"station": 7, "kind": "regular_pair", "reps": 2},
        {"station": 8, "kind": "high_single", "reps": 2},
        {"station": 8, "kind": "low_single", "reps": 2},
    ]
    # per station 1/2/6: 1+1+4 = 6 → 18; st7: 4; st8: 4 → 26
    out = compose_payload(blocks, name="12678")
    assert out["target_count"] == 26
    assert out["slots"][0]["station"] == 1
    assert out["slots"][-1]["station"] == 8


def test_compose_finals_prep_3454():
    blocks = [
        {"station": 3, "kind": "high_single", "reps": 1},
        {"station": 3, "kind": "low_single", "reps": 1},
        {"station": 3, "kind": "high_pair", "reps": 2},
        {"station": 3, "kind": "low_pair", "reps": 2},
        {"station": 4, "kind": "high_single", "reps": 1},
        {"station": 4, "kind": "low_single", "reps": 1},
        {"station": 4, "kind": "high_single", "reps": 1},
        {"station": 4, "kind": "low_single", "reps": 1},
        {"station": 5, "kind": "high_single", "reps": 1},
        {"station": 5, "kind": "low_single", "reps": 1},
        {"station": 5, "kind": "high_pair", "reps": 2},
        {"station": 5, "kind": "low_pair", "reps": 2},
        {"station": 4, "kind": "high_pair", "reps": 2},
        {"station": 4, "kind": "low_pair", "reps": 2},
    ]
    out = compose_payload(blocks, name="3454")
    # st3: 1+1+4+4=10; st4: 4; st5: 10; st4: 4+4=8 → 32
    assert out["target_count"] == 32


def test_init_db_seeds_middle_walk(tmp_path):
    db = tmp_path / "t.db"
    init_db(db)
    with get_connection(db) as conn:
        templates = list_templates(conn)
    by_id = {t["template_id"]: t for t in templates}
    assert "builtin-middle-walk" in by_id
    assert by_id["builtin-middle-walk"]["target_count"] == 56
    assert by_id["builtin-middle-walk-high"]["target_count"] == 28
    assert by_id["builtin-middle-walk-low"]["target_count"] == 28


def test_compose_middle_walk_high():
    from skeet_tracker.drills import MIDDLE_WALK_HIGH_BLOCKS

    out = compose_payload(MIDDLE_WALK_HIGH_BLOCKS, name="Middle Walk · High")
    assert out["target_count"] == 28
    assert out["slots"][0]["station"] == 8
    assert out["slots"][0]["target_house"] == "high"
    assert out["slots"][-1]["station"] == 4
    assert out["slots"][-1]["is_double"] is True


def test_compose_approved_batch_e1_e7_e14_e15():
    from skeet_tracker.drills import (
        FOUR_HOUSE_PAIRS_BLOCKS,
        REVERSE_DOUBLE_BLOCKS,
        SECOND_HALF_BLOCKS,
        THREE_FOUR_FIVE_OUT_BACK_BLOCKS,
    )

    second = compose_payload(SECOND_HALF_BLOCKS, name="Second half")
    assert second["target_count"] == 34
    assert second["slots"][0]["station"] == 7

    rev = compose_payload(REVERSE_DOUBLE_BLOCKS, name="Reverse · Double")
    assert rev["target_count"] == 50
    assert rev["slots"][0]["station"] == 8
    assert rev["slots"][-1]["station"] == 1

    four = compose_payload(FOUR_HOUSE_PAIRS_BLOCKS, name="4 House · Pairs")
    assert four["target_count"] == 24
    assert all(s["station"] == 4 and s["is_double"] for s in four["slots"])

    out_back = compose_payload(
        THREE_FOUR_FIVE_OUT_BACK_BLOCKS, name="345 · Out and back"
    )
    assert out_back["target_count"] == 36
    assert out_back["slots"][0]["station"] == 3
    assert out_back["slots"][-1]["station"] == 3


def test_init_db_seeds_approved_batch(tmp_path):
    db = tmp_path / "approved.db"
    init_db(db)
    with get_connection(db) as conn:
        templates = {t["template_id"]: t for t in list_templates(conn)}
    assert templates["builtin-second-half"]["target_count"] == 34
    assert templates["builtin-reverse-double"]["target_count"] == 50
    assert templates["builtin-4-house-pairs"]["target_count"] == 24
    assert templates["builtin-345-out-back"]["target_count"] == 36


def test_parse_rejects_empty():
    try:
        parse_blocks([])
        assert False
    except ValueError:
        pass
