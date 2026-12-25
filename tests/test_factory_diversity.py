"""Unit & real-Playwright tests for declared + rendered DOM Tree-Edit Distance & SVG structural diversity gates."""

from __future__ import annotations

from pathlib import Path

import pytest

from factory.builder import FaultState, render_variant_html
from factory.diversity import (
    BUILTIN_BLUEPRINTS,
    evaluate_blueprint_diversity,
    evaluate_rendered_diversity,
    make_cosmetic_reskin,
    normalized_tree_edit_distance,
    select_diverse_blueprints,
    svg_structural_signature,
    validate_icon_diversity,
)
from factory.gui_eval import extract_rendered_evidence
from factory.runner import run_pipeline, scaffold_run
from factory.spec import BUILTIN_SPECS, IconAsset


def test_identical_layout_trees_have_zero_ted() -> None:
    bp = BUILTIN_BLUEPRINTS[0]
    assert normalized_tree_edit_distance(bp.layout_tree, bp.layout_tree) == 0.0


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


def _collect_roles_and_regions(node: dict) -> tuple[set[str], set[str]]:
    roles = {str(node.get("role", ""))}
    regions = {str(node.get("region", ""))}
    for child in node.get("children", []):
        cr, cg = _collect_roles_and_regions(child)
        roles |= cr
        regions |= cg
    return roles, regions


@pytest.mark.asyncio
async def test_rendered_dom_gate_blocks_fake_declared_tree_with_reskinned_html(tmp_path: Path) -> None:
    """Bypass attempt: declare kanban `layout_tree` + distinct icons in metadata, but render topbar-table HTML."""
    spec = BUILTIN_SPECS["liveops_dispatch"]
    bp_honest = BUILTIN_BLUEPRINTS[0]
    bp_spoofed = BUILTIN_BLUEPRINTS[1].model_copy(
        update={
            "variant_id": "var_spoofed_kanban_claim",
            "archetype": "topbar_table_inline",  # renders identical topbar DOM skeleton despite kanban metadata!
            "primary_color": "#7C3AED",
            "surface_bg": "#FAF5FF",
        }
    )

    # Metadata-only diversity check is fooled because declared layout_tree & icons come from blueprint[1]
    declared_rep = evaluate_blueprint_diversity([bp_honest, bp_spoofed], min_ted_threshold=35.0)
    assert declared_rep.passed is True

    # Real 1440x900 Playwright rendered extraction catches the reskinned HTML immediately
    run_dir = scaffold_run(
        spec_id="liveops_dispatch",
        split="public_dev",
        style_count=2,
        run_id="anti_bypass_dom",
        base_dir=tmp_path,
        min_ted=35.0,
    )
    with pytest.raises(RuntimeError, match="Rendered DOM/SVG diversity gate hard-rejected"):
        await run_pipeline(
            run_dir=run_dir,
            max_rounds=1,
            candidate_blueprints=[bp_honest, bp_spoofed],
            initial_faults=FaultState(),
        )

    # Verify extracted rendered tree contains real semantic roles and normalized spatial regions
    honest_html = tmp_path / "honest.html"
    honest_html.write_text(render_variant_html(spec, bp_honest, FaultState()), encoding="utf-8")
    ev = await extract_rendered_evidence(honest_html)
    roles, regions = _collect_roles_and_regions(ev.layout_tree)
    assert {"nav", "main", "table", "form", "button", "modal"}.issubset(roles)
    assert (regions - {"app"}).issubset({"top", "left", "right", "bottom", "center"})


@pytest.mark.asyncio
async def test_rendered_svg_gate_blocks_fake_declared_icons_with_cloned_dom_svg(tmp_path: Path) -> None:
    """Bypass attempt: genuinely different DOM layouts, fake distinct declared icons, but cloned `<svg>` in DOM."""
    spec = BUILTIN_SPECS["liveops_dispatch"]
    bp_a = BUILTIN_BLUEPRINTS[0]
    bp_b = BUILTIN_BLUEPRINTS[1]
    assert evaluate_blueprint_diversity([bp_a, bp_b]).passed is True

    # Render bp_b with bp_a's icon geometry (recolored only) while keeping bp_b's declared blueprint icons untouched
    bp_b_cloned_icons = bp_b.model_copy(
        update={
            "icons": [
                IconAsset(
                    semantic_role=ic.semantic_role,
                    svg_markup=ic.svg_markup.replace(bp_a.primary_color, "#DC2626"),
                )
                for ic in bp_a.icons
            ]
        }
    )
    html_a = tmp_path / "a.html"
    html_b = tmp_path / "b.html"
    html_a.write_text(render_variant_html(spec, bp_a, FaultState()), encoding="utf-8")
    html_b.write_text(render_variant_html(spec, bp_b_cloned_icons, FaultState()), encoding="utf-8")

    ev_a = await extract_rendered_evidence(html_a)
    ev_b = await extract_rendered_evidence(html_b)
    rep = evaluate_rendered_diversity({"var_a": ev_a, "var_b": ev_b}, min_ted_threshold=35.0)
    assert rep.passed is False
    assert rep.pairs[0].normalized_ted >= 35.0  # layouts genuinely differ
    assert rep.pairs[0].svg_overlap == 1.0  # but rendered SVG primitive geometry collided!
    assert any("RENDERED_SVG_GEOMETRY_COLLISION" in r for r in rep.reasons)
