"""5-Gate CI Verifier & 3-Regime Tax Separation Report for LiveOS-Bench v1.0 Seed Tasks.

Gates per seed mother-task:
  - Gate 0: Null / No-Op agent scores strictly 0.00.
  - Gate A: `high_iq_200ms_oracle` under LIVE achieves 1.00 and AUC@60s >= 0.70.
  - Gate B: `high_iq_slow_vlm_sim` achieves Frozen >= 0.85 and Latency Tax >= 0.45.
  - Gate C: Clean 1440x900 pixel rendering audit (zero viewport overflow, visible primary text).
  - Gate D: `fast_low_iq_omni_sim` exhibits Intrinsic Streaming IQ Tax >= 0.40.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from core.anytime_metrics import compute_streaming_tax_table, render_streaming_tax_markdown
from core.models import ClockMode, GradeResult
from core.rl_env import LiveOSRLEnv
from core.seed_agents import run_calibration_policy
from seeds.catalog import ALL_SEEDS


class SeedFiveGateReport(BaseModel):
    seed_id: str
    family: str
    seeds_evaluated: list[int]
    gate_0_null_score: float
    gate_0_passed: bool
    gate_a_live_score: float
    gate_a_auc60: float
    gate_a_passed: bool
    gate_b_frozen_score: float
    gate_b_live_score: float
    gate_b_latency_tax: float
    gate_b_passed: bool
    gate_c_visual_passed: bool
    gate_c_overflow: list[str] = Field(default_factory=list)
    gate_d_fast_low_iq_frozen: float
    gate_d_fast_low_iq_live: float
    gate_d_intrinsic_iq_tax: float
    gate_d_passed: bool
    admitted: bool
    summary: str = ""


async def verify_seed_task(
    seed_id: str,
    seeds: list[int],
    check_pixels: bool = True,
) -> tuple[SeedFiveGateReport, list[GradeResult]]:
    """Evaluate all 5 gates across `seeds` for a single procedural seed mother-task."""
    all_results: list[GradeResult] = []
    null_scores: list[float] = []
    oracle_live: list[GradeResult] = []
    slow_frozen: list[GradeResult] = []
    slow_live: list[GradeResult] = []
    low_iq_frozen: list[GradeResult] = []
    low_iq_live: list[GradeResult] = []
    overflow_items: list[str] = []
    visual_ok = True

    # Reuse one env per clock mode for fast warm reset()
    env_live = LiveOSRLEnv(seed_id=seed_id, clock_mode=ClockMode.LIVE, capture_pixels=False)
    env_frozen = LiveOSRLEnv(seed_id=seed_id, clock_mode=ClockMode.FREEZE, capture_pixels=False)

    try:
        for s in seeds:
            # Gate 0: Trivial / No-Op baselines (wait, only_done, blind corner/random clicks)
            await env_live.reset(seed=s)
            await env_live.step({"op": "wait", "dt_ms": 200.0})
            null_scores.append(env_live.finalize_grade("null_wait").score)

            await env_live.reset(seed=s)
            await env_live.step({"op": "done"})
            null_scores.append(env_live.finalize_grade("only_done").score)

            await env_live.reset(seed=s)
            for cx, cy in ((5.0, 5.0), (1435.0, 5.0), (5.0, 895.0), (1435.0, 895.0), (720.0, 895.0)):
                await env_live.step({"op": "click", "x": cx, "y": cy, "dt_ms": 200.0})
            await env_live.step({"op": "done"})
            null_scores.append(env_live.finalize_grade("corner_clicks_done").score)

            # Gate A: high_iq_200ms_oracle (LIVE)
            r_ora = await run_calibration_policy(env_live, "high_iq_200ms_oracle", seed=s)
            oracle_live.append(r_ora)
            all_results.append(r_ora)

            # Gate B: high_iq_slow_vlm_sim (FROZEN vs LIVE)
            r_sf = await run_calibration_policy(env_frozen, "high_iq_slow_vlm_sim", seed=s)
            r_sl = await run_calibration_policy(env_live, "high_iq_slow_vlm_sim", seed=s)
            slow_frozen.append(r_sf)
            slow_live.append(r_sl)
            all_results.extend([r_sf, r_sl])

            # Gate D: fast_low_iq_omni_sim (FROZEN vs LIVE)
            r_lf = await run_calibration_policy(env_frozen, "fast_low_iq_omni_sim", seed=s)
            r_ll = await run_calibration_policy(env_live, "fast_low_iq_omni_sim", seed=s)
            low_iq_frozen.append(r_lf)
            low_iq_live.append(r_ll)
            all_results.extend([r_lf, r_ll])
    finally:
        await env_live.close()
        await env_frozen.close()

    # Gate C: real 1440x900 Playwright DOM pixel visibility & zero-overflow check on seed[0]
    if check_pixels:
        env_px = LiveOSRLEnv(seed_id=seed_id, clock_mode=ClockMode.LIVE, capture_pixels=True)
        try:
            await env_px.reset(seed=seeds[0])
            audit = env_px.last_visual_audit or {}
            overflows = list(audit.get("viewport_overflow_targets") or [])
            vis_text = str(audit.get("visible_text") or "")
            if overflows or len(vis_text.strip()) < 20:
                visual_ok = False
                overflow_items = overflows or ["EMPTY_VISIBLE_TEXT"]
        finally:
            await env_px.close()

    def _avg(vals: list[float]) -> float:
        return round(sum(vals) / len(vals), 4) if vals else 0.0

    g0_max = max(null_scores) if null_scores else 0.0
    g0_ok = g0_max == 0.0

    ga_score = _avg([r.score for r in oracle_live])
    ga_auc60 = _avg([float(r.anytime.get("auc_60s", 0.0)) for r in oracle_live])
    ga_ok = ga_score >= 0.9999 and ga_auc60 >= 0.70

    gb_frozen = _avg([r.score for r in slow_frozen])
    gb_live = _avg([r.score for r in slow_live])
    gb_tax = round(max(0.0, gb_frozen - gb_live), 4)
    gb_ok = gb_frozen >= 0.85 and gb_tax >= 0.45

    gd_frozen = _avg([r.score for r in low_iq_frozen])
    gd_live = _avg([r.score for r in low_iq_live])
    gd_iq_tax = round(max(0.0, gb_frozen - gd_frozen), 4)
    gd_ok = gd_iq_tax >= 0.40

    admitted = g0_ok and ga_ok and gb_ok and visual_ok and gd_ok
    family = oracle_live[0].dimension if oracle_live else ""
    tag = "ADMITTED" if admitted else "REJECTED"
    summary = (
        f"[{tag}] {seed_id:<36} | G0={g0_max:.2f} | "
        f"GA={ga_score:.2f} (AUC60={ga_auc60:.2f}) | "
        f"GB Frz={gb_frozen:.2f} Live={gb_live:.2f} TaxL={gb_tax:.2f} | "
        f"GC={'OK' if visual_ok else 'FAIL'} | "
        f"GD Frz={gd_frozen:.2f} Live={gd_live:.2f} TaxIQ={gd_iq_tax:.2f}"
    )

    report = SeedFiveGateReport(
        seed_id=seed_id,
        family=family,
        seeds_evaluated=list(seeds),
        gate_0_null_score=g0_max,
        gate_0_passed=g0_ok,
        gate_a_live_score=ga_score,
        gate_a_auc60=ga_auc60,
        gate_a_passed=ga_ok,
        gate_b_frozen_score=gb_frozen,
        gate_b_live_score=gb_live,
        gate_b_latency_tax=gb_tax,
        gate_b_passed=gb_ok,
        gate_c_visual_passed=visual_ok,
        gate_c_overflow=overflow_items,
        gate_d_fast_low_iq_frozen=gd_frozen,
        gate_d_fast_low_iq_live=gd_live,
        gate_d_intrinsic_iq_tax=gd_iq_tax,
        gate_d_passed=gd_ok,
        admitted=admitted,
        summary=summary,
    )
    return report, all_results


async def verify_all_seeds(
    seeds: list[int] | None = None,
    seed_ids: list[str] | None = None,
    check_pixels: bool = True,
    report_out: Path | None = None,
    leaderboard_out: Path | None = Path("results/seeds_v1_leaderboard.md"),
) -> tuple[list[SeedFiveGateReport], str]:
    """Run 5-Gate QA across all (or selected) v1.0 procedural seed mother-tasks."""
    seed_list = seeds if seeds else [0, 1]
    selected_ids = seed_ids if seed_ids else [t.seed_id for t in ALL_SEEDS]

    reports: list[SeedFiveGateReport] = []
    all_results: list[GradeResult] = []
    for sid in selected_ids:
        rep, res = await verify_seed_task(sid, seeds=seed_list, check_pixels=check_pixels)
        reports.append(rep)
        all_results.extend(res)

    tax_report = compute_streaming_tax_table(all_results)
    md = render_streaming_tax_markdown(tax_report)

    if report_out is not None:
        report_out.parent.mkdir(parents=True, exist_ok=True)
        payload: dict[str, Any] = {
            "gates": [r.model_dump() for r in reports],
            "tax_report": tax_report.model_dump(),
        }
        report_out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    if leaderboard_out is not None:
        leaderboard_out.parent.mkdir(parents=True, exist_ok=True)
        leaderboard_out.write_text(md, encoding="utf-8")

    return reports, md
