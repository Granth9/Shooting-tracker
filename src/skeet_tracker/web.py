"""FastAPI web UI for Skeet Tracker."""

from __future__ import annotations

import os
import uuid
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Literal, Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.base import BaseHTTPMiddleware

from skeet_tracker.api_data import (
    build_drill_payload,
    competitions_payload,
    compose_drill_payload,
    dashboard_payload,
    doubles_payload,
    drills_payload,
    readiness_payload,
    save_day_note,
    sequence_payload,
    station_comparison_payload,
    stations_payload,
)
from skeet_tracker.ballistics import BallisticParams, summarize_engagement
from skeet_tracker.competitions import delete_meet, save_meet
from skeet_tracker.db import DEFAULT_DB_PATH, get_connection, init_db
from skeet_tracker.drills import delete_template, get_template, save_template
from skeet_tracker.ingest import IngestError, insert_round, insert_training_load
from skeet_tracker.models import RoundInput, ShotInput, TrainingLoad
from skeet_tracker.plan import (
    add_extra_drill_to_plan,
    add_scheduling_rule,
    adjust_ammo_remaining,
    build_training_plan,
    debit_linked_round_ammo,
    fetch_plan_sessions,
    move_plan_day,
    save_plan_drills,
    save_plan_session,
    save_plan_stability,
    save_planner_prefs,
    set_coach_question,
    set_plan_settings,
    weather_skip_day,
)
from skeet_tracker.plan_block import (
    approve_week_block,
    clear_week_block,
    replace_block_session,
    use_block_backup,
)

from skeet_tracker.video_review import create_video_router

STATIC_DIR = Path(__file__).resolve().parent / "static"


class ShotBody(BaseModel):
    sequence_order: int = Field(ge=1, le=100)
    is_hit: bool
    miss_direction: Optional[
        Literal["behind", "above", "below", "ahead", "unknown"]
    ] = None
    station: Optional[int] = Field(default=None, ge=1, le=8)
    target_house: Optional[Literal["high", "low"]] = None
    is_double: Optional[bool] = None
    pair_position: Optional[int] = Field(default=None, ge=0, le=2)


class RoundBody(BaseModel):
    event_type: Literal["practice", "qualification", "final", "drill"] = "practice"
    format: Literal["issf_25", "issf_final_36", "drill"] = "issf_25"
    drill_name: Optional[str] = None
    round_id: Optional[str] = None
    location: Optional[str] = None
    round_number: Optional[int] = Field(default=None, ge=1, le=5)
    wind_speed_mph: Optional[int] = Field(default=None, ge=0)
    weather_condition: Optional[str] = None
    choke_used: Optional[str] = None
    notes: Optional[str] = None
    plan_week_start: Optional[str] = None
    plan_day_slot: Optional[int] = Field(default=None, ge=1, le=14)
    plan_step_index: Optional[int] = Field(default=None, ge=0)
    plan_template_id: Optional[str] = None
    shots: list[ShotBody]


class DrillBlockBody(BaseModel):
    station: int = Field(ge=1, le=8)
    kind: Literal["high_single", "low_single", "high_pair", "low_pair"]
    reps: int = Field(ge=1, le=40)


class ComposeDrillBody(BaseModel):
    name: Optional[str] = None
    blocks: list[DrillBlockBody]


class SaveTemplateBody(BaseModel):
    name: str
    description: Optional[str] = None
    blocks: list[DrillBlockBody]
    template_id: Optional[str] = None


class MeetBody(BaseModel):
    meet_id: Optional[str] = None
    name: str
    year: int = Field(ge=1990, le=2100)
    event_date: Optional[str] = None
    date_precision: Literal["day", "year"] = "year"
    category: Optional[str] = None
    level: Literal["domestic", "international"] = "domestic"
    qualification_score: Optional[int] = None
    final_score: Optional[int] = None
    selection_aggregate: Optional[int] = None
    rounds: Optional[list[int]] = None
    rounds_text: Optional[str] = None
    round_times: Optional[list[str | None]] = Field(default=None, max_length=40)
    placing: Optional[int] = None
    medal: Optional[Literal["gold", "silver", "bronze"]] = None
    source_url: Optional[str] = None
    source_label: Optional[str] = None
    notes: Optional[str] = None


class DayNoteBody(BaseModel):
    note_date: str
    notes: str = ""


class OffRangeActivityBody(BaseModel):
    activity_id: int | None = Field(default=None, ge=1)
    activity_date: date
    kind: Literal["strength", "aerobic", "mobility", "recovery", "other"]
    title: str = Field(min_length=1, max_length=120)
    minutes: int | None = Field(default=None, ge=1, le=1440)
    completed: bool = False


class LoadBody(BaseModel):
    load_date: str
    workload: float = Field(ge=0)
    notes: Optional[str] = None


class PlanSettingsBody(BaseModel):
    target_date: str
    lesson_start: Optional[str] = None
    lesson_end: Optional[str] = None
    coach_notes: Optional[str] = None
    next_comp_start: Optional[str] = None
    next_comp_end: Optional[str] = None
    ammo_remaining: Optional[int] = Field(default=None, ge=0)


class PlanSessionBody(BaseModel):
    week_start: str
    day_slot: int = Field(ge=1, le=14)
    notes: Optional[str] = None
    completed: Optional[bool] = None
    session: Optional[dict[str, Any]] = None
    rpe: Optional[int] = Field(default=None, ge=1, le=10)
    skipped: Optional[bool] = None
    clear_date_override: Optional[bool] = None


class PlanExtraDrillBody(BaseModel):
    drill_name: str = Field(min_length=1)
    template_id: Optional[str] = None
    week_start: Optional[str] = None
    day_slot: Optional[int] = Field(default=None, ge=1, le=14)


class PlanSessionMoveBody(BaseModel):
    week_start: str
    day_slot: int = Field(ge=1, le=14)
    target_date: Optional[str] = None


class PlanLogLinkBody(BaseModel):
    week_start: str
    day_slot: int = Field(ge=1, le=14)
    round_id: str = Field(min_length=1)


class PlanCoachQuestionBody(BaseModel):
    text: Optional[str] = None
    resolve: bool = False
    resolution: Optional[str] = None


class PlanRuleBody(BaseModel):
    rule: str
    day_type: Optional[str] = None
    detail: Optional[str] = None
    skip_keeps_session_next: Optional[bool] = None
    blackout_prefer_skip: Optional[bool] = None
    short_high_days: Optional[bool] = None


class PlanWeatherSkipBody(BaseModel):
    week_start: str
    day_slot: int = Field(ge=1, le=14)


class PlanBlockApproveBody(BaseModel):
    review_date: Optional[str] = None
    sessions: Optional[list[dict[str, Any]]] = None


class PlanBlockReplaceBody(BaseModel):
    week_start: str
    day_slot: int = Field(ge=1, le=14)
    session: dict[str, Any]
    scope: Literal["this_day", "future"] = "this_day"
    as_backup: bool = False


class PlanBlockBackupBody(BaseModel):
    week_start: str
    day_slot: int = Field(ge=1, le=14)


class PlanStabilityBody(BaseModel):
    week_start: str
    slot: int = Field(ge=1, le=4)
    notes: Optional[str] = None
    completed: Optional[bool] = None


class BallisticsBody(BaseModel):
    r: float = Field(gt=0, description="Slant range meters")
    theta: float = Field(description="Crossing angle degrees")
    t: float = Field(ge=0, description="Engagement time seconds")
    v0: float = 25.0
    k_drag: float = 0.05
    v_shot: float = 350.0


def _db_path() -> Path:
    return Path(os.environ.get("SKEET_DB", str(DEFAULT_DB_PATH)))


def create_app(db_path: Path | None = None) -> FastAPI:
    path = db_path or _db_path()
    init_db(path)

    app = FastAPI(title="Skeet Tracker", version="0.2.0")
    app.state.db_path = path
    app.include_router(create_video_router(path.resolve()))

    class _NoStoreStatic(BaseHTTPMiddleware):
        async def dispatch(self, request, call_next):
            response = await call_next(request)
            url_path = request.url.path
            if url_path == "/" or url_path.startswith("/static"):
                response.headers["Cache-Control"] = "no-store"
            return response

    app.add_middleware(_NoStoreStatic)

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/sequence")
    def api_sequence(
        format: str = Query("issf_25", pattern="^(issf_25|issf_final_36)$"),
    ) -> dict[str, Any]:
        try:
            return sequence_payload(format)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/api/drills")
    def api_drills() -> dict[str, Any]:
        with get_connection(app.state.db_path) as conn:
            return drills_payload(conn)

    @app.get("/api/drills/build")
    def api_drills_build(
        station: int = Query(ge=1, le=8),
        targets: int = Query(10, ge=1, le=100),
        pattern: str = Query("double_hl"),
    ) -> dict[str, Any]:
        try:
            return build_drill_payload(station, targets, pattern)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/drills/compose")
    def api_drills_compose(payload: ComposeDrillBody) -> dict[str, Any]:
        try:
            return compose_drill_payload(
                [b.model_dump() for b in payload.blocks],
                name=payload.name,
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/api/drill-templates")
    def api_list_templates() -> dict[str, Any]:
        with get_connection(app.state.db_path) as conn:
            return {"templates": drills_payload(conn)["templates"]}

    @app.get("/api/drill-templates/{template_id}")
    def api_get_template(template_id: str) -> dict[str, Any]:
        try:
            with get_connection(app.state.db_path) as conn:
                return get_template(conn, template_id)
        except KeyError as exc:
            raise HTTPException(404, "Template not found") from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/drill-templates")
    def api_save_template(payload: SaveTemplateBody) -> dict[str, Any]:
        try:
            with get_connection(app.state.db_path) as conn:
                return save_template(
                    conn,
                    name=payload.name,
                    blocks=[b.model_dump() for b in payload.blocks],
                    description=payload.description,
                    template_id=payload.template_id,
                )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.delete("/api/drill-templates/{template_id}")
    def api_delete_template(template_id: str) -> dict[str, Any]:
        try:
            with get_connection(app.state.db_path) as conn:
                delete_template(conn, template_id)
        except KeyError as exc:
            raise HTTPException(404, "Template not found") from exc
        return {"ok": True, "template_id": template_id}

    @app.get("/api/dashboard")
    def api_dashboard() -> dict[str, Any]:
        with get_connection(app.state.db_path) as conn:
            return dashboard_payload(conn)

    @app.post("/api/day-notes")
    def api_save_day_note(payload: DayNoteBody) -> dict[str, str]:
        try:
            with get_connection(app.state.db_path) as conn:
                return save_day_note(conn, payload.note_date, payload.notes)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/api/competitions")
    def api_competitions() -> dict[str, Any]:
        with get_connection(app.state.db_path) as conn:
            return competitions_payload(conn)

    @app.post("/api/competitions")
    def api_save_competition(payload: MeetBody) -> dict[str, Any]:
        try:
            with get_connection(app.state.db_path) as conn:
                return save_meet(conn, payload.model_dump())
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.delete("/api/competitions/{meet_id}")
    def api_delete_competition(meet_id: str) -> dict[str, Any]:
        try:
            with get_connection(app.state.db_path) as conn:
                delete_meet(conn, meet_id)
        except KeyError as exc:
            raise HTTPException(404, "Meet not found") from exc
        return {"ok": True, "meet_id": meet_id}

    @app.get("/api/stations")
    def api_stations() -> dict[str, Any]:
        with get_connection(app.state.db_path) as conn:
            return stations_payload(conn)

    @app.get("/api/doubles")
    def api_doubles() -> dict[str, Any]:
        with get_connection(app.state.db_path) as conn:
            return doubles_payload(conn)

    @app.get("/api/readiness")
    def api_readiness() -> dict[str, Any]:
        with get_connection(app.state.db_path) as conn:
            return readiness_payload(conn)

    @app.get("/api/plan")
    def api_plan() -> dict[str, Any]:
        with get_connection(app.state.db_path) as conn:
            return build_training_plan(conn)

    @app.get("/api/plan/off-range")
    def api_off_range_calendar(week_start: date) -> dict[str, Any]:
        if week_start.weekday() != 0 or week_start > date.max - timedelta(days=6):
            raise HTTPException(422, "Choose a Monday with room for the full week.")
        end = week_start + timedelta(days=6)
        with get_connection(app.state.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM off_range_activities WHERE activity_date BETWEEN ? AND ? "
                "ORDER BY activity_date, activity_id",
                (week_start.isoformat(), end.isoformat()),
            ).fetchall()
        return {"week_start": week_start, "week_end": end, "activities": [dict(row) for row in rows]}

    @app.post("/api/plan/off-range")
    def api_off_range_save(payload: OffRangeActivityBody) -> dict[str, int]:
        title = payload.title.strip()
        if not title:
            raise HTTPException(422, "Enter an activity name.")
        values = (payload.activity_date.isoformat(), payload.kind, title, payload.minutes, payload.completed)
        with get_connection(app.state.db_path) as conn:
            if payload.activity_id is None:
                cursor = conn.execute(
                    "INSERT INTO off_range_activities (activity_date, kind, title, minutes, completed) "
                    "VALUES (?, ?, ?, ?, ?)", values,
                )
                return {"activity_id": cursor.lastrowid}
            result = conn.execute(
                "UPDATE off_range_activities SET activity_date = ?, kind = ?, title = ?, minutes = ?, "
                "completed = ? WHERE activity_id = ?", (*values, payload.activity_id),
            )
            if result.rowcount != 1:
                raise HTTPException(404, "Off-range activity not found.")
            return {"activity_id": payload.activity_id}

    @app.delete("/api/plan/off-range/{activity_id}")
    def api_off_range_delete(activity_id: int) -> dict[str, bool]:
        with get_connection(app.state.db_path) as conn:
            result = conn.execute("DELETE FROM off_range_activities WHERE activity_id = ?", (activity_id,))
            if result.rowcount != 1:
                raise HTTPException(404, "Off-range activity not found.")
        return {"ok": True}

    @app.get("/api/plan/station-results")
    def api_plan_station_results(review_date: date | None = None) -> dict[str, Any]:
        with get_connection(app.state.db_path) as conn:
            try:
                return station_comparison_payload(conn, review_date=review_date)
            except OverflowError as exc:
                raise HTTPException(422, "Choose a date with room for both review windows.") from exc

    @app.post("/api/plan/settings")
    def api_plan_settings(payload: PlanSettingsBody) -> dict[str, Any]:
        try:
            with get_connection(app.state.db_path) as conn:
                set_plan_settings(
                    conn,
                    target_date=payload.target_date,
                    lesson_start=payload.lesson_start,
                    lesson_end=payload.lesson_end,
                    coach_notes=payload.coach_notes,
                    next_comp_start=payload.next_comp_start,
                    next_comp_end=payload.next_comp_end,
                    ammo_remaining=payload.ammo_remaining,
                )
                return build_training_plan(conn)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/plan/save-drills")
    def api_plan_save_drills() -> dict[str, Any]:
        with get_connection(app.state.db_path) as conn:
            return save_plan_drills(conn)

    @app.post("/api/plan/session/add-drill")
    def api_plan_add_extra_drill(payload: PlanExtraDrillBody) -> dict[str, Any]:
        try:
            with get_connection(app.state.db_path) as conn:
                return add_extra_drill_to_plan(
                    conn,
                    drill_name=payload.drill_name,
                    template_id=payload.template_id,
                    week_start=payload.week_start,
                    day_slot=payload.day_slot,
                )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/plan/session")
    def api_plan_session(payload: PlanSessionBody) -> dict[str, Any]:
        try:
            import json

            with get_connection(app.state.db_path) as conn:
                session_json = None
                clear_session = False
                prior = fetch_plan_sessions(conn, payload.week_start).get(
                    int(payload.day_slot), {}
                )
                was_done = bool(prior.get("completed"))
                already_debited = int(prior.get("ammo_debited") or 0)
                if payload.completed is True:
                    # Prefer client-edited session, then saved draft, then live plan
                    if payload.session is not None:
                        session_json = json.dumps(payload.session)
                    else:
                        draft = prior.get("session_json")
                        if draft:
                            session_json = draft
                        else:
                            plan_now = build_training_plan(conn)
                            for d in plan_now.get("this_week", {}).get("days") or []:
                                if int(d.get("slot") or 0) == int(payload.day_slot):
                                    session_json = json.dumps(d.get("session") or {})
                                    break
                elif payload.completed is False:
                    clear_session = True
                elif payload.session is not None:
                    # Draft edit before Complete — sticks across refresh
                    session_json = json.dumps(payload.session)
                status = save_plan_session(
                    conn,
                    week_start=payload.week_start,
                    day_slot=payload.day_slot,
                    notes=payload.notes,
                    completed=payload.completed,
                    session_json=session_json,
                    clear_session=clear_session,
                    rpe=payload.rpe,
                    skipped=payload.skipped,
                    clear_date_override=bool(payload.clear_date_override),
                )
                # Ammo ledger: Complete charges only the remainder after linked saves
                snap_for_ammo = session_json or prior.get("session_json")
                shells = 0
                if snap_for_ammo:
                    try:
                        frozen = json.loads(snap_for_ammo)
                        shells = int((frozen or {}).get("estimated_shots") or 0)
                    except (TypeError, json.JSONDecodeError, ValueError):
                        shells = 0
                if shells > 0:
                    remainder = max(0, shells - already_debited)
                    if payload.completed is True and not was_done and remainder > 0:
                        adjust_ammo_remaining(conn, -remainder)
                    elif payload.completed is False and was_done and remainder > 0:
                        adjust_ammo_remaining(conn, remainder)
                # Completing a coach day promotes session notes → lasting coach notes
                if payload.completed is True and (payload.notes or "").strip():
                    plan_peek = build_training_plan(conn)
                    for d in plan_peek.get("this_week", {}).get("days") or []:
                        if int(d.get("slot") or 0) != int(payload.day_slot):
                            continue
                        if d.get("day_type") == "coach" or d.get("is_lesson"):
                            settings = plan_peek
                            set_plan_settings(
                                conn,
                                target_date=settings["target_date"],
                                lesson_start=settings["lesson_start"],
                                lesson_end=settings["lesson_end"],
                                coach_notes=payload.notes,
                            )
                        break
                plan = build_training_plan(conn)
                evidence_days = [
                    d
                    for d in (plan.get("this_week", {}).get("days") or [])
                    + ((plan.get("next_week") or {}).get("days") or [])
                    if d.get("evidence")
                ]
                return {
                    "ok": True,
                    "session": status,
                    "this_week": plan["this_week"],
                    "next_week": plan.get("next_week"),
                    "next_session": plan.get("next_session"),
                    "planner_decision": plan.get("planner_decision"),
                    "rebuilt": bool(payload.completed is True),
                    "soft_reassessed": bool(
                        plan.get("this_week", {}).get("soft_reassessed")
                    ),
                    "soft_pivoted": bool(
                        plan.get("this_week", {}).get("soft_pivoted")
                    ),
                    "evidence_updated": bool(
                        payload.completed is True and evidence_days
                    ),
                }
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/plan/session/move")
    def api_plan_session_move(payload: PlanSessionMoveBody) -> dict[str, Any]:
        try:
            with get_connection(app.state.db_path) as conn:
                return move_plan_day(
                    conn,
                    week_start=payload.week_start,
                    day_slot=payload.day_slot,
                    target_date=payload.target_date,
                )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/plan/session/link-log")
    def api_plan_link_log(payload: PlanLogLinkBody) -> dict[str, bool]:
        with get_connection(app.state.db_path) as conn:
            saved = fetch_plan_sessions(conn, payload.week_start).get(payload.day_slot, {})
            if not saved.get("completed") or saved.get("skipped"):
                raise HTTPException(409, "Choose a completed session.")
            result = conn.execute(
                """
                UPDATE rounds SET plan_week_start = ?, plan_day_slot = ?
                WHERE round_id = ? AND plan_week_start IS NULL AND plan_day_slot IS NULL
                  AND date(timestamp) BETWEEN date(?) AND date(?, '+6 days')
                """,
                (payload.week_start, payload.day_slot, payload.round_id, payload.week_start, payload.week_start),
            )
            if result.rowcount != 1:
                raise HTTPException(409, "The log is already linked or outside that week.")
        return {"ok": True}

    @app.post("/api/plan/weather-skip")
    def api_plan_weather_skip(payload: PlanWeatherSkipBody) -> dict[str, Any]:
        try:
            with get_connection(app.state.db_path) as conn:
                return weather_skip_day(
                    conn,
                    week_start=payload.week_start,
                    day_slot=payload.day_slot,
                )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/plan/coach-question")
    def api_plan_coach_question(payload: PlanCoachQuestionBody) -> dict[str, Any]:
        try:
            with get_connection(app.state.db_path) as conn:
                settings = set_coach_question(
                    conn,
                    text=payload.text,
                    resolve=payload.resolve,
                    resolution=payload.resolution,
                )
                plan = build_training_plan(conn)
                return {
                    "ok": True,
                    "coach_question": settings.get("planner_prefs", {}).get(
                        "open_coach_question"
                    ),
                    "planner_prefs": settings.get("planner_prefs"),
                    "this_week": plan["this_week"],
                    "next_session": plan.get("next_session"),
                }
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/plan/rules")
    def api_plan_rules(payload: PlanRuleBody) -> dict[str, Any]:
        try:
            with get_connection(app.state.db_path) as conn:
                if payload.rule:
                    add_scheduling_rule(
                        conn,
                        rule=payload.rule,
                        day_type=payload.day_type,
                        detail=payload.detail,
                    )
                prefs_update: dict[str, Any] = {}
                if payload.skip_keeps_session_next is not None:
                    prefs_update["skip_keeps_session_next"] = bool(
                        payload.skip_keeps_session_next
                    )
                if payload.blackout_prefer_skip is not None:
                    prefs_update["blackout_prefer_skip"] = bool(
                        payload.blackout_prefer_skip
                    )
                if payload.short_high_days is not None:
                    prefs_update["short_high_days"] = bool(payload.short_high_days)
                if prefs_update:
                    save_planner_prefs(conn, prefs_update)
                plan = build_training_plan(conn)
                return {
                    "ok": True,
                    "planner_prefs": plan.get("planner_prefs"),
                    "this_week": plan["this_week"],
                    "next_session": plan.get("next_session"),
                }
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/plan/block/approve")
    def api_plan_block_approve(payload: PlanBlockApproveBody) -> dict[str, Any]:
        try:
            with get_connection(app.state.db_path) as conn:
                return approve_week_block(
                    conn,
                    review_date=payload.review_date,
                    sessions=payload.sessions,
                )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/plan/block/clear")
    def api_plan_block_clear() -> dict[str, Any]:
        with get_connection(app.state.db_path) as conn:
            return clear_week_block(conn)

    @app.post("/api/plan/block/replace")
    def api_plan_block_replace(payload: PlanBlockReplaceBody) -> dict[str, Any]:
        try:
            with get_connection(app.state.db_path) as conn:
                return replace_block_session(
                    conn,
                    week_start=payload.week_start,
                    day_slot=payload.day_slot,
                    session=payload.session,
                    scope=payload.scope,
                    as_backup=payload.as_backup,
                )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/plan/block/use-backup")
    def api_plan_block_use_backup(payload: PlanBlockBackupBody) -> dict[str, Any]:
        try:
            with get_connection(app.state.db_path) as conn:
                return use_block_backup(
                    conn,
                    week_start=payload.week_start,
                    day_slot=payload.day_slot,
                )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/plan/stability")
    def api_plan_stability(payload: PlanStabilityBody) -> dict[str, Any]:
        try:
            with get_connection(app.state.db_path) as conn:
                status = save_plan_stability(
                    conn,
                    week_start=payload.week_start,
                    slot=payload.slot,
                    notes=payload.notes,
                    completed=payload.completed,
                )
                plan = build_training_plan(conn)
                return {
                    "ok": True,
                    "stability": status,
                    "this_week": plan["this_week"],
                }
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/rounds")
    def api_add_round(payload: RoundBody) -> dict[str, Any]:
        round_input = RoundInput(
            round_id=payload.round_id or str(uuid.uuid4()),
            event_type=payload.event_type,
            format=payload.format,
            drill_name=payload.drill_name,
            location=payload.location,
            round_number=payload.round_number,
            wind_speed_mph=payload.wind_speed_mph,
            weather_condition=payload.weather_condition,
            choke_used=payload.choke_used,
            notes=payload.notes,
            plan_week_start=payload.plan_week_start,
            plan_day_slot=payload.plan_day_slot,
            plan_step_index=payload.plan_step_index,
            plan_template_id=payload.plan_template_id,
            shots=[
                ShotInput(
                    sequence_order=s.sequence_order,
                    is_hit=s.is_hit,
                    miss_direction=s.miss_direction,
                    station=s.station,
                    target_house=s.target_house,
                    is_double=s.is_double,
                    pair_position=s.pair_position,
                )
                for s in payload.shots
            ],
        )
        ammo_info: dict[str, Any] | None = None
        try:
            with get_connection(app.state.db_path) as conn:
                rid = insert_round(conn, round_input)
                # Linked home saves debit ammo as you go (Complete only charges remainder)
                if payload.plan_week_start and payload.plan_day_slot is not None:
                    ammo_info = debit_linked_round_ammo(
                        conn,
                        week_start=payload.plan_week_start,
                        day_slot=int(payload.plan_day_slot),
                        shot_count=len(payload.shots),
                    )
        except IngestError as exc:
            raise HTTPException(400, str(exc)) from exc
        hits = sum(1 for s in payload.shots if s.is_hit)
        out: dict[str, Any] = {
            "round_id": rid,
            "hits": hits,
            "shots": len(payload.shots),
            "format": round_input.format,
            "event_type": round_input.event_type,
        }
        if ammo_info is not None:
            out["ammo_remaining"] = ammo_info.get("ammo_remaining")
            out["ammo_debited"] = ammo_info.get("ammo_debited")
            out["ammo_debited_now"] = ammo_info.get("debited_now")
        return out

    @app.post("/api/loads")
    def api_add_load(payload: LoadBody) -> dict[str, Any]:
        try:
            with get_connection(app.state.db_path) as conn:
                insert_training_load(
                    conn,
                    TrainingLoad(
                        load_date=payload.load_date,
                        workload=payload.workload,
                        notes=payload.notes,
                    ),
                )
        except IngestError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"ok": True, "load_date": payload.load_date}

    @app.post("/api/ballistics")
    def api_ballistics(payload: BallisticsBody) -> dict[str, float]:
        params = BallisticParams(
            v0=payload.v0, k_drag=payload.k_drag, v_shot_avg=payload.v_shot
        )
        return summarize_engagement(
            t=payload.t,
            r=payload.r,
            theta_crossing_deg=payload.theta,
            params=params,
        )

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    if STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    return app


app = create_app()
