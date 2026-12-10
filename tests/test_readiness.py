from datetime import date

import pytest

from skeet_tracker.db import get_connection, init_db
from skeet_tracker.readiness import (
    contrasts,
    load_history,
    planned_break_note,
    save_checkin,
    wellness_summary,
)


def test_checkin_roundtrip_and_validation(tmp_path):
    db = tmp_path / "r.db"
    init_db(db)
    with get_connection(db) as conn:
        save_checkin(conn, {"checkin_date": "2026-12-10", "sleep_hours": 6, "energy": 2, "stress": 4})
        w = wellness_summary(conn, date(2026, 12, 10))
        assert w["today"]["energy"] == 2
        assert "6h sleep" in w["flags"] and "energy" in w["flags"]
        assert w["status"] == "watch"
        with pytest.raises(ValueError):
            save_checkin(conn, {"checkin_date": "2026-12-10", "energy": 7})


def test_load_history_counts_rest_days(tmp_path):
    db = tmp_path / "r.db"
    init_db(db)
    with get_connection(db) as conn:
        conn.execute("INSERT INTO training_loads (load_date, workload) VALUES ('2026-11-01', 200)")
        conn.commit()
        hist = load_history(conn, date(2026, 12, 1))
        assert hist["sufficient"]  # 31 days from first shooting day, rest days = 0
        assert hist["loads"][0] == 200 and sum(hist["loads"]) == 200


def test_contrasts_explain_missing_data(tmp_path):
    db = tmp_path / "r.db"
    init_db(db)
    with get_connection(db) as conn:
        rows = {c["id"]: c for c in contrasts(conn, date(2026, 12, 10))}
        assert set(rows) == {"pressure", "fatigue", "wind"}
        assert not rows["wind"]["ready"] and "wind speed" in rows["wind"]["need"]


def test_planned_break_note():
    assert planned_break_note(date(2026, 12, 20))
    assert planned_break_note(date(2026, 12, 10)) is None
