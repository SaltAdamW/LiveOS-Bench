"""Unit tests for Evidence Gate function tree and physics-grounded LispKernel 5-Gate QA."""

from __future__ import annotations

from factory.evidence_tree import build_evidence_function_tree
from factory.gui_eval import BoundingBox, GuiCaseResult, GuiEvalSummary
from factory.spec import BUILTIN_SPECS
from factory.task_synth import synthesize_tasks_from_evidence, verify_synthesized_task_5gate


def test_evidence_gate_excludes_failed_untested_and_overflow_leaves() -> None:
    spec = BUILTIN_SPECS["liveops_dispatch"]
    summary = GuiEvalSummary(
        variant_id="var_test",
        round_label="v1",
        app_dir="/tmp/app",
        viewport=(1440, 900),
        zero_debug_overlays=True,
        cases=[
            GuiCaseResult(
                case_id="c1",
                function_id="fn_search_filter",
                passed=True,
                checkpoint="filter_status_contains:filtered",
                bbox=BoundingBox(x=20, y=20, width=150, height=34),
            ),
            GuiCaseResult(
                case_id="c2",
                function_id="fn_select_item",
                passed=True,
                checkpoint="selected_label_nonempty",
                bbox=BoundingBox(x=40, y=180, width=90, height=30),
            ),
            GuiCaseResult(
                case_id="c3",
                function_id="fn_edit_qty",
                passed=False,
                checkpoint="qty_preview_equals:16",
                bbox=BoundingBox(x=200, y=80, width=120, height=34),
                failure_reason="CHECKPOINT_MISMATCH",
            ),
            GuiCaseResult(
                case_id="c4",
                function_id="fn_save_draft",
                passed=True,
                checkpoint="status_equals:DRAFT",
                bbox=BoundingBox(x=1390, y=80, width=120, height=34),  # overflows 1440px!
            ),
            # fn_enter_verify and fn_safety_confirm omitted -> UNTESTED
        ],
    )
    tree = build_evidence_function_tree(spec, summary)
    supported_ids = {lf.function_id for lf in tree.supported_leaves()}
    excluded = {lf.function_id: lf.excluded_reason for lf in tree.excluded_leaves()}
    assert supported_ids == {"fn_search_filter", "fn_select_item"}
    assert excluded["fn_edit_qty"] == "CHECKPOINT_MISMATCH"
    assert excluded["fn_save_draft"] == "INVALID_OR_OVERFLOW_BBOX"
    assert excluded["fn_enter_verify"] == "UNTESTED"
    assert excluded["fn_safety_confirm"] == "UNTESTED"

    tasks = synthesize_tasks_from_evidence(tree, split="hosted_private")
    assert len(tasks) == 2  # easy + normal only, no hard because only 2 verified leaves
    for t in tasks:
        assert set(t.function_ids).issubset(supported_ids)
        assert set(t.evidence_case_ids).issubset({"c1", "c2"})
        assert set(t.leaf_bboxes.keys()) == set(t.function_ids)


def test_evidence_gate_blocks_all_leaves_when_debug_overlay_present() -> None:
    spec = BUILTIN_SPECS["liveops_dispatch"]
    summary = GuiEvalSummary(
        variant_id="var_debug_leak",
        round_label="v1",
        app_dir="/tmp/app",
        viewport=(1440, 900),
        zero_debug_overlays=False,
        cases=[
            GuiCaseResult(
                case_id="c1",
                function_id="fn_search_filter",
                passed=True,
                checkpoint="filter_status_contains:filtered",
                bbox=BoundingBox(x=20, y=20, width=150, height=34),
            )
        ],
    )
    tree = build_evidence_function_tree(spec, summary)
    assert tree.supported_count == 0
    assert synthesize_tasks_from_evidence(tree) == []


def test_synthesized_tasks_pass_real_lisp_kernel_5gate_qa() -> None:
    spec = BUILTIN_SPECS["liveops_dispatch"]
    summary = GuiEvalSummary(
        variant_id="var_ok",
        round_label="v3",
        app_dir="/tmp/app",
        viewport=(1440, 900),
        zero_debug_overlays=True,
        gate_c_passed=True,
        cases=[
            GuiCaseResult(
                case_id=f"ok_{i}",
                function_id=fn.id,
                passed=True,
                checkpoint=fn.acceptance_checkpoint,
                bbox=BoundingBox(x=40, y=40 + i * 50, width=120, height=32),
            )
            for i, fn in enumerate(spec.functions)
        ],
    )
    tree = build_evidence_function_tree(spec, summary)
    tasks = synthesize_tasks_from_evidence(tree, split="hosted_private")
    assert [t.difficulty for t in tasks] == ["easy", "normal", "hard"]

    for t in tasks:
        rep = verify_synthesized_task_5gate(t, gate_c_visual_passed=True, eval_summary=summary)
        assert rep.gate_0_null_wait_score == 0.0
        assert rep.gate_0_only_done_score == 0.0
        assert rep.gate_0_blind_click_score == 0.0
        assert rep.gate_0_null_score == 0.0
        assert rep.gate_0_passed is True
        assert rep.gate_a_live_score == 1.0
        assert rep.gate_b_frozen_score == 1.0
        assert rep.gate_b_live_score == 0.0
        assert rep.gate_b_latency_tax == 1.0
        assert rep.gate_d_intrinsic_iq_tax >= 0.4
        assert rep.admitted is True

    # Failing Gate C must block admission
    rep_fail = verify_synthesized_task_5gate(tasks[0], gate_c_visual_passed=False, eval_summary=summary)
    assert rep_fail.admitted is False


def test_5gate_rejects_ungrounded_or_overflow_bbox_tasks() -> None:
    """Tasks without real measured in-viewport bboxes cannot pass 5-Gate (no fake primary_done shortcut)."""
    spec = BUILTIN_SPECS["incident_triage_console"]
    summary = GuiEvalSummary(
        variant_id="var_inc",
        round_label="v3",
        app_dir="/tmp/app",
        viewport=(1440, 900),
        zero_debug_overlays=True,
        gate_c_passed=True,
        cases=[
            GuiCaseResult(
                case_id=f"inc_{i}",
                function_id=fn.id,
                passed=True,
                checkpoint=fn.acceptance_checkpoint,
                bbox=BoundingBox(x=60, y=50 + i * 60, width=140, height=34),
            )
            for i, fn in enumerate(spec.functions)
        ],
    )
    tree = build_evidence_function_tree(spec, summary)
    tasks = synthesize_tasks_from_evidence(tree, split="public_dev")
    hard = tasks[-1]

    # Strip measured bboxes -> oracle cannot ground clicks -> Gate A must fail
    stripped = hard.model_copy(update={"leaf_bboxes": {}})
    rep_no_box = verify_synthesized_task_5gate(stripped, gate_c_visual_passed=True)
    assert rep_no_box.gate_a_live_score == 0.0
    assert rep_no_box.admitted is False

    # Corrupt one case in eval_summary to failed -> Gate A refuses admission
    bad_summary = summary.model_copy(deep=True)
    bad_summary.cases[0].passed = False
    rep_bad_eval = verify_synthesized_task_5gate(hard, gate_c_visual_passed=True, eval_summary=bad_summary)
    assert rep_bad_eval.gate_a_live_score == 0.0
    assert rep_bad_eval.admitted is False
