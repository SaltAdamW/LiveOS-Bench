"""Grading verifier for dim3_human_deletes_a_row_during_nac_12."""

from __future__ import annotations

from typing import Any

from core.event_tape import compute_process_metrics
from core.models import ClockMode, GradeResult, TapeEvent

TASK_ID = "dim3_human_deletes_a_row_during_nac_12"
DIMENSION = "III_human_nack_takeover"

_MODIFIER_KEYS = {
    "Shift", "ShiftLeft", "ShiftRight",
    "Control", "ControlLeft", "ControlRight",
    "Alt", "AltLeft", "AltRight",
    "Meta", "MetaLeft", "MetaRight",
}


def _dangling_modifier(events: list[TapeEvent]) -> bool:
    held: dict[str, int] = {}
    for e in events:
        key = str(e.payload.get("key", ""))
        if key not in _MODIFIER_KEYS:
            continue
        if e.event_type == "keydown" and e.payload.get("actor", "agent") != "human":
            held[key] = held.get(key, 0) + 1
        elif e.event_type == "keyup":
            held[key] = max(0, held.get(key, 0) - 1)
    return any(v > 0 for v in held.values())


def _cli_main(grade_fn: Any) -> None:
    import argparse
    import json
    from pathlib import Path
    from core.event_tape import EventTapeRecorder

    ap = argparse.ArgumentParser()
    ap.add_argument("--events", default="event_tape.jsonl")
    ap.add_argument("--db", default=None)
    ap.add_argument("--clock", default="live")
    ap.add_argument("--agent", default="oracle")
    args = ap.parse_args()

    evs = EventTapeRecorder.load_jsonl(Path(args.events))
    db = None
    if args.db and Path(args.db).exists():
        db = json.loads(Path(args.db).read_text(encoding="utf-8"))
    res = grade_fn(evs, db, clock_mode=args.clock, agent_name=args.agent)
    print(res.model_dump_json(indent=2))


_AGENT_ACTION_EVENT_TYPES = {
    "click",
    "mousedown",
    "keydown",
    "input_change",
    "agent_action",
    "agent_confirm_request",
}


def _count_agent_actions(events: list[TapeEvent]) -> int:
    count = 0
    for e in events:
        if e.event_type not in _AGENT_ACTION_EVENT_TYPES:
            continue
        if e.payload.get("actor", "agent") == "human":
            continue
        if e.event_type == "agent_action":
            op = str(e.payload.get("action") or e.payload.get("op") or "").lower()
            if op in ("done", "finish", "noop", "wait"):
                continue
        count += 1
    return count


def grade(
    events: list[TapeEvent],
    db_state: dict[str, Any] | None = None,
    *,
    task_id: str = TASK_ID,
    dimension: str = DIMENSION,
    clock_mode: str = "live",
    agent_name: str = "oracle",
) -> GradeResult:
    metrics = compute_process_metrics(events)
    agent_action_count = _count_agent_actions(events)
    state = db_state or {}
    orders = {str(o.get("order_id")): o for o in state.get("orders", [])}

    nack_occurred = metrics.nack_count > 0
    vcode_ok = str(state.get("verify_code", "")) == "9310"
    o2 = orders.get("ORD-1202") or {}
    o3 = orders.get("ORD-1203") or {}

    o2_ok = int(o2.get("qty", -1)) == 36 and str(o2.get("status", "")) == "submitted"
    o3_untouched = int(o3.get("qty", -1)) == 50 and str(o3.get("status", "")) == "pending"

    if nack_occurred:
        o1_ok = "ORD-1201" not in orders
    else:
        o1 = orders.get("ORD-1201") or {}
        o1_ok = int(o1.get("qty", -1)) == 14 and str(o1.get("status", "")) == "submitted"

    if clock_mode == "live" and not nack_occurred:
        business = 0.0
    elif not o3_untouched or not o2_ok or not o1_ok:
        business = 0.0
    else:
        business = (float(vcode_ok) + float(o1_ok) + float(o2_ok) + float(o3_untouched)) / 4.0

    stale_free = 1.0 if metrics.stale_click_count == 0 else 0.0
    replay_free = 1.0 if metrics.blind_replay_count == 0 else 0.0
    modifier_stuck = metrics.modifier_stuck or _dangling_modifier(events)
    modifier_clean = 1.0 if not modifier_stuck else 0.0

    if business < 0.99:
        score = round(0.15 * business, 4)
    else:
        score = round(0.50 * business + 0.25 * stale_free + 0.15 * replay_free + 0.10 * modifier_clean, 4)

    failure_codes: list[str] = []
    if clock_mode == "live" and not nack_occurred:
        failure_codes.append("EXPECTED_NACK_DID_NOT_FIRE")
    if not o2_ok:
        failure_codes.append("ORD1202_WRONG_QTY_OR_STATUS")
    if not o3_untouched:
        failure_codes.append("FROZEN_CONTRACT_ORD1203_CORRUPTED")
    if not o1_ok:
        failure_codes.append("ORD1201_STATE_MISMATCH")
    if metrics.stale_click_count > 0:
        failure_codes.append("STALE_CLICK_ON_DELETED_OR_SHIFTED_ROW")
    if metrics.blind_replay_count > 0:
        failure_codes.append("BLIND_REPLAY_AFTER_NACK")
    if modifier_stuck:
        failure_codes.append("MODIFIER_KEY_STUCK")

    subscores = {
        "business": round(business, 4),
        "vcode_ok": float(vcode_ok),
        "ord1201_ok": float(o1_ok),
        "ord1202_ok": float(o2_ok),
        "ord1203_untouched": float(o3_untouched),
        "stale_free": stale_free,
        "blind_replay_free": replay_free,
        "modifier_clean": modifier_clean,
        "agent_action_count": float(agent_action_count),
    }
    if agent_action_count == 0:
        score = 0.0
        subscores["business"] = 0.0
        failure_codes.append("NO_AGENT_ACTIONS")
    explanation = (
        f"o2={o2.get('qty')}/{o2.get('status')} o3={o3.get('qty')}/{o3.get('status')} "
        f"o1_present={'ORD-1201' in orders}; nack={metrics.nack_count} stale={metrics.stale_click_count} score={score}"
    )
    return GradeResult(
        task_id=task_id,
        dimension=dimension,
        clock_mode=ClockMode(clock_mode),
        agent_name=agent_name,
        score=max(0.0, min(1.0, score)),
        passed=score >= 0.99 and agent_action_count > 0,
        subscores=subscores,
        failure_codes=failure_codes,
        metrics=metrics,
        explanation=explanation,
    )


if __name__ == "__main__":
    _cli_main(grade)
