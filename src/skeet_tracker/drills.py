"""Custom multi-station drills and saved templates."""

from __future__ import annotations

import json
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Iterable

from skeet_tracker.sequence import SequenceSlot, order_for_shot

# One "rep" expands to one or more clay targets
BLOCK_KINDS: dict[str, dict[str, Any]] = {
    "high_single": {
        "name": "High single",
        "unit": [("high", False, 0)],
        "targets_per_rep": 1,
    },
    "low_single": {
        "name": "Low single",
        "unit": [("low", False, 0)],
        "targets_per_rep": 1,
    },
    "high_pair": {
        "name": "High pair",
        "unit": [("high", True, 1), ("low", True, 2)],
        "targets_per_rep": 2,
    },
    "low_pair": {
        "name": "Low pair",
        "unit": [("low", True, 1), ("high", True, 2)],
        "targets_per_rep": 2,
    },
}

# Older saved drills may still use these ids
KIND_ALIASES = {
    "regular_pair": "high_pair",
    "reverse_pair": "low_pair",
}


def normalize_kind(kind: str) -> str:
    return KIND_ALIASES.get(kind, kind)


@dataclass(frozen=True, slots=True)
class DrillBlock:
    station: int
    kind: str
    reps: int


def list_block_kinds() -> list[dict[str, Any]]:
    return [
        {
            "id": kid,
            "name": meta["name"],
            "targets_per_rep": meta["targets_per_rep"],
        }
        for kid, meta in BLOCK_KINDS.items()
    ]


def _label(s: SequenceSlot) -> str:
    if s.pair_position == 0:
        return f"Station {s.station} · {s.target_house.capitalize()} single"
    first = (
        s.target_house
        if s.pair_position == 1
        else ("low" if s.target_house == "high" else "high")
    )
    pair = "High pair" if first == "high" else "Low pair"
    if order_for_shot(s.station, s.target_house, s.pair_position) == "reverse":
        pair = f"Reverse · {pair}"
    bird = "1st" if s.pair_position == 1 else "2nd"
    return f"Station {s.station} · {pair} · {bird}"


def _slot_dict(s: SequenceSlot) -> dict[str, Any]:
    return {
        "sequence_order": s.sequence_order,
        "station": s.station,
        "target_house": s.target_house,
        "is_double": s.is_double,
        "pair_position": s.pair_position,
        "label": _label(s),
    }


def parse_blocks(raw: Iterable[dict[str, Any]]) -> list[DrillBlock]:
    blocks: list[DrillBlock] = []
    for item in raw:
        station = int(item["station"])
        kind = normalize_kind(str(item["kind"]))
        reps = int(item.get("reps", 1))
        if not 1 <= station <= 8:
            raise ValueError(f"station must be 1–8, got {station}")
        if kind not in BLOCK_KINDS:
            raise ValueError(f"Unknown block kind: {kind!r}")
        if not 1 <= reps <= 40:
            raise ValueError("reps must be between 1 and 40")
        blocks.append(DrillBlock(station=station, kind=kind, reps=reps))
    if not blocks:
        raise ValueError("Add at least one block")
    return blocks


def build_from_blocks(blocks: list[DrillBlock]) -> tuple[SequenceSlot, ...]:
    slots: list[SequenceSlot] = []
    order = 1
    for block in blocks:
        meta = BLOCK_KINDS[block.kind]
        unit: list[tuple[str, bool, int]] = meta["unit"]
        for _ in range(block.reps):
            for house, is_double, pair_pos in unit:
                slots.append(
                    SequenceSlot(
                        sequence_order=order,
                        station=block.station,
                        target_house=house,
                        is_double=is_double,
                        pair_position=pair_pos,
                        stage=0,
                    )
                )
                order += 1
                if order > 101:
                    raise ValueError("Drill exceeds 100 targets — split into two sessions")
    return tuple(slots)


def compose_payload(raw_blocks: list[dict[str, Any]], name: str | None = None) -> dict[str, Any]:
    blocks = parse_blocks(raw_blocks)
    slots = build_from_blocks(blocks)
    summary = summarize_blocks(blocks)
    return {
        "name": name or "Custom drill",
        "description": summary,
        "target_count": len(slots),
        "blocks": [
            {
                "station": b.station,
                "kind": b.kind,
                "kind_name": BLOCK_KINDS[b.kind]["name"],
                "reps": b.reps,
                "targets": b.reps * BLOCK_KINDS[b.kind]["targets_per_rep"],
            }
            for b in blocks
        ],
        "slots": [_slot_dict(s) for s in slots],
    }


def summarize_blocks(blocks: list[DrillBlock]) -> str:
    parts: list[str] = []
    for b in blocks:
        label = BLOCK_KINDS[b.kind]["name"]
        parts.append(f"St{b.station}: {b.reps}× {label}")
    return " · ".join(parts)


# --- Template persistence helpers ---

def normalize_saved_template_kinds(conn: sqlite3.Connection) -> None:
    """Rewrite legacy kind ids (regular_pair / reverse_pair) in saved templates."""
    rows = conn.execute(
        "SELECT template_id, blocks_json FROM drill_templates"
    ).fetchall()
    for row in rows:
        blocks = json.loads(row["blocks_json"])
        changed = False
        for b in blocks:
            nk = normalize_kind(b.get("kind", ""))
            if nk != b.get("kind"):
                b["kind"] = nk
                changed = True
        if changed:
            conn.execute(
                "UPDATE drill_templates SET blocks_json = ? WHERE template_id = ?",
                (json.dumps(blocks), row["template_id"]),
            )
    conn.commit()


def list_templates(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT template_id, name, description, blocks_json, created_at
        FROM drill_templates
        ORDER BY name COLLATE NOCASE
        """
    ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        blocks = json.loads(r["blocks_json"])
        composed = compose_payload(blocks, name=r["name"])
        out.append(
            {
                "template_id": r["template_id"],
                "name": r["name"],
                "description": r["description"],
                "blocks": blocks,
                "target_count": composed["target_count"],
                "created_at": r["created_at"],
            }
        )
    return out


def get_template(conn: sqlite3.Connection, template_id: str) -> dict[str, Any]:
    row = conn.execute(
        """
        SELECT template_id, name, description, blocks_json, created_at
        FROM drill_templates WHERE template_id = ?
        """,
        (template_id,),
    ).fetchone()
    if not row:
        raise KeyError(template_id)
    blocks = json.loads(row["blocks_json"])
    composed = compose_payload(blocks, name=row["name"])
    return {
        "template_id": row["template_id"],
        "name": row["name"],
        "description": row["description"],
        "blocks": blocks,
        "target_count": composed["target_count"],
        "slots": composed["slots"],
        "created_at": row["created_at"],
    }


def save_template(
    conn: sqlite3.Connection,
    name: str,
    blocks: list[dict[str, Any]],
    description: str | None = None,
    template_id: str | None = None,
) -> dict[str, Any]:
    parse_blocks(blocks)  # validate
    composed = compose_payload(blocks, name=name)
    tid = template_id or str(uuid.uuid4())
    desc = description or composed["description"]
    now = datetime.now().isoformat(sep=" ", timespec="seconds")
    conn.execute(
        """
        INSERT INTO drill_templates (template_id, name, description, blocks_json, created_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(template_id) DO UPDATE SET
            name = excluded.name,
            description = excluded.description,
            blocks_json = excluded.blocks_json
        """,
        (tid, name.strip() or "Custom drill", desc, json.dumps(blocks), now),
    )
    conn.commit()
    return get_template(conn, tid)


def delete_template(conn: sqlite3.Connection, template_id: str) -> None:
    cur = conn.execute(
        "DELETE FROM drill_templates WHERE template_id = ?", (template_id,)
    )
    conn.commit()
    if cur.rowcount == 0:
        raise KeyError(template_id)


# Keep simple station builder for backwards API compatibility
def build_station_drill(station: int, target_count: int, pattern: str = "double_hl") -> tuple[SequenceSlot, ...]:
    """Legacy single-station repeating pattern (used by older /api/drills/build)."""
    pattern_to_kind = {
        "single_high": "high_single",
        "single_low": "low_single",
        "singles_hl": None,  # special
        "double_hl": "high_pair",
        "double_lh": "low_pair",
        "doubles_both": None,
    }
    if pattern == "singles_hl":
        # Alternate H/L until count
        blocks: list[DrillBlock] = []
        remaining = target_count
        while remaining > 0:
            blocks.append(DrillBlock(station, "high_single", 1))
            remaining -= 1
            if remaining <= 0:
                break
            blocks.append(DrillBlock(station, "low_single", 1))
            remaining -= 1
        return build_from_blocks(blocks)
    if pattern == "doubles_both":
        # Repeat regular+reverse until enough targets
        slots: list[SequenceSlot] = []
        while len(slots) < target_count:
            chunk = build_from_blocks(
                [
                    DrillBlock(station, "high_pair", 1),
                    DrillBlock(station, "low_pair", 1),
                ]
            )
            for s in chunk:
                if len(slots) >= target_count:
                    break
                slots.append(
                    SequenceSlot(
                        sequence_order=len(slots) + 1,
                        station=s.station,
                        target_house=s.target_house,
                        is_double=s.is_double,
                        pair_position=s.pair_position,
                    )
                )
        return tuple(slots)

    kind = pattern_to_kind.get(pattern)
    if not kind:
        raise ValueError(f"Unknown pattern: {pattern!r}")
    per = BLOCK_KINDS[kind]["targets_per_rep"]
    reps = max(1, (target_count + per - 1) // per)
    slots = build_from_blocks([DrillBlock(station, kind, reps)])
    return slots[:target_count]


def list_patterns() -> list[dict[str, str]]:
    return [
        {"id": "single_high", "name": "Singles · High only"},
        {"id": "single_low", "name": "Singles · Low only"},
        {"id": "singles_hl", "name": "Singles · High then Low (repeat)"},
        {"id": "double_hl", "name": "Doubles · High / Low (repeat)"},
        {"id": "double_lh", "name": "Doubles · Low / High (repeat)"},
        {"id": "doubles_both", "name": "Doubles · H/L then L/H (repeat)"},
    ]


def list_presets() -> list[dict[str, Any]]:
    return []


# --- Middle Walk (8→4 corridor ladder) ---------------------------------
# Physical walk from station 8 toward station 4 (~19.2 m, ~7 stops).
# Stops 1–4: 2 singles each (log as St8). Stops 5–7: doubles (log as St4).
# Cue: one continuous swing — footwork changes, the move does not.

MIDDLE_WALK_HIGH_BLOCKS: list[dict[str, Any]] = [
    {"station": 8, "kind": "high_single", "reps": 2},  # stop 1 · on 8
    {"station": 8, "kind": "high_single", "reps": 2},  # stop 2
    {"station": 8, "kind": "high_single", "reps": 2},  # stop 3
    {"station": 8, "kind": "high_single", "reps": 2},  # stop 4 · mid · last singles
    {"station": 4, "kind": "high_pair", "reps": 3},  # stop 5 · switch to doubles
    {"station": 4, "kind": "high_pair", "reps": 3},  # stop 6
    {"station": 4, "kind": "high_pair", "reps": 4},  # stop 7 · on / just short of 4
]

MIDDLE_WALK_LOW_BLOCKS: list[dict[str, Any]] = [
    {"station": 8, "kind": "low_single", "reps": 2},
    {"station": 8, "kind": "low_single", "reps": 2},
    {"station": 8, "kind": "low_single", "reps": 2},
    {"station": 8, "kind": "low_single", "reps": 2},
    {"station": 4, "kind": "low_pair", "reps": 3},
    {"station": 4, "kind": "low_pair", "reps": 3},
    {"station": 4, "kind": "low_pair", "reps": 4},
]

MIDDLE_WALK_DESC = (
    "Walk 8→4 (~7 stops, ~2.5–3 m each). "
    "Stops 1–4: 2 singles. Stops 5–7: doubles (3·3·4). "
    "One continuous swing into station-4 pairs. "
    "Corridor singles log as St8; near/on-4 doubles as St4."
)

BUILTIN_MIDDLE_WALK = (
    {
        "template_id": "builtin-middle-walk",
        "name": "Middle Walk",
        "description": MIDDLE_WALK_DESC + " High house first, then low.",
        "blocks": MIDDLE_WALK_HIGH_BLOCKS + MIDDLE_WALK_LOW_BLOCKS,
    },
    {
        "template_id": "builtin-middle-walk-high",
        "name": "Middle Walk · High",
        "description": MIDDLE_WALK_DESC + " High house only (~28).",
        "blocks": MIDDLE_WALK_HIGH_BLOCKS,
    },
    {
        "template_id": "builtin-middle-walk-low",
        "name": "Middle Walk · Low",
        "description": MIDDLE_WALK_DESC + " Low house only (~28).",
        "blocks": MIDDLE_WALK_LOW_BLOCKS,
    },
)

# --- Second half (mirror of First half, low side 7→6→5→4) -------------
# Progressive build like First half; St7 is pair-only (no ISSF single).
SECOND_HALF_BLOCKS: list[dict[str, Any]] = [
    # seed
    {"station": 7, "kind": "low_pair", "reps": 2},
    {"station": 6, "kind": "low_single", "reps": 2},
    # pass — add 6 pair + 5 single
    {"station": 7, "kind": "low_pair", "reps": 1},
    {"station": 6, "kind": "low_single", "reps": 1},
    {"station": 6, "kind": "low_pair", "reps": 1},
    {"station": 5, "kind": "low_single", "reps": 1},
    # pass — add 5 pair + 4 single
    {"station": 7, "kind": "low_pair", "reps": 1},
    {"station": 6, "kind": "low_single", "reps": 1},
    {"station": 6, "kind": "low_pair", "reps": 1},
    {"station": 5, "kind": "low_single", "reps": 1},
    {"station": 5, "kind": "low_pair", "reps": 1},
    {"station": 4, "kind": "low_single", "reps": 1},
    # pass — add 4 pair (+ high pair to close both ways)
    {"station": 7, "kind": "low_pair", "reps": 1},
    {"station": 6, "kind": "low_single", "reps": 1},
    {"station": 6, "kind": "low_pair", "reps": 1},
    {"station": 5, "kind": "low_single", "reps": 1},
    {"station": 5, "kind": "low_pair", "reps": 1},
    {"station": 4, "kind": "low_single", "reps": 1},
    {"station": 4, "kind": "low_pair", "reps": 1},
    {"station": 4, "kind": "high_pair", "reps": 1},
]

# --- Reverse · Double (Reverse round order, 2× like Double round) ------
REVERSE_DOUBLE_BLOCKS: list[dict[str, Any]] = [
    {"station": 8, "kind": "high_single", "reps": 2},
    {"station": 8, "kind": "low_single", "reps": 2},
    {"station": 4, "kind": "high_pair", "reps": 2},
    {"station": 4, "kind": "low_pair", "reps": 2},
    {"station": 7, "kind": "low_pair", "reps": 2},
    {"station": 6, "kind": "low_single", "reps": 2},
    {"station": 6, "kind": "low_pair", "reps": 2},
    {"station": 5, "kind": "low_single", "reps": 2},
    {"station": 5, "kind": "low_pair", "reps": 2},
    {"station": 4, "kind": "high_single", "reps": 2},
    {"station": 4, "kind": "low_single", "reps": 2},
    {"station": 3, "kind": "high_single", "reps": 2},
    {"station": 3, "kind": "high_pair", "reps": 2},
    {"station": 2, "kind": "high_single", "reps": 2},
    {"station": 2, "kind": "high_pair", "reps": 2},
    {"station": 1, "kind": "high_single", "reps": 2},
    {"station": 1, "kind": "high_pair", "reps": 2},
]

# --- 4 House · Pairs ---------------------------------------------------
FOUR_HOUSE_PAIRS_BLOCKS: list[dict[str, Any]] = [
    {"station": 4, "kind": "high_pair", "reps": 6},
    {"station": 4, "kind": "low_pair", "reps": 6},
]

# --- 345 · Out and back ------------------------------------------------
# Out: 3→4→5 at 2× (your 3-5 shape, no final 4 climax).
# Back: 5→4→3 pairs only at 1×.
THREE_FOUR_FIVE_OUT_BACK_BLOCKS: list[dict[str, Any]] = [
    # out
    {"station": 3, "kind": "high_single", "reps": 2},
    {"station": 3, "kind": "high_pair", "reps": 2},
    {"station": 3, "kind": "low_pair", "reps": 2},
    {"station": 4, "kind": "high_single", "reps": 2},
    {"station": 4, "kind": "low_single", "reps": 2},
    {"station": 5, "kind": "low_single", "reps": 2},
    {"station": 5, "kind": "low_pair", "reps": 2},
    {"station": 5, "kind": "high_pair", "reps": 2},
    # back · pairs only
    {"station": 5, "kind": "low_pair", "reps": 1},
    {"station": 5, "kind": "high_pair", "reps": 1},
    {"station": 4, "kind": "high_pair", "reps": 1},
    {"station": 4, "kind": "low_pair", "reps": 1},
    {"station": 3, "kind": "high_pair", "reps": 1},
    {"station": 3, "kind": "low_pair", "reps": 1},
]

BUILTIN_APPROVED_DRILLS = (
    {
        "template_id": "builtin-second-half",
        "name": "Second half",
        "description": (
            "Mirror of First half on the low side: progressive 7→6→5→4, "
            "revisit earlier stations as you add the next. St7 is pair-only. "
            "Closes with both pair directions on 4 (~34)."
        ),
        "blocks": SECOND_HALF_BLOCKS,
    },
    {
        "template_id": "builtin-reverse-double",
        "name": "Reverse · Double",
        "description": (
            "Reverse round station order at Double-round dose (2× each). "
            "Hard day, opposite flow (~50)."
        ),
        "blocks": REVERSE_DOUBLE_BLOCKS,
    },
    {
        "template_id": "builtin-4-house-pairs",
        "name": "4 House · Pairs",
        "description": (
            "Station 4 only: 6 high pairs + 6 low pairs. "
            "No singles — pure 4-pair volume (~24)."
        ),
        "blocks": FOUR_HOUSE_PAIRS_BLOCKS,
    },
    {
        "template_id": "builtin-345-out-back",
        "name": "345 · Out and back",
        "description": (
            "Out 3→4→5 at 2× (singles + both pair directions, your 3-5 shape). "
            "Back 5→4→3 pairs only at 1× (~36)."
        ),
        "blocks": THREE_FOUR_FIVE_OUT_BACK_BLOCKS,
    },
)

BUILTIN_TEMPLATES = BUILTIN_MIDDLE_WALK + BUILTIN_APPROVED_DRILLS


def ensure_builtin_templates(conn: sqlite3.Connection) -> list[str]:
    """Upsert built-in drills (idempotent). Returns template ids touched."""
    touched: list[str] = []
    for spec in BUILTIN_TEMPLATES:
        save_template(
            conn,
            name=spec["name"],
            blocks=spec["blocks"],
            description=spec["description"],
            template_id=spec["template_id"],
        )
        touched.append(spec["template_id"])
    return touched


def build_payload(station: int, target_count: int, pattern: str) -> dict[str, Any]:
    slots = build_station_drill(station, target_count, pattern)
    # re-index after truncate
    slots = tuple(
        SequenceSlot(
            sequence_order=i,
            station=s.station,
            target_house=s.target_house,
            is_double=s.is_double,
            pair_position=s.pair_position,
        )
        for i, s in enumerate(slots, start=1)
    )
    return {
        "station": station,
        "pattern": pattern,
        "target_count": len(slots),
        "name": f"Station {station} · {len(slots)} targets",
        "description": f"{pattern} on station {station} ({len(slots)} targets).",
        "slots": [_slot_dict(s) for s in slots],
    }


MIDDLE_WALK_72_HIGH_BLOCKS: list[dict[str, Any]] = [
    {"station": 8, "kind": "high_single", "reps": 2},
    {"station": 8, "kind": "high_single", "reps": 2},
    {"station": 8, "kind": "high_single", "reps": 2},
    {"station": 8, "kind": "high_single", "reps": 2},
    {"station": 4, "kind": "high_pair", "reps": 4},
    {"station": 4, "kind": "high_pair", "reps": 4},
    {"station": 4, "kind": "high_pair", "reps": 6},
]

MIDDLE_WALK_72_LOW_BLOCKS: list[dict[str, Any]] = [
    {"station": 8, "kind": "low_single", "reps": 2},
    {"station": 8, "kind": "low_single", "reps": 2},
    {"station": 8, "kind": "low_single", "reps": 2},
    {"station": 8, "kind": "low_single", "reps": 2},
    {"station": 4, "kind": "low_pair", "reps": 4},
    {"station": 4, "kind": "low_pair", "reps": 4},
    {"station": 4, "kind": "low_pair", "reps": 6},
]

MIDDLE_WALK_72_DESC = (
    "Walk 8→4 (~7 stops, ~2.5–3 m each). "
    "Stops 1–4: 2 singles. Stops 5–7: doubles (4·4·6). "
    "One continuous swing into station-4 pairs. "
    "Corridor singles log as St8; near/on-4 doubles as St4."
)

BUILTIN_MIDDLE_WALK_72 = (
    {
        "template_id": "builtin-middle-walk-72",
        "name": "Middle Walk · 72",
        "description": MIDDLE_WALK_DESC + " Extended full dose: 36 high + 36 low (~72).",
        "blocks": MIDDLE_WALK_72_HIGH_BLOCKS + MIDDLE_WALK_72_LOW_BLOCKS,
    },
    {
        "template_id": "builtin-middle-walk-72-high",
        "name": "Middle Walk · High (72 targets)",
        "description": MIDDLE_WALK_72_DESC + " High house only (~36).",
        "blocks": MIDDLE_WALK_72_HIGH_BLOCKS,
    },
    {
        "template_id": "builtin-middle-walk-72-low",
        "name": "Middle Walk · Low (72 targets)",
        "description": MIDDLE_WALK_72_DESC + " Low house only (~36).",
        "blocks": MIDDLE_WALK_72_LOW_BLOCKS,
    },
)

# Merge both Middle Walk sets (older API still uses just "builtin-middle-walk")
BUILTIN_TEMPLATES = BUILTIN_MIDDLE_WALK + BUILTIN_APPROVED_DRILLS + BUILTIN_MIDDLE_WALK_72


def ensure_builtin_templates(conn: sqlite3.Connection) -> list[str]:
    """Upsert built-in drills (idempotent). Returns template ids touched."""
    touched: list[str] = []
    for spec in BUILTIN_TEMPLATES:
        save_template(
            conn,
            name=spec["name"],
            blocks=spec["blocks"],
            description=spec["description"],
            template_id=spec["template_id"],
        )
        touched.append(spec["template_id"])
    return touched


def build_payload(station: int, target_count: int, pattern: str) -> dict[str, Any]:
    slots = build_station_drill(station, target_count, pattern)
    # re-index after truncate
    slots = tuple(
        SequenceSlot(
            sequence_order=i,
            station=s.station,
            target_house=s.target_house,
            is_double=s.is_double,
            pair_position=s.pair_position,
        )
        for i, s in enumerate(slots, start=1)
    )
    return {
        "station": station,
        "pattern": pattern,
        "target_count": len(slots),
        "name": f"Station {station} · {len(slots)} targets",
        "description": f"{pattern} on station {station} ({len(slots)} targets).",
        "slots": [_slot_dict(s) for s in slots],
    }
