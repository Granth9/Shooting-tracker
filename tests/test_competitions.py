"""Tests for competition meet archive and Pathway seed."""

from __future__ import annotations

import json

import pytest

from skeet_tracker.competitions import (
    delete_meet,
    ensure_pathway_seed,
    get_meet,
    parse_rounds_text,
    results_payload,
    save_meet,
)
from skeet_tracker.db import get_connection, init_db


def test_parse_rounds_text():
    assert parse_rounds_text("24 22 23 23 23") == [24, 22, 23, 23, 23]
    assert parse_rounds_text("24,22,23") == [24, 22, 23]
    assert parse_rounds_text("") is None
    assert parse_rounds_text(None) is None


def test_parse_rounds_rejects_out_of_range():
    try:
        parse_rounds_text("26")
        assert False
    except ValueError:
        pass


def test_pathway_seed_inserts_once(tmp_path):
    db = tmp_path / "c.db"
    init_db(db)
    with get_connection(db) as conn:
        n1 = ensure_pathway_seed(conn)
        before = conn.execute("SELECT COUNT(*) AS c FROM competition_meets").fetchone()[
            "c"
        ]
        assert before >= 10
        assert n1 >= 10
        # Mutate a seeded row
        conn.execute(
            "UPDATE competition_meets SET name = 'EDITED' WHERE meet_id = '2025-jo-gold'"
        )
        conn.commit()
        ensure_pathway_seed(conn)
        row = conn.execute(
            "SELECT name FROM competition_meets WHERE meet_id = '2025-jo-gold'"
        ).fetchone()
        assert row["name"] == "EDITED"
        after = conn.execute("SELECT COUNT(*) AS c FROM competition_meets").fetchone()[
            "c"
        ]
        assert after == before


def test_results_payload_seasons(tmp_path):
    db = tmp_path / "c.db"
    init_db(db)
    with get_connection(db) as conn:
        payload = results_payload(conn)
    assert not payload["empty"]
    assert payload["totals"]["gold"] >= 1
    years = {s["year"] for s in payload["seasons"]}
    assert 2025 in years
    assert any(p["score"] == 113 for p in payload["timeline"])


def test_save_and_delete_meet(tmp_path):
    db = tmp_path / "c.db"
    init_db(db)
    with get_connection(db) as conn:
        saved = save_meet(
            conn,
            {
                "name": "Test Cup",
                "year": 2026,
                "qualification_score": 120,
                "rounds_text": "24 24 24 24 24",
                "medal": "silver",
                "placing": 2,
            },
        )
        assert saved["meet_id"]
        assert saved["rounds"] == [24, 24, 24, 24, 24]
        assert saved["medal"] == "silver"
        mid = saved["meet_id"]
        delete_meet(conn, mid)
        try:
            delete_meet(conn, mid)
            assert False
        except KeyError:
            pass


def test_save_updates_existing(tmp_path):
    db = tmp_path / "c.db"
    init_db(db)
    with get_connection(db) as conn:
        save_meet(
            conn,
            {
                "meet_id": "custom-1",
                "name": "Custom",
                "year": 2024,
                "qualification_score": 100,
            },
        )
        save_meet(
            conn,
            {
                "meet_id": "custom-1",
                "name": "Custom Updated",
                "year": 2024,
                "qualification_score": 110,
                "rounds": [22, 22, 22, 22, 22],
            },
        )
        row = conn.execute(
            "SELECT name, qualification_score, rounds_json FROM competition_meets WHERE meet_id = 'custom-1'"
        ).fetchone()
        assert row["name"] == "Custom Updated"
        assert row["qualification_score"] == 110
        assert json.loads(row["rounds_json"]) == [22, 22, 22, 22, 22]


def test_course_review_uses_recorded_times_and_ignores_overnight_gaps(tmp_path):
    db = tmp_path / "round-times.db"
    init_db(db)
    with get_connection(db) as conn:
        fall = get_meet(conn, "2026-fall-selection-m21")
        assert [course["total"] for course in fall["course_review"]] == [115, 119]
        assert fall["round_times"] == []

        entry = {
            "meet_id": "timed-cup",
            "name": "Timed Cup",
            "year": 2026,
            "rounds": [21, 23, 22, 25, 24, 23],
            "round_times": [
                "2026-12-01T09:00", "2026-12-01T10:10", None,
                "2026-12-01T13:00", "2026-12-02T09:00", "2026-12-02T10:00",
            ],
        }
        saved = save_meet(conn, entry)
        first, remaining = saved["course_review"]
        assert (first["total"], first["possible"], first["spread"]) == (115, 125, 4)
        assert remaining["possible"] == 25
        assert [r["gap_minutes"] for r in first["rounds"]] == [None, 70, None, None, None]
        assert remaining["rounds"][0]["gap_minutes"] == 60

        with pytest.raises(ValueError, match="chronological"):
            save_meet(conn, {**entry, "round_times": entry["round_times"][::-1]})
        amended = {key: value for key, value in entry.items() if key != "round_times"}
        assert save_meet(conn, amended)["round_times"] == entry["round_times"]
        assert save_meet(conn, {**amended, "rounds": [20, 24]})["round_times"] == []
