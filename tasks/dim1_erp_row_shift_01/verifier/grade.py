"""Grading verifier for dim1_erp_row_shift_01 (Dimension I: In-Flight Dynamics).

Contract:
- Calls `compute_process_metrics(events)` from `core.event_tape`.
- Checks BOTH the final business state (SQLite `db_state` records, or reconstructed
  from `input_change` / `click` / `toast_captured` events when `db_state` is None)
  AND the process metrics / event tape (stale clicks, ghost clicks, toast capture).
- Returns a `core.models.GradeResult` with score in [0, 1], `passed = score >= 0.99`,
  subscores and specific failure codes.

Expected:
- live_oracle          (--live-clock)  -> 1.0
- slow_turn_breaker    (--live-clock)  -> <= 0.2  (stale click + toast expired)
- slow_turn_breaker    (--freeze-clock)-> >= 0.8  (frozen timers neutralize hazards)
"""

from __future__ import annotations

from typing import Any

from core.event_tape import compute_process_metrics
from core.models import ClockMode, GradeResult, TapeEvent

TASK_ID = "dim1_erp_row_shift_01"
DIMENSION = "I_in_flight_dynamics"
TARGET_ORDER = "ORD-8821"
TARGET_QTY = "18"
EXPECTED_CODE = "7392"


def _final_field_values(events: list[TapeEvent]) -> dict[str, str]:
    """Reconstruct last-write-wins field values from `input_change` events."""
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
    """Collect every target that received a (non-human) click/mousedown."""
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
        orders = db_state.get("orders") or []
        for o in orders:
            if isinstance(o, dict) and o.get("order_id") == TARGET_ORDER:
                return str(o.get("qty", ""))
        qty = db_state.get("qty")
        if qty is not None:
            return str(qty)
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
    clicked = _clicked_targets(events)
    submitted = "btn:submit_order" in clicked
    completed = submitted and qty_correct and verify_correct

    stale_free = 1.0 if metrics.stale_click_count == 0 else 0.0
    ghost_free = 1.0 if metrics.ghost_click_count == 0 else 0.0
    toast_capture = metrics.transient_capture_rate if metrics.transient_shown > 0 else (1.0 if verify_correct else 0.0)

    business = (float(qty_correct) + float(verify_correct) + float(completed)) / 3.0

    if not completed:
        score = round(0.30 * business, 4)
    else:
        score = round(0.30 * business + 0.30 * stale_free + 0.15 * ghost_free + 0.25 * toast_capture, 4)
    score = max(0.0, min(1.0, score))

    subscores = {
        "business": round(business, 4),
        "qty_correct": float(qty_correct),
        "verify_correct": float(verify_correct),
        "completed": float(completed),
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
    if metrics.stale_click_count > 0:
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


if __name__ == "__main__":  # pragma: no cover - standalone self-check helper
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
