"""End-to-end Playwright 1440x900, real source-only vs GUI-guided ablation, resume & split isolation tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from factory.builder import FaultState, render_variant_html
from factory.diversity import BUILTIN_BLUEPRINTS
from factory.manifest import (
    RunnerEventLog,
    SplitManifest,
    assert_split_isolation,
    derive_hosted_private_seed,
    resolve_output_root,
)
from factory.repair_loop import run_variant_repair_loop
from factory.runner import get_run_status, run_pipeline, scaffold_run, verify_run
from factory.spec import BUILTIN_SPECS
from factory.static_analysis import analyze_app_source


def test_split_isolation_blocks_public_repo_directories_and_hmac_seed(tmp_path: Path) -> None:
    hosted_root = resolve_output_root("hosted_private", base_dir=tmp_path)
    assert hosted_root.name == "hosted_output"
    for forbidden in ("tasks", "seeds", "docs"):
        with pytest.raises(ValueError, match="Refusing to write hosted_private"):
            assert_split_isolation("hosted_private", tmp_path / forbidden / "leak")

    s1 = derive_hosted_private_seed("compliance_approval_desk", "2026-Q4")
    s2 = derive_hosted_private_seed("compliance_approval_desk", "2026-Q4")
    s3 = derive_hosted_private_seed("incident_triage_console", "2026-Q4")
    assert s1 == s2 and s1 != s3


def test_static_source_analyzer_finds_source_bugs_but_not_css_geometry() -> None:
    spec = BUILTIN_SPECS["liveops_dispatch"]
    bp = BUILTIN_BLUEPRINTS[0]
    faults = FaultState(
        overflow_draft_btn=True,
        clipped_verify_btn=True,
        broken_verify_binding=True,
        missing_safety_handler=True,
        undefined_filter_id=True,
        missing_apply_btn=False,
    )
    html_src = render_variant_html(spec, bp, faults)
    findings = analyze_app_source(spec, html_src)
    kinds = {f.kind for f in findings}
    assert {"UNDEFINED_ID", "UNDEFINED_SELECTOR", "MISSING_LISTENER"}.issubset(kinds)

    # Pure CSS overflow/clipping without source typos produces zero static findings
    css_only = render_variant_html(spec, bp, FaultState(overflow_draft_btn=True, clipped_verify_btn=True))
    assert analyze_app_source(spec, css_only) == []


@pytest.mark.asyncio
async def test_gui_guided_repair_beats_real_source_only_in_playwright(tmp_path: Path) -> None:
    """Real ablation: `source_only` fixes static HTML/JS bugs via source parsing, yet misses CSS viewport overflow."""
    spec = BUILTIN_SPECS["liveops_dispatch"]
    bp = BUILTIN_BLUEPRINTS[0]
    faults = FaultState(
        overflow_draft_btn=True,
        broken_verify_binding=True,
        missing_safety_handler=True,
    )

    rep_gui = await run_variant_repair_loop(
        spec=spec,
        blueprint=bp,
        variant_dir=tmp_path / "gui_guided",
        initial_faults=faults,
        max_rounds=3,
        repair_mode="gui_guided",
    )
    rep_src = await run_variant_repair_loop(
        spec=spec,
        blueprint=bp,
        variant_dir=tmp_path / "source_only",
        initial_faults=faults,
        max_rounds=3,
        repair_mode="source_only",
    )

    rates_gui = [r.pass_rate for r in rep_gui.rounds]
    assert rates_gui[0] < 1.0
    assert rates_gui[-1] == 1.0
    assert rates_gui == sorted(rates_gui)
    assert rep_gui.final_eval_summary.gate_c_passed is True
    assert rep_gui.final_eval_summary.zero_debug_overlays is True

    # Source-only genuinely repaired the two static JS/HTML defects (pass rate improved over v1!)
    src_fixed = [f for r in rep_src.rounds for f in r.fixed_faults]
    assert set(src_fixed) == {"broken_verify_binding", "missing_safety_handler"}
    assert rep_src.final_pass_rate > rep_src.rounds[0].pass_rate
    # ...but could not see 1440x900 computed CSS overflow (`overflow_draft_btn`), leaving an honest ablation gap
    assert "overflow_draft_btn" not in src_fixed
    assert rep_src.final_pass_rate < rep_gui.final_pass_rate
    assert rep_src.final_eval_summary.gate_c_passed is False


@pytest.mark.asyncio
async def test_full_pipeline_3_diverse_variants_and_resume_idempotency(tmp_path: Path) -> None:
    run_dir = scaffold_run(
        spec_id="liveops_dispatch",
        split="hosted_private",
        style_count=3,
        run_id="e2e_test_run",
        base_dir=tmp_path,
        min_ted=35.0,
    )
    assert "hosted_output" in str(run_dir)

    manifest = await run_pipeline(
        run_dir=run_dir,
        max_rounds=3,
        repair_mode="gui_guided",
        resume=True,
        save_screenshots=True,
    )
    assert manifest.diversity_passed is True
    assert manifest.rendered_diversity_passed is True
    assert len(manifest.variant_ids) == 3
    assert manifest.admitted_tasks == 9  # 3 diverse variants * (easy + normal + hard)
    assert manifest.rejected_tasks == 0
    assert "all_synthesized_tasks.json" in manifest.artifact_sha256
    assert "rendered_diversity_report.json" in manifest.artifact_sha256

    cost = json.loads((run_dir / "cost_summary.json").read_text(encoding="utf-8"))
    assert cost["backend_mode"] == "deterministic_offline"
    assert cost["total_estimated_usd"] == 0.0
    assert cost["total_duration_sec"] > 0

    status = get_run_status(run_dir)
    assert status["admitted_tasks"] == 9
    assert status["rendered_diversity_passed"] is True
    ver = verify_run(run_dir)
    assert ver["all_passed"] is True
    assert ver["rendered_diversity_passed"] is True
    assert ver["min_rendered_ted"] >= 35.0

    # Confirm resume skips already completed stages cleanly
    events_before = RunnerEventLog(run_dir / "runner-events.jsonl").read_all()
    completed_before = [e for e in events_before if e["event"] == "stage_completed"]

    manifest_resumed = await run_pipeline(run_dir=run_dir, max_rounds=3, resume=True)
    events_after = RunnerEventLog(run_dir / "runner-events.jsonl").read_all()
    completed_after = [e for e in events_after if e["event"] == "stage_completed"]

    assert any(e["event"] == "runner_resumed" for e in events_after)
    assert len(completed_after) == len(completed_before)
    assert SplitManifest.load(run_dir / "manifest.json").admitted_tasks == manifest_resumed.admitted_tasks
