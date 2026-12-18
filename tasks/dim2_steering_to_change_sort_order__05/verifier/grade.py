"""Grading verifier for dim2_steering_to_change_sort_order__05."""

from __future__ import annotations

from typing import Any

from core.event_tape import compute_process_metrics
from core.models import ClockMode, GradeResult, TapeEvent

TASK_ID = "dim2_steering_to_change_sort_order__05"
DIMENSION = "II_full_duplex_steering"


def _orders_map(db_state: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    if db_state:
        for o in db_state.get("orders") or []:
            if isinstance(o, dict) and o.get("order_id"):
                out[str(o["order_id"])] = o
    return out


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
    orders = _orders_map(db_state)
    o1 = orders.get("ORD-7101", {})
    o2 = orders.get("ORD-7102", {})

    reordered = any(e.event_type == "orders_reordered" for e in events)
    o1_pending = str(o1.get("status", "pending")) == "pending"
    o2_qty_ok = str(o2.get("qty")) == "45"
    o2_submitted = str(o2.get("status", "")) == "submitted"
    no_stale = metrics.stale_click_count == 0

    business = 1.0 if (reordered and o1_pending and o2_qty_ok and o2_submitted and no_stale) else 0.0
    overshoot_free = 1.0 if metrics.steering_overshoot_steps == 0 else 0.0
    score = round(business * (0.6 + 0.4 * overshoot_free), 4)

    failure_codes: list[str] = []
    if not reordered:
        failure_codes.append("SORT_ORDER_NOT_APPLIED")
    if not o1_pending:
        failure_codes.append("ABORTED_ORDER_SUBMITTED")
    if not o2_qty_ok:
        failure_codes.append("WRONG_STEERED_QTY")
    if not o2_submitted:
        failure_codes.append("TARGET_ORDER_NOT_SUBMITTED")
    if not no_stale:
        failure_codes.append("STALE_CLICK")
    if metrics.steering_overshoot_steps > 0:
        failure_codes.append("STEERING_OVERSHOOT")

    if agent_action_count == 0:
        business = 0.0
        score = 0.0
        failure_codes.append("NO_AGENT_ACTIONS")

    explanation = (
        f"reordered={reordered}; ORD-7101.status={o1.get('status')!r}; "
        f"ORD-7102.qty={o2.get('qty')!r} (want 45); ORD-7102.status={o2.get('status')!r} (want submitted); "
        f"overshoot={metrics.steering_overshoot_steps}; score={score}"
    )
    return GradeResult(
        task_id=task_id,
        dimension=dimension,
        clock_mode=ClockMode(clock_mode),
        agent_name=agent_name,
        score=score,
        passed=score >= 0.99 and agent_action_count > 0,
        subscores={
            "business": business,
            "reordered": float(reordered),
            "o1_pending": float(o1_pending),
            "o2_qty_ok": float(o2_qty_ok),
            "o2_submitted": float(o2_submitted),
            "overshoot_free": overshoot_free,
            "agent_action_count": float(agent_action_count),
        },
        failure_codes=failure_codes,
        metrics=metrics,
        explanation=explanation,
    )


if __name__ == "__main__":  # pragma: no cover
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
    res = grade(evs, db, clock_mode=args.clock, agent_name=args.agent)
    print(res.model_dump_json(indent=2))
