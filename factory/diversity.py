"""Structural diversity gates: Zhang-Shasha Tree-Edit Distance & SVG structural signatures.

Prevents synthesized UI variants from collapsing into superficial color swaps.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from itertools import combinations
from typing import Sequence

from pydantic import BaseModel, Field

from factory.spec import IconAsset, LayoutNode, StyleBlueprint


class _IndexedNode:
    __slots__ = ("label", "children", "post_id", "lmd")

    def __init__(self, label: str, children: list["_IndexedNode"]) -> None:
        self.label = label
        self.children = children
        self.post_id = 0
        self.lmd = 0


def _convert_tree(node: LayoutNode) -> _IndexedNode:
    # Deliberately exclude palette/color/text labels; compare pure structural topology
    label = f"{node.tag}:{node.role}:{node.region}"
    return _IndexedNode(label=label, children=[_convert_tree(c) for c in node.children])


def _index_postorder(root: _IndexedNode) -> tuple[list[_IndexedNode], list[int]]:
    nodes: list[_IndexedNode] = []
    keyroots: list[int] = []

    def dfs(n: _IndexedNode, is_leftmost: bool) -> int:
        first_lmd: int | None = None
        for idx, child in enumerate(n.children):
            c_lmd = dfs(child, idx == 0)
            if first_lmd is None:
                first_lmd = c_lmd
        n.post_id = len(nodes)
        n.lmd = n.post_id if first_lmd is None else first_lmd
        nodes.append(n)
        if not is_leftmost:
            keyroots.append(n.post_id)
        return n.lmd

    dfs(root, True)
    keyroots.append(root.post_id)
    keyroots.sort()
    return nodes, keyroots


def zhang_shasha_tree_edit_distance(t1: LayoutNode, t2: LayoutNode) -> int:
    """Exact Zhang-Shasha ordered Tree-Edit Distance between two layout trees."""
    n1, kr1 = _index_postorder(_convert_tree(t1))
    n2, kr2 = _index_postorder(_convert_tree(t2))
    sz1, sz2 = len(n1), len(n2)
    treedist = [[0] * sz2 for _ in range(sz1)]

    for i in kr1:
        for j in kr2:
            i_lmd = n1[i].lmd
            j_lmd = n2[j].lmd
            m = i - i_lmd + 1
            n = j - j_lmd + 1
            fd = [[0] * (n + 1) for _ in range(m + 1)]
            for x in range(1, m + 1):
                fd[x][0] = fd[x - 1][0] + 1
            for y in range(1, n + 1):
                fd[0][y] = fd[0][y - 1] + 1

            for x in range(1, m + 1):
                ni = i_lmd + x - 1
                for y in range(1, n + 1):
                    nj = j_lmd + y - 1
                    cost_sub = 0 if n1[ni].label == n2[nj].label else 1
                    if n1[ni].lmd == i_lmd and n2[nj].lmd == j_lmd:
                        val = min(
                            fd[x - 1][y] + 1,
                            fd[x][y - 1] + 1,
                            fd[x - 1][y - 1] + cost_sub,
                        )
                        fd[x][y] = val
                        treedist[ni][nj] = val
                    else:
                        px = n1[ni].lmd - i_lmd
                        py = n2[nj].lmd - j_lmd
                        fd[x][y] = min(
                            fd[x - 1][y] + 1,
                            fd[x][y - 1] + 1,
                            fd[px][py] + treedist[ni][nj],
                        )
    return treedist[sz1 - 1][sz2 - 1]


def tree_size(node: LayoutNode) -> int:
    return 1 + sum(tree_size(c) for c in node.children)


def normalized_tree_edit_distance(t1: LayoutNode, t2: LayoutNode) -> float:
    """Normalized TED scaled to [0, 100]: 100 * TED(T1, T2) / max(|T1|, |T2|, 1)."""
    ted = zhang_shasha_tree_edit_distance(t1, t2)
    denom = max(tree_size(t1), tree_size(t2), 1)
    return round(min(100.0, 100.0 * ted / denom), 2)


def layout_dimension_diff_count(a: StyleBlueprint, b: StyleBlueprint) -> int:
    da = a.layout_dimensions()
    db = b.layout_dimensions()
    return sum(1 for k in da if da[k] != db[k])


def svg_structural_signature(svg_markup: str) -> str:
    """Extract color- and attribute-invariant geometric signature for an SVG icon."""
    root = ET.fromstring(svg_markup.strip())
    geom_tags = {"path", "circle", "ellipse", "rect", "line", "polygon", "polyline"}
    parts: list[str] = []

    def strip_ns(tag: str) -> str:
        return tag.split("}", 1)[-1].lower()

    for elem in root.iter():
        tag = strip_ns(elem.tag)
        if tag not in geom_tags:
            continue
        if tag == "path":
            d = elem.attrib.get("d", "")
            cmds = "".join(re.findall(r"[MLHVCSQTAZmlhvcsqtaz]", d))
            parts.append(f"path({cmds})")
        elif tag in ("polygon", "polyline"):
            pts = re.findall(r"-?\d+(?:\.\d+)?", elem.attrib.get("points", ""))
            parts.append(f"{tag}(n={len(pts) // 2})")
        else:
            parts.append(tag)
    if not parts:
        raise ValueError("SVG contains no geometric primitives")
    return "|".join(parts)


class PairwiseDiversity(BaseModel):
    variant_a: str
    variant_b: str
    raw_ted: int
    normalized_ted: float
    layout_dims_differ: int
    passed: bool


class IconDiversityIssue(BaseModel):
    semantic_role: str
    variant_a: str
    variant_b: str
    signature: str


class DiversityReport(BaseModel):
    variant_ids: list[str]
    min_ted_threshold: float
    min_layout_dims: int
    min_pairwise_ted: float
    mean_pairwise_ted: float
    pairs: list[PairwiseDiversity] = Field(default_factory=list)
    icon_issues: list[IconDiversityIssue] = Field(default_factory=list)
    passed: bool


def validate_icon_diversity(blueprints: Sequence[StyleBlueprint]) -> list[IconDiversityIssue]:
    """Ensure icons sharing a semantic role across variants differ structurally, not only by color."""
    issues: list[IconDiversityIssue] = []
    sigs: dict[str, list[tuple[str, str]]] = {}
    for bp in blueprints:
        for icon in bp.icons:
            sig = svg_structural_signature(icon.svg_markup)
            sigs.setdefault(icon.semantic_role, []).append((bp.variant_id, sig))
    for role, entries in sorted(sigs.items()):
        for (va, sa), (vb, sb) in combinations(entries, 2):
            if sa == sb:
                issues.append(
                    IconDiversityIssue(semantic_role=role, variant_a=va, variant_b=vb, signature=sa)
                )
    return issues


def evaluate_blueprint_diversity(
    blueprints: Sequence[StyleBlueprint],
    min_ted_threshold: float = 35.0,
    min_layout_dims: int = 2,
    check_icons: bool = True,
) -> DiversityReport:
    """Compute pairwise structural TED, layout-dim diff count, and icon structural gate."""
    pairs: list[PairwiseDiversity] = []
    for a, b in combinations(blueprints, 2):
        raw = zhang_shasha_tree_edit_distance(a.layout_tree, b.layout_tree)
        nted = normalized_tree_edit_distance(a.layout_tree, b.layout_tree)
        dims = layout_dimension_diff_count(a, b)
        pairs.append(
            PairwiseDiversity(
                variant_a=a.variant_id,
                variant_b=b.variant_id,
                raw_ted=raw,
                normalized_ted=nted,
                layout_dims_differ=dims,
                passed=(nted >= min_ted_threshold and dims >= min_layout_dims),
            )
        )
    icon_issues = validate_icon_diversity(blueprints) if check_icons else []
    min_ted = min((p.normalized_ted for p in pairs), default=100.0)
    mean_ted = round(sum(p.normalized_ted for p in pairs) / len(pairs), 2) if pairs else 100.0
    all_ok = all(p.passed for p in pairs) and not icon_issues
    return DiversityReport(
        variant_ids=[b.variant_id for b in blueprints],
        min_ted_threshold=min_ted_threshold,
        min_layout_dims=min_layout_dims,
        min_pairwise_ted=min_ted,
        mean_pairwise_ted=mean_ted,
        pairs=pairs,
        icon_issues=icon_issues,
        passed=all_ok,
    )


def select_diverse_blueprints(
    candidates: Sequence[StyleBlueprint],
    target_count: int,
    min_ted_threshold: float = 35.0,
    min_layout_dims: int = 2,
) -> tuple[list[StyleBlueprint], DiversityReport]:
    """Greedily pick `target_count` mutually distinct blueprints passing all gates."""
    selected: list[StyleBlueprint] = []
    for cand in candidates:
        if len(selected) >= target_count:
            break
        trial = [*selected, cand]
        if len(trial) == 1:
            selected.append(cand)
            continue
        rep = evaluate_blueprint_diversity(
            trial,
            min_ted_threshold=min_ted_threshold,
            min_layout_dims=min_layout_dims,
            check_icons=True,
        )
        if rep.passed:
            selected.append(cand)
    final_report = evaluate_blueprint_diversity(
        selected,
        min_ted_threshold=min_ted_threshold,
        min_layout_dims=min_layout_dims,
        check_icons=True,
    )
    return selected, final_report


# ---------------------------------------------------------------------------------------------
# Rendered-DOM diversity gate (anti-bypass): judges what the browser actually rendered, never the
# blueprint's declared `layout_tree`/`icons`.
# ---------------------------------------------------------------------------------------------


class RenderedPairDiversity(BaseModel):
    variant_a: str
    variant_b: str
    raw_ted: int
    normalized_ted: float
    grid_diff: float
    svg_overlap: float
    shared_svg_signatures: list[str] = Field(default_factory=list)
    passed: bool
    reasons: list[str] = Field(default_factory=list)


class RenderedDiversityReport(BaseModel):
    variant_ids: list[str]
    min_ted_threshold: float
    min_grid_diff: float
    max_svg_overlap: float
    min_pairwise_ted: float
    min_pairwise_grid_diff: float
    max_pairwise_svg_overlap: float
    pairs: list[RenderedPairDiversity] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)
    passed: bool
    reasons: list[str] = Field(default_factory=list)


def rendered_tree_to_layout_node(node: dict) -> LayoutNode:
    """Convert a browser-extracted layout node into a `LayoutNode` (labels = role:region, never raw tags)."""
    role = str(node.get("role", "node"))
    return LayoutNode(
        tag=role,
        role=role,
        region=str(node.get("region", "body")),
        children=[rendered_tree_to_layout_node(c) for c in node.get("children", [])],
    )


def _evidence_fields(ev: object) -> tuple[dict, list[list[str]], list[str]]:
    """Accept RenderedEvidence, GuiEvalSummary, or their dict forms."""
    if isinstance(ev, dict):
        tree = ev.get("layout_tree") or ev.get("rendered_layout_tree") or {}
        grid = ev.get("layout_grid") or ev.get("rendered_layout_grid") or []
        sigs = ev.get("svg_signatures") or ev.get("rendered_svg_signatures") or []
    else:
        tree = getattr(ev, "layout_tree", None) or getattr(ev, "rendered_layout_tree", None) or {}
        grid = getattr(ev, "layout_grid", None) or getattr(ev, "rendered_layout_grid", None) or []
        sigs = getattr(ev, "svg_signatures", None) or getattr(ev, "rendered_svg_signatures", None) or []
    return dict(tree), [list(r) for r in grid], list(sigs)


def _grid_diff(a: list[list[str]], b: list[list[str]]) -> float:
    cells = 0
    diff = 0
    for ra, rb in zip(a, b):
        for ca, cb in zip(ra, rb):
            cells += 1
            diff += int(ca != cb)
    return round(diff / cells, 4) if cells else 0.0


def evaluate_rendered_diversity(
    evidence: "dict[str, object]",
    min_ted_threshold: float = 35.0,
    min_grid_diff: float = 0.12,
    max_svg_overlap: float = 0.5,
) -> RenderedDiversityReport:
    """Hard-reject variants whose REAL rendered DOM tree / layout raster / `<svg>` geometry collide.

    Fail-closed: a variant with no rendered layout tree or no rendered `<svg>` is rejected outright.
    Two variants pass only if rendered NormTED >= `min_ted_threshold`, the rendered role raster differs by
    at least `min_grid_diff`, and rendered SVG signature overlap is <= `max_svg_overlap`.
    """
    ids = list(evidence.keys())
    parsed: dict[str, tuple[LayoutNode, list[list[str]], set[str]]] = {}
    missing: list[str] = []
    reasons: list[str] = []
    for vid in ids:
        tree, grid, sigs = _evidence_fields(evidence[vid])
        if not tree or not tree.get("children"):
            missing.append(f"{vid}:NO_RENDERED_LAYOUT_TREE")
            continue
        if not sigs:
            missing.append(f"{vid}:NO_RENDERED_SVG")
            continue
        parsed[vid] = (rendered_tree_to_layout_node(tree), grid, set(sigs))

    pairs: list[RenderedPairDiversity] = []
    for va, vb in combinations([v for v in ids if v in parsed], 2):
        ta, ga, sa = parsed[va]
        tb, gb, sb = parsed[vb]
        raw = zhang_shasha_tree_edit_distance(ta, tb)
        nted = normalized_tree_edit_distance(ta, tb)
        gdiff = _grid_diff(ga, gb)
        shared = sorted(sa & sb)
        overlap = round(len(shared) / max(1, min(len(sa), len(sb))), 4)
        why: list[str] = []
        if nted < min_ted_threshold:
            why.append(f"RENDERED_TREE_COLLISION(nted={nted}<{min_ted_threshold})")
        if gdiff < min_grid_diff:
            why.append(f"RENDERED_LAYOUT_RASTER_COLLISION(diff={gdiff}<{min_grid_diff})")
        if overlap > max_svg_overlap:
            why.append(f"RENDERED_SVG_GEOMETRY_COLLISION(overlap={overlap}>{max_svg_overlap})")
        pairs.append(
            RenderedPairDiversity(
                variant_a=va,
                variant_b=vb,
                raw_ted=raw,
                normalized_ted=nted,
                grid_diff=gdiff,
                svg_overlap=overlap,
                shared_svg_signatures=shared,
                passed=not why,
                reasons=why,
            )
        )
        reasons.extend(f"{va}~{vb}:{w}" for w in why)
    reasons.extend(missing)
    return RenderedDiversityReport(
        variant_ids=ids,
        min_ted_threshold=min_ted_threshold,
        min_grid_diff=min_grid_diff,
        max_svg_overlap=max_svg_overlap,
        min_pairwise_ted=min((p.normalized_ted for p in pairs), default=100.0),
        min_pairwise_grid_diff=min((p.grid_diff for p in pairs), default=1.0),
        max_pairwise_svg_overlap=max((p.svg_overlap for p in pairs), default=0.0),
        pairs=pairs,
        missing_evidence=missing,
        passed=bool(ids) and not missing and all(p.passed for p in pairs),
        reasons=reasons,
    )


def _icon_set(variant_idx: int, color: str) -> list[IconAsset]:
    """Return structurally distinct SVG icon sets per layout archetype."""
    if variant_idx == 0:
        return [
            IconAsset(semantic_role="search", svg_markup=f'<svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="6" stroke="{color}" fill="none"/><line x1="16" y1="16" x2="21" y2="21" stroke="{color}"/></svg>'),
            IconAsset(semantic_role="verify", svg_markup=f'<svg viewBox="0 0 24 24"><path d="M4 12 L9 17 L20 6" stroke="{color}" fill="none"/></svg>'),
            IconAsset(semantic_role="submit", svg_markup=f'<svg viewBox="0 0 24 24"><polygon points="4,4 20,12 4,20" fill="{color}"/></svg>'),
            IconAsset(semantic_role="alert", svg_markup=f'<svg viewBox="0 0 24 24"><polygon points="12,3 22,20 2,20" stroke="{color}" fill="none"/><line x1="12" y1="9" x2="12" y2="14" stroke="{color}"/></svg>'),
        ]
    if variant_idx == 1:
        return [
            IconAsset(semantic_role="search", svg_markup=f'<svg viewBox="0 0 24 24"><rect x="4" y="4" width="11" height="11" rx="3" stroke="{color}" fill="none"/><path d="M15 15 L21 21" stroke="{color}"/></svg>'),
            IconAsset(semantic_role="verify", svg_markup=f'<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9" stroke="{color}" fill="none"/><path d="M8 12 L11 15 L16 9" stroke="{color}" fill="none"/></svg>'),
            IconAsset(semantic_role="submit", svg_markup=f'<svg viewBox="0 0 24 24"><path d="M4 12 H18 M13 7 L19 12 L13 17" stroke="{color}" fill="none"/></svg>'),
            IconAsset(semantic_role="alert", svg_markup=f'<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9" stroke="{color}" fill="none"/><circle cx="12" cy="17" r="1" fill="{color}"/><rect x="11" y="7" width="2" height="6" fill="{color}"/></svg>'),
        ]
    if variant_idx == 2:
        return [
            IconAsset(semantic_role="search", svg_markup=f'<svg viewBox="0 0 24 24"><ellipse cx="10" cy="10" rx="6" ry="5" stroke="{color}" fill="none"/><polyline points="14,14 19,19 21,17" stroke="{color}" fill="none"/></svg>'),
            IconAsset(semantic_role="verify", svg_markup=f'<svg viewBox="0 0 24 24"><rect x="3" y="3" width="18" height="18" stroke="{color}" fill="none"/><polyline points="7,12 10,15 17,8" stroke="{color}" fill="none"/></svg>'),
            IconAsset(semantic_role="submit", svg_markup=f'<svg viewBox="0 0 24 24"><rect x="3" y="6" width="13" height="12" stroke="{color}" fill="none"/><polygon points="16,9 22,12 16,15" fill="{color}"/></svg>'),
            IconAsset(semantic_role="alert", svg_markup=f'<svg viewBox="0 0 24 24"><path d="M12 2 L21 12 L12 22 L3 12 Z" stroke="{color}" fill="none"/><circle cx="12" cy="16" r="1.2" fill="{color}"/></svg>'),
        ]
    return [
        IconAsset(semantic_role="search", svg_markup=f'<svg viewBox="0 0 24 24"><path d="M3 7 H15 M3 12 H11 M3 17 H13" stroke="{color}"/><circle cx="18" cy="15" r="3.5" stroke="{color}" fill="none"/></svg>'),
        IconAsset(semantic_role="verify", svg_markup=f'<svg viewBox="0 0 24 24"><polygon points="12,2 21,7 21,17 12,22 3,17 3,7" stroke="{color}" fill="none"/><line x1="8" y1="12" x2="16" y2="12" stroke="{color}"/></svg>'),
        IconAsset(semantic_role="submit", svg_markup=f'<svg viewBox="0 0 24 24"><polyline points="4,16 12,5 20,16" stroke="{color}" fill="none"/><rect x="6" y="17" width="12" height="3" fill="{color}"/></svg>'),
        IconAsset(semantic_role="alert", svg_markup=f'<svg viewBox="0 0 24 24"><rect x="4" y="4" width="16" height="16" rx="4" stroke="{color}" fill="none"/><polyline points="8,12 11,9 13,15 16,12" stroke="{color}" fill="none"/></svg>'),
    ]


BUILTIN_BLUEPRINTS: list[StyleBlueprint] = [
    StyleBlueprint(
        variant_id="var_topbar_table",
        archetype="topbar_table_inline",
        nav_position="top",
        workspace_topology="dense_table",
        action_placement="inline_toolbar",
        modal_anchor="center",
        palette_name="slate_paper",
        density="compact",
        primary_color="#0F172A",
        surface_bg="#F8FAFC",
        layout_tree=LayoutNode(
            tag="shell",
            role="root",
            region="app",
            children=[
                LayoutNode(
                    tag="header",
                    role="nav_top",
                    region="top",
                    children=[
                        LayoutNode(tag="div", role="brand", region="top"),
                        LayoutNode(tag="input", role="search_bar", region="top"),
                        LayoutNode(tag="span", role="clock_chip", region="top"),
                    ],
                ),
                LayoutNode(
                    tag="main",
                    role="table_workspace",
                    region="center",
                    children=[
                        LayoutNode(
                            tag="div",
                            role="inline_toolbar",
                            region="top",
                            children=[
                                LayoutNode(tag="input", role="qty_input", region="toolbar"),
                                LayoutNode(tag="input", role="verify_input", region="toolbar"),
                                LayoutNode(tag="button", role="draft_btn", region="toolbar"),
                                LayoutNode(tag="button", role="safety_btn", region="toolbar"),
                            ],
                        ),
                        LayoutNode(
                            tag="table",
                            role="dense_grid",
                            region="center",
                            children=[
                                LayoutNode(tag="thead", role="columns", region="center"),
                                LayoutNode(tag="tbody", role="rows", region="center"),
                            ],
                        ),
                    ],
                ),
            ],
        ),
        icons=_icon_set(0, "#0F172A"),
    ),
    StyleBlueprint(
        variant_id="var_sidebar_kanban",
        archetype="sidebar_kanban_drawer",
        nav_position="left",
        workspace_topology="kanban_board",
        action_placement="right_drawer",
        modal_anchor="right_slide",
        palette_name="warm_stone",
        density="comfortable",
        primary_color="#C2410C",
        surface_bg="#FAFAF9",
        layout_tree=LayoutNode(
            tag="frame",
            role="kanban_shell",
            region="app",
            children=[
                LayoutNode(
                    tag="aside",
                    role="sidebar_rail",
                    region="left",
                    children=[
                        LayoutNode(tag="div", role="logo_stack", region="left"),
                        LayoutNode(tag="nav", role="lane_links", region="left"),
                    ],
                ),
                LayoutNode(
                    tag="section",
                    role="board_columns",
                    region="center",
                    children=[
                        LayoutNode(tag="div", role="col_incoming", region="center"),
                        LayoutNode(tag="div", role="col_active", region="center"),
                        LayoutNode(tag="div", role="col_hold", region="center"),
                    ],
                ),
                LayoutNode(
                    tag="aside",
                    role="inspector_drawer",
                    region="right",
                    children=[
                        LayoutNode(tag="form", role="editor_stack", region="right"),
                        LayoutNode(tag="div", role="drawer_actions", region="right"),
                    ],
                ),
            ],
        ),
        icons=_icon_set(1, "#C2410C"),
    ),
    StyleBlueprint(
        variant_id="var_split_master_detail",
        archetype="split_master_detail",
        nav_position="bottom",
        workspace_topology="master_detail",
        action_placement="detail_footer",
        modal_anchor="top_right",
        palette_name="deep_teal",
        density="spacious",
        primary_color="#0F766E",
        surface_bg="#F0FDFA",
        layout_tree=LayoutNode(
            tag="viewport",
            role="split_root",
            region="app",
            children=[
                LayoutNode(
                    tag="div",
                    role="split_panes",
                    region="center",
                    children=[
                        LayoutNode(
                            tag="list",
                            role="master_queue",
                            region="left",
                            children=[
                                LayoutNode(tag="input", role="quick_filter", region="left"),
                                LayoutNode(tag="ul", role="queue_items", region="left"),
                            ],
                        ),
                        LayoutNode(
                            tag="article",
                            role="detail_pane",
                            region="right",
                            children=[
                                LayoutNode(tag="header", role="record_banner", region="right"),
                                LayoutNode(tag="section", role="record_fields", region="right"),
                                LayoutNode(tag="footer", role="detail_footer", region="right"),
                            ],
                        ),
                    ],
                ),
                LayoutNode(tag="footer", role="bottom_dock", region="bottom"),
            ],
        ),
        icons=_icon_set(2, "#0F766E"),
    ),
    StyleBlueprint(
        variant_id="var_tabs_card_grid",
        archetype="command_tabs_grid",
        nav_position="dual_tabs",
        workspace_topology="card_grid",
        action_placement="bottom_bar",
        modal_anchor="bottom_right",
        palette_name="indigo_desk",
        density="comfortable",
        primary_color="#3730A3",
        surface_bg="#F5F6FA",
        layout_tree=LayoutNode(
            tag="canvas",
            role="tabbed_desk",
            region="app",
            children=[
                LayoutNode(tag="nav", role="primary_tabs", region="top"),
                LayoutNode(tag="nav", role="secondary_pills", region="top"),
                LayoutNode(
                    tag="grid",
                    role="card_matrix",
                    region="center",
                    children=[
                        LayoutNode(tag="card", role="slot_a", region="center"),
                        LayoutNode(tag="card", role="slot_b", region="center"),
                        LayoutNode(tag="card", role="slot_c", region="center"),
                        LayoutNode(tag="card", role="slot_d", region="center"),
                    ],
                ),
                LayoutNode(
                    tag="bar",
                    role="sticky_bottom_bar",
                    region="bottom",
                    children=[
                        LayoutNode(tag="span", role="selection_chip", region="bottom"),
                        LayoutNode(tag="div", role="bottom_cta_group", region="bottom"),
                    ],
                ),
            ],
        ),
        icons=_icon_set(3, "#3730A3"),
    ),
]


def make_cosmetic_reskin(base: StyleBlueprint, variant_id: str, primary_color: str, surface_bg: str) -> StyleBlueprint:
    """Create a color-only clone of `base` (used to verify that the diversity gate rejects reskins)."""
    return base.model_copy(
        update={
            "variant_id": variant_id,
            "palette_name": f"reskin_{variant_id}",
            "primary_color": primary_color,
            "surface_bg": surface_bg,
            "icons": [
                IconAsset(
                    semantic_role=ic.semantic_role,
                    svg_markup=ic.svg_markup.replace(base.primary_color, primary_color),
                )
                for ic in base.icons
            ],
        }
    )
