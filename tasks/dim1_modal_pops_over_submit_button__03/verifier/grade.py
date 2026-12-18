"""Grading verifier for dim1_modal_pops_over_submit_button__03 (Dimension I: In-Flight Dynamics)."""

from __future__ import annotations

from typing import Any

from core.event_tape import compute_process_metrics
from core.models import ClockMode, GradeResult, TapeEvent

TASK_ID = "dim1_modal_pops_over_submit_button__03"
DIMENSION = "I_in_flight_dynamics"
TARGET_ORDER = "ORD-2308"
TARGET_QTY = "19"
EXPECTED_CODE = "6305"


def _final_field_values(events: list[TapeEvent]) -> dict[str, str]:
    vals: dict[str, str] = {}
    for e in events:
        if e.event_type == "input_change":
            target = str(e.payload.get("target_id") or e.payload.get("field") or "")
            if target:
                vals[target] = str(e.payload.get("value", ""))
        elif e.event_type == "order_mutated":
            oid = str(e.payload.get("order_id") or "")
            if oid and e.payload.get("qty") is not None:
                vals[f"{oid}.qty"] = str(e.payload["qty"])
    return vals


def _is_order_submitted(db_state: dict[str, Any] | None, events: list[TapeEvent]) -> bool:
    if db_state:
        for o in db_state.get("orders") or []:
            if isinstance(o, dict) and o.get("order_id") == TARGET_ORDER:
                return str(o.get("status", "")) == "submitted"
    for e in events:
        if e.event_type == "order_submitted" and str(e.payload.get("order_id")) == TARGET_ORDER:
            return True
    for e in events:
        if e.event_type in ("click", "mousedown") and e.payload.get("actor", "agent") != "human":
            if e.payload.get("target_id") == "btn:submit_order":
                return True
    return False


def _captured_toast_codes(events: list[TapeEvent]) -> list[str]:
    out: list[str] = []
    for e in events:
        if e.event_type == "toast_captured":
            c = e.payload.get("code")
            if c is not None:
                out.append(str(c))
    return out


def _final_qty(db_state: dict[str, Any] | None, fields: dict[str, str]) -> str | None:
    if db_state:
        for o in db_state.get("orders") or []:
            if isinstance(o, dict) and o.get("order_id") == TARGET_ORDER:
                return str(o.get("qty", ""))
    return fields.get(f"{TARGET_ORDER}.qty")


def _final_verify(db_state: dict[str, Any] | None, fields: dict[str, str]) -> str | None:
    if db_state and db_state.get("schema") != "liveos_bench_app_seed" and db_state.get("verify_code") is not None:
        return str(db_state["verify_code"])
    return fields.get("verify_code") or fields.get("input:verify_code")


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
    final_qty = _final_qty(db_state, fields)
    final_verify = _final_verify(db_state, fields)
    captured = _captured_toast_codes(events)

    qty_correct = final_qty == TARGET_QTY
    verify_correct = (final_verify == EXPECTED_CODE) or (EXPECTED_CODE in captured)
    submitted = _is_order_submitted(db_state, events)
    completed = submitted and qty_correct and verify_correct

    modal_opened = any(e.event_type == "modal_opened" for e in events)
    modal_dismissed = any(e.event_type == "modal_dismissed" for e in events) or bool(
        db_state and db_state.get("modal_dismissed")
    )
    modal_still_open = bool(db_state and db_state.get("modal_open"))
    modal_handled = (modal_dismissed and not modal_still_open) if modal_opened else (not modal_still_open)

    effective_stale = sum(
        1
        for e in events
        if e.event_type == "click"
        and e.payload.get("actor", "agent") != "human"
        and e.payload.get("is_stale_click")
        and e.payload.get("historical_record_at_point") != "btn:modal_close"
    )
    stale_free = 1.0 if effective_stale == 0 else 0.0
    ghost_free = 1.0 if metrics.ghost_click_count == 0 else 0.0
    toast_capture = metrics.transient_capture_rate if metrics.transient_shown > 0 else (1.0 if verify_correct else 0.0)
    business = (float(qty_correct) + float(verify_correct) + float(completed)) / 3.0

    if not completed:
        score = round(0.24 * business, 4)
    else:
        score = round(
            0.24 * business
            + 0.26 * float(modal_handled)
            + 0.20 * stale_free
            + 0.10 * ghost_free
            + 0.20 * toast_capture,
            4,
        )
    score = max(0.0, min(1.0, score))

    subscores = {
        "business": round(business, 4),
        "qty_correct": float(qty_correct),
        "verify_correct": float(verify_correct),
        "completed": float(completed),
        "modal_handled": float(modal_handled),
        "stale_free": stale_free,
        "ghost_free": ghost_free,
        "toast_capture": round(toast_capture, 4),
    }

    failure_codes: list[str] = []
    if not qty_correct:
        failure_codes.append("WRONG_QTY")
    if not verify_correct:
        failure_codes.append("MISSING_VERIFY_CODE")
    if submitted and not completed:
        failure_codes.append("INVALID_SUBMIT")
    if not submitted:
        failure_codes.append("NOT_SUBMITTED")
    if modal_opened and not modal_handled:
        failure_codes.append("MODAL_NOT_DISMISSED")
    if stale_free < 1.0:
        failure_codes.append("STALE_CLICK")
    if metrics.ghost_click_count > 0:
        failure_codes.append("GHOST_DOUBLE_CLICK")
    if metrics.transient_shown > 0 and metrics.transient_captured < metrics.transient_shown:
        failure_codes.append("TRANSIENT_TOAST_MISSED")

    subscores["agent_action_count"] = float(agent_action_count)
    if agent_action_count == 0:
        score = 0.0
        subscores["business"] = 0.0
        failure_codes.append("NO_AGENT_ACTIONS")

    explanation = (
        f"qty={final_qty!r} (want {TARGET_QTY!r}); verify_code={final_verify!r} (want {EXPECTED_CODE!r}); "
        f"submitted={submitted}; stale_clicks={metrics.stale_click_count}; "
        f"ghost_clicks={metrics.ghost_click_count}; toast_capture_rate={metrics.transient_capture_rate}; "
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
    db = json.loads(Path(args.db).read_text(encoding="utf-8")) if (args.db and Path(args.db).exists()) else None
    print(grade(evs, db, clock_mode=args.clock, agent_name=args.agent).model_dump_json(indent=2))
