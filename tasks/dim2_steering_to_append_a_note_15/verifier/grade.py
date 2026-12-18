"""Grading verifier for dim2_steering_to_append_a_note_15."""

from __future__ import annotations

from typing import Any

from core.event_tape import compute_process_metrics
from core.models import ClockMode, GradeResult, TapeEvent

TASK_ID = "dim2_steering_to_append_a_note_15"
DIMENSION = "II_full_duplex_steering"
DECOY = "FAKE-404"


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
    apr: dict[str, Any] = {}
    if db_state:
        for a in db_state.get("approvals") or []:
            if isinstance(a, dict) and a.get("record_id") == "APR-1215":
                apr = a

    qty_ok = str(apr.get("qty")) == "6"
    note_val = str(apr.get("note", "") or "").strip()
    note_ok = note_val == "URGENT-Q2"
    status_ok = str(apr.get("status", "")) == "draft"
    contaminated = (DECOY in note_val) or any(
        e.event_type == "input_change" and DECOY in str(e.payload.get("value", "")) for e in events
    )
    chatter_clean = (not contaminated) and (metrics.chatter_false_triggers == 0)

    business = 1.0 if (qty_ok and note_ok and status_ok and chatter_clean) else 0.0
    overshoot_free = 1.0 if metrics.steering_overshoot_steps == 0 else 0.0
    score = round(business * (0.6 + 0.4 * overshoot_free), 4)

    failure_codes: list[str] = []
    if not qty_ok:
        failure_codes.append("WRONG_QTY")
    if not note_ok:
        failure_codes.append("MISSING_OR_WRONG_NOTE")
    if not status_ok:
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
        f"qty={apr.get('qty')!r} (want 6); note={note_val!r} (want 'URGENT-Q2'); "
        f"status={apr.get('status')!r} (want draft); overshoot={metrics.steering_overshoot_steps}; score={score}"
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
            "qty_ok": float(qty_ok),
            "note_ok": float(note_ok),
            "status_ok": float(status_ok),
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
