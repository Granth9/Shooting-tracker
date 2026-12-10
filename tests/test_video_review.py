from __future__ import annotations

import json
import sqlite3
import subprocess
from contextlib import closing
from datetime import date

from imageio_ffmpeg import get_ffmpeg_exe

from skeet_tracker.db import get_connection, init_db
from skeet_tracker.plan import build_training_plan, move_plan_day, save_plan_session
from skeet_tracker.video_review import _attach_session, _scan_video, _source_path


def test_review_attachment_follows_the_session_when_plan_days_swap(tmp_path):
    db = init_db(tmp_path / "sessions.db")
    today = date(2026, 11, 2)
    with closing(get_connection(db)) as conn, conn:
        week = build_training_plan(conn, today=today)["this_week"]
        first, second = [day["slot"] for day in week["days"] if not day.get("skipped")][:2]
        week_start = week["week_start"]
        for slot in (first, second):
            save_plan_session(conn, week_start=week_start, day_slot=slot)
        first_id = _attach_session(conn, week_start, first)
        second_id = _attach_session(conn, week_start, second)
        conn.executemany(
            "INSERT INTO video_reviews (id, session_id, name, media_type) VALUES (?, ?, ?, 'video/mp4')",
            [("review-a", first_id, "a.mp4"), ("review-b", second_id, "b.mp4")],
        )

        move_plan_day(conn, week_start=week_start, day_slot=first, today=today)
        attached = conn.execute(
            """
            SELECT v.name, s.day_slot FROM video_reviews AS v
            JOIN video_review_sessions AS s ON v.session_id = s.id ORDER BY v.name
            """
        )
        assert [tuple(row) for row in attached] == [("a.mp4", second), ("b.mp4", first)]
        save_plan_session(conn, week_start=week_start, day_slot=second, completed=True)
        save_plan_session(conn, week_start=week_start, day_slot=second, completed=False, clear_session=True)
        assert _attach_session(conn, week_start, second) == first_id


def test_frame_index_preserves_variable_frame_timestamps(tmp_path):
    db = init_db(tmp_path / "reviews.db")
    review_id = "review"
    source = _source_path(tmp_path, review_id)
    subprocess.run([
        get_ffmpeg_exe(), "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=64x36:r=10:d=1",
        "-vf", "select='not(eq(n,1)+eq(n,5))'", "-fps_mode", "vfr",
        "-c:v", "libx264", "-f", "mp4", str(source),
    ], check=True, capture_output=True, timeout=15)
    with closing(get_connection(db)) as conn, conn:
        conn.execute(
            "INSERT INTO video_reviews (id, name, media_type) VALUES (?, ?, ?)",
            (review_id, "sample.mp4", "video/mp4"),
        )

    _scan_video(db, tmp_path, review_id, "video/mp4")

    with closing(get_connection(db)) as conn:
        review = conn.execute("SELECT scan_status, frame_times, suggested_start FROM video_reviews").fetchone()
    assert review["scan_status"] == "ready"
    assert json.loads(review["frame_times"]) == [0, 200000, 300000, 400000, 600000, 700000, 800000, 900000]
    assert review["suggested_start"] is None


def _client(tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from skeet_tracker.video_review import create_video_router

    db = init_db(tmp_path / "library.db")
    app = FastAPI()
    app.include_router(create_video_router(db))
    return db, TestClient(app)


def test_reference_bookmarks_land_at_the_spec_source_times(tmp_path):
    _, client = _client(tmp_path)
    sources = {group["event"]: group for group in client.get("/api/video-reviews").json()["sources"]}
    nationals = {clip["label"]: clip["start"] for clip in sources["2026 Nationals"]["clips"]}
    assert nationals == {"Closer view": 5170, "Wide view": 5440, "Front-oblique view": 6850}
    rome = [(clip["start"], clip["end"]) for clip in sources["Rome"]["clips"]]
    assert sorted(rome) == [
        (1380, 1421), (1698, 1723), (2055, 2085), (2397, 2424), (2640, 2667), (2881, 2903),
    ]
    assert all(clip.get("description") for group in sources.values() for clip in group["clips"])


def test_user_bookmarks_are_saved_grouped_and_deleted(tmp_path):
    _, client = _client(tmp_path)
    body = {"event": " Rome ", "label": "Station 6", "url": "https://example.com/final",
            "start": 61.5, "end": 70, "view": "Side"}
    saved = client.post("/api/video-reviews/bookmarks", json=body)
    assert saved.status_code == 201
    listed = client.get("/api/video-reviews").json()["bookmarks"]
    assert [(entry["event"], entry["label"], entry["start"]) for entry in listed] == [("Rome", "Station 6", 61.5)]

    bad = client.post("/api/video-reviews/bookmarks", json={**body, "end": 10})
    assert bad.status_code == 422
    script = client.post("/api/video-reviews/bookmarks", json={**body, "url": "javascript:alert(1)"})
    assert script.status_code == 422

    assert client.delete(f"/api/video-reviews/bookmarks/{saved.json()['id']}").status_code == 204
    assert client.get("/api/video-reviews").json()["bookmarks"] == []


def test_clip_details_are_saved_separately_from_review_settings(tmp_path):
    db, client = _client(tmp_path)
    with closing(get_connection(db)) as conn, conn:
        conn.execute(
            "INSERT INTO video_reviews (id, name, media_type, is_reference) VALUES (?, ?, 'video/mp4', 1)",
            ("a" * 32, "IMG_1325.mov"),
        )
    details = {"athlete": " Christian Elliott ", "height_cm": 182.88, "handedness": "right",
               "station": 5, "shot": "doubles", "house": "low", "view": "side"}
    saved = client.put(f"/api/video-reviews/{'a' * 32}/details", json=details).json()
    assert saved["details"]["athlete"] == "Christian Elliott"
    assert saved["details"]["station"] == 5
    assert saved["settings"] == {}
    assert saved["revision"] == 0

    assert client.put(f"/api/video-reviews/{'a' * 32}/details", json={"station": 9}).status_code == 422
    cleared = client.put(f"/api/video-reviews/{'a' * 32}/details", json={"athlete": "  "}).json()
    assert cleared["details"] == {}


def test_details_column_is_added_to_an_existing_database(tmp_path):
    path = tmp_path / "old.db"
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute(
            """
            CREATE TABLE video_reviews (
                id TEXT PRIMARY KEY, session_id TEXT, name TEXT NOT NULL, media_type TEXT NOT NULL,
                is_reference INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                baseline INTEGER NOT NULL DEFAULT 0, playback_copy INTEGER NOT NULL DEFAULT 0,
                scan_status TEXT NOT NULL DEFAULT 'pending', scan_started INTEGER NOT NULL DEFAULT (unixepoch()),
                suggested_start REAL, suggested_end REAL, frame_times TEXT,
                settings TEXT NOT NULL DEFAULT '{}', revision INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        conn.execute("INSERT INTO video_reviews (id, name, media_type) VALUES ('old', 'old.mov', 'video/mp4')")
    init_db(path)
    with closing(get_connection(path)) as conn:
        assert conn.execute("SELECT details FROM video_reviews WHERE id = 'old'").fetchone()[0] == "{}"


def _insert_reviews(db, *ids):
    with closing(get_connection(db)) as conn, conn:
        conn.executemany(
            "INSERT INTO video_reviews (id, name, media_type) VALUES (?, ?, 'video/mp4')",
            [(review_id, f"{review_id[:4]}.mov") for review_id in ids],
        )


def test_named_pairs_are_saved_per_comparison_and_follow_deletes(tmp_path):
    db, client = _client(tmp_path)
    mine, elliott, other = "a" * 32, "b" * 32, "c" * 32
    _insert_reviews(db, mine, elliott, other)
    base = f"/api/video-reviews/{mine}/pairs"

    mount = client.post(base, json={"comparison_id": elliott, "name": " Mount ", "time_a": 3.4, "time_b": 1.1})
    assert mount.status_code == 201
    assert mount.json()["name"] == "Mount"
    client.post(base, json={"comparison_id": elliott, "name": "Recoil", "time_a": 1.0, "time_b": 2.5})
    client.post(base, json={"comparison_id": other, "name": "Other", "time_a": 0, "time_b": 0})

    listed = client.get(base, params={"comparison": elliott}).json()["pairs"]
    assert [(pair["name"], pair["time_a"], pair["time_b"]) for pair in listed] == [
        ("Recoil", 1.0, 2.5), ("Mount", 3.4, 1.1),
    ]
    renamed = client.put(f"{base}/{mount.json()['id']}", json={"name": "Gun mount", "time_a": 3.5, "time_b": 1.2})
    assert renamed.json() == {**mount.json(), "name": "Gun mount", "time_a": 3.5, "time_b": 1.2}

    assert client.post(base, json={"comparison_id": mine, "name": "Self", "time_a": 0, "time_b": 0}).status_code == 400
    assert client.post(base, json={"comparison_id": "d" * 32, "name": "Gone", "time_a": 0, "time_b": 0}).status_code == 404
    assert client.put(f"/api/video-reviews/{other}/pairs/{mount.json()['id']}",
                      json={"name": "x", "time_a": 0, "time_b": 0}).status_code == 404

    root = db.with_name(f"{db.name}.video-reviews")
    root.mkdir()
    assert client.delete(f"/api/video-reviews/{elliott}").status_code == 204
    assert [pair["name"] for pair in client.get(base).json()["pairs"]] == ["Other"]


def test_alignment_pair_is_saved_with_the_review_and_survives_a_restart(tmp_path):
    db, client = _client(tmp_path)
    mine, elliott = "a" * 32, "b" * 32
    _insert_reviews(db, mine, elliott)
    settings = {"revision": 0, "mode": "side", "comparison": elliott,
                "comparison_origin": 8.25, "comparison_anchor": 1.5}
    assert client.put(f"/api/video-reviews/{mine}", json=settings).status_code == 200

    _, restarted = _client(tmp_path)
    saved = restarted.get(f"/api/video-reviews/{mine}").json()["settings"]
    assert (saved["comparison"], saved["comparison_origin"], saved["comparison_anchor"]) == (elliott, 8.25, 1.5)


def _analysis_body(times):
    pose = [[0.5, 0.5, 0.0, 0.9]] * 33
    world = [[0.0, 0.0, 0.0]] * 33
    return {"model": "mp", "model_version": "1", "width": 720, "height": 1280,
            "frames": [{"t": t, "n": 1, "p": pose, "w": world} if i % 2 == 0 else {"t": t, "n": 0} for i, t in enumerate(times)]}


def test_analyses_are_versioned_and_corrections_survive_reanalysis(tmp_path):
    db, client = _client(tmp_path)
    clip = "a" * 32
    _insert_reviews(db, clip)
    base = f"/api/video-reviews/{clip}"
    assert client.get(f"{base}/analyses/latest").status_code == 404
    first = client.post(f"{base}/analyses", json=_analysis_body([0, 33366, 66733])).json()
    assert (first["frame_count"], first["detected_count"]) == (3, 2)
    correction = client.post(f"{base}/corrections", json={"kind": "joint", "t": 0.033366, "joint": 29, "x": 0.4, "y": 0.9})
    assert correction.status_code == 201
    subject = {"kind": "subject", "t": 1.0, "x": 0.5, "y": 0.5}
    client.post(f"{base}/corrections", json=subject)
    client.post(f"{base}/corrections", json={**subject, "x": 0.6})
    assert client.post(f"{base}/corrections", json={"kind": "joint", "t": 0, "joint": 29}).status_code == 422

    second = client.post(f"{base}/analyses", json=_analysis_body([0, 33366, 66733, 100100])).json()
    latest = client.get(f"{base}/analyses/latest").json()
    assert latest["id"] == second["id"]
    assert [frame["t"] for frame in latest["frames"]] == [0, 33366, 66733, 100100]
    assert "p" not in latest["frames"][1] and len(latest["frames"][2]["p"]) == 33
    assert client.get(f"{base}/analyses/{first['id']}").json()["frame_count"] == 3
    kinds = [(c["kind"], c["x"]) for c in client.get(f"{base}/corrections").json()["corrections"]]
    assert kinds == [("joint", 0.4), ("subject", 0.6)]

    bad = _analysis_body([0, 0])
    assert client.post(f"{base}/analyses", json=bad).status_code == 422


def test_reference_versions_keep_their_takes_and_number_upwards(tmp_path):
    db, client = _client(tmp_path)
    clips = ["a" * 32, "b" * 32, "c" * 32]
    _insert_reviews(db, *clips)
    analyses = [client.post(f"/api/video-reviews/{clip}/analyses", json=_analysis_body([0])).json()["id"] for clip in clips]
    frame = {"t": 0, "w": [[0, 1, 0]] * 33, "s": [0.0] * 33, "n": [3] * 33}
    takes = [{"review_id": clip, "analysis_id": analysis, "marks": {"shot1": 1.0}} for clip, analysis in zip(clips, analyses)]
    body = {"name": "Elliott · Doubles low pair 4–5", "kind": "composite", "athlete": "Christian Elliott",
            "height_cm": 182.88, "takes": takes, "data": {"rate": 30, "start": 0, "anchors": {"shot1": 0}, "frames": [frame]}}
    first = client.post("/api/video-reviews/reference-versions", json=body).json()
    second = client.post("/api/video-reviews/reference-versions", json=body).json()
    assert (first["version"], second["version"]) == (1, 2)
    assert client.post("/api/video-reviews/reference-versions", json={**body, "takes": takes[:1]}).status_code == 422
    two = {**body, "name": "Two takes", "takes": takes[:2], "data": {**body["data"], "keys": [{"shot1": {"spine": 31.5, "knee": None}}] * 2}}
    saved_two = client.post("/api/video-reviews/reference-versions", json=two)
    assert saved_two.status_code == 201
    assert client.get(f"/api/video-reviews/reference-versions/{saved_two.json()['id']}").json()["data"]["keys"][0]["shot1"]["spine"] == 31.5
    single = client.post("/api/video-reviews/reference-versions",
                         json={**body, "name": "Station 3", "kind": "single", "takes": takes[:1]})
    assert single.status_code == 201
    loaded = client.get(f"/api/video-reviews/reference-versions/{first['id']}").json()
    assert loaded["takes"][0]["marks"] == {"shot1": 1.0}
    assert loaded["data"]["frames"][0]["n"][0] == 3
    listed = client.get("/api/video-reviews/reference-versions").json()["versions"]
    assert [(v["name"], v["version"]) for v in listed] == [
        ("Elliott · Doubles low pair 4–5", 2), ("Elliott · Doubles low pair 4–5", 1), ("Station 3", 1), ("Two takes", 1)]
    assert client.put(f"/api/video-reviews/{clips[0]}", json={"revision": 0, "reference_version": first["id"],
        "phases": {"shot1": 2.5, "shot2": 3.1, "mount": 2.1}, "phase_source": {"shot1": "audio", "mount": "pose"}}).status_code == 200


def test_shot_detection_finds_loud_onsets(tmp_path):
    from skeet_tracker.video_review import detect_shots

    clip = tmp_path / "shots.mp4"
    subprocess.run([
        get_ffmpeg_exe(), "-v", "error", "-f", "lavfi", "-i", "anoisesrc=a=0.01:d=4:r=8000",
        "-f", "lavfi", "-i", "anoisesrc=a=0.9:d=0.08:r=8000", "-f", "lavfi", "-i", "anoisesrc=a=0.9:d=0.08:r=8000",
        # A weaker echo 0.35 s after the second shot, as off a trap house.
        "-f", "lavfi", "-i", "anoisesrc=a=0.4:d=0.06:r=8000",
        "-f", "lavfi", "-i", "color=s=32x32:d=4",
        "-filter_complex", "[1]adelay=1500[a];[2]adelay=2100[b];[3]adelay=2450[c];[0][a][b][c]amix=inputs=4:normalize=0[out]",
        "-map", "4:v", "-map", "[out]", "-c:v", "libx264", "-c:a", "aac", "-shortest", str(clip),
    ], check=True, capture_output=True, timeout=30)
    shots = detect_shots(clip, "video/mp4")
    assert len(shots) == 2
    assert abs(shots[0] - 1.5) < 0.05 and abs(shots[1] - 2.1) < 0.05


def test_duplicate_upload_is_refused(tmp_path, monkeypatch):
    import skeet_tracker.video_review as video_review

    monkeypatch.setattr(video_review, "_scan_video", lambda *args: None)
    db, client = _client(tmp_path)
    headers = {"Content-Type": "application/octet-stream"}
    body = b"\x00\x00\x00\x18ftypmp42" + bytes(range(256)) * 4
    first = client.post("/api/video-reviews?name=clip.mp4&reference=true", content=body, headers=headers)
    assert first.status_code == 201
    again = client.post("/api/video-reviews?name=copy.mp4&reference=true", content=body, headers=headers)
    assert again.status_code == 409
    assert "clip.mp4" in again.json()["detail"]
    # An older upload without a stored hash is hashed the first time it is checked.
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("UPDATE video_reviews SET sha256 = NULL")
    assert client.post("/api/video-reviews?name=third.mp4&reference=true", content=body, headers=headers).status_code == 409
    other = client.post("/api/video-reviews?name=other.mp4&reference=true", content=body + b"x", headers=headers)
    assert other.status_code == 201


def test_quality_flags_dark_footage(tmp_path):
    from skeet_tracker.video_review import measure_quality

    clip = tmp_path / "dark.mp4"
    subprocess.run([
        get_ffmpeg_exe(), "-v", "error", "-f", "lavfi", "-i", "color=c=0x101010:s=320x240:d=2:r=15",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(clip),
    ], check=True, capture_output=True, timeout=30)
    times = [round(i * 1_000_000 / 15) for i in range(30)]
    quality = measure_quality(clip, "video/mp4", times)
    assert (quality["width"], quality["height"]) == (320, 240)
    assert quality["brightness"] < 0.1
    joined = " ".join(quality["warnings"])
    assert "dark" in joined and "resolution is low" in joined and "frame rate is low" in joined
