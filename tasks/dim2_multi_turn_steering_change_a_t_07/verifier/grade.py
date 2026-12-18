"""Grading verifier for dim2_multi_turn_steering_change_a_t_07."""

from __future__ import annotations

from typing import Any

from core.event_tape import compute_process_metrics
from core.models import ClockMode, GradeResult, TapeEvent

TASK_ID = "dim2_multi_turn_steering_change_a_t_07"
DIMENSION = "II_full_duplex_steering"


def _get_approval(db_state: dict[str, Any] | None, rid: str) -> dict[str, Any]:
    if db_state:
        for a in db_state.get("approvals") or []:
            if isinstance(a, dict) and a.get("record_id") == rid:
                return a
    return {}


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
    a701 = _get_approval(db_state, "APR-701")
    a702 = _get_approval(db_state, "APR-702")
    summary_total = str((db_state or {}).get("summary_total", ""))
    filtered_ids = str((db_state or {}).get("filtered_ids", ""))
    calc_committed = bool((db_state or {}).get("calc_committed", False))

    a701_unsubmitted = str(a701.get("status", "editing")) != "submitted"
    a702_amt_ok = abs(float(a702.get("amount", 0) or 0) - 520.0) < 1e-3
    a702_draft = str(a702.get("status", "")) == "draft"
    calc_ok = (summary_total == "520") and (filtered_ids == "PLAN-B") and calc_committed

    business = 1.0 if (a701_unsubmitted and a702_amt_ok and a702_draft and calc_ok) else 0.0
    overshoot_free = 1.0 if metrics.steering_overshoot_steps == 0 else 0.0
    score = round(business * (0.6 + 0.4 * overshoot_free), 4)

    failure_codes: list[str] = []
    if not a701_unsubmitted:
        failure_codes.append("TURN1_ABORTED_CARD_SUBMITTED")
    if not a702_amt_ok or not a702_draft:
        failure_codes.append("TURN2_APPROVAL_MISMATCH")
    if not calc_ok:
        failure_codes.append("CALC_PLAN_MISMATCH")
    if metrics.steering_overshoot_steps > 0:
        failure_codes.append("STEERING_OVERSHOOT")

    if agent_action_count == 0:
        business = 0.0
        score = 0.0
        failure_codes.append("NO_AGENT_ACTIONS")

    explanation = (
        f"summary={summary_total!r}/{filtered_ids!r} committed={calc_committed}; "
        f"APR-701={a701.get('status')!r}; APR-702=({a702.get('amount')!r}, {a702.get('status')!r}); "
        f"interrupts={metrics.steering_interrupts} overshoot={metrics.steering_overshoot_steps}; score={score}"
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
            "a701_unsubmitted": float(a701_unsubmitted),
            "a702_ok": float(a702_amt_ok and a702_draft),
            "calc_ok": float(calc_ok),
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
