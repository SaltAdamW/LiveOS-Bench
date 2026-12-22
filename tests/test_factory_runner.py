"""End-to-end Playwright 1440x900, repair-loop ablation, resume & split isolation tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from factory.builder import FaultState
from factory.diversity import BUILTIN_BLUEPRINTS
from factory.manifest import RunnerEventLog, SplitManifest, assert_split_isolation, resolve_output_root
from factory.repair_loop import run_variant_repair_loop
from factory.runner import get_run_status, run_pipeline, scaffold_run, verify_run
from factory.spec import BUILTIN_SPECS


def test_split_isolation_blocks_public_repo_directories(tmp_path: Path) -> None:
    hosted_root = resolve_output_root("hosted_private", base_dir=tmp_path)
    assert hosted_root.name == "hosted_output"
    with pytest.raises(ValueError, match="Refusing to write hosted_private"):
        assert_split_isolation("hosted_private", tmp_path / "tasks" / "leak")
    with pytest.raises(ValueError, match="Refusing to write hosted_private"):
        assert_split_isolation("hosted_private", tmp_path / "seeds" / "leak")


@pytest.mark.asyncio
async def test_gui_guided_repair_beats_source_only_in_real_playwright(tmp_path: Path) -> None:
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

    rates = [r.pass_rate for r in rep_gui.rounds]
    assert rates[0] < 1.0
    assert rates[-1] == 1.0
    assert rates == sorted(rates)
    assert rep_gui.final_eval_summary.gate_c_passed is True
    assert rep_gui.final_eval_summary.zero_debug_overlays is True

    # Source-only stays stuck at initial failure rate without runtime GUI feedback
    assert rep_src.final_pass_rate == rep_src.rounds[0].pass_rate
    assert rep_src.final_pass_rate < 1.0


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
    assert len(manifest.variant_ids) == 3
    assert manifest.admitted_tasks == 9  # 3 diverse variants * (easy + normal + hard)
    assert manifest.rejected_tasks == 0
    assert "all_synthesized_tasks.json" in manifest.artifact_sha256

    cost = json.loads((run_dir / "cost_summary.json").read_text(encoding="utf-8"))
    assert cost["backend_mode"] == "deterministic_offline"
    assert cost["total_duration_sec"] > 0

    status = get_run_status(run_dir)
    assert status["admitted_tasks"] == 9
    ver = verify_run(run_dir)
    assert ver["all_passed"] is True

    # Confirm resume skips already completed stages cleanly
    events_before = RunnerEventLog(run_dir / "runner-events.jsonl").read_all()
    completed_before = [e for e in events_before if e["event"] == "stage_completed"]

    manifest_resumed = await run_pipeline(run_dir=run_dir, max_rounds=3, resume=True)
    events_after = RunnerEventLog(run_dir / "runner-events.jsonl").read_all()
    completed_after = [e for e in events_after if e["event"] == "stage_completed"]

    assert any(e["event"] == "runner_resumed" for e in events_after)
    assert len(completed_after) == len(completed_before)
    assert SplitManifest.load(run_dir / "manifest.json").admitted_tasks == manifest_resumed.admitted_tasks
