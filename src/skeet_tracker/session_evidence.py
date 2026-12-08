"""One-day session evidence for the next plan card.

Observation only — never rewrites live-fire drills, volume, or intensity.
The queue follows week and slot order. Linked logs identify the source session.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, timedelta
from typing import Any


PRIOR_LOOKBACK_DAYS = 28
MIN_FULL_ROUND_SHOTS = 20  # roughly one ISSF round — ignore tiny fragments
LOW_ROUND_RATE_PAD = 0.02  # below day mean − pad counts as a low round
TREND_FLAT_EPS = 0.008  # day-to-day slope treated as steady


def _shot_day(shot: dict[str, Any]) -> str | None:
    ts = shot.get("timestamp")
    if not ts:
        return None
    return str(ts)[:10]


def _is_full_round_shot(shot: dict[str, Any]) -> bool:
    et = (shot.get("event_type") or "").lower()
    fmt = (shot.get("format") or "").lower()
    if et == "drill" or fmt == "drill":
        return False
    return et in ("practice", "qualification", "final") or fmt in (
        "issf_25",
        "issf_final_36",
    )


def _is_drill_shot(shot: dict[str, Any]) -> bool:
    et = (shot.get("event_type") or "").lower()
    fmt = (shot.get("format") or "").lower()
    return et == "drill" or fmt == "drill"


def _context_key(shot: dict[str, Any]) -> str:
    et = (shot.get("event_type") or "").lower()
    if et == "drill" or (shot.get("format") or "").lower() == "drill":
        return "drill"
    if et == "qualification":
        return "competition"
    if et == "final":
        return "competition"
    return "practice"


def _bucket_days(
    shots: list[dict[str, Any]],
    *,
    predicate,
    day_from: date,
    day_to: date,
) -> dict[str, dict[str, Any]]:
    """Aggregate hits/attempts by calendar day for shots matching predicate."""
    out: dict[str, dict[str, Any]] = {}
    for s in shots:
        if not predicate(s):
            continue
        d = _shot_day(s)
        if not d:
            continue
        try:
            dd = date.fromisoformat(d)
        except ValueError:
            continue
        if dd < day_from or dd > day_to:
            continue
        bucket = out.get(d)
        if bucket is None:
            bucket = {
                "date": d,
                "hits": 0,
                "attempts": 0,
                "round_ids": set(),
                "drill_names": set(),
                "by_round": {},
            }
            out[d] = bucket
        bucket["attempts"] += 1
        if s.get("is_hit"):
            bucket["hits"] += 1
        rid = s.get("round_id")
        if rid:
            rid_s = str(rid)
            bucket["round_ids"].add(rid_s)
            rnd = bucket["by_round"].setdefault(
                rid_s, {"hits": 0, "attempts": 0, "event_type": s.get("event_type")}
            )
            rnd["attempts"] += 1
            if s.get("is_hit"):
                rnd["hits"] += 1
        name = (s.get("drill_name") or "").strip()
        if name:
            bucket["drill_names"].add(name)
    for b in out.values():
        n = int(b["attempts"])
        b["rate"] = (b["hits"] / n) if n else None
        b["n_rounds"] = len(b["round_ids"])
        b["round_ids"] = sorted(b["round_ids"])
        b["drill_names"] = sorted(b["drill_names"])
        rounds = []
        for rid, rnd in b["by_round"].items():
            att = int(rnd["attempts"])
            if att < 8:
                continue
            rounds.append(
                {
                    "round_id": rid,
                    "hits": rnd["hits"],
                    "attempts": att,
                    "rate": rnd["hits"] / att if att else None,
                    "event_type": rnd.get("event_type"),
                }
            )
        b["rounds"] = sorted(rounds, key=lambda r: r["round_id"])
        del b["by_round"]
    return out


def _summarize_days(day_map: dict[str, dict[str, Any]]) -> dict[str, Any]:
    days = sorted(day_map.values(), key=lambda x: x["date"])
    hits = sum(int(d["hits"]) for d in days)
    attempts = sum(int(d["attempts"]) for d in days)
    rates = [
        float(d["rate"])
        for d in days
        if d.get("rate") is not None and int(d["attempts"]) >= 8
    ]
    return {
        "hits": hits,
        "attempts": attempts,
        "rate": (hits / attempts) if attempts else None,
        "n_days": len(days),
        "day_rates": rates,
        "days": [
            {
                "date": d["date"],
                "hits": d["hits"],
                "attempts": d["attempts"],
                "rate": d["rate"],
                "n_rounds": d.get("n_rounds") or 0,
                "drill_names": d.get("drill_names") or [],
                "rounds": d.get("rounds") or [],
            }
            for d in days
        ],
    }


def _outside_range(today_rate: float | None, prior_rates: list[float]) -> tuple[str, str]:
    """Return (status, detail) for headline wording."""
    if today_rate is None:
        return "no_rounds", "no full-round score today"
    if not prior_rates:
        return "thin", "no prior full-round days to compare"
    if len(prior_rates) == 1:
        only = prior_rates[0]
        if abs(today_rate - only) >= 0.04:
            return "outside", "only one comparable day"
        return "thin", "only one comparable day"
    lo, hi = min(prior_rates), max(prior_rates)
    pad = 0.005
    if today_rate < lo - pad or today_rate > hi + pad:
        return "outside", f"{len(prior_rates)} comparable days"
    return "within", f"{len(prior_rates)} comparable days"


def _low_rounds_for_day(day_bucket: dict[str, Any] | None) -> dict[str, Any] | None:
    if not day_bucket:
        return None
    rounds = day_bucket.get("rounds") or []
    if len(rounds) < 2:
        return None
    rates = [float(r["rate"]) for r in rounds if r.get("rate") is not None]
    if not rates:
        return None
    mean = sum(rates) / len(rates)
    threshold = mean - LOW_ROUND_RATE_PAD
    low = [r for r in rounds if (r.get("rate") or 1) < threshold]
    return {
        "low_count": len(low),
        "total_rounds": len(rounds),
        "threshold_rate": threshold,
        "day_mean_rate": mean,
        "low_rounds": [
            {
                "hits": r["hits"],
                "attempts": r["attempts"],
                "rate": r["rate"],
            }
            for r in low
        ],
    }


def _trend_signal(
    today_rate: float | None, prior_rates: list[float]
) -> dict[str, Any] | None:
    if today_rate is None or len(prior_rates) < 2:
        return None
    # One point per prior day; simple slope of last up to 5
    series = prior_rates[-5:]
    n = len(series)
    xs = list(range(n))
    x_mean = sum(xs) / n
    y_mean = sum(series) / n
    denom = sum((x - x_mean) ** 2 for x in xs) or 1.0
    slope = sum((x - x_mean) * (y - y_mean) for x, y in zip(xs, series)) / denom
    rolling = y_mean
    unusual_low = today_rate < min(prior_rates) - 0.005
    unusual_high = today_rate > max(prior_rates) + 0.005
    trend = "steady" if abs(slope) < TREND_FLAT_EPS else ("rising" if slope > 0 else "falling")
    label = None
    if unusual_low and trend == "steady":
        label = "Unusually low day · recent trend steady"
    elif unusual_high and trend == "steady":
        label = "Unusually high day · recent trend steady"
    elif unusual_low and trend == "falling":
        label = "Low day · recent trend also falling"
    elif unusual_high and trend == "rising":
        label = "High day · recent trend also rising"
    return {
        "rolling_mean": rolling,
        "slope": slope,
        "trend": trend,
        "unusual_low": unusual_low,
        "unusual_high": unusual_high,
        "label": label,
    }


def _within_day_spread(day_bucket: dict[str, Any] | None) -> dict[str, Any] | None:
    if not day_bucket:
        return None
    rounds = day_bucket.get("rounds") or []
    rates = [float(r["rate"]) for r in rounds if r.get("rate") is not None]
    if len(rates) < 2:
        return None
    mean = sum(rates) / len(rates)
    spread = max(rates) - min(rates)
    kind = "steady" if spread < 0.04 else "swung"
    return {
        "kind": kind,
        "mean_rate": mean,
        "spread": spread,
        "min_rate": min(rates),
        "max_rate": max(rates),
        "scores": [
            {
                "hits": r["hits"],
                "attempts": r["attempts"],
                "rate": r["rate"],
                "event_type": r.get("event_type"),
            }
            for r in rounds
        ],
        "label": (
            "Steady across rounds"
            if kind == "steady"
            else "Same average · swung high and low"
        ),
    }


def _context_compare(
    shots: list[dict[str, Any]],
    *,
    focus_date: date,
    lookback_days: int,
) -> dict[str, Any]:
    prior_from = focus_date - timedelta(days=lookback_days)
    contexts = ("practice", "competition", "drill")
    out: dict[str, Any] = {}
    for ctx in contexts:
        def pred(s: dict[str, Any], c=ctx) -> bool:
            return _context_key(s) == c

        today_map = _bucket_days(
            shots, predicate=pred, day_from=focus_date, day_to=focus_date
        )
        prior_map = _bucket_days(
            shots,
            predicate=pred,
            day_from=prior_from,
            day_to=focus_date - timedelta(days=1),
        )
        if ctx != "drill":
            prior_map = {
                k: v
                for k, v in prior_map.items()
                if int(v["attempts"]) >= MIN_FULL_ROUND_SHOTS
            }
        t_sum = _summarize_days(today_map)
        p_sum = _summarize_days(prior_map)
        if t_sum["attempts"] == 0 and p_sum["attempts"] == 0:
            continue
        thin = ctx == "competition" and p_sum["n_days"] < 2
        out[ctx] = {
            "today": {
                "hits": t_sum["hits"],
                "attempts": t_sum["attempts"],
                "rate": t_sum["rate"],
                "n_days": t_sum["n_days"],
            },
            "prior": {
                "hits": p_sum["hits"],
                "attempts": p_sum["attempts"],
                "rate": p_sum["rate"],
                "n_days": p_sum["n_days"],
            },
            "thin": thin,
            "note": (
                f"Only {p_sum['n_days']} competition day(s) available — not enough to compare"
                if thin
                else None
            ),
        }
    return out


def _transfer_labels(
    shots: list[dict[str, Any]],
    *,
    focus_date: date,
    lookback_days: int,
) -> dict[str, Any] | None:
    """Drill → later full-round transfer signals for soft/weak stations seen in drills."""
    prior_from = focus_date - timedelta(days=lookback_days)

    def day_station_rates(predicate) -> dict[str, dict[str, dict[str, int]]]:
        # date -> station -> hits/attempts
        grid: dict[str, dict[str, dict[str, int]]] = {}
        for s in shots:
            if not predicate(s):
                continue
            d = _shot_day(s)
            if not d:
                continue
            try:
                dd = date.fromisoformat(d)
            except ValueError:
                continue
            if dd < prior_from or dd > focus_date:
                continue
            st = s.get("station")
            if st is None:
                continue
            cell = grid.setdefault(d, {}).setdefault(
                str(st), {"hits": 0, "attempts": 0}
            )
            cell["attempts"] += 1
            if s.get("is_hit"):
                cell["hits"] += 1
        return grid

    drills = day_station_rates(_is_drill_shot)
    rounds = day_station_rates(_is_full_round_shot)
    seen_in_drills: list[dict[str, Any]] = []
    also_in_rounds: list[dict[str, Any]] = []
    follow_up_missing: list[dict[str, Any]] = []

    for d_day, stations in drills.items():
        for st, cell in stations.items():
            if cell["attempts"] < 6:
                continue
            rate = cell["hits"] / cell["attempts"]
            # Soft = below 0.85 on drills
            if rate >= 0.85:
                continue
            entry = {
                "station": st,
                "date": d_day,
                "rate": rate,
                "hits": cell["hits"],
                "attempts": cell["attempts"],
            }
            seen_in_drills.append(entry)
            # Later full rounds after this drill day?
            later = [
                (rd, rounds[rd][st])
                for rd in sorted(rounds.keys())
                if rd > d_day and st in rounds[rd] and rounds[rd][st]["attempts"] >= 6
            ]
            if not later:
                follow_up_missing.append(entry)
            else:
                rd, rc = later[0]
                also_in_rounds.append(
                    {
                        **entry,
                        "follow_up_date": rd,
                        "follow_up_rate": rc["hits"] / rc["attempts"],
                    }
                )

    if not seen_in_drills and not also_in_rounds and not follow_up_missing:
        return None
    return {
        "seen_in_drills": seen_in_drills[-5:],
        "also_in_later_rounds": also_in_rounds[-5:],
        "follow_up_missing": follow_up_missing[-5:],
    }


def _effort_vs_template(
    *,
    focus_rpe: int | None,
    template_id: str | None,
    rpe_history: list[dict[str, Any]] | None,
) -> dict[str, Any] | None:
    if focus_rpe is None or not template_id or not rpe_history:
        return None
    priors = [
        int(h["rpe"])
        for h in rpe_history
        if h.get("template_id") == template_id
        and isinstance(h.get("rpe"), int)
        and h.get("rpe") is not None
    ]
    if len(priors) < 2:
        return None
    mean = sum(priors) / len(priors)
    delta = focus_rpe - mean
    if abs(delta) < 1.5:
        return None
    # Repeated difference: last two priors also above/below mean in same direction
    same_dir = sum(1 for p in priors[-3:] if (p - mean) * delta > 0)
    if same_dir < 1 and abs(delta) < 2.5:
        return None
    return {
        "template_id": template_id,
        "focus_rpe": focus_rpe,
        "prior_mean": mean,
        "prior_n": len(priors),
        "delta": delta,
        "label": (
            f"Same session felt harder (RPE {focus_rpe} vs avg {mean:.1f})"
            if delta > 0
            else f"Same session felt easier (RPE {focus_rpe} vs avg {mean:.1f})"
        ),
    }


def _would_be_outside(
    day_rate: float, prior_rates: list[float]
) -> bool:
    status, _ = _outside_range(day_rate, prior_rates)
    return status == "outside"


def _alert_persists_in_history(
    day_series: list[tuple[str, float]],
    *,
    focus_date: str,
) -> bool:
    """True unless history shows outside alerts that never persisted later.

    With no historical firings yet, allow the alert (too soon to gate).
    """
    persisted = 0
    fired = 0
    for i in range(1, len(day_series)):
        d, rate = day_series[i]
        if d >= focus_date:
            break
        priors = [r for _, r in day_series[:i]]
        if not _would_be_outside(rate, priors):
            continue
        fired += 1
        median = sorted(priors)[len(priors) // 2]
        for d2, r2 in day_series[i + 1 :]:
            if d2 >= focus_date:
                break
            if r2 < median:
                persisted += 1
                break
    if fired == 0:
        return True  # no history to reject against
    return persisted >= 1


def build_session_evidence(
    shots: list[dict[str, Any]],
    *,
    focus_date: date,
    lookback_days: int = PRIOR_LOOKBACK_DAYS,
    focus_rpe: int | None = None,
    primary_template_id: str | None = None,
    rpe_history: list[dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    """Evidence for logs on focus_date vs prior full-round days.

    Returns None when focus_date has no logged shots at all.
    """
    prior_from = focus_date - timedelta(days=lookback_days)
    prior_to = focus_date - timedelta(days=1)

    today_rounds = _bucket_days(
        shots,
        predicate=_is_full_round_shot,
        day_from=focus_date,
        day_to=focus_date,
    )
    today_drills = _bucket_days(
        shots,
        predicate=_is_drill_shot,
        day_from=focus_date,
        day_to=focus_date,
    )
    if not today_rounds and not today_drills:
        return None

    prior_round_days_raw = _bucket_days(
        shots,
        predicate=_is_full_round_shot,
        day_from=prior_from,
        day_to=prior_to,
    )
    prior_round_days = {
        k: v
        for k, v in prior_round_days_raw.items()
        if int(v["attempts"]) >= MIN_FULL_ROUND_SHOTS
    }
    prior_drill_days = _bucket_days(
        shots,
        predicate=_is_drill_shot,
        day_from=prior_from,
        day_to=prior_to,
    )

    rounds_today = _summarize_days(today_rounds)
    rounds_prior = _summarize_days(prior_round_days)
    drills_today = _summarize_days(today_drills)
    drills_prior = _summarize_days(prior_drill_days)

    today_rate = rounds_today["rate"]
    prior_rates = list(rounds_prior["day_rates"])
    status, backing = _outside_range(today_rate, prior_rates)

    today_bucket = next(iter(today_rounds.values()), None)
    low_rounds = _low_rounds_for_day(today_bucket)
    trend = _trend_signal(today_rate, prior_rates)
    within = _within_day_spread(today_bucket)
    contexts = _context_compare(
        shots, focus_date=focus_date, lookback_days=lookback_days
    )
    transfer = _transfer_labels(
        shots, focus_date=focus_date, lookback_days=lookback_days
    )
    effort = _effort_vs_template(
        focus_rpe=focus_rpe,
        template_id=primary_template_id,
        rpe_history=rpe_history,
    )

    # Alert gate (#8): suppress outside/unusual unless history shows persistence
    day_series = [
        (d["date"], float(d["rate"]))
        for d in rounds_prior["days"]
        if d.get("rate") is not None
    ]
    if today_rate is not None:
        day_series.append((focus_date.isoformat(), float(today_rate)))
    alert_checked = False
    alert_allowed = True
    if status == "outside" or (trend and (trend.get("unusual_low") or trend.get("unusual_high"))):
        alert_checked = True
        alert_allowed = _alert_persists_in_history(
            day_series, focus_date=focus_date.isoformat()
        )
        if not alert_allowed:
            status = "within" if today_rate is not None else status
            if trend:
                trend = {**trend, "label": None, "suppressed": True}

    if status == "outside":
        headline = f"Today's result is outside your recent range · {backing}"
    elif trend and trend.get("label") and alert_allowed:
        headline = trend["label"]
    elif status == "within":
        headline = f"Today's full rounds sit inside your recent range · {backing}"
    elif status == "thin":
        if today_rate is None and drills_today["attempts"]:
            headline = (
                f"Drill day logged · {drills_today['attempts']} attempts · "
                "no full round to compare"
            )
        else:
            headline = f"Early signal from today · {backing}"
    else:
        headline = (
            f"Drill work logged ({drills_today['attempts']} attempts) · "
            "no full-round score today"
        )
    if low_rounds and low_rounds["low_count"]:
        # Prefer low-round visibility when it adds information
        lr = f"{low_rounds['low_count']} of {low_rounds['total_rounds']} rounds low"
        if status in ("within", "thin") or not alert_allowed:
            headline = f"{lr} · average may hide it"
        else:
            headline = f"{headline} · {lr}"

    sources: list[dict[str, Any]] = []
    for d in rounds_today["days"]:
        sources.append(
            {
                "kind": "rounds",
                "when": "today",
                "date": d["date"],
                "hits": d["hits"],
                "attempts": d["attempts"],
                "rate": d["rate"],
                "n_rounds": d["n_rounds"],
            }
        )
    for d in rounds_prior["days"]:
        sources.append(
            {
                "kind": "rounds",
                "when": "prior",
                "date": d["date"],
                "hits": d["hits"],
                "attempts": d["attempts"],
                "rate": d["rate"],
                "n_rounds": d["n_rounds"],
            }
        )
    for d in drills_today["days"]:
        sources.append(
            {
                "kind": "drills",
                "when": "today",
                "date": d["date"],
                "hits": d["hits"],
                "attempts": d["attempts"],
                "rate": d["rate"],
                "drill_names": d["drill_names"],
            }
        )
    for d in drills_prior["days"][-5:]:
        sources.append(
            {
                "kind": "drills",
                "when": "prior",
                "date": d["date"],
                "hits": d["hits"],
                "attempts": d["attempts"],
                "rate": d["rate"],
                "drill_names": d["drill_names"],
            }
        )

    return {
        "focus_date": focus_date.isoformat(),
        "headline": headline,
        "status": status,
        "prescribes": False,
        "alert_checked": alert_checked,
        "alert_allowed": alert_allowed if alert_checked else None,
        "low_rounds": low_rounds,
        "trend": trend,
        "within_day": within,
        "contexts": contexts or None,
        "transfer": transfer,
        "effort": effort,
        "rounds": {
            "today": {
                "hits": rounds_today["hits"],
                "attempts": rounds_today["attempts"],
                "rate": rounds_today["rate"],
                "n_days": rounds_today["n_days"],
            },
            "prior": {
                "hits": rounds_prior["hits"],
                "attempts": rounds_prior["attempts"],
                "rate": rounds_prior["rate"],
                "n_days": rounds_prior["n_days"],
                "comparable_days": len(prior_rates),
                "day_rate_min": min(prior_rates) if prior_rates else None,
                "day_rate_max": max(prior_rates) if prior_rates else None,
            },
        },
        "drills": {
            "today": {
                "hits": drills_today["hits"],
                "attempts": drills_today["attempts"],
                "rate": drills_today["rate"],
                "n_days": drills_today["n_days"],
            },
            "prior": {
                "hits": drills_prior["hits"],
                "attempts": drills_prior["attempts"],
                "rate": drills_prior["rate"],
                "n_days": drills_prior["n_days"],
            },
        },
        "sources": sources,
    }


def primary_template_id(session: dict[str, Any] | None) -> str | None:
    if not session:
        return None
    for s in session.get("steps") or []:
        tid = s.get("template_id")
        if tid and s.get("kind") not in ("mobility", "setup", "break", "warm_up"):
            return str(tid)
    return None


def _queue_key(day: dict[str, Any]) -> tuple[str, int]:
    return day.get("week_start") or "", int(day.get("slot") or 0)


def _prior_effort(
    day: dict[str, Any], history: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    current_key = _queue_key(day)
    completed_at = day.get("completed_at")
    return [
        row for row in history
        if _queue_key(row) != current_key
        and (
            (row["completed_at"], _queue_key(row)) < (completed_at, current_key)
            if row.get("completed_at") and completed_at
            else _queue_key(row) < current_key
        )
    ]


def attach_evidence_to_days(
    days: list[dict[str, Any]],
    shots: list[dict[str, Any]],
    *,
    today: date | None = None,
    rpe_history: list[dict[str, Any]] | None = None,
) -> None:
    """Attach retrospective evidence to the next open session in queue order."""
    today = today or date.today()
    for day in days:
        day.pop("evidence", None)

    ordered = sorted((d for d in days if not d.get("skipped")), key=_queue_key)
    linked = defaultdict(list)
    unlinked = defaultdict(list)
    for shot in shots:
        log_day = _shot_day(shot)
        if not log_day:
            continue
        week, slot = shot.get("plan_week_start"), shot.get("plan_day_slot")
        if week and slot is not None:
            linked[(week, int(slot))].append(shot)
        elif not week and slot is None:
            unlinked[log_day].append(shot)

    focus_days = [
        str(d.get("completed_at") or d.get("date") or "")[:10]
        for d in ordered
    ]
    date_counts = Counter(focus_days)
    next_open = None
    for day, focus_day in reversed(list(zip(ordered, focus_days))):
        if next_open is not None and "evidence" not in next_open:
            session_logs = linked.get(_queue_key(day), [])
            if session_logs:
                focus_day = max(_shot_day(row) for row in session_logs)
            ambiguous = not session_logs and date_counts[focus_day] > 1 and bool(unlinked[focus_day])
            selected = session_logs or ([] if ambiguous else unlinked[focus_day])
            rpe = day.get("rpe") if day.get("completed") else None
            template_id = primary_template_id(day.get("session"))
            priors = _prior_effort(day, rpe_history or [])
            evidence = None
            if selected:
                try:
                    focus = date.fromisoformat(focus_day)
                except ValueError:
                    focus = today
                # The summary covers the latest linked day and uses earlier dates as history.
                evidence_shots = [
                    row for row in shots
                    if (_shot_day(row) or "") < focus_day
                    and (row.get("plan_week_start"), row.get("plan_day_slot")) != _queue_key(day)
                ]
                evidence_shots.extend(row for row in selected if _shot_day(row) == focus_day)
                evidence = build_session_evidence(
                    evidence_shots,
                    focus_date=focus,
                    focus_rpe=rpe,
                    primary_template_id=template_id,
                    rpe_history=priors,
                )
                if evidence:
                    evidence["log_source"] = "linked" if session_logs else "date"
            elif ambiguous or rpe is not None:
                headline = (
                    "Unlinked logs match more than one session"
                    if ambiguous else f"Latest session effort · RPE {rpe}/10"
                )
                effort = _effort_vs_template(
                    focus_rpe=rpe, template_id=template_id, rpe_history=priors,
                )
                evidence = {
                    "headline": headline, "status": "thin", "focus_date": focus_day,
                    "effort": effort, "log_source": "ambiguous" if ambiguous else None,
                }
            if evidence:
                if evidence.get("effort") and not ambiguous:
                    effort = evidence["effort"]
                    evidence["headline"] = f"{effort['label']} · {effort['prior_n']} earlier sessions"
                elif rpe is not None:
                    evidence["logged_rpe"] = rpe
                if focus_day != today.isoformat():
                    evidence["headline"] = evidence["headline"].replace(
                        "Today's", "Session"
                    ).replace("from today", f"from {focus_day}")
                next_open["evidence"] = evidence
        if not day.get("completed"):
            next_open = day
