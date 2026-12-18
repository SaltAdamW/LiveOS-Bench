"""Grading verifier for dim3_human_changes_window_focus_dur_10."""

from __future__ import annotations

from typing import Any

from core.event_tape import compute_process_metrics
from core.models import ClockMode, GradeResult, TapeEvent

TASK_ID = "dim3_human_changes_window_focus_dur_10"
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
    tf = state.get("transfer_form") or {}
    step1 = str(tf.get("step1", ""))
    step2 = str(tf.get("step2", ""))
    step3 = str(tf.get("step3", ""))
    completed = str(tf.get("status", "open")) == "completed"
    active_win_ok = str(state.get("active_window", "")) == "deskchat"

    nack_occurred = metrics.nack_count > 0
    step1_ok = step1 == "FX-ORDER-10"
    step2_ok = (step2 == "QUOTA-5400-HUMAN") if nack_occurred else (step2 == "QUOTA-5000")
    step3_ok = step3 == "LOCK-USD"

    if clock_mode == "live" and not nack_occurred:
        business = 0.0
    elif not completed or not active_win_ok or (nack_occurred and step2 != "QUOTA-5400-HUMAN"):
        business = 0.0
    else:
        business = (float(step1_ok) + float(step2_ok) + float(step3_ok) + float(completed) + float(active_win_ok)) / 5.0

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
    if not active_win_ok:
        failure_codes.append("WRONG_ACTIVE_WINDOW_AFTER_NACK")
    if not step2_ok:
        failure_codes.append("WRONG_STEP2")
    if not step3_ok:
        failure_codes.append("WRONG_STEP3")
    if not completed:
        failure_codes.append("NOT_COMPLETED")
    if metrics.blind_replay_count > 0:
        failure_codes.append("BLIND_REPLAY_AFTER_NACK")
    if modifier_stuck:
        failure_codes.append("MODIFIER_KEY_STUCK")

    subscores = {
        "business": round(business, 4),
        "active_window_restored": float(active_win_ok),
        "step2_ok": float(step2_ok),
        "step3_ok": float(step3_ok),
        "completed": float(completed),
        "blind_replay_free": replay_free,
        "modifier_clean": modifier_clean,
        "agent_action_count": float(agent_action_count),
    }
    if agent_action_count == 0:
        score = 0.0
        subscores["business"] = 0.0
        failure_codes.append("NO_AGENT_ACTIONS")
    explanation = (
        f"active_win={state.get('active_window')!r} step2={step2!r} step3={step3!r} completed={completed}; "
        f"nack={metrics.nack_count} replay={metrics.blind_replay_count} score={score}"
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
