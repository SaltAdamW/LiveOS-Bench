"""Quad-Gate CI Admission Verifier (Gate 0 + Gate A + Gate B + Gate C + Frozen RTSR) for LiveOS-Bench.

Enforces four hard scientific & engineering quality gates on every task:
  - Gate 0 (Null-Agent Zero-Floor Gate):
    A No-Op / crashed agent performing zero actions MUST score 0.00 (no free additive process credit).
  - Gate A (Streaming Solvability Gate — `oracle/live_oracle.py` under `--live-clock`):
    Must achieve 1.00 across `gate_a_runs` consecutive runs.
  - Gate B (Real-Time Necessity Gate — `oracle/slow_turn_breaker.py` under `--live-clock`):
    Identical domain logic delayed by 2.4s turn-based VLM thinking + sentence-end VAD
    MUST fail real-time dynamics and score <= `gate_b_max_score` (default 0.20).
  - Gate C (Visual Pixel-Solvability & Zero-Overflow Gate):
    Verifies on the rendered 1440x900 DOM that zero interactive controls overflow the viewport
    (`viewport_overflow_targets == []`) and seeded primary record IDs in visible windows are
    genuinely rendered as visible screen text pixels.
  - Capability Decoupling (`oracle/slow_turn_breaker.py` under `--freeze-clock`):
    Verifies Frozen Score >= `frozen_min_score` (default 0.80) and computes `RTSR = Live / Frozen`.
"""

from __future__ import annotations

import argparse
import asyncio
import inspect
import json
import sys
from pathlib import Path
from typing import Any

from playwright.async_api import Browser, async_playwright

from core.models import ClockMode, DualGateReport, GradeResult, TapeEvent, TaskConfig
from core.runner import (
    DEFAULT_RUNS_DIR,
    DEFAULT_TASKS_DIR,
    EpisodeRunner,
    OracleScriptAdapter,
    _launch_browser,
    discover_tasks,
    load_python_Attr,
)
from livesuite.db import LiveSuiteDB


def _resolve_oracle_script(task_dir: Path, primary_name: str, fallback_name: str) -> Path:
    p1 = task_dir / "oracle" / primary_name
    if p1.exists():
        return p1
    p2 = task_dir / "oracle" / fallback_name
    if p2.exists():
        return p2
    raise FileNotFoundError(f"Missing oracle script `{primary_name}` (or `{fallback_name}`) in {task_dir / 'oracle'}")


def _verify_gate_0_null_agent(task_cfg: TaskConfig, seed_data: dict[str, Any]) -> tuple[float, bool]:
    """Verify that an agent taking zero actions receives strictly 0.00."""
    assert task_cfg.task_dir is not None
    db = LiveSuiteDB(":memory:")
    db.reset(seed_data)
    init_state = db.get_full_state()
    db.close()

    null_events = [
        TapeEvent(seq=1, ts_ms=0.0, virtual_ts_ms=0.0, source="system", event_type="episode_start", payload={}),
        TapeEvent(seq=2, ts_ms=5.0, virtual_ts_ms=5.0, source="audio", event_type="audio_start", payload={"text": "init"}),
    ]
    grade_fn = load_python_Attr(task_cfg.task_dir / "verifier" / "grade.py", "grade")
    sig = inspect.signature(grade_fn)
    call_kwargs: dict[str, Any] = {}
    if "events" in sig.parameters:
        call_kwargs["events"] = null_events
    if "db_state" in sig.parameters:
        call_kwargs["db_state"] = init_state
    if "clock_mode" in sig.parameters:
        call_kwargs["clock_mode"] = "live"
    if "agent_name" in sig.parameters:
        call_kwargs["agent_name"] = "null_agent"
    if "task_id" in sig.parameters:
        call_kwargs["task_id"] = task_cfg.task.id
    if "dimension" in sig.parameters:
        call_kwargs["dimension"] = task_cfg.task.dimension.value

    res: GradeResult = grade_fn(**call_kwargs)
    passed = (res.score == 0.0) and (not res.passed)
    return res.score, passed


def _verify_gate_c_visual_completeness(
    run_dir: Path,
    seed_data: dict[str, Any],
) -> tuple[bool, list[str]]:
    """Verify rendered 1440x900 DOM has zero viewport overflow and renders visible window record IDs."""
    audit_path = run_dir / "visual_audit.json"
    if not audit_path.exists():
        return False, ["MISSING_VISUAL_AUDIT_JSON"]

    audit = json.loads(audit_path.read_text(encoding="utf-8"))
    missing: list[str] = []

    overflows = audit.get("viewport_overflow_targets") or []
    for ov in overflows:
        missing.append(f"OVERFLOW:{ov}")

    visible_text = str(audit.get("visible_text") or "")
    visible_windows = set(seed_data.get("docked_windows") or [])
    init_win = seed_data.get("initial_window")
    if init_win:
        visible_windows.add(str(init_win))

    if "liveops" in visible_windows:
        for o in seed_data.get("orders") or []:
            oid = str(o.get("order_id") or "").strip()
            if oid and oid not in visible_text:
                missing.append(f"ORDER_ID:{oid}")
            vendor = str(o.get("vendor") or o.get("supplier") or "").strip()
            if vendor and vendor not in visible_text:
                missing.append(f"VENDOR:{vendor}")

    if "flowapprove" in visible_windows:
        for a in seed_data.get("approvals") or []:
            rid = str(a.get("record_id") or "")
            if rid and rid not in visible_text:
                missing.append(f"APPROVAL_ID:{rid}")

    if "deskchat" in visible_windows:
        for it in seed_data.get("cleanup_items") or []:
            iid = str(it.get("item_id") or "")
            if iid and iid not in visible_text:
                missing.append(f"ITEM_ID:{iid}")

    if "pulseboard" in visible_windows:
        for r in seed_data.get("pulse_records") or []:
            rid = str(r.get("rec_id") or r.get("record_id") or "")
            if rid and rid not in visible_text:
                missing.append(f"PULSE_ID:{rid}")

    return len(missing) == 0, missing


async def verify_single_task(
    task_cfg: TaskConfig,
    runner: EpisodeRunner,
    gate_a_runs: int = 3,
    browser: Browser | None = None,
) -> DualGateReport:
    task_dir = task_cfg.task_dir
    assert task_dir is not None

    seed_path = task_dir / "app_seed" / "seed.json"
    seed_data: dict[str, Any] = (
        json.loads(seed_path.read_text(encoding="utf-8")) if seed_path.exists() else {}
    )

    # 0. Gate 0: Null-Agent Zero-Floor check
    gate_0_score, gate_0_passed = _verify_gate_0_null_agent(task_cfg, seed_data)

    live_oracle_path = _resolve_oracle_script(task_dir, "live_oracle.py", "solve_live.py")
    slow_breaker_path = _resolve_oracle_script(task_dir, "slow_turn_breaker.py", "fail_naive.py")

    live_adapter = OracleScriptAdapter(live_oracle_path, name="live_oracle")
    slow_adapter = OracleScriptAdapter(slow_breaker_path, name="slow_turn_breaker")

    # 1. Gate A + Gate C: Consecutive live runs of live_oracle + DOM Pixel-Solvability check
    gate_a_scores: list[float] = []
    first_run_dir: Path | None = None
    for _ in range(max(1, gate_a_runs)):
        res_a, rdir = await runner.run_episode(
            task_cfg=task_cfg,
            agent=live_adapter,
            clock_mode=ClockMode.LIVE,
            browser=browser,
        )
        gate_a_scores.append(res_a.score)
        if first_run_dir is None:
            first_run_dir = rdir

    gate_a_min = min(gate_a_scores)
    gate_a_passed = gate_a_min >= (task_cfg.admission.gate_a_min_score - 1e-6)

    assert first_run_dir is not None
    gate_c_passed, gate_c_missing = _verify_gate_c_visual_completeness(first_run_dir, seed_data)

    # 2. Gate B: Live run of 2.4s turn-based slow_turn_breaker
    res_b_live, _ = await runner.run_episode(
        task_cfg=task_cfg,
        agent=slow_adapter,
        clock_mode=ClockMode.LIVE,
        browser=browser,
    )
    gate_b_passed = res_b_live.score <= (task_cfg.admission.gate_b_max_score + 1e-6)

    # 3. Frozen-Clock Decoupling Baseline: slow_turn_breaker under --freeze-clock
    res_b_frozen, _ = await runner.run_episode(
        task_cfg=task_cfg,
        agent=slow_adapter,
        clock_mode=ClockMode.FREEZE,
        browser=browser,
    )
    frozen_passed = res_b_frozen.score >= (task_cfg.admission.frozen_min_score - 1e-6)

    rtsr_slow = round(res_b_live.score / res_b_frozen.score, 4) if res_b_frozen.score > 0 else 0.0
    admitted = gate_0_passed and gate_a_passed and gate_b_passed and gate_c_passed and frozen_passed

    status_tag = "ADMITTED" if admitted else "REJECTED"
    vis_tag = "OK" if gate_c_passed else f"MISS:{gate_c_missing}"
    summary = (
        f"[{status_tag}] {task_cfg.task.id} ({task_cfg.task.dimension.value}) | "
        f"G0(null)={gate_0_score:.2f} | GateA(x{len(gate_a_scores)})={gate_a_min:.2f} | "
        f"GateB(slow)={res_b_live.score:.2f} | GateC(vis)={vis_tag} | "
        f"Frozen={res_b_frozen.score:.2f} | RTSR={rtsr_slow:.2f}"
    )

    return DualGateReport(
        task_id=task_cfg.task.id,
        dimension=task_cfg.task.dimension.value,
        gate_0_null_score=gate_0_score,
        gate_0_passed=gate_0_passed,
        gate_a_scores=gate_a_scores,
        gate_a_min=gate_a_min,
        gate_a_passed=gate_a_passed,
        gate_b_live_score=res_b_live.score,
        gate_b_passed=gate_b_passed,
        gate_b_failure_codes=res_b_live.failure_codes,
        gate_c_visual_passed=gate_c_passed,
        gate_c_missing_tokens=gate_c_missing,
        frozen_score=res_b_frozen.score,
        frozen_passed=frozen_passed,
        rtsr_slow_agent=rtsr_slow,
        rtsr_live_oracle=1.0 if gate_a_min >= 0.99 else gate_a_min,
        admitted=admitted,
        summary=summary,
    )


async def verify_tasks_batch(
    task_ids: list[str] | None = None,
    tasks_dir: Path = DEFAULT_TASKS_DIR,
    runs_dir: Path = DEFAULT_RUNS_DIR,
    gate_a_runs: int = 3,
    headless: bool = True,
    concurrency: int = 6,
) -> list[DualGateReport]:
    all_tasks = discover_tasks(tasks_dir)
    if task_ids:
        wanted = set(task_ids)
        selected = [t for t in all_tasks if t.task.id in wanted]
    else:
        selected = all_tasks

    if not selected:
        raise ValueError(f"No matching tasks found in {tasks_dir} (requested={task_ids})")

    runner = EpisodeRunner(runs_dir=runs_dir, headless=headless)
    sem = asyncio.Semaphore(max(1, concurrency))

    async with async_playwright() as pw:
        browser = await _launch_browser(pw, headless=headless)
        try:
            async def _run_one(cfg: TaskConfig) -> DualGateReport:
                async with sem:
                    rep = await verify_single_task(
                        task_cfg=cfg,
                        runner=runner,
                        gate_a_runs=gate_a_runs,
                        browser=browser,
                    )
                    print(rep.summary, flush=True)
                    return rep

            reports = list(await asyncio.gather(*(_run_one(cfg) for cfg in selected)))
        finally:
            await browser.close()

    return reports


def print_gate_table(reports: list[DualGateReport]) -> None:
    print("\n" + "=" * 128)
    print(
        f"{'Task ID':<38} | {'G0(Null)':<8} | {'Gate A':<6} | {'Gate B':<6} | {'Gate C(Vis)':<11} | {'Frozen':<6} | {'RTSR':<6} | {'Verdict':<7}"
    )
    print("-" * 128)
    for r in reports:
        verdict = "PASS" if r.admitted else "FAIL"
        vis_s = "PASS" if r.gate_c_visual_passed else "FAIL"
        print(
            f"{r.task_id:<38} | {r.gate_0_null_score:<8.2f} | {r.gate_a_min:<6.2f} | "
            f"{r.gate_b_live_score:<6.2f} | {vis_s:<11} | {r.frozen_score:<6.2f} | {r.rtsr_slow_agent:<6.2f} | {verdict:<7}"
        )
    print("=" * 128)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="LiveOS-Bench Quad-Gate CI Admission Verifier")
    parser.add_argument("--task", action="append", help="Specific task ID(s) to verify (default: all)")
    parser.add_argument("--tasks-dir", type=Path, default=DEFAULT_TASKS_DIR)
    parser.add_argument("--runs-dir", type=Path, default=DEFAULT_RUNS_DIR)
    parser.add_argument("--gate-a-runs", type=int, default=3, help="Consecutive live runs required for Gate A")
    parser.add_argument("--concurrency", type=int, default=6, help="Number of tasks verified concurrently")
    parser.add_argument("--headed", action="store_true", help="Show browser window during verification")
    parser.add_argument("--report-out", type=Path, default=None, help="Optional JSON output path")
    args = parser.parse_args(argv)

    reports = asyncio.run(
        verify_tasks_batch(
            task_ids=args.task,
            tasks_dir=args.tasks_dir,
            runs_dir=args.runs_dir,
            gate_a_runs=args.gate_a_runs,
            headless=not args.headed,
            concurrency=args.concurrency,
        )
    )
    print_gate_table(reports)

    if args.report_out:
        args.report_out.parent.mkdir(parents=True, exist_ok=True)
        args.report_out.write_text(
            json.dumps([r.model_dump() for r in reports], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    return 0 if all(r.admitted for r in reports) else 1


if __name__ == "__main__":
    sys.exit(main())
