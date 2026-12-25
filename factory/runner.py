"""End-to-end LiveOS-Factory pipeline orchestrator with resume, rendered-DOM diversity gates & split isolation."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from factory.builder import CodeRepairBackend, DeterministicRepairBackend, FaultState, RepairMode
from factory.cost import CostLedger
from factory.diversity import (
    BUILTIN_BLUEPRINTS,
    DiversityReport,
    RenderedDiversityReport,
    evaluate_rendered_diversity,
    select_diverse_blueprints,
)
from factory.evidence_tree import EvidenceFunctionTree, build_evidence_function_tree, save_evidence_tree
from factory.manifest import RunnerEventLog, SplitManifest, assert_split_isolation, resolve_output_root
from factory.repair_loop import RepairLoopReport, run_variant_repair_loop
from factory.spec import BUILTIN_SPECS, SoftwareSpec, SplitType, StyleBlueprint
from factory.task_synth import SynthesizedRealtimeTask, synthesize_tasks_from_evidence, verify_synthesized_task_5gate


def scaffold_run(
    spec_id: str = "liveops_dispatch",
    split: SplitType = "public_dev",
    style_count: int = 3,
    run_id: str = "factory_demo",
    base_dir: Path | None = None,
    min_ted: float = 35.0,
) -> Path:
    """Create run directory, stage config, manifest, and initial event log (no GUI/API calls)."""
    if spec_id not in BUILTIN_SPECS:
        raise ValueError(f"Unknown spec `{spec_id}`. Available: {sorted(BUILTIN_SPECS)}")
    if style_count < 1 or style_count > len(BUILTIN_BLUEPRINTS):
        raise ValueError(f"style_count must be between 1 and {len(BUILTIN_BLUEPRINTS)}")

    out_root = resolve_output_root(split, base_dir=base_dir)
    run_dir = out_root / run_id
    assert_split_isolation(split, run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)

    spec = BUILTIN_SPECS[spec_id]
    config = {
        "run_id": run_id,
        "spec_id": spec_id,
        "split": split,
        "style_count": style_count,
        "min_ted": min_ted,
        "backend_mode": "deterministic_offline",
    }
    (run_dir / "pipeline_config.json").write_text(json.dumps(config, indent=2), encoding="utf-8")
    (run_dir / "spec.json").write_text(spec.model_dump_json(indent=2), encoding="utf-8")

    manifest = SplitManifest(
        run_id=run_id,
        spec_id=spec_id,
        split=split,
        backend_mode="deterministic_offline",
        style_count=style_count,
    )
    manifest.save(run_dir / "manifest.json")

    CostLedger(run_id=run_id, backend_mode="deterministic_offline").save(run_dir / "cost_summary.json")
    RunnerEventLog(run_dir / "runner-events.jsonl").emit("scaffold_created", stage="scaffold", split=split)
    return run_dir


async def run_pipeline(
    run_dir: Path,
    max_rounds: int = 3,
    repair_mode: RepairMode = "gui_guided",
    stop_on_pass: bool = True,
    resume: bool = True,
    save_screenshots: bool = False,
    backend: CodeRepairBackend | None = None,
    candidate_blueprints: list[StyleBlueprint] | None = None,
    initial_faults: FaultState | None = None,
    html_overrides: dict[str, str] | None = None,
) -> SplitManifest:
    """Execute the 4-stage synthesis pipeline with rendered-DOM anti-bypass diversity gates & `--resume`."""
    cfg = json.loads((run_dir / "pipeline_config.json").read_text(encoding="utf-8"))
    split: SplitType = cfg["split"]
    assert_split_isolation(split, run_dir)

    spec = SoftwareSpec.model_validate_json((run_dir / "spec.json").read_text(encoding="utf-8"))
    events = RunnerEventLog(run_dir / "runner-events.jsonl")
    manifest_path = run_dir / "manifest.json"
    cost_path = run_dir / "cost_summary.json"
    manifest = SplitManifest.load(manifest_path)
    repair_backend = backend or DeterministicRepairBackend()
    backend_mode = "deterministic_offline" if repair_backend.mode_name == "deterministic_offline" else "openai_compatible"
    manifest.backend_mode = backend_mode
    ledger = CostLedger.load(cost_path) if cost_path.exists() else CostLedger(cfg["run_id"], backend_mode=backend_mode)
    done = events.completed_keys() if resume else set()

    if resume and done:
        events.emit("runner_resumed", stage="global", completed_count=len(done))
    else:
        events.emit("runner_started", stage="global", repair_mode=repair_mode)

    # Stage 1: Declared Structural Diversity Pre-Selection
    div_path = run_dir / "diversity_report.json"
    sel_bp_path = run_dir / "selected_blueprints.json"
    min_ted = float(cfg["min_ted"])
    if ("design_diversity", "global") not in done or not sel_bp_path.exists():
        events.emit("stage_started", stage="design_diversity")
        t0 = time.perf_counter()
        cands = candidate_blueprints if candidate_blueprints is not None else BUILTIN_BLUEPRINTS
        selected, div_report = select_diverse_blueprints(
            cands,
            target_count=int(cfg["style_count"]),
            min_ted_threshold=min_ted,
        )
        if len(selected) < int(cfg["style_count"]) or not div_report.passed:
            events.emit("gate_failed", stage="design_diversity", reason="INSUFFICIENT_DIVERSE_BLUEPRINTS")
            raise RuntimeError(
                f"Diversity gate failed: selected {len(selected)}/{cfg['style_count']} blueprints (passed={div_report.passed})"
            )
        div_path.write_text(div_report.model_dump_json(indent=2), encoding="utf-8")
        sel_bp_path.write_text(
            json.dumps([b.model_dump() for b in selected], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        ledger.record("design_diversity", duration_sec=time.perf_counter() - t0)
        ledger.save(cost_path)
        manifest.variant_ids = [b.variant_id for b in selected]
        manifest.diversity_passed = div_report.passed
        events.emit("stage_completed", stage="design_diversity", min_ted=div_report.min_pairwise_ted)
    else:
        raw_bps = json.loads(sel_bp_path.read_text(encoding="utf-8"))
        selected = [StyleBlueprint.model_validate(x) for x in raw_bps]
        div_report = DiversityReport.model_validate_json(div_path.read_text(encoding="utf-8"))
        manifest.variant_ids = [b.variant_id for b in selected]
        manifest.diversity_passed = div_report.passed

    rel_artifacts: list[str] = [
        "pipeline_config.json",
        "spec.json",
        "diversity_report.json",
        "selected_blueprints.json",
    ]

    # Stage 2: Build, Playwright 1440x900 GUI Eval & Iterative Repair Loop
    loop_reports: dict[str, RepairLoopReport] = {}
    for bp in selected:
        vdir = run_dir / "software_variants" / bp.variant_id
        rep_path = vdir / "repair_report.json"
        if ("build_eval_repair", bp.variant_id) not in done or not rep_path.exists():
            events.emit("stage_started", stage="build_eval_repair", variant_id=bp.variant_id)
            loop_rep = await run_variant_repair_loop(
                spec=spec,
                blueprint=bp,
                variant_dir=vdir,
                ledger=ledger,
                backend=repair_backend,
                initial_faults=initial_faults,
                max_rounds=max_rounds,
                repair_mode=repair_mode,
                stop_on_pass=stop_on_pass,
                save_screenshots=save_screenshots,
                html_override=(html_overrides or {}).get(bp.variant_id),
            )
            ledger.save(cost_path)
            events.emit(
                "stage_completed",
                stage="build_eval_repair",
                variant_id=bp.variant_id,
                final_round=loop_rep.final_round_label,
                final_pass_rate=loop_rep.final_pass_rate,
            )
        else:
            loop_rep = RepairLoopReport.model_validate_json(rep_path.read_text(encoding="utf-8"))
        loop_reports[bp.variant_id] = loop_rep
        rel_artifacts.append(f"software_variants/{bp.variant_id}/repair_report.json")

    # Stage 2 Anti-Bypass Gate: Real Rendered DOM Layout Tree & Inline SVG Structural Diversity
    rendered_div_path = run_dir / "rendered_diversity_report.json"
    if ("rendered_diversity", "global") not in done or not rendered_div_path.exists():
        events.emit("stage_started", stage="rendered_diversity")
        t_rd = time.perf_counter()
        rendered_div = evaluate_rendered_diversity(
            {vid: rep.final_eval_summary for vid, rep in loop_reports.items()},
            min_ted_threshold=min_ted,
        )
        rendered_div_path.write_text(rendered_div.model_dump_json(indent=2), encoding="utf-8")
        ledger.record("rendered_diversity", duration_sec=time.perf_counter() - t_rd)
        ledger.save(cost_path)
        manifest.rendered_diversity_passed = rendered_div.passed
        manifest.diversity_passed = bool(div_report.passed and rendered_div.passed)
        if not rendered_div.passed:
            manifest.save(manifest_path)
            events.emit("gate_failed", stage="rendered_diversity", reasons=rendered_div.reasons)
            raise RuntimeError(
                f"Rendered DOM/SVG diversity gate hard-rejected variants: {rendered_div.reasons}"
            )
        events.emit(
            "stage_completed",
            stage="rendered_diversity",
            min_rendered_ted=rendered_div.min_pairwise_ted,
            max_svg_overlap=rendered_div.max_pairwise_svg_overlap,
        )
    else:
        rendered_div = RenderedDiversityReport.model_validate_json(rendered_div_path.read_text(encoding="utf-8"))
        manifest.rendered_diversity_passed = rendered_div.passed
        manifest.diversity_passed = bool(div_report.passed and rendered_div.passed)
        if not rendered_div.passed:
            raise RuntimeError(
                f"Rendered DOM/SVG diversity gate hard-rejected variants: {rendered_div.reasons}"
            )

    rel_artifacts.append("rendered_diversity_report.json")

    all_tasks: list[SynthesizedRealtimeTask] = []
    for bp in selected:
        vdir = run_dir / "software_variants" / bp.variant_id
        loop_rep = loop_reports[bp.variant_id]

        # Stage 3: Evidence Gate Function Tree
        ev_path = vdir / "evidence_tree.json"
        if ("evidence_tree", bp.variant_id) not in done or not ev_path.exists():
            events.emit("stage_started", stage="evidence_tree", variant_id=bp.variant_id)
            t_ev = time.perf_counter()
            ev_tree = build_evidence_function_tree(spec, loop_rep.final_eval_summary)
            save_evidence_tree(ev_tree, ev_path)
            ledger.record("evidence_tree", variant_id=bp.variant_id, duration_sec=time.perf_counter() - t_ev)
            ledger.save(cost_path)
            events.emit(
                "stage_completed",
                stage="evidence_tree",
                variant_id=bp.variant_id,
                supported=ev_tree.supported_count,
                excluded=ev_tree.excluded_count,
            )
        else:
            ev_tree = EvidenceFunctionTree.model_validate_json(ev_path.read_text(encoding="utf-8"))

        rel_artifacts.append(f"software_variants/{bp.variant_id}/evidence_tree.json")

        # Stage 4: Dynamic Task Synthesis & Rendered-Diversity + BBox/SLA 5-Gate QA
        tasks_path = vdir / "synthesized_tasks.json"
        if ("task_synthesis_and_5gate", bp.variant_id) not in done or not tasks_path.exists():
            events.emit("stage_started", stage="task_synthesis_and_5gate", variant_id=bp.variant_id)
            if not rendered_div.passed:
                events.emit("gate_failed", stage="task_synthesis_and_5gate", variant_id=bp.variant_id, reason="RENDERED_DIVERSITY_FAILED")
                raise RuntimeError(f"Refusing Stage 4 task synthesis on failed rendered diversity: {rendered_div.reasons}")
            t_sy = time.perf_counter()
            v_tasks = synthesize_tasks_from_evidence(ev_tree, split=split)
            for t in v_tasks:
                verify_synthesized_task_5gate(
                    t,
                    gate_c_visual_passed=loop_rep.final_eval_summary.gate_c_passed,
                    eval_summary=loop_rep.final_eval_summary,
                )
            tasks_path.write_text(
                json.dumps([t.model_dump() for t in v_tasks], ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            ledger.record("task_synthesis_and_5gate", variant_id=bp.variant_id, duration_sec=time.perf_counter() - t_sy)
            ledger.save(cost_path)
            admitted_v = sum(1 for t in v_tasks if t.gate_report and t.gate_report.admitted)
            events.emit(
                "stage_completed",
                stage="task_synthesis_and_5gate",
                variant_id=bp.variant_id,
                total=len(v_tasks),
                admitted=admitted_v,
            )
        else:
            raw_tasks = json.loads(tasks_path.read_text(encoding="utf-8"))
            v_tasks = [SynthesizedRealtimeTask.model_validate(x) for x in raw_tasks]

        rel_artifacts.append(f"software_variants/{bp.variant_id}/synthesized_tasks.json")
        all_tasks.extend(v_tasks)

    all_tasks_path = run_dir / "all_synthesized_tasks.json"
    all_tasks_path.write_text(
        json.dumps([t.model_dump() for t in all_tasks], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    rel_artifacts.extend(["all_synthesized_tasks.json", "cost_summary.json"])

    admitted = sum(1 for t in all_tasks if t.gate_report and t.gate_report.admitted)
    manifest.admitted_tasks = admitted
    manifest.rejected_tasks = len(all_tasks) - admitted
    manifest.completed_stages = sorted({f"{s}:{v}" for s, v in events.completed_keys()})
    manifest.record_hashes(run_dir, rel_artifacts)
    manifest.save(manifest_path)

    events.emit("runner_completed", stage="global", admitted_tasks=admitted, total_tasks=len(all_tasks))
    return manifest


def get_run_status(run_dir: Path) -> dict[str, Any]:
    manifest = SplitManifest.load(run_dir / "manifest.json")
    cost = json.loads((run_dir / "cost_summary.json").read_text(encoding="utf-8"))
    events = RunnerEventLog(run_dir / "runner-events.jsonl").read_all()
    variants: dict[str, Any] = {}
    for vid in manifest.variant_ids:
        rp = run_dir / "software_variants" / vid / "repair_report.json"
        if rp.exists():
            data = json.loads(rp.read_text(encoding="utf-8"))
            variants[vid] = {
                "final_round": data["final_round_label"],
                "final_pass_rate": data["final_pass_rate"],
                "round_pass_rates": {r["round_label"]: r["pass_rate"] for r in data["rounds"]},
            }
    return {
        "run_id": manifest.run_id,
        "split": manifest.split,
        "backend_mode": manifest.backend_mode,
        "diversity_passed": manifest.diversity_passed,
        "rendered_diversity_passed": manifest.rendered_diversity_passed,
        "admitted_tasks": manifest.admitted_tasks,
        "rejected_tasks": manifest.rejected_tasks,
        "total_duration_sec": cost.get("total_duration_sec", 0.0),
        "total_estimated_usd": cost.get("total_estimated_usd", 0.0),
        "events_count": len(events),
        "variants": variants,
    }


def verify_run(run_dir: Path) -> dict[str, Any]:
    """Re-audit rendered DOM/SVG diversity and 5-Gate admission from stored evaluation evidence."""
    cfg = json.loads((run_dir / "pipeline_config.json").read_text(encoding="utf-8"))
    manifest = SplitManifest.load(run_dir / "manifest.json")
    raw_tasks = json.loads((run_dir / "all_synthesized_tasks.json").read_text(encoding="utf-8"))
    tasks = [SynthesizedRealtimeTask.model_validate(x) for x in raw_tasks]

    eval_by_variant: dict[str, Any] = {}
    for vid in manifest.variant_ids:
        rp = run_dir / "software_variants" / vid / "repair_report.json"
        if rp.exists():
            rep = RepairLoopReport.model_validate_json(rp.read_text(encoding="utf-8"))
            eval_by_variant[vid] = rep.final_eval_summary

    rendered_div = evaluate_rendered_diversity(eval_by_variant, min_ted_threshold=float(cfg.get("min_ted", 35.0)))
    admitted: list[str] = []
    rejected: list[str] = []
    for t in tasks:
        ev_sum = eval_by_variant.get(t.variant_id)
        gate_c_ok = ev_sum.gate_c_passed if ev_sum is not None else bool(t.gate_report and t.gate_report.gate_c_visual_passed)
        fresh = verify_synthesized_task_5gate(t, gate_c_visual_passed=gate_c_ok, eval_summary=ev_sum)
        if fresh.admitted and rendered_div.passed:
            admitted.append(t.task_id)
        else:
            rejected.append(t.task_id)

    return {
        "run_id": manifest.run_id,
        "split": manifest.split,
        "backend_mode": manifest.backend_mode,
        "diversity_passed": manifest.diversity_passed,
        "rendered_diversity_passed": rendered_div.passed,
        "min_rendered_ted": rendered_div.min_pairwise_ted,
        "max_svg_overlap": rendered_div.max_pairwise_svg_overlap,
        "admitted_count": len(admitted),
        "rejected_count": len(rejected),
        "admitted_tasks": admitted,
        "rejected_tasks": rejected,
        "all_passed": manifest.diversity_passed and rendered_div.passed and len(tasks) > 0 and len(rejected) == 0,
    }
