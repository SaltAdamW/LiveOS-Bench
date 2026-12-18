"""Grading verifier for dim2_accent_word_level_partial_stee_11."""

from __future__ import annotations

from typing import Any

from core.event_tape import compute_process_metrics
from core.models import ClockMode, GradeResult, TapeEvent

TASK_ID = "dim2_accent_word_level_partial_stee_11"
DIMENSION = "II_full_duplex_steering"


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
    apr: dict[str, Any] = {}
    if db_state:
        for a in db_state.get("approvals") or []:
            if isinstance(a, dict) and a.get("record_id") == "APR-811":
                apr = a

    amt_ok = abs(float(apr.get("amount", 0) or 0) - 1280.0) < 1e-3
    status_ok = str(apr.get("status", "")) == "draft"

    business = 1.0 if (amt_ok and status_ok) else 0.0
    overshoot_free = 1.0 if metrics.steering_overshoot_steps == 0 else 0.0
    score = round(0.6 * business + 0.4 * overshoot_free, 4)

    failure_codes: list[str] = []
    if not amt_ok:
        failure_codes.append("WRONG_STEERED_AMOUNT")
    if not status_ok:
        failure_codes.append("WRONG_FINAL_STATUS")
    if metrics.steering_overshoot_steps > 0:
        failure_codes.append("STEERING_OVERSHOOT")

    explanation = (
        f"amount={apr.get('amount')!r} (want 1280); status={apr.get('status')!r} (want draft); "
        f"overshoot={metrics.steering_overshoot_steps}; score={score}"
    )
    return GradeResult(
        task_id=task_id,
        dimension=dimension,
        clock_mode=ClockMode(clock_mode),
        agent_name=agent_name,
        score=score,
        passed=score >= 0.99,
        subscores={
            "business": business,
            "amt_ok": float(amt_ok),
            "status_ok": float(status_ok),
            "overshoot_free": overshoot_free,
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
