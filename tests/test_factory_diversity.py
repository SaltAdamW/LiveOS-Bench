"""Unit tests for Zhang-Shasha Tree-Edit Distance & SVG structural diversity gates."""

from __future__ import annotations

from factory.diversity import (
    BUILTIN_BLUEPRINTS,
    evaluate_blueprint_diversity,
    make_cosmetic_reskin,
    normalized_tree_edit_distance,
    select_diverse_blueprints,
    svg_structural_signature,
    validate_icon_diversity,
)
from factory.spec import IconAsset


def test_identical_layout_trees_have_zero_ted() -> None:
    bp = BUILTIN_BLUEPRINTS[0]
    assert normalized_tree_edit_distance(bp.layout_tree, bp.layout_tree) == 0.0


def test_cosmetic_reskin_is_rejected_by_diversity_and_icon_gates() -> None:
    base = BUILTIN_BLUEPRINTS[0]
    reskin = make_cosmetic_reskin(base, "var_reskin_red", "#DC2626", "#FEF2F2")
    report = evaluate_blueprint_diversity([base, reskin], min_ted_threshold=35.0, min_layout_dims=2)
    assert report.passed is False
    assert report.min_pairwise_ted == 0.0
    assert report.pairs[0].layout_dims_differ == 0
    assert len(report.icon_issues) == len(base.icons)


def test_all_four_builtin_archetypes_pass_structural_diversity_gate() -> None:
    report = evaluate_blueprint_diversity(
        BUILTIN_BLUEPRINTS, min_ted_threshold=35.0, min_layout_dims=2, check_icons=True
    )
    assert report.passed is True, report.model_dump_json(indent=2)
    assert report.min_pairwise_ted >= 35.0
    assert not report.icon_issues
    assert all(p.layout_dims_differ >= 2 for p in report.pairs)


def test_svg_signature_ignores_colors_and_ids() -> None:
    svg_a = '<svg viewBox="0 0 24 24"><circle id="a" cx="12" cy="12" r="8" fill="#111"/></svg>'
    svg_b = '<svg viewBox="0 0 24 24"><circle id="b" cx="12" cy="12" r="8" fill="#F00" stroke="#0F0"/></svg>'
    assert svg_structural_signature(svg_a) == svg_structural_signature(svg_b)


def test_select_diverse_blueprints_skips_reskin_candidate() -> None:
    reskin = make_cosmetic_reskin(BUILTIN_BLUEPRINTS[0], "var_fake_clone", "#9333EA", "#FAF5FF")
    candidates = [BUILTIN_BLUEPRINTS[0], reskin, BUILTIN_BLUEPRINTS[1], BUILTIN_BLUEPRINTS[2]]
    selected, report = select_diverse_blueprints(candidates, target_count=3, min_ted_threshold=35.0)
    assert [b.variant_id for b in selected] == [
        "var_topbar_table",
        "var_sidebar_kanban",
        "var_split_master_detail",
    ]
    assert report.passed is True


def test_icon_gate_detects_color_only_icon_clone() -> None:
    bp1 = BUILTIN_BLUEPRINTS[0].model_copy(
        update={
            "icons": [
                IconAsset(
                    semantic_role="submit",
                    svg_markup='<svg viewBox="0 0 24 24"><path d="M2 12 L22 12" stroke="#000"/></svg>',
                )
            ]
        }
    )
    bp2 = BUILTIN_BLUEPRINTS[1].model_copy(
        update={
            "icons": [
                IconAsset(
                    semantic_role="submit",
                    svg_markup='<svg viewBox="0 0 24 24"><path d="M2 12 L22 12" stroke="#F00"/></svg>',
                )
            ]
        }
    )
    issues = validate_icon_diversity([bp1, bp2])
    assert len(issues) == 1
    assert issues[0].semantic_role == "submit"
