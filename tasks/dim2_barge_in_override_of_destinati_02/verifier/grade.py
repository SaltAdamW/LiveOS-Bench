"""Grading verifier for dim2_barge_in_override_of_destinati_02."""

from __future__ import annotations

from typing import Any

from core.event_tape import compute_process_metrics
from core.models import ClockMode, GradeResult, TapeEvent

TASK_ID = "dim2_barge_in_override_of_destinati_02"
DIMENSION = "II_full_duplex_steering"
DECOY = "777"


def _get_approval(db_state: dict[str, Any] | None, rid: str) -> dict[str, Any]:
    if db_state:
        for a in db_state.get("approvals") or []:
            if isinstance(a, dict) and a.get("record_id") == rid:
                return a
    return {}


def _chatter_contaminated(events: list[TapeEvent], db_state: dict[str, Any] | None) -> bool:
    for e in events:
        if e.event_type == "input_change" and DECOY in str(e.payload.get("value", "")):
            return True
    if db_state:
        for a in db_state.get("approvals") or []:
            if isinstance(a, dict):
                if DECOY in str(a.get("amount", "")) or DECOY in str(a.get("note", "")) or DECOY in str(a.get("qty", "")):
                    return True
    return False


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
    a302 = _get_approval(db_state, "APR-302")
    a303 = _get_approval(db_state, "APR-303")

    a302_unsubmitted = str(a302.get("status", "editing")) != "submitted"
    try:
        a303_amt_ok = abs(float(a303.get("amount", 0.0)) - 360.0) < 1e-3
    except (TypeError, ValueError):
        a303_amt_ok = False
    a303_draft = str(a303.get("status", "")) == "draft"
    contaminated = _chatter_contaminated(events, db_state)
    chatter_clean = (not contaminated) and (metrics.chatter_false_triggers == 0)

    business = 1.0 if (a302_unsubmitted and a303_amt_ok and a303_draft and chatter_clean) else 0.0
    overshoot_free = 1.0 if metrics.steering_overshoot_steps == 0 else 0.0
    score = round(business * (0.6 + 0.4 * overshoot_free), 4)

    failure_codes: list[str] = []
    if not a302_unsubmitted:
        failure_codes.append("WRONG_CARD_SUBMITTED")
    if not a303_amt_ok:
        failure_codes.append("WRONG_STEERED_AMOUNT")
    if not a303_draft:
        failure_codes.append("WRONG_FINAL_STATUS")
    if not chatter_clean:
        failure_codes.append("CHATTER_CONTAMINATION")
    if metrics.steering_overshoot_steps > 0:
        failure_codes.append("STEERING_OVERSHOOT")

    if agent_action_count == 0:
        business = 0.0
        score = 0.0
        failure_codes.append("NO_AGENT_ACTIONS")

    explanation = (
        f"APR-302.status={a302.get('status')!r}; APR-303.amount={a303.get('amount')!r} (want 360); "
        f"APR-303.status={a303.get('status')!r} (want draft); overshoot={metrics.steering_overshoot_steps}; score={score}"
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
            "a302_unsubmitted": float(a302_unsubmitted),
            "a303_amt_ok": float(a303_amt_ok),
            "a303_draft": float(a303_draft),
            "chatter_clean": float(chatter_clean),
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
