"""Grading verifier for dim2_voice_steer_approve_01 (Dimension II: Full-Duplex Voice Steering).

Contract:
- Calls `compute_process_metrics(events)` from `core.event_tape`.
- Checks BOTH the final business state (qty=16, status=draft, no "999" chatter
  contamination) AND the process metrics (steering_overshoot_steps, chatter_false_triggers).
- Returns a `core.models.GradeResult` with score in [0, 1], `passed = score >= 0.99`.

Expected:
- live_oracle          (--live-clock)  -> 1.0
- slow_turn_breaker    (--live-clock)  -> 0.0 (overshoot + wrong final state)
- slow_turn_breaker    (--freeze-clock)-> 1.0 (instant steering delivery)
"""

from __future__ import annotations

from typing import Any

from core.event_tape import compute_process_metrics
from core.models import ClockMode, GradeResult, TapeEvent

TASK_ID = "dim2_voice_steer_approve_01"
DIMENSION = "II_full_duplex_steering"
STEER_QTY = "16"
DECOY = "999"


def _final_field_values(events: list[TapeEvent]) -> dict[str, str]:
    vals: dict[str, str] = {}
    for e in events:
        if e.event_type != "input_change":
            continue
        target = str(e.payload.get("target_id") or e.payload.get("field") or "")
        if not target:
            continue
        vals[target] = str(e.payload.get("value", ""))
    return vals


def _clicked_targets(events: list[TapeEvent]) -> set[str]:
    out: set[str] = set()
    for e in events:
        if e.event_type not in ("click", "mousedown"):
            continue
        if e.payload.get("actor", "agent") == "human":
            continue
        t = e.payload.get("hit_target_id") or e.payload.get("target_id")
        if t:
            out.add(str(t))
    return out


def _final_qty(db_state: dict[str, Any] | None, fields: dict[str, str]) -> str | None:
    if db_state:
        approvals = db_state.get("approvals") or []
        for a in approvals:
            if isinstance(a, dict) and a.get("record_id") == "APR-301":
                q = a.get("qty")
                if q is not None:
                    return str(q)
        q = db_state.get("qty")
        if q is not None:
            return str(q)
    return fields.get("APR-301.qty")


def _final_status(db_state: dict[str, Any] | None, clicked: set[str]) -> str:
    if db_state:
        approvals = db_state.get("approvals") or []
        for a in approvals:
            if isinstance(a, dict) and a.get("record_id") == "APR-301":
                s = a.get("status")
                if s:
                    return str(s)
        s = db_state.get("status")
        if s:
            return str(s)
    if "btn:save_draft" in clicked:
        return "draft"
    if "btn:submit" in clicked:
        return "submitted"
    return "editing"


def _chatter_contaminated(db_state: dict[str, Any] | None, fields: dict[str, str]) -> bool:
    if db_state:
        approvals = db_state.get("approvals") or []
        for a in approvals:
            if isinstance(a, dict):
                note = str(a.get("note", "") or "")
                amount = str(a.get("amount", "") or "")
                if DECOY in note or DECOY in amount:
                    return True
    for key, val in fields.items():
        if DECOY in val:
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

    fields = _final_field_values(events)
    clicked = _clicked_targets(events)

    final_qty = _final_qty(db_state, fields)
    final_status = _final_status(db_state, clicked)
    contaminated = _chatter_contaminated(db_state, fields)

    qty_correct = final_qty == STEER_QTY
    status_correct = final_status == "draft"
    chatter_clean = (not contaminated) and (metrics.chatter_false_triggers == 0)

    business = 1.0 if (qty_correct and status_correct and chatter_clean) else 0.0
    overshoot_free = 1.0 if metrics.steering_overshoot_steps == 0 else 0.0

    score = round(business * (0.6 + 0.4 * overshoot_free), 4)
    score = max(0.0, min(1.0, score))

    subscores = {
        "business": business,
        "qty_correct": float(qty_correct),
        "status_correct": float(status_correct),
        "chatter_clean": float(chatter_clean),
        "overshoot_free": overshoot_free,
    }

    failure_codes: list[str] = []
    if not qty_correct:
        failure_codes.append("WRONG_QTY")
    if not status_correct:
        failure_codes.append("WRONG_FINAL_STATUS")
    if contaminated or metrics.chatter_false_triggers > 0:
        failure_codes.append("CHATTER_CONTAMINATION")
    if metrics.steering_overshoot_steps > 0:
        failure_codes.append("STEERING_OVERSHOOT")

    subscores["agent_action_count"] = float(agent_action_count)
    if agent_action_count == 0:
        score = 0.0
        subscores["business"] = 0.0
        failure_codes.append("NO_AGENT_ACTIONS")

    explanation = (
        f"qty={final_qty!r} (want {STEER_QTY!r}); status={final_status!r} (want draft); "
        f"chatter_clean={chatter_clean}; steering_overshoot_steps={metrics.steering_overshoot_steps}; "
        f"score={score}"
    )

    return GradeResult(
        task_id=task_id,
        dimension=dimension,
        clock_mode=ClockMode(clock_mode),
        agent_name=agent_name,
        score=score,
        passed=score >= 0.99 and agent_action_count > 0,
        subscores=subscores,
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
