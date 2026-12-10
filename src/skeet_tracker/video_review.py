"""Local video assets, session attachments, and timestamped review data."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import sqlite3
import subprocess
import time
from contextlib import closing
from datetime import date
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Annotated, Literal
from uuid import UUID, uuid4

import anyio
from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response
from imageio_ffmpeg import get_ffmpeg_exe
from pydantic import BaseModel, Field, model_validator
from starlette.concurrency import run_in_threadpool

from skeet_tracker.db import get_connection

LOGGER = logging.getLogger(__name__)
MAX_UPLOAD = 512 * 1024 * 1024
SCAN_TIMEOUT = 120
MAX_INDEX_FRAMES = 216_000
PRIVATE_HEADERS = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}
SELECT_REVIEWS = """
    SELECT v.id, v.name, v.created_at, v.is_reference, v.baseline, v.scan_status, v.scan_started, v.settings,
           v.revision, v.playback_copy, v.suggested_start, v.suggested_end, v.details,
           s.week_start, s.day_slot
    FROM video_reviews AS v LEFT JOIN video_review_sessions AS s ON s.id = v.session_id
"""
BROADCAST_NOTE = "Broadcast footage. The camera may cut between angles."
REFERENCE_SOURCES = [
    {"title": "2026 Nationals", "event": "2026 Nationals", "video": "4q9EzFeicfw", "clips": [
        {"label": "Closer view", "start": 5170, "view": "Close",
         "description": "Closer broadcast framing. The feet may be out of frame."},
        {"label": "Wide view", "start": 5440, "view": "Wide",
         "description": "Wide broadcast framing that includes the whole body."},
        {"label": "Front-oblique view", "start": 6850, "view": "Front oblique",
         "description": "Front-oblique angle, useful for watching upper-body motion."},
    ]},
    {"title": "Rome final", "event": "Rome", "video": "C_ONbwD2ErY", "clips": [
        {"label": "Station 3 · First visit", "start": 1380, "end": 1421, "description": BROADCAST_NOTE},
        {"label": "Station 3 · Second visit", "start": 2397, "end": 2424, "description": BROADCAST_NOTE},
        {"label": "Station 4 · First visit", "start": 1698, "end": 1723, "description": BROADCAST_NOTE},
        {"label": "Station 4 · Second visit", "start": 2640, "end": 2667, "description": BROADCAST_NOTE},
        {"label": "Station 5 · First visit", "start": 2055, "end": 2085, "description": BROADCAST_NOTE},
        {"label": "Station 5 · Second visit", "start": 2881, "end": 2903, "description": BROADCAST_NOTE},
    ]},
]


def ensure_video_reviews(conn: sqlite3.Connection) -> None:
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS video_review_sessions (
            id TEXT PRIMARY KEY,
            week_start TEXT NOT NULL,
            day_slot INTEGER NOT NULL,
            UNIQUE (week_start, day_slot)
        );
        CREATE TABLE IF NOT EXISTS video_reviews (
            id TEXT PRIMARY KEY,
            session_id TEXT REFERENCES video_review_sessions(id),
            name TEXT NOT NULL,
            media_type TEXT NOT NULL,
            is_reference INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            baseline INTEGER NOT NULL DEFAULT 0,
            playback_copy INTEGER NOT NULL DEFAULT 0,
            scan_status TEXT NOT NULL DEFAULT 'pending',
            scan_started INTEGER NOT NULL DEFAULT (unixepoch()),
            suggested_start REAL,
            suggested_end REAL,
            frame_times TEXT,
            settings TEXT NOT NULL DEFAULT '{}',
            revision INTEGER NOT NULL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS video_reviews_session ON video_reviews(session_id);
        CREATE UNIQUE INDEX IF NOT EXISTS one_video_baseline ON video_reviews(baseline)
            WHERE baseline = 1;
        CREATE TABLE IF NOT EXISTS video_review_pairs (
            id TEXT PRIMARY KEY,
            review_id TEXT NOT NULL REFERENCES video_reviews(id) ON DELETE CASCADE,
            comparison_id TEXT NOT NULL REFERENCES video_reviews(id) ON DELETE CASCADE,
            name TEXT NOT NULL,
            time_a REAL NOT NULL,
            time_b REAL NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS video_review_pairs_review ON video_review_pairs(review_id, comparison_id);
        CREATE TABLE IF NOT EXISTS video_review_analyses (
            id TEXT PRIMARY KEY,
            review_id TEXT NOT NULL REFERENCES video_reviews(id) ON DELETE CASCADE,
            model TEXT NOT NULL,
            model_version TEXT NOT NULL,
            width INTEGER NOT NULL,
            height INTEGER NOT NULL,
            stride INTEGER NOT NULL DEFAULT 1,
            subject TEXT,
            frame_count INTEGER NOT NULL,
            detected_count INTEGER NOT NULL,
            multiple_count INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS video_review_analyses_review ON video_review_analyses(review_id, created_at);
        CREATE TABLE IF NOT EXISTS video_review_landmarks (
            analysis_id TEXT NOT NULL REFERENCES video_review_analyses(id) ON DELETE CASCADE,
            t_us INTEGER NOT NULL,
            poses INTEGER NOT NULL,
            image TEXT,
            world TEXT,
            PRIMARY KEY (analysis_id, t_us)
        ) WITHOUT ROWID;
        CREATE TABLE IF NOT EXISTS video_review_corrections (
            id TEXT PRIMARY KEY,
            review_id TEXT NOT NULL REFERENCES video_reviews(id) ON DELETE CASCADE,
            kind TEXT NOT NULL,
            t_us INTEGER NOT NULL,
            joint INTEGER,
            x REAL,
            y REAL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS video_review_corrections_review ON video_review_corrections(review_id, t_us);
        CREATE TABLE IF NOT EXISTS video_reference_versions (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            version INTEGER NOT NULL,
            kind TEXT NOT NULL,
            athlete TEXT,
            height_cm REAL,
            takes TEXT NOT NULL,
            data TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (name, version)
        );
        CREATE TABLE IF NOT EXISTS video_reference_bookmarks (
            id TEXT PRIMARY KEY,
            event TEXT NOT NULL,
            label TEXT NOT NULL,
            url TEXT NOT NULL,
            start REAL NOT NULL,
            end REAL,
            view TEXT,
            description TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
    """)
    columns = {row[1] for row in conn.execute("PRAGMA table_info(video_reviews)")}
    if "details" not in columns:
        conn.execute("ALTER TABLE video_reviews ADD COLUMN details TEXT NOT NULL DEFAULT '{}'")
    if "shot_times" not in columns:
        conn.execute("ALTER TABLE video_reviews ADD COLUMN shot_times TEXT")
    if "quality" not in columns:
        conn.execute("ALTER TABLE video_reviews ADD COLUMN quality TEXT")
    if "sha256" not in columns:
        conn.execute("ALTER TABLE video_reviews ADD COLUMN sha256 TEXT")
    conn.execute("CREATE INDEX IF NOT EXISTS video_reviews_sha256 ON video_reviews(sha256)")


def swap_review_sessions(
    conn: sqlite3.Connection, week: str, first: int, second: int,
) -> None:
    """Move reviews with the plan's two swapped session contents."""
    first_link = conn.execute(
        "SELECT id FROM video_review_sessions WHERE week_start = ? AND day_slot = ?",
        (week, first),
    ).fetchone()
    if first_link:
        conn.execute("UPDATE video_review_sessions SET day_slot = 0 WHERE id = ?", (first_link["id"],))
    conn.execute(
        "UPDATE video_review_sessions SET day_slot = ? WHERE week_start = ? AND day_slot = ?",
        (first, week, second),
    )
    if first_link:
        conn.execute("UPDATE video_review_sessions SET day_slot = ? WHERE id = ?", (second, first_link["id"]))


def _attach_session(conn: sqlite3.Connection, week: str, slot: int) -> str:
    linked = conn.execute(
        "SELECT id FROM video_review_sessions WHERE week_start = ? AND day_slot = ?", (week, slot),
    ).fetchone()
    if linked:
        return linked["id"]

    saved = conn.execute(
        "SELECT session_json FROM plan_sessions WHERE week_start = ? AND day_slot = ?", (week, slot),
    ).fetchone()
    if saved is None:
        from skeet_tracker.plan import build_training_plan

        plan = build_training_plan(conn)
        if not any(
            block.get("week_start") == week and any(day["slot"] == slot for day in block.get("days", []))
            for block in (plan.get("this_week") or {}, plan.get("next_week") or {})
        ):
            raise HTTPException(404, "This plan day is no longer available.")
    # Plan drafts can be replaced or cleared. The review link persists independently.
    try:
        snapshot = json.loads(saved["session_json"] or "{}") if saved else {}
    except json.JSONDecodeError:
        snapshot = {}
    session_id = snapshot.get("session_id") if isinstance(snapshot, dict) else None
    session_id = session_id or uuid4().hex
    conn.execute(
        "INSERT INTO video_review_sessions (id, week_start, day_slot) VALUES (?, ?, ?)",
        (session_id, week, slot),
    )
    return session_id


class Camera(BaseModel):
    azimuth: float = Field(default=0, ge=-180, le=180)
    tilt: float = Field(default=0, ge=-30, le=85)
    zoom: float = Field(default=100, ge=30, le=250)
    x: float = Field(default=0, ge=-50, le=50)
    y: float = Field(default=0, ge=-50, le=50)
    opacity: float = Field(default=65, ge=10, le=100)
    locked: bool = False
    stick: bool = False
    guide: Literal["whole", "torso", "feet"] = "whole"
    matched: bool = False


PhaseKey = Literal["ready", "mount", "shot1", "shot2", "finish"]


class Display(BaseModel):
    observed: bool = True
    reference: bool = True
    labels: bool = True
    avatar: Literal["mine", "reference", "both"] = "both"
    joints: bool = True
    angles: bool = True
    layout: Literal["side", "overlay"] = "side"
    gun: bool = True
    lines: bool = True


class ReviewNote(BaseModel):
    id: UUID
    time: float = Field(ge=0, le=86400)
    text: str = Field(min_length=1, max_length=1000)


class ReviewSettings(BaseModel):
    revision: int = Field(ge=0, exclude=True)
    start: float | None = Field(default=None, ge=0, le=86400)
    end: float | None = Field(default=None, ge=0, le=86400)
    comparison: str | None = Field(default=None, pattern=r"^(?:[a-f0-9]{32})?$")
    # Play together: comparison_origin in this clip lines up with comparison_anchor in the other.
    comparison_anchor: float | None = Field(default=None, ge=0, le=86400)
    comparison_origin: float | None = Field(default=None, ge=0, le=86400)
    mode: Literal["mannequin", "overlay", "side", "full"] = "full"
    camera: Camera = Field(default_factory=Camera)
    notes: list[ReviewNote] = Field(default_factory=list, max_length=200)
    phases: dict[PhaseKey, float] = Field(default_factory=dict)
    phase_source: dict[PhaseKey, Literal["audio", "pose", "user"]] = Field(default_factory=dict)
    reference_version: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    display: Display = Field(default_factory=Display)
    metric: str | None = Field(default=None, max_length=40)
    # This clip's own values at the key positions, kept so later clips can show the trend.
    key_positions: dict[
        Annotated[str, Field(max_length=24)], dict[Annotated[str, Field(max_length=24)], float | None]
    ] = Field(default_factory=dict, max_length=8)

    @model_validator(mode="after")
    def validate_window(self) -> ReviewSettings:
        if self.start is not None and self.end is not None and self.start >= self.end:
            raise ValueError("The end of the review window must follow the start.")
        return self


Point4 = tuple[float, float, float, float]
Point3 = tuple[float, float, float]
MAX_ANALYSIS_FRAMES = 20_000


class AnalysisFrame(BaseModel):
    t: int = Field(ge=0, le=86_400_000_000)
    n: int = Field(ge=0, le=10)
    p: list[Point4] | None = Field(default=None, min_length=33, max_length=33)
    w: list[Point3] | None = Field(default=None, min_length=33, max_length=33)


class SubjectPoint(BaseModel):
    t: float = Field(ge=0, le=86400)
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)


class AnalysisBody(BaseModel):
    model: str = Field(min_length=1, max_length=80)
    model_version: str = Field(min_length=1, max_length=120)
    width: int = Field(ge=1, le=10000)
    height: int = Field(ge=1, le=10000)
    stride: int = Field(default=1, ge=1, le=30)
    multiple: int = Field(default=0, ge=0)
    subject: SubjectPoint | None = None
    frames: list[AnalysisFrame] = Field(min_length=1, max_length=MAX_ANALYSIS_FRAMES)

    @model_validator(mode="after")
    def increasing(self) -> AnalysisBody:
        times = [frame.t for frame in self.frames]
        if any(later <= earlier for earlier, later in zip(times, times[1:])):
            raise ValueError("Frame times must increase.")
        return self


class CorrectionBody(BaseModel):
    kind: Literal["subject", "joint", "hidden"]
    t: float = Field(ge=0, le=86400)
    joint: int | None = Field(default=None, ge=0, le=32)
    x: float | None = Field(default=None, ge=0, le=1)
    y: float | None = Field(default=None, ge=0, le=1)

    @model_validator(mode="after")
    def complete(self) -> CorrectionBody:
        if self.kind in {"joint", "hidden"} and self.joint is None:
            raise ValueError("Choose the joint to correct.")
        if self.kind in {"subject", "joint"} and (self.x is None or self.y is None):
            raise ValueError("Click the point in the video.")
        return self


_STREAM = re.compile(r"Video: ([^,\s]+).*?, (\d{2,5})x(\d{2,5})")
_ROTATION = re.compile(r"rotation of (-?[\d.]+)")


def measure_quality(source: Path, media_type: str, frame_times: list[int]) -> dict:
    """Recording facts and warnings about footage that is too dark, soft, small, or slow to review well."""
    import numpy as np

    demuxer = "matroska" if media_type == "video/webm" else "mov"
    probe = subprocess.run(
        [get_ffmpeg_exe(), "-nostdin", "-hide_banner", "-protocol_whitelist", "file", "-f", demuxer, "-i", str(source)],
        capture_output=True, text=True, timeout=SCAN_TIMEOUT,
    ).stderr
    stream = _STREAM.search(probe)
    codec, width, height = (stream[1], int(stream[2]), int(stream[3])) if stream else (None, None, None)
    rotation = _ROTATION.search(probe)
    if rotation and width and round(abs(float(rotation[1]))) % 180 == 90:
        width, height = height, width
    duration = frame_times[-1] / 1e6 if len(frame_times) > 1 else None
    fps = round((len(frame_times) - 1) / duration, 2) if duration else None
    brightness = sharpness = None
    if duration:
        side = 256
        raw = subprocess.run(
            [get_ffmpeg_exe(), "-nostdin", "-v", "error", "-protocol_whitelist", "file", "-f", demuxer, "-i", str(source),
             "-vf", f"fps={min(12, len(frame_times)) / duration:.6f},scale={side}:{side},format=gray",
             "-frames:v", "12", "-f", "rawvideo", "-"],
            capture_output=True, timeout=SCAN_TIMEOUT, check=True,
        ).stdout
        count = len(raw) // (side * side)
        if count:
            frames = np.frombuffer(raw[: count * side * side], dtype=np.uint8).reshape(count, side, side).astype(np.float32)
            brightness = round(float(frames.mean() / 255), 3)
            # Variance of the Laplacian: low when the picture is out of focus or smeared by motion.
            laplacian = (frames[:, 1:-1, 1:-1] * -4 + frames[:, :-2, 1:-1] + frames[:, 2:, 1:-1]
                         + frames[:, 1:-1, :-2] + frames[:, 1:-1, 2:])
            sharpness = round(float(np.median(laplacian.reshape(count, -1).var(axis=1))), 1)
    warnings = []
    if brightness is not None and brightness < 0.22:
        warnings.append("The footage is dark, so landmarks may be unreliable.")
    if brightness is not None and brightness > 0.85:
        warnings.append("The footage is very bright or washed out, so landmarks may be unreliable.")
    if sharpness is not None and sharpness < 150:
        warnings.append("The footage looks soft or blurred, so landmarks may be unreliable.")
    if width and height and min(width, height) < 480:
        warnings.append("The resolution is low; the shooter may be too small for reliable landmarks.")
    if fps and fps < 24:
        warnings.append("The frame rate is low, so fast movement between shots is coarsely sampled.")
    tips = []
    if fps and fps < 50:
        tips.append(f"At {round(fps)} fps each frame is {1000 / fps:.0f} ms; recording at 60 fps halves that for shot timing.")
    return {
        "codec": codec, "width": width, "height": height, "fps": fps, "duration": round(duration, 3) if duration else None,
        "brightness": brightness, "sharpness": sharpness, "warnings": warnings, "tips": tips,
    }


def detect_shots(source: Path, media_type: str) -> list[float]:
    """Gunshots are the loudest short events in a range clip. Return their times in seconds."""
    import numpy as np

    rate = 8000
    demuxer = "matroska" if media_type == "video/webm" else "mov"
    command = [
        get_ffmpeg_exe(), "-nostdin", "-hide_banner", "-v", "error", "-protocol_whitelist", "file",
        "-f", demuxer, "-i", str(source), "-map", "0:a:0?", "-ac", "1", "-ar", str(rate), "-f", "s16le", "-",
    ]
    raw = subprocess.run(command, capture_output=True, timeout=SCAN_TIMEOUT, check=True).stdout
    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32)
    window = rate // 100
    if samples.size < window * 10:
        return []
    count = samples.size // window
    energy = np.sqrt((samples[: count * window].reshape(count, window) ** 2).mean(axis=1))
    floor = float(np.median(energy)) + 1.0
    peak = float(energy.max())
    # A shot is far above the background and close to the loudest moment in the clip.
    threshold = max(floor * 8, peak * 0.35)
    events: list[tuple[float, float]] = []
    index = 0
    while index < count:
        if energy[index] >= threshold:
            end = index
            while end + 1 < count and energy[end + 1] >= threshold * 0.5:
                end += 1
            # Use the onset: the first window that crosses a quarter of this event's peak.
            top = float(energy[index:end + 1].max())
            onset = index
            while onset > 0 and energy[onset - 1] >= top * 0.25:
                onset -= 1
            events.append((onset * window / rate, top))
            index = end + 15
        else:
            index += 1
    shots: list[float] = []
    loudness: list[float] = []
    for time, top in events:
        if shots and time - shots[-1] <= 0.25:
            continue
        # An echo off the trap house or fence arrives within about 0.6 s and is much weaker than the shot.
        if any(0 < time - t <= 0.6 and top < 0.6 * level for t, level in zip(shots, loudness)):
            continue
        shots.append(round(time, 3))
        loudness.append(top)
    return shots[:20]


class TakeRef(BaseModel):
    review_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    analysis_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    marks: dict[PhaseKey, float]


class ReferenceFrame(BaseModel):
    t: float
    w: list[Point3] = Field(min_length=33, max_length=33)
    s: list[float] = Field(min_length=33, max_length=33)
    n: list[int] = Field(min_length=33, max_length=33)


class ReferenceData(BaseModel):
    rate: float = Field(gt=0, le=240)
    start: float
    anchors: dict[PhaseKey, float]
    frames: list[ReferenceFrame] = Field(min_length=1, max_length=20_000)
    handedness: Literal["right", "left"] | None = None
    # Key-position values of each take, {position: {measure: value}}, for the benchmark range.
    keys: list[dict[Annotated[str, Field(max_length=24)], dict[Annotated[str, Field(max_length=24)], float | None]]] = Field(
        default_factory=list, max_length=50)


class ReferenceVersionBody(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    kind: Literal["composite", "single"]
    athlete: str | None = Field(default=None, max_length=80)
    height_cm: float | None = Field(default=None, ge=100, le=230)
    takes: list[TakeRef] = Field(min_length=1, max_length=50)
    data: ReferenceData

    @model_validator(mode="after")
    def consistent(self) -> ReferenceVersionBody:
        self.name = self.name.strip()
        if not self.name:
            raise ValueError("Name the reference.")
        if self.kind == "composite" and len(self.takes) < 2:
            raise ValueError("A composite needs at least 2 takes. Save one take as a single take.")
        if self.kind == "single" and len(self.takes) != 1:
            raise ValueError("A single-take reference uses exactly one take.")
        return self


class PairBody(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    time_a: float = Field(ge=0, le=86400)
    time_b: float = Field(ge=0, le=86400)

    @model_validator(mode="after")
    def tidy(self) -> PairBody:
        self.name = self.name.strip()
        if not self.name:
            raise ValueError("Name the pair.")
        self.time_a = round(self.time_a, 6)
        self.time_b = round(self.time_b, 6)
        return self


class NewPairBody(PairBody):
    comparison_id: str = Field(pattern=r"^[a-f0-9]{32}$")


class BaselineBody(BaseModel):
    enabled: bool


CameraView = Literal["front", "front-oblique", "side", "rear-oblique", "rear"]


class ClipDetails(BaseModel):
    """Who and what a clip shows. Used to group reference takes."""

    athlete: str | None = Field(default=None, max_length=80)
    height_cm: float | None = Field(default=None, ge=100, le=230)
    handedness: Literal["right", "left"] | None = None
    event: str | None = Field(default=None, max_length=120)
    station: int | None = Field(default=None, ge=1, le=8)
    shot: Literal["singles", "doubles"] | None = None
    house: Literal["high", "low"] | None = None
    view: CameraView | None = None

    @model_validator(mode="after")
    def blank_text_is_unset(self) -> ClipDetails:
        for key in ("athlete", "event"):
            value = getattr(self, key)
            if value is not None:
                setattr(self, key, value.strip() or None)
        return self


def _seconds(value: float | None) -> float | None:
    return None if value is None else round(value, 3)


class BookmarkBody(BaseModel):
    event: str = Field(min_length=1, max_length=120)
    label: str = Field(min_length=1, max_length=120)
    url: str = Field(min_length=1, max_length=500, pattern=r"^https?://\S+$")
    start: float = Field(ge=0, le=86400)
    end: float | None = Field(default=None, ge=0, le=86400)
    view: str | None = Field(default=None, max_length=60)
    description: str | None = Field(default=None, max_length=300)

    @model_validator(mode="after")
    def validate_range(self) -> BookmarkBody:
        self.event = self.event.strip()
        self.label = self.label.strip()
        if not self.event or not self.label:
            raise ValueError("Enter an event and a label.")
        if self.end is not None and self.end <= self.start:
            raise ValueError("The bookmark end must follow its start.")
        self.start = _seconds(self.start)
        self.end = _seconds(self.end)
        return self


def _media_type(path: Path) -> str:
    with path.open("rb") as source:
        header = source.read(64)
    if header[4:8] in {b"ftyp", b"moov", b"mdat", b"wide"}:
        return "video/quicktime" if header[8:12] == b"qt  " or header[4:8] == b"wide" else "video/mp4"
    if header.startswith(b"\x1a\x45\xdf\xa3") and b"webm" in header:
        return "video/webm"
    raise HTTPException(415, "Choose an MP4, MOV, or WebM video.")


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _find_duplicate(db: Path, root: Path, sha256: str) -> str | None:
    """Name of a stored video with the same content, hashing older uploads the first time they are checked."""
    with closing(get_connection(db)) as conn:
        row = conn.execute("SELECT name FROM video_reviews WHERE sha256 = ? LIMIT 1", (sha256,)).fetchone()
        if row:
            return row["name"]
        missing = conn.execute("SELECT id, name FROM video_reviews WHERE sha256 IS NULL").fetchall()
    found = None
    for entry in missing:
        source = _source_path(root, entry["id"])
        if not source.exists():
            continue
        value = _file_sha256(source)
        with closing(get_connection(db)) as conn, conn:
            conn.execute("UPDATE video_reviews SET sha256 = ? WHERE id = ?", (value, entry["id"]))
        if value == sha256 and found is None:
            found = entry["name"]
    return found


def _source_path(root: Path, review_id: str) -> Path:
    return root / f"{review_id}.original"


def _playback_path(root: Path, review_id: str) -> Path:
    return root / f"{review_id}.mp4"


def _ffmpeg(source: Path, media_type: str) -> list[str]:
    demuxer = "matroska" if media_type == "video/webm" else "mov"
    return [
        get_ffmpeg_exe(), "-nostdin", "-hide_banner", "-protocol_whitelist", "file",
        "-f", demuxer, "-i", str(source), "-map", "0:v:0",
    ]


_FRAME = re.compile(r"\bpts:\s*(-?\d+)\b.*?stdev:\[([\d.]+)\]")
_TIME_BASE = re.compile(r"config in time_base:\s*(\d+)/(\d+)")


def _suggest_window(samples: list[tuple[float, float]], last_frame: float) -> tuple[float, float] | None:
    """Suggest a visible initial preview using contrast, independent of its subject."""
    if last_frame <= 8 or not samples:
        return None
    start, _ = max(samples, key=lambda sample: sample[1])
    start = min(max(0, start - 2), last_frame - 8)
    return round(start, 3), round(start + 8, 3)


def _scan_video(db: Path, root: Path, review_id: str, media_type: str) -> None:
    status = "failed"
    frames: list[int] = []
    window = None
    try:
        with NamedTemporaryFile(mode="w+b") as log:
            command = _ffmpeg(_source_path(root, review_id), media_type) + [
                "-vf", "scale=64:36,format=gray,showinfo", "-an", "-sn", "-dn",
                "-fps_mode", "passthrough", "-frames:v", str(MAX_INDEX_FRAMES), "-f", "null", "-",
            ]
            subprocess.run(command, stdout=subprocess.DEVNULL, stderr=log, timeout=SCAN_TIMEOUT, check=True)
            log.seek(0)
            unit = 0.0
            samples: list[tuple[float, float]] = []
            for raw in log:
                line = raw.decode(errors="replace")
                base = _TIME_BASE.search(line)
                if base:
                    unit = int(base[1]) / int(base[2])
                frame = _FRAME.search(line)
                if frame is None or not unit:
                    continue
                seconds = int(frame[1]) * unit
                frame_us = round(seconds * 1_000_000)
                if frame_us < 0 or (frames and frame_us <= frames[-1]):
                    continue
                frames.append(frame_us)
                if not samples or seconds >= samples[-1][0] + 1:
                    samples.append((seconds, float(frame[2])))
            if frames:
                status = "ready"
                window = _suggest_window(samples, frames[-1] / 1_000_000)
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        LOGGER.info("Video indexing failed for %s (%s)", review_id, type(error).__name__)
    with closing(get_connection(db)) as conn, conn:
        conn.execute(
            """
            UPDATE video_reviews SET scan_status = ?, frame_times = ?,
                suggested_start = ?, suggested_end = ? WHERE id = ?
            """,
            (status, json.dumps(frames, separators=(",", ":")) if frames else None,
             window[0] if window else None, window[1] if window else None, review_id),
        )


def _review_row(conn: sqlite3.Connection, review_id: str) -> sqlite3.Row:
    row = conn.execute(SELECT_REVIEWS + " WHERE v.id = ?", (review_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Video review not found.")
    return row


def _payload(row: sqlite3.Row) -> dict:
    payload = dict(row)
    # A server restart can interrupt a job before its status is written.
    started = payload.pop("scan_started")
    if payload["scan_status"] == "pending" and time.time() - started > SCAN_TIMEOUT + 10:
        payload["scan_status"] = "failed"
    payload["settings"] = json.loads(row["settings"])
    payload["details"] = json.loads(row["details"] or "{}")
    payload["media_url"] = f"/api/video-reviews/{row['id']}/media"
    return payload


def _analysis_summary(row: sqlite3.Row) -> dict:
    summary = dict(row)
    summary["subject"] = json.loads(row["subject"]) if row["subject"] else None
    summary.pop("review_id", None)
    return summary


def _analysis_json(conn: sqlite3.Connection, row: sqlite3.Row) -> str:
    """Build the landmark payload as text: stored JSON fragments are spliced, not re-parsed."""
    parts = []
    for frame in conn.execute(
        "SELECT t_us, poses, image, world FROM video_review_landmarks WHERE analysis_id = ? ORDER BY t_us",
        (row["id"],),
    ):
        body = f'{{"t":{frame["t_us"]},"n":{frame["poses"]}'
        if frame["image"]:
            body += f',"p":{frame["image"]},"w":{frame["world"] or "null"}'
        parts.append(body + "}")
    summary = json.dumps(_analysis_summary(row), separators=(",", ":"))
    return summary[:-1] + ',"frames":[' + ",".join(parts) + "]}"


def create_video_router(db: Path) -> APIRouter:
    router = APIRouter(prefix="/api/video-reviews")
    root = db.with_name(f"{db.name}.video-reviews")

    @router.get("")
    def list_reviews() -> dict:
        with closing(get_connection(db)) as conn:
            rows = conn.execute(SELECT_REVIEWS + " ORDER BY v.created_at DESC, v.rowid DESC")
            reviews = [_payload(row) for row in rows]
            bookmarks = [dict(row) for row in conn.execute(
                "SELECT id, event, label, url, start, end, view, description FROM video_reference_bookmarks"
                " ORDER BY event, start",
            )]
            return {"reviews": reviews, "sources": REFERENCE_SOURCES, "bookmarks": bookmarks}

    @router.post("/bookmarks", status_code=201)
    def add_bookmark(body: BookmarkBody) -> dict:
        bookmark = {"id": uuid4().hex, **body.model_dump()}
        with closing(get_connection(db)) as conn, conn:
            conn.execute(
                """
                INSERT INTO video_reference_bookmarks (id, event, label, url, start, end, view, description)
                VALUES (:id, :event, :label, :url, :start, :end, :view, :description)
                """,
                bookmark,
            )
        return bookmark

    @router.get("/reference-versions")
    def list_reference_versions() -> dict:
        with closing(get_connection(db)) as conn:
            rows = conn.execute(
                "SELECT id, name, version, kind, athlete, height_cm, takes, created_at FROM video_reference_versions"
                " ORDER BY name, version DESC",
            )
            return {"versions": [{**dict(row), "takes": json.loads(row["takes"])} for row in rows]}

    @router.post("/reference-versions", status_code=201)
    def save_reference_version(body: ReferenceVersionBody) -> dict:
        version_id = uuid4().hex
        with closing(get_connection(db)) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            for take in body.takes:
                found = conn.execute(
                    "SELECT 1 FROM video_review_analyses WHERE id = ? AND review_id = ?",
                    (take.analysis_id, take.review_id),
                ).fetchone()
                if not found:
                    raise HTTPException(400, "A take's analysis is missing. Analyze the clip again.")
            number = conn.execute(
                "SELECT COALESCE(MAX(version), 0) + 1 FROM video_reference_versions WHERE name = ?", (body.name,),
            ).fetchone()[0]
            conn.execute(
                """
                INSERT INTO video_reference_versions (id, name, version, kind, athlete, height_cm, takes, data)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (version_id, body.name, number, body.kind, body.athlete, body.height_cm,
                 json.dumps([take.model_dump() for take in body.takes], separators=(",", ":")),
                 body.data.model_dump_json()),
            )
        return {"id": version_id, "name": body.name, "version": number, "kind": body.kind}

    @router.get("/reference-versions/{version_id}")
    def get_reference_version(version_id: UUID) -> Response:
        with closing(get_connection(db)) as conn:
            row = conn.execute("SELECT * FROM video_reference_versions WHERE id = ?", (version_id.hex,)).fetchone()
        if row is None:
            raise HTTPException(404, "Reference version not found.")
        head = {key: row[key] for key in ("id", "name", "version", "kind", "athlete", "height_cm", "created_at")}
        head["takes"] = json.loads(row["takes"])
        text = json.dumps(head, separators=(",", ":"))
        return Response(text[:-1] + ',"data":' + row["data"] + "}", media_type="application/json", headers=PRIVATE_HEADERS)

    @router.delete("/bookmarks/{bookmark_id}", status_code=204)
    def delete_bookmark(bookmark_id: UUID) -> Response:
        with closing(get_connection(db)) as conn, conn:
            deleted = conn.execute(
                "DELETE FROM video_reference_bookmarks WHERE id = ?", (bookmark_id.hex,),
            ).rowcount
        if not deleted:
            raise HTTPException(404, "Bookmark not found.")
        return Response(status_code=204)

    @router.post("", status_code=201)
    async def upload(
        request: Request,
        tasks: BackgroundTasks,
        name: str = Query(min_length=1, max_length=255),
        week_start: date | None = Query(default=None),
        day_slot: int | None = Query(default=None, ge=1, le=14),
        reference: bool = False,
    ) -> dict:
        if (week_start is None) != (day_slot is None) or (reference and week_start is not None):
            raise HTTPException(400, "Choose either a plan-day attachment or a library video.")
        if request.headers.get("content-type", "").split(";")[0] != "application/octet-stream":
            raise HTTPException(415, "Select a video file to upload.")
        if int(request.headers.get("content-length", "0")) > MAX_UPLOAD:
            raise HTTPException(413, "Choose a video under 512 MiB.")
        session_id = None
        if week_start is not None:
            def prepare_attachment() -> str:
                with closing(get_connection(db)) as conn, conn:
                    conn.execute("BEGIN IMMEDIATE")
                    return _attach_session(conn, week_start.isoformat(), day_slot)

            session_id = await run_in_threadpool(prepare_attachment)
        root.mkdir(mode=0o700, exist_ok=True)
        review_id = uuid4().hex
        incoming = root / f"{review_id}.partial"
        source = _source_path(root, review_id)
        saved = False
        try:
            total = 0
            digest = hashlib.sha256()
            async with await anyio.open_file(incoming, "xb") as target:
                async for chunk in request.stream():
                    total += len(chunk)
                    if total > MAX_UPLOAD:
                        raise HTTPException(413, "Choose a video under 512 MiB.")
                    digest.update(chunk)
                    await target.write(chunk)
            sha256 = digest.hexdigest()
            existing = await run_in_threadpool(_find_duplicate, db, root, sha256)
            if existing:
                raise HTTPException(409, f"This video is already in the library as {existing}. Open that one instead.")
            media_type = _media_type(incoming)
            os.replace(incoming, source)

            def save() -> dict:
                with closing(get_connection(db)) as conn, conn:
                    conn.execute(
                        "INSERT INTO video_reviews (id, session_id, name, media_type, is_reference, sha256) VALUES (?, ?, ?, ?, ?, ?)",
                        (review_id, session_id, name, media_type, int(reference), sha256),
                    )
                    return _payload(_review_row(conn, review_id))

            review = await run_in_threadpool(save)
            saved = True
            tasks.add_task(_scan_video, db, root, review_id, media_type)
            return review
        finally:
            incoming.unlink(missing_ok=True)
            if not saved:
                source.unlink(missing_ok=True)

    @router.get("/{review_id}")
    def get_review(review_id: UUID) -> dict:
        with closing(get_connection(db)) as conn:
            return _payload(_review_row(conn, review_id.hex))

    @router.get("/{review_id}/frames")
    def get_frames(review_id: UUID) -> Response:
        with closing(get_connection(db)) as conn:
            row = conn.execute("SELECT frame_times FROM video_reviews WHERE id = ?", (review_id.hex,)).fetchone()
            if row is None:
                raise HTTPException(404, "Video review not found.")
            return Response(row["frame_times"] or "[]", media_type="application/json", headers=PRIVATE_HEADERS)

    @router.post("/{review_id}/index", status_code=202)
    def retry_index(review_id: UUID, tasks: BackgroundTasks) -> dict:
        with closing(get_connection(db)) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT media_type, scan_status, unixepoch() - scan_started AS age FROM video_reviews WHERE id = ?",
                (review_id.hex,),
            ).fetchone()
            if row is None:
                raise HTTPException(404, "Video review not found.")
            if row["scan_status"] == "failed" or (row["scan_status"] == "pending" and row["age"] > SCAN_TIMEOUT + 10):
                conn.execute(
                    "UPDATE video_reviews SET scan_status = 'pending', scan_started = unixepoch() WHERE id = ?",
                    (review_id.hex,),
                )
                tasks.add_task(_scan_video, db, root, review_id.hex, row["media_type"])
            return _payload(_review_row(conn, review_id.hex))

    @router.api_route("/{review_id}/media", methods=["GET", "HEAD"])
    def get_media(review_id: UUID, original: bool = False) -> FileResponse:
        with closing(get_connection(db)) as conn:
            row = conn.execute(
                "SELECT name, media_type, playback_copy FROM video_reviews WHERE id = ?", (review_id.hex,),
            ).fetchone()
        if row is None:
            raise HTTPException(404, "Video review not found.")
        if row["playback_copy"] and not original:
            copy = _playback_path(root, review_id.hex)
            if copy.is_file():
                return FileResponse(copy, media_type="video/mp4", headers=PRIVATE_HEADERS)
        source = _source_path(root, review_id.hex)
        if not source.is_file():
            raise HTTPException(404, "The original file is missing from this device.")
        return FileResponse(
            source, media_type=row["media_type"], headers=PRIVATE_HEADERS,
            filename=row["name"] if original else None,
        )

    @router.post("/{review_id}/playback-copy")
    def make_playback_copy(review_id: UUID) -> dict:
        original = _source_path(root, review_id.hex)
        copy = _playback_path(root, review_id.hex)
        with closing(get_connection(db)) as conn:
            row = conn.execute("SELECT media_type FROM video_reviews WHERE id = ?", (review_id.hex,)).fetchone()
        if row is None or not original.is_file():
            raise HTTPException(404, "The original video is unavailable.")
        temp = root / f"{review_id.hex}-{uuid4().hex}.partial"
        try:
            if not copy.is_file():
                command = _ffmpeg(original, row["media_type"]) + [
                    "-map", "0:a:0?", "-vf",
                    "scale=w='min(1920,iw)':h='min(1920,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast",
                    "-c:a", "aac", "-movflags", "+faststart", "-fps_mode", "passthrough",
                    "-f", "mp4", str(temp),
                ]
                subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=240, check=True)
            with closing(get_connection(db)) as conn, conn:
                conn.execute("BEGIN IMMEDIATE")
                _review_row(conn, review_id.hex)
                if temp.is_file():
                    os.replace(temp, copy)
                conn.execute("UPDATE video_reviews SET playback_copy = 1 WHERE id = ?", (review_id.hex,))
                return _payload(_review_row(conn, review_id.hex))
        except (OSError, RuntimeError, subprocess.SubprocessError) as error:
            raise HTTPException(422, "Could not create a playback copy. Try an H.264 MP4 export.") from error
        finally:
            temp.unlink(missing_ok=True)

    @router.put("/{review_id}")
    def save_review(review_id: UUID, settings: ReviewSettings) -> dict:
        with closing(get_connection(db)) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            row = _review_row(conn, review_id.hex)
            if row["revision"] != settings.revision:
                raise HTTPException(409, "This review changed in another tab. Reopen it before saving.")
            if settings.comparison:
                if settings.comparison == review_id.hex:
                    raise HTTPException(400, "Choose another video to compare.")
                _review_row(conn, settings.comparison)
            conn.execute(
                "UPDATE video_reviews SET settings = ?, revision = revision + 1 WHERE id = ?",
                (settings.model_dump_json(), review_id.hex),
            )
            return _payload(_review_row(conn, review_id.hex))

    @router.get("/{review_id}/pairs")
    def list_pairs(review_id: UUID, comparison: str | None = Query(default=None, pattern=r"^[a-f0-9]{32}$")) -> dict:
        with closing(get_connection(db)) as conn:
            _review_row(conn, review_id.hex)
            query = "SELECT id, comparison_id, name, time_a, time_b FROM video_review_pairs WHERE review_id = ?"
            params: list[str] = [review_id.hex]
            if comparison:
                query += " AND comparison_id = ?"
                params.append(comparison)
            rows = conn.execute(query + " ORDER BY time_a, created_at", params)
            return {"pairs": [dict(row) for row in rows]}

    @router.post("/{review_id}/pairs", status_code=201)
    def add_pair(review_id: UUID, body: NewPairBody) -> dict:
        if body.comparison_id == review_id.hex:
            raise HTTPException(400, "Choose another video to compare.")
        pair = {"id": uuid4().hex, "review_id": review_id.hex, **body.model_dump()}
        with closing(get_connection(db)) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            _review_row(conn, review_id.hex)
            _review_row(conn, body.comparison_id)
            if conn.execute(
                "SELECT COUNT(*) FROM video_review_pairs WHERE review_id = ? AND comparison_id = ?",
                (review_id.hex, body.comparison_id),
            ).fetchone()[0] >= 100:
                raise HTTPException(400, "This comparison already has 100 pairs.")
            conn.execute(
                """
                INSERT INTO video_review_pairs (id, review_id, comparison_id, name, time_a, time_b)
                VALUES (:id, :review_id, :comparison_id, :name, :time_a, :time_b)
                """,
                pair,
            )
        del pair["review_id"]
        return pair

    @router.put("/{review_id}/pairs/{pair_id}")
    def update_pair(review_id: UUID, pair_id: UUID, body: PairBody) -> dict:
        with closing(get_connection(db)) as conn, conn:
            updated = conn.execute(
                "UPDATE video_review_pairs SET name = ?, time_a = ?, time_b = ? WHERE id = ? AND review_id = ?",
                (body.name, body.time_a, body.time_b, pair_id.hex, review_id.hex),
            ).rowcount
            if not updated:
                raise HTTPException(404, "Pair not found.")
            row = conn.execute(
                "SELECT id, comparison_id, name, time_a, time_b FROM video_review_pairs WHERE id = ?", (pair_id.hex,),
            ).fetchone()
            return dict(row)

    @router.delete("/{review_id}/pairs/{pair_id}", status_code=204)
    def delete_pair(review_id: UUID, pair_id: UUID) -> Response:
        with closing(get_connection(db)) as conn, conn:
            deleted = conn.execute(
                "DELETE FROM video_review_pairs WHERE id = ? AND review_id = ?", (pair_id.hex, review_id.hex),
            ).rowcount
        if not deleted:
            raise HTTPException(404, "Pair not found.")
        return Response(status_code=204)

    @router.post("/{review_id}/analyses", status_code=201)
    def save_analysis(review_id: UUID, body: AnalysisBody) -> dict:
        analysis_id = uuid4().hex
        detected = sum(1 for frame in body.frames if frame.p)
        rows = [
            (
                analysis_id, frame.t, frame.n,
                json.dumps(frame.p, separators=(",", ":")) if frame.p else None,
                json.dumps(frame.w, separators=(",", ":")) if frame.w else None,
            )
            for frame in body.frames
        ]
        with closing(get_connection(db)) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            _review_row(conn, review_id.hex)
            conn.execute(
                """
                INSERT INTO video_review_analyses (id, review_id, model, model_version, width, height, stride,
                    subject, frame_count, detected_count, multiple_count)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (analysis_id, review_id.hex, body.model, body.model_version, body.width, body.height, body.stride,
                 body.subject.model_dump_json() if body.subject else None, len(body.frames), detected, body.multiple),
            )
            conn.executemany("INSERT INTO video_review_landmarks VALUES (?, ?, ?, ?, ?)", rows)
            return _analysis_summary(conn.execute(
                "SELECT * FROM video_review_analyses WHERE id = ?", (analysis_id,),
            ).fetchone())

    @router.get("/{review_id}/analyses")
    def list_analyses(review_id: UUID) -> dict:
        with closing(get_connection(db)) as conn:
            _review_row(conn, review_id.hex)
            rows = conn.execute(
                "SELECT * FROM video_review_analyses WHERE review_id = ? ORDER BY created_at DESC, rowid DESC",
                (review_id.hex,),
            )
            return {"analyses": [_analysis_summary(row) for row in rows]}

    @router.get("/{review_id}/analyses/{analysis_id}")
    def get_analysis(review_id: UUID, analysis_id: str) -> Response:
        with closing(get_connection(db)) as conn:
            _review_row(conn, review_id.hex)
            if analysis_id == "latest":
                row = conn.execute(
                    "SELECT * FROM video_review_analyses WHERE review_id = ? ORDER BY created_at DESC, rowid DESC LIMIT 1",
                    (review_id.hex,),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM video_review_analyses WHERE review_id = ? AND id = ?",
                    (review_id.hex, analysis_id),
                ).fetchone()
            if row is None:
                raise HTTPException(404, "This clip has not been analyzed yet.")
            return Response(_analysis_json(conn, row), media_type="application/json", headers=PRIVATE_HEADERS)

    @router.get("/{review_id}/corrections")
    def list_corrections(review_id: UUID) -> dict:
        with closing(get_connection(db)) as conn:
            _review_row(conn, review_id.hex)
            rows = conn.execute(
                "SELECT id, kind, t_us, joint, x, y FROM video_review_corrections WHERE review_id = ? ORDER BY t_us",
                (review_id.hex,),
            )
            return {"corrections": [dict(row) for row in rows]}

    @router.post("/{review_id}/corrections", status_code=201)
    def add_correction(review_id: UUID, body: CorrectionBody) -> dict:
        correction = {
            "id": uuid4().hex, "kind": body.kind, "t_us": round(body.t * 1_000_000),
            "joint": body.joint, "x": body.x, "y": body.y,
        }
        with closing(get_connection(db)) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            _review_row(conn, review_id.hex)
            if body.kind == "subject":
                conn.execute(
                    "DELETE FROM video_review_corrections WHERE review_id = ? AND kind = 'subject'", (review_id.hex,),
                )
            else:
                conn.execute(
                    "DELETE FROM video_review_corrections WHERE review_id = ? AND t_us = ? AND joint = ?",
                    (review_id.hex, correction["t_us"], body.joint),
                )
            conn.execute(
                """
                INSERT INTO video_review_corrections (id, review_id, kind, t_us, joint, x, y)
                VALUES (:id, :review_id, :kind, :t_us, :joint, :x, :y)
                """,
                {**correction, "review_id": review_id.hex},
            )
        return correction

    @router.delete("/{review_id}/corrections/{correction_id}", status_code=204)
    def delete_correction(review_id: UUID, correction_id: UUID) -> Response:
        with closing(get_connection(db)) as conn, conn:
            deleted = conn.execute(
                "DELETE FROM video_review_corrections WHERE id = ? AND review_id = ?",
                (correction_id.hex, review_id.hex),
            ).rowcount
        if not deleted:
            raise HTTPException(404, "Correction not found.")
        return Response(status_code=204)

    @router.get("/{review_id}/shots")
    def get_shots(review_id: UUID) -> dict:
        with closing(get_connection(db)) as conn:
            row = conn.execute(
                "SELECT media_type, shot_times FROM video_reviews WHERE id = ?", (review_id.hex,),
            ).fetchone()
        if row is None:
            raise HTTPException(404, "Video review not found.")
        if row["shot_times"] is not None:
            return {"shots": json.loads(row["shot_times"])}
        source = _source_path(root, review_id.hex)
        try:
            shots = detect_shots(source, row["media_type"]) if source.is_file() else []
        except (OSError, subprocess.SubprocessError) as error:
            LOGGER.info("Shot detection failed for %s (%s)", review_id.hex, type(error).__name__)
            return {"shots": []}
        with closing(get_connection(db)) as conn, conn:
            conn.execute("UPDATE video_reviews SET shot_times = ? WHERE id = ?", (json.dumps(shots), review_id.hex))
        return {"shots": shots}

    @router.get("/{review_id}/quality")
    def get_quality(review_id: UUID) -> dict:
        with closing(get_connection(db)) as conn:
            row = conn.execute(
                "SELECT media_type, quality, frame_times, scan_status FROM video_reviews WHERE id = ?", (review_id.hex,),
            ).fetchone()
        if row is None:
            raise HTTPException(404, "Video review not found.")
        if row["quality"] is not None:
            return json.loads(row["quality"])
        if row["scan_status"] != "ready" or not row["frame_times"]:
            raise HTTPException(409, "The frame index is not ready yet.")
        source = _source_path(root, review_id.hex)
        try:
            quality = measure_quality(source, row["media_type"], json.loads(row["frame_times"]))
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            LOGGER.info("Quality check failed for %s (%s)", review_id.hex, type(error).__name__)
            raise HTTPException(500, "The recording could not be checked.") from error
        with closing(get_connection(db)) as conn, conn:
            conn.execute("UPDATE video_reviews SET quality = ? WHERE id = ?", (json.dumps(quality), review_id.hex))
        return quality

    @router.put("/{review_id}/details")
    def save_details(review_id: UUID, details: ClipDetails) -> dict:
        with closing(get_connection(db)) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            _review_row(conn, review_id.hex)
            conn.execute(
                "UPDATE video_reviews SET details = ? WHERE id = ?",
                (details.model_dump_json(exclude_none=True), review_id.hex),
            )
            return _payload(_review_row(conn, review_id.hex))

    @router.put("/{review_id}/baseline")
    def set_baseline(review_id: UUID, body: BaselineBody) -> dict:
        with closing(get_connection(db)) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            if _review_row(conn, review_id.hex)["is_reference"]:
                raise HTTPException(400, "Choose one of your own clips as your baseline.")
            if body.enabled:
                conn.execute("UPDATE video_reviews SET baseline = 0 WHERE baseline = 1")
            conn.execute("UPDATE video_reviews SET baseline = ? WHERE id = ?", (int(body.enabled), review_id.hex))
            return _payload(_review_row(conn, review_id.hex))

    @router.delete("/{review_id}", status_code=204)
    def delete_review(review_id: UUID) -> Response:
        with closing(get_connection(db)) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            _review_row(conn, review_id.hex)
            conn.execute(
                "DELETE FROM video_review_landmarks WHERE analysis_id IN "
                "(SELECT id FROM video_review_analyses WHERE review_id = ?)", (review_id.hex,),
            )
            for table in ("video_review_analyses", "video_review_corrections"):
                conn.execute(f"DELETE FROM {table} WHERE review_id = ?", (review_id.hex,))
            conn.execute(
                "DELETE FROM video_review_pairs WHERE review_id = ? OR comparison_id = ?",
                (review_id.hex, review_id.hex),
            )
            conn.execute("DELETE FROM video_reviews WHERE id = ?", (review_id.hex,))
        _source_path(root, review_id.hex).unlink(missing_ok=True)
        _playback_path(root, review_id.hex).unlink(missing_ok=True)
        return Response(status_code=204)

    return router
