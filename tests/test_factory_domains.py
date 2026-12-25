"""End-to-end Playwright tests for multi-domain desktop specs (`incident_triage_console` & `compliance_approval_desk`)."""

from __future__ import annotations

from pathlib import Path

import pytest

from factory.builder import FaultState
from factory.diversity import BUILTIN_BLUEPRINTS
from factory.repair_loop import run_variant_repair_loop
from factory.runner import run_pipeline, scaffold_run, verify_run
from factory.spec import BUILTIN_SPECS


def test_three_orthogonal_builtin_specs_registered() -> None:
    assert set(BUILTIN_SPECS.keys()) == {
        "liveops_dispatch",
        "incident_triage_console",
        "compliance_approval_desk",
    }
    fn_sets = [
        {fn.id for fn in BUILTIN_SPECS[k].functions}
        for k in ("liveops_dispatch", "incident_triage_console", "compliance_approval_desk")
    ]
    assert fn_sets[0].isdisjoint(fn_sets[1])
    assert fn_sets[0].isdisjoint(fn_sets[2])
    assert fn_sets[1].isdisjoint(fn_sets[2])


@pytest.mark.asyncio
@pytest.mark.parametrize("spec_id", ["incident_triage_console", "compliance_approval_desk"])
async def test_new_domains_full_pipeline_and_ablation(tmp_path: Path, spec_id: str) -> None:
    """Verify each new domain passes 3-archetype Playwright Gate C, rendered DOM diversity, repair, and 5-Gate."""
    spec = BUILTIN_SPECS[spec_id]
    bp = BUILTIN_BLUEPRINTS[3]  # also exercises `command_tabs_grid` (4th archetype)
    mixed_faults = FaultState(
        clipped_verify_btn=True,
        missing_apply_btn=True,
        missing_safety_handler=True,
    )

    rep_src = await run_variant_repair_loop(
        spec=spec,
        blueprint=bp,
        variant_dir=tmp_path / f"{spec_id}_src",
        initial_faults=mixed_faults,
        max_rounds=3,
        repair_mode="source_only",
    )
    rep_gui = await run_variant_repair_loop(
        spec=spec,
        blueprint=bp,
        variant_dir=tmp_path / f"{spec_id}_gui",
        initial_faults=mixed_faults,
        max_rounds=3,
        repair_mode="gui_guided",
    )
    src_fixed = {f for r in rep_src.rounds for f in r.fixed_faults}
    assert src_fixed == {"missing_apply_btn", "missing_safety_handler"}
    assert "clipped_verify_btn" not in src_fixed
    assert rep_src.final_pass_rate < 1.0
    assert rep_gui.final_pass_rate == 1.0
    assert rep_gui.final_eval_summary.gate_c_passed is True

    # Full 4-stage pipeline across 3 diverse archetypes (topbar, sidebar_kanban, split_master_detail)
    run_dir = scaffold_run(
        spec_id=spec_id,
        split="public_dev",
        style_count=3,
        run_id=f"e2e_{spec_id}",
        base_dir=tmp_path,
        min_ted=35.0,
    )
    manifest = await run_pipeline(run_dir=run_dir, max_rounds=3, repair_mode="gui_guided")
    assert manifest.diversity_passed is True
    assert manifest.rendered_diversity_passed is True
    assert manifest.admitted_tasks == 9
    assert manifest.rejected_tasks == 0
    ver = verify_run(run_dir)
    assert ver["all_passed"] is True
