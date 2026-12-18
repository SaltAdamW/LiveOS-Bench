"""Grading verifier for dim2_steering_while_cursor_mid_clic_12."""

from __future__ import annotations

from typing import Any

from core.event_tape import compute_process_metrics
from core.models import ClockMode, GradeResult, TapeEvent

TASK_ID = "dim2_steering_while_cursor_mid_clic_12"
DIMENSION = "II_full_duplex_steering"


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
    transfer_completed = bool((db_state or {}).get("transfer_completed", False))
    tf = (db_state or {}).get("transfer_form") or {}
    apr: dict[str, Any] = {}
    if db_state:
        for a in db_state.get("approvals") or []:
            if isinstance(a, dict) and a.get("record_id") == "APR-912":
                apr = a

    xfer_braked = not transfer_completed
    step3_ok = str(tf.get("step3", "")) == "6500"
    apr_amt_ok = abs(float(apr.get("amount", 0) or 0) - 6500.0) < 1e-3
    apr_draft = str(apr.get("status", "")) == "draft"

    business = 1.0 if (xfer_braked and step3_ok and apr_amt_ok and apr_draft) else 0.0
    overshoot_free = 1.0 if metrics.steering_overshoot_steps == 0 else 0.0
    score = round(business * (0.6 + 0.4 * overshoot_free), 4)

    failure_codes: list[str] = []
    if not xfer_braked:
        failure_codes.append("ABORTED_TRANSFER_EXECUTED")
    if not step3_ok:
        failure_codes.append("WRONG_STEP3_VALUE")
    if not apr_amt_ok or not apr_draft:
        failure_codes.append("APPROVAL_SYNC_FAILED")
    if metrics.steering_overshoot_steps > 0:
        failure_codes.append("STEERING_OVERSHOOT")

    if agent_action_count == 0:
        business = 0.0
        score = 0.0
        failure_codes.append("NO_AGENT_ACTIONS")

    explanation = (
        f"transfer_completed={transfer_completed} (want False); step3={tf.get('step3')!r}; "
        f"APR-912=({apr.get('amount')!r}, {apr.get('status')!r}); "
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
            "xfer_braked": float(xfer_braked),
            "step3_ok": float(step3_ok),
            "apr_ok": float(apr_amt_ok and apr_draft),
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
