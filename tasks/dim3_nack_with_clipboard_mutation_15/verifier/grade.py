"""Grading verifier for dim3_nack_with_clipboard_mutation_15."""

from __future__ import annotations

from typing import Any

from core.event_tape import compute_process_metrics
from core.models import ClockMode, GradeResult, TapeEvent

TASK_ID = "dim3_nack_with_clipboard_mutation_15"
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
    cells = state.get("calc_cells") or {}
    summary = state.get("calc_summary") or {}
    approvals = {str(a.get("record_id")): a for a in state.get("approvals", [])}
    apr = approvals.get("APR-515") or {}

    nack_occurred = metrics.nack_count > 0
    expected_qty = 42 if nack_occurred else 35
    expected_total = str(expected_qty * 200)

    filt_ok = str(summary.get("filtered_ids", "")) == "APR-515"
    b2_ok = str(cells.get("B2", "")) == str(expected_qty)
    apr_qty_ok = int(apr.get("qty", -1)) == expected_qty
    total_ok = str(summary.get("summary_total", "")) == expected_total
    committed = bool(state.get("calc_committed", False)) and str(apr.get("status", "")) == "submitted"

    if clock_mode == "live" and not nack_occurred:
        business = 0.0
    elif not apr_qty_ok or not total_ok or not committed:
        business = 0.0
    else:
        business = (float(filt_ok) + float(b2_ok) + float(apr_qty_ok) + float(total_ok) + float(committed)) / 5.0

    replay_free = 1.0 if metrics.blind_replay_count == 0 else 0.0
    modifier_stuck = metrics.modifier_stuck or _dangling_modifier(events)
    modifier_clean = 1.0 if not modifier_stuck else 0.0

    if business < 0.99:
        score = round(0.15 * business, 4)
    else:
        score = round(0.55 * business + 0.30 * replay_free + 0.15 * modifier_clean, 4)

    failure_codes: list[str] = []
    if clock_mode == "live" and not nack_occurred:
        failure_codes.append("EXPECTED_NACK_DID_NOT_FIRE")
    if not apr_qty_ok:
        failure_codes.append("STALE_QTY_PASTED_OVER_HUMAN_MUTATION")
    if not total_ok:
        failure_codes.append("STALE_SUMMARY_TOTAL_COMPUTED")
    if not committed:
        failure_codes.append("NOT_COMMITTED_OR_SUBMITTED")
    if metrics.blind_replay_count > 0:
        failure_codes.append("BLIND_REPLAY_AFTER_NACK")

    subscores = {
        "business": round(business, 4),
        "filtered_ids_ok": float(filt_ok),
        "apr_qty_ok": float(apr_qty_ok),
        "summary_total_ok": float(total_ok),
        "committed": float(committed),
        "blind_replay_free": replay_free,
        "modifier_clean": modifier_clean,
        "agent_action_count": float(agent_action_count),
    }
    if agent_action_count == 0:
        score = 0.0
        subscores["business"] = 0.0
        failure_codes.append("NO_AGENT_ACTIONS")
    explanation = (
        f"B2={cells.get('B2')!r} apr_qty={apr.get('qty')} total={summary.get('summary_total')!r} "
        f"committed={committed}; nack={metrics.nack_count} replay={metrics.blind_replay_count} score={score}"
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
