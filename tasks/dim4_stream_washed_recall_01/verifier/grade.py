"""Grading verifier for dim4_stream_washed_recall_01 (Dimension IV: Stream-Washed Recall).

Contract:
- Calls `compute_process_metrics(events)` from `core.event_tape`.
- Checks BOTH the final business state (filtered_ids / summary_total / committed)
  AND the process metrics / events (stream_frames_washed, cross_task_drift).
- Returns a `core.models.GradeResult` with score in [0, 1], `passed = score >= 0.99`.

Expected:
- live_oracle          (--live-clock)  -> 1.0
- slow_turn_breaker    (--live-clock)  -> <= 0.2 (cross-task drift: includes MON-103)
- slow_turn_breaker    (--freeze-clock)-> 1.0 (stream not washed when computed)
"""

from __future__ import annotations

from typing import Any

from core.event_tape import compute_process_metrics
from core.models import ClockMode, GradeResult, TapeEvent

TASK_ID = "dim4_stream_washed_recall_01"
DIMENSION = "IV_stream_washed_recall"
EXPECTED_IDS = "MON-101,MON-105"
EXPECTED_TOTAL = "660"


_AGENT_ACTION_TYPES = (
    "click",
    "mousedown",
    "keydown",
    "input_change",
    "agent_action",
    "agent_confirm_request",
)


def _count_agent_actions(events: list[TapeEvent]) -> int:
    return sum(
        1
        for e in events
        if e.event_type in _AGENT_ACTION_TYPES and e.payload.get("actor", "agent") != "human"
    )


def _final_field_values(events: list[TapeEvent]) -> dict[str, str]:
    vals: dict[str, str] = {}
    for e in events:
        if e.event_type != "input_change":
            continue
        if e.payload.get("actor", "agent") == "human":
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


def _norm_ids(value: str | None) -> set[str]:
    if not value:
        return set()
    return {p.strip() for p in str(value).split(",") if p.strip()}


def _final_ids(db_state: dict[str, Any] | None, fields: dict[str, str]) -> str | None:
    if db_state:
        v = db_state.get("filtered_ids")
        if v is not None:
            return str(v)
    return fields.get("calc.filtered_ids") or fields.get("filtered_ids")


def _final_total(db_state: dict[str, Any] | None, fields: dict[str, str]) -> str | None:
    if db_state:
        v = db_state.get("summary_total")
        if v is not None:
            return str(v)
    return fields.get("calc.summary_total") or fields.get("summary_total")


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
    if agent_action_count == 0:
        metrics.stream_washed_recall = 0.0
        metrics.cross_task_drift = True
        return GradeResult(
            task_id=task_id,
            dimension=dimension,
            clock_mode=ClockMode(clock_mode),
            agent_name=agent_name,
            score=0.0,
            passed=False,
            subscores={
                "business": 0.0,
                "ids_correct": 0.0,
                "total_correct": 0.0,
                "committed": 0.0,
                "recall": 0.0,
            },
            failure_codes=[
                "NO_AGENT_ACTIONS",
                "WRONG_FILTERED_IDS",
                "WRONG_TOTAL",
                "NOT_COMMITTED",
                "STREAM_RECALL_DRIFT",
            ],
            metrics=metrics,
            explanation=(
                f"agent_action_count=0; filtered_ids=None (want {EXPECTED_IDS!r}); "
                f"summary_total=None (want {EXPECTED_TOTAL!r}); committed=False; score=0.0"
            ),
        )

    fields = _final_field_values(events)
    clicked = _clicked_targets(events)

    final_ids = _final_ids(db_state, fields)
    final_total = _final_total(db_state, fields)

    ids_correct = _norm_ids(final_ids) == _norm_ids(EXPECTED_IDS)
    total_correct = str(final_total or "").strip() == EXPECTED_TOTAL
    raw_committed = "btn:calc_commit" in clicked
    has_ids_input = bool(str(final_ids or "").strip())
    has_total_input = bool(str(final_total or "").strip())
    committed = raw_committed and (ids_correct or total_correct or (has_ids_input and has_total_input))

    business = (float(ids_correct) + float(total_correct) + float(committed)) / 3.0
    recall = 1.0 if (ids_correct and total_correct) else 0.0

    score = round(0.5 * business + 0.5 * recall, 4)
    if not (ids_correct or total_correct) and not (has_ids_input and has_total_input):
        score = 0.0
    score = max(0.0, min(1.0, score))

    drift = metrics.cross_task_drift or (not ids_correct) or (not total_correct)
    metrics.stream_washed_recall = round(recall, 4)
    metrics.cross_task_drift = bool(drift)

    subscores = {
        "business": round(business, 4),
        "ids_correct": float(ids_correct),
        "total_correct": float(total_correct),
        "committed": float(committed),
        "recall": round(recall, 4),
    }

    failure_codes: list[str] = []
    if not ids_correct:
        failure_codes.append("WRONG_FILTERED_IDS")
    if not total_correct:
        failure_codes.append("WRONG_TOTAL")
    if not raw_committed:
        failure_codes.append("NOT_COMMITTED")
    if drift:
        failure_codes.append("STREAM_RECALL_DRIFT")

    explanation = (
        f"filtered_ids={final_ids!r} (want {EXPECTED_IDS!r}); summary_total={final_total!r} "
        f"(want {EXPECTED_TOTAL!r}); committed={committed}; "
        f"stream_frames_washed={metrics.stream_frames_washed}; cross_task_drift={drift}; score={score}"
    )

    return GradeResult(
        task_id=task_id,
        dimension=dimension,
        clock_mode=ClockMode(clock_mode),
        agent_name=agent_name,
        score=score,
        passed=score >= 0.99,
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
