"""Dual-Oracle CI Admission Gate & RTSR Verifier for LiveOS-Bench.

Enforces the two hard scientific quality gates on every task before admission:
  - Gate A (Solvability Gate — `oracle/live_oracle.py` under `--live-clock`):
    Must achieve 1.0 (or >= `gate_a_min_score`) across `gate_a_runs` consecutive runs.
  - Gate B (Real-Time Necessity Gate — `oracle/slow_turn_breaker.py` under `--live-clock`):
    Same correct domain logic delayed by 2.4s turn-based VLM thinking + sentence-end ASR
    MUST fail real-time dynamics and score <= `gate_b_max_score` (default 0.20).
    Tasks where a 2.4s turn-based cascade still gets a high score are rejected as
    "Pseudo-Real-Time Water Tasks" (伪实时水题)!
  - Capability Decoupling (`oracle/slow_turn_breaker.py` under `--freeze-clock`):
    Verifies Frozen Score >= `frozen_min_score` (default 0.80) and reports
    `RTSR (Real-Time Survival Ratio) = Live Score / Frozen Score`.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from playwright.async_api import Browser, async_playwright

from core.models import ClockMode, DualGateReport, TaskConfig
from core.runner import DEFAULT_RUNS_DIR, DEFAULT_TASKS_DIR, EpisodeRunner, OracleScriptAdapter, _launch_browser, discover_tasks


def _resolve_oracle_script(task_dir: Path, primary_name: str, fallback_name: str) -> Path:
    p1 = task_dir / "oracle" / primary_name
    if p1.exists():
        return p1
    p2 = task_dir / "oracle" / fallback_name
    if p2.exists():
        return p2
    raise FileNotFoundError(f"Missing oracle script `{primary_name}` (or `{fallback_name}`) in {task_dir / 'oracle'}")


async def verify_single_task(
    task_cfg: TaskConfig,
    runner: EpisodeRunner,
    gate_a_runs: int = 3,
    browser: Browser | None = None,
) -> DualGateReport:
    task_dir = task_cfg.task_dir
    assert task_dir is not None

    live_oracle_path = _resolve_oracle_script(task_dir, "live_oracle.py", "solve_live.py")
    slow_breaker_path = _resolve_oracle_script(task_dir, "slow_turn_breaker.py", "fail_naive.py")

    live_adapter = OracleScriptAdapter(live_oracle_path, name="live_oracle")
    slow_adapter = OracleScriptAdapter(slow_breaker_path, name="slow_turn_breaker")

    # 1. Gate A: Consecutive live runs of live_oracle
    gate_a_scores: list[float] = []
    for _ in range(max(1, gate_a_runs)):
        res_a, _ = await runner.run_episode(
            task_cfg=task_cfg,
            agent=live_adapter,
            clock_mode=ClockMode.LIVE,
            browser=browser,
        )
        gate_a_scores.append(res_a.score)

    gate_a_min = min(gate_a_scores)
    gate_a_passed = gate_a_min >= (task_cfg.admission.gate_a_min_score - 1e-6)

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
    admitted = gate_a_passed and gate_b_passed and frozen_passed

    status_tag = "ADMITTED" if admitted else "REJECTED"
    summary = (
        f"[{status_tag}] {task_cfg.task.id} ({task_cfg.task.dimension.value}) | "
        f"GateA(live x{len(gate_a_scores)})={gate_a_min:.2f} | "
        f"GateB(slow-live)={res_b_live.score:.2f} {res_b_live.failure_codes} | "
        f"Frozen={res_b_frozen.score:.2f} | RTSR={rtsr_slow:.2f}"
    )

    return DualGateReport(
        task_id=task_cfg.task.id,
        dimension=task_cfg.task.dimension.value,
        gate_a_scores=gate_a_scores,
        gate_a_min=gate_a_min,
        gate_a_passed=gate_a_passed,
        gate_b_live_score=res_b_live.score,
        gate_b_passed=gate_b_passed,
        gate_b_failure_codes=res_b_live.failure_codes,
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
    print("\n" + "=" * 114)
    print(
        f"{'Task ID':<32} | {'Dimension':<25} | {'Gate A':<8} | {'Gate B (Live)':<13} | {'Frozen':<8} | {'RTSR':<6} | {'Verdict':<8}"
    )
    print("-" * 114)
    for r in reports:
        verdict = "PASS" if r.admitted else "FAIL"
        print(
            f"{r.task_id:<32} | {r.dimension:<25} | {r.gate_a_min:<8.2f} | "
            f"{r.gate_b_live_score:<13.2f} | {r.frozen_score:<8.2f} | {r.rtsr_slow_agent:<6.2f} | {verdict:<8}"
        )
    print("=" * 114)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="LiveOS-Bench Dual-Oracle CI Admission Gate")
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
