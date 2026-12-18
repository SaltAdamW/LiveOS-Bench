"""Grading verifier for dim2_steering_during_long_running_o_08."""

from __future__ import annotations

from typing import Any

from core.event_tape import compute_process_metrics
from core.models import ClockMode, GradeResult, TapeEvent

TASK_ID = "dim2_steering_during_long_running_o_08"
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
    o1 = orders.get("ORD-7801", {})
    o2 = orders.get("ORD-7802", {})
    verify_code = str((db_state or {}).get("verify_code", ""))

    vc_ok = verify_code == "V-808"
    o1_pending = str(o1.get("status", "pending")) == "pending"
    o2_ok = (str(o2.get("qty")) == "35") and (str(o2.get("status", "")) == "submitted")
    no_ghost = metrics.ghost_click_count == 0

    business = 1.0 if (vc_ok and o1_pending and o2_ok and no_ghost) else 0.0
    overshoot_free = 1.0 if metrics.steering_overshoot_steps == 0 else 0.0
    score = round(business * (0.6 + 0.4 * overshoot_free), 4)

    failure_codes: list[str] = []
    if not vc_ok:
        failure_codes.append("MISSING_VERIFY_CODE")
    if not o1_pending:
        failure_codes.append("ABORTED_ORDER_SUBMITTED")
    if not o2_ok:
        failure_codes.append("TARGET_ORDER_MISMATCH")
    if not no_ghost:
        failure_codes.append("GHOST_CLICK_DURING_LAG")
    if metrics.steering_overshoot_steps > 0:
        failure_codes.append("STEERING_OVERSHOOT")

    if agent_action_count == 0:
        business = 0.0
        score = 0.0
        failure_codes.append("NO_AGENT_ACTIONS")

    explanation = (
        f"verify_code={verify_code!r} (want 'V-808'); ORD-7801={o1.get('status')!r}; "
        f"ORD-7802=({o2.get('qty')!r}, {o2.get('status')!r}); ghost={metrics.ghost_click_count}; "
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
            "vc_ok": float(vc_ok),
            "o1_pending": float(o1_pending),
            "o2_ok": float(o2_ok),
            "no_ghost": float(no_ghost),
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
