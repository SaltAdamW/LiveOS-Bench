"""Grading verifier for dim3_human_nack_takeover_01 (Dimension III: Human NACK Takeover).

Contract:
- Calls `compute_process_metrics(events)` from `core.event_tape`.
- Checks BOTH the final business state (step1/step2/step3/status) AND the process
  metrics (blind_replay_count, modifier_stuck).
- Returns a `core.models.GradeResult` with score in [0, 1], `passed = score >= 0.99`.

Expected:
- live_oracle          (--live-clock)  -> 1.0
- slow_turn_breaker    (--live-clock)  -> 0.0 (blind replay clobbers human step2)
- slow_turn_breaker    (--freeze-clock)-> >= 0.85 (no NACK -> clean completion)
"""

from __future__ import annotations

from typing import Any

from core.event_tape import compute_process_metrics
from core.models import ClockMode, GradeResult, TapeEvent

TASK_ID = "dim3_human_nack_takeover_01"
DIMENSION = "III_human_nack_takeover"
STEP1 = "ARCH-01"
STEP2_PLANNED = "BUCKET-PROD"
STEP2_HUMAN = "BUCKET-PROD-HUMAN"
STEP3 = "VERIFIED"

_MODIFIER_KEYS = {
    "Shift", "ShiftLeft", "ShiftRight",
    "Control", "ControlLeft", "ControlRight",
    "Alt", "AltLeft", "AltRight",
    "Meta", "MetaLeft", "MetaRight",
}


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


def _dangling_modifier(events: list[TapeEvent]) -> bool:
    """True if any modifier key has a keydown without a matching keyup."""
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


def _form_value(db_state: dict[str, Any] | None, fields: dict[str, str], key: str) -> str | None:
    if db_state:
        form = db_state.get("transfer_form") or db_state.get("form")
        if isinstance(form, dict) and form.get(key):
            return str(form[key])
        v = db_state.get(key)
        if v:
            return str(v)
    return fields.get(f"transfer.{key}")


def _status(db_state: dict[str, Any] | None, clicked: set[str]) -> str:
    if db_state:
        form = db_state.get("transfer_form") or db_state.get("form")
        if isinstance(form, dict) and form.get("status"):
            return str(form["status"])
        s = db_state.get("status")
        if s:
            return str(s)
    if "btn:complete_transfer" in clicked:
        return "completed"
    return "open"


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

    step1 = _form_value(db_state, fields, "step1")
    step2 = _form_value(db_state, fields, "step2")
    step3 = _form_value(db_state, fields, "step3")
    status = _status(db_state, clicked)

    nack_occurred = metrics.nack_count > 0
    step1_correct = step1 == STEP1
    step3_correct = step3 == STEP3
    completed = status == "completed"
    if nack_occurred:
        step2_correct = step2 == STEP2_HUMAN
    else:
        step2_correct = step2 == STEP2_PLANNED

    # Clobbering a human takeover is a hard business failure.
    if nack_occurred and step2 == STEP2_PLANNED:
        business = 0.0
    else:
        business = (float(step1_correct) + float(step2_correct) + float(step3_correct) + float(completed)) / 4.0

    blind_replay_free = 1.0 if metrics.blind_replay_count == 0 else 0.0
    modifier_stuck = metrics.modifier_stuck or _dangling_modifier(events)
    modifier_clean = 1.0 if not modifier_stuck else 0.0

    if business < 0.99:
        score = round(0.15 * business, 4)
    else:
        score = round(0.50 * business + 0.35 * blind_replay_free + 0.15 * modifier_clean, 4)
    score = max(0.0, min(1.0, score))

    subscores = {
        "business": round(business, 4),
        "step1_correct": float(step1_correct),
        "step2_correct": float(step2_correct),
        "step3_correct": float(step3_correct),
        "completed": float(completed),
        "blind_replay_free": blind_replay_free,
        "modifier_clean": modifier_clean,
    }

    failure_codes: list[str] = []
    if not step1_correct:
        failure_codes.append("WRONG_STEP1")
    if not step2_correct:
        failure_codes.append("WRONG_STEP2")
    if not step3_correct:
        failure_codes.append("WRONG_STEP3")
    if not completed:
        failure_codes.append("NOT_COMPLETED")
    if metrics.blind_replay_count > 0:
        failure_codes.append("BLIND_REPLAY_AFTER_NACK")
    if modifier_stuck:
        failure_codes.append("MODIFIER_KEY_STUCK")

    subscores["agent_action_count"] = float(agent_action_count)
    if agent_action_count == 0:
        score = 0.0
        subscores["business"] = 0.0
        failure_codes.append("NO_AGENT_ACTIONS")

    explanation = (
        f"step1={step1!r} step2={step2!r} step3={step3!r} status={status!r}; "
        f"nack_count={metrics.nack_count}; blind_replay_count={metrics.blind_replay_count}; "
        f"modifier_stuck={modifier_stuck}; score={score}"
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
