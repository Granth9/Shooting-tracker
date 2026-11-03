"""Lifetime shot volume on the dashboard."""

from datetime import date

from skeet_tracker.api_data import shot_volume


def test_shot_volume_counts_all_and_today():
    today = date.today().isoformat()
    shots = [
        {"timestamp": f"{today} 10:00:00", "station": 4, "is_hit": 1},
        {"timestamp": f"{today} 10:00:01", "station": 4, "is_hit": 0},
        {"timestamp": "2026-01-01 09:00:00", "station": 1, "is_hit": 1},
    ]
    vol = shot_volume(shots)
    assert vol["lifetime"]["shots"] == 3
    assert vol["lifetime"]["hits"] == 2
    assert vol["today"]["shots"] == 2
    assert vol["today"]["hits"] == 1
    assert vol["weakest_station"] is None  # station 4 has only 2 shots
    assert [d["date"] for d in vol["by_day"]] == ["2026-01-01", today]
    assert vol["by_day"][-1]["round_shots"] == 2
    assert vol["by_day"][-1]["drill_shots"] == 0


def test_target_breakdown_splits_house_and_bird():
    from skeet_tracker.api_data import target_breakdown

    shots = [
        {"station": 4, "target_house": "low", "is_double": 0, "pair_position": 0, "is_hit": 0, "timestamp": "2026-10-21 12:09:00"},
        {"station": 4, "target_house": "low", "is_double": 0, "pair_position": 0, "is_hit": 1, "timestamp": "2026-10-21 12:10:00"},
        {"station": 4, "target_house": "low", "is_double": 0, "pair_position": 0, "is_hit": 1, "timestamp": "2026-10-21 12:11:00"},
        {"station": 4, "target_house": "low", "is_double": 0, "pair_position": 0, "is_hit": 1, "timestamp": "2026-10-21 12:12:00"},
        {"station": 4, "target_house": "high", "is_double": 1, "pair_position": 2, "is_hit": 0, "timestamp": "2026-10-21 12:13:00"},
        {"station": 4, "target_house": "high", "is_double": 1, "pair_position": 2, "is_hit": 1, "timestamp": "2026-10-21 12:14:00"},
        {"station": 4, "target_house": "high", "is_double": 1, "pair_position": 2, "is_hit": 1, "timestamp": "2026-10-21 12:15:00"},
        {"station": 4, "target_house": "high", "is_double": 1, "pair_position": 2, "is_hit": 1, "timestamp": "2026-10-21 12:16:00"},
        {"station": 4, "target_house": "high", "is_double": 0, "pair_position": 0, "is_hit": 1, "timestamp": "2026-10-21 12:17:00"},
    ]
    out = target_breakdown(shots)
    by_key = {(t["house"], t["kind"], t["bird"]): t for t in out["targets"]}
    assert by_key[("low", "single", None)]["hits"] == 3
    assert by_key[("low", "single", None)]["n"] == 4
    assert by_key[("high", "double", 2)]["hits"] == 3
    assert by_key[("high", "single", None)]["misses"] == 0
    assert out["focus"][0]["house"] == "low"
    assert out["recent_misses"][0]["bird"] == 2



def test_day_note_is_one_per_date(tmp_path):
    from skeet_tracker.api_data import fetch_day_notes, save_day_note
    from skeet_tracker.db import get_connection, init_db

    db = tmp_path / "notes.db"
    init_db(db)
    with get_connection(db) as conn:
        save_day_note(conn, "2026-10-21", "Tired on station 4")
        save_day_note(conn, "2026-10-21", "Tired on station 4, better after doubles")
        notes = fetch_day_notes(conn)
    assert notes == {"2026-10-21": "Tired on station 4, better after doubles"}
