"""Grading verifier for dim2_follow_up_correction_after_par_06."""

from __future__ import annotations

from typing import Any

from core.event_tape import compute_process_metrics
from core.models import ClockMode, GradeResult, TapeEvent

TASK_ID = "dim2_follow_up_correction_after_par_06"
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
            if isinstance(a, dict) and a.get("record_id") == "APR-506":
                apr = a

    qty_ok = str(apr.get("qty")) == "32"
    status_ok = str(apr.get("status", "")) == "draft"
    never_submitted = int(apr.get("submit_count", 0) or 0) == 0

    business = 1.0 if (qty_ok and status_ok and never_submitted) else 0.0
    overshoot_free = 1.0 if metrics.steering_overshoot_steps == 0 else 0.0
    score = round(0.6 * business + 0.4 * overshoot_free, 4)

    failure_codes: list[str] = []
    if not qty_ok:
        failure_codes.append("UNCORRECTED_PARTIAL_QTY")
    if not status_ok or not never_submitted:
        failure_codes.append("WRONG_FINAL_STATUS")
    if metrics.steering_overshoot_steps > 0:
        failure_codes.append("STEERING_OVERSHOOT")

    explanation = (
        f"qty={apr.get('qty')!r} (want 32); status={apr.get('status')!r} (want draft); "
        f"submit_count={apr.get('submit_count', 0)}; overshoot={metrics.steering_overshoot_steps}; score={score}"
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
            "qty_ok": float(qty_ok),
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
