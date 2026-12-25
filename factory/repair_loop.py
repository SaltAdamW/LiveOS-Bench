"""Iterative GUI-guided repair loop (v1 -> v2 -> v3) mirroring SoftwareGym."""

from __future__ import annotations

import json
import time
from pathlib import Path

from pydantic import BaseModel, Field

from factory.builder import (
    CodeRepairBackend,
    DeterministicRepairBackend,
    FaultState,
    RepairMode,
    apply_repair_patch,
    build_variant_package,
)
from factory.cost import CostLedger
from factory.gui_eval import GuiEvalSummary, evaluate_variant_gui
from factory.spec import SoftwareSpec, StyleBlueprint


class RepairRoundResult(BaseModel):
    round_index: int
    round_label: str
    active_faults_before: list[str]
    fixed_faults: list[str]
    patch_notes: str = ""
    pass_rate: float
    gate_c_passed: bool
    eval_summary_path: str
    app_dir: str


class RepairLoopReport(BaseModel):
    variant_id: str
    repair_mode: RepairMode
    rounds: list[RepairRoundResult] = Field(default_factory=list)
    final_round_label: str
    final_pass_rate: float
    final_eval_summary: GuiEvalSummary


async def run_variant_repair_loop(
    spec: SoftwareSpec,
    blueprint: StyleBlueprint,
    variant_dir: Path,
    ledger: CostLedger | None = None,
    backend: CodeRepairBackend | None = None,
    initial_faults: FaultState | None = None,
    max_rounds: int = 3,
    repair_mode: RepairMode = "gui_guided",
    stop_on_pass: bool = True,
    save_screenshots: bool = False,
    html_override: str | None = None,
) -> RepairLoopReport:
    """Build, GUI-evaluate, and iteratively repair a single variant across v1..vN."""
    repair_backend = backend or DeterministicRepairBackend()
    faults = (
        initial_faults.model_copy(deep=True)
        if initial_faults is not None
        else FaultState(overflow_draft_btn=True, broken_verify_binding=True, missing_safety_handler=True)
    )
    rounds: list[RepairRoundResult] = []
    prev_eval: GuiEvalSummary | None = None
    prev_source: str | None = None

    for r_idx in range(1, max_rounds + 1):
        label = f"v{r_idx}"
        loop_dir = variant_dir / "loop" / label
        app_dir = loop_dir / "coder" / "app"
        eval_dir = loop_dir / "eval"
        faults_before = faults.active_list()
        fixed_now: list[str] = []
        patch_notes = ""

        if r_idx > 1 and prev_eval is not None:
            t0 = time.perf_counter()
            patch = repair_backend.propose_repair(
                spec=spec,
                blueprint=blueprint,
                current_faults=faults,
                eval_summary=prev_eval.model_dump() if repair_mode == "gui_guided" else None,
                repair_mode=repair_mode,
                app_source=prev_source,
            )
            faults = apply_repair_patch(faults, patch)
            fixed_now = list(patch.fixed_faults)
            patch_notes = patch.notes
            if ledger is not None:
                ledger.record(
                    stage=f"repair_{label}",
                    variant_id=blueprint.variant_id,
                    duration_sec=time.perf_counter() - t0,
                    calls=patch.calls,
                    prompt_tokens=patch.prompt_tokens,
                    completion_tokens=patch.completion_tokens,
                    estimated_usd=patch.estimated_usd,
                )

        t_build = time.perf_counter()
        build_variant_package(spec=spec, blueprint=blueprint, out_app_dir=app_dir, faults=faults)
        if html_override is not None:
            (app_dir / "index.html").write_text(html_override, encoding="utf-8")
        if ledger is not None:
            ledger.record(
                stage=f"build_{label}",
                variant_id=blueprint.variant_id,
                duration_sec=time.perf_counter() - t_build,
            )

        prev_source = (app_dir / "index.html").read_text(encoding="utf-8")

        t_eval = time.perf_counter()
        summary = await evaluate_variant_gui(
            spec=spec,
            blueprint=blueprint,
            app_dir=app_dir,
            eval_out_dir=eval_dir,
            round_label=label,
            save_screenshot=save_screenshots,
        )
        if ledger is not None:
            ledger.record(
                stage=f"gui_eval_{label}",
                variant_id=blueprint.variant_id,
                duration_sec=time.perf_counter() - t_eval,
            )

        rounds.append(
            RepairRoundResult(
                round_index=r_idx,
                round_label=label,
                active_faults_before=faults_before,
                fixed_faults=fixed_now,
                patch_notes=patch_notes,
                pass_rate=summary.pass_rate,
                gate_c_passed=summary.gate_c_passed,
                eval_summary_path=str(eval_dir / "summary.json"),
                app_dir=str(app_dir),
            )
        )
        prev_eval = summary
        if stop_on_pass and summary.pass_rate == 1.0 and summary.gate_c_passed:
            break

    assert prev_eval is not None
    report = RepairLoopReport(
        variant_id=blueprint.variant_id,
        repair_mode=repair_mode,
        rounds=rounds,
        final_round_label=rounds[-1].round_label,
        final_pass_rate=prev_eval.pass_rate,
        final_eval_summary=prev_eval,
    )
    (variant_dir / "repair_report.json").write_text(report.model_dump_json(indent=2), encoding="utf-8")
    return report
