"""Variant app builder & pluggable CodeRepairBackend for LiveOS-Factory.

Generates clean, agent-transparent 1440x900 HTML/CSS/JS workbenches across
structurally distinct layout archetypes (table / kanban / master-detail / tabs-grid)
with zero debug overlays or hidden DOM answer hints.
"""

from __future__ import annotations

import html
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar, Literal, Protocol

from pydantic import BaseModel, Field

from factory.domains import DomainTemplate, get_domain, icon_svg
from factory.spec import SoftwareSpec, StyleBlueprint
from factory.static_analysis import analyze_app_source, finding_to_fault

RepairMode = Literal["gui_guided", "source_only"]


class RepairPatch(BaseModel):
    """Repairs enabled for the next build iteration."""

    fixed_faults: list[str] = Field(default_factory=list)
    notes: str = ""
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    estimated_usd: float = 0.0


class FaultState(BaseModel):
    """Tracks unresolved defects in a synthesized variant (used for v1->vN repair loops).

    Source-visible defects are detectable from HTML/JS text alone; render-only defects exist only in
    the computed 1440x900 layout (CSS positioning / parent clipping) and need real GUI evidence.
    """

    # render-only (invisible to static source analysis)
    overflow_draft_btn: bool = False  # CSS class pushes the domain's primary button off-viewport
    clipped_verify_btn: bool = False  # parent `overflow:hidden` pocket clips the apply/verify control
    # source-visible
    broken_verify_binding: bool = False  # bind() uses an undefined selector for the apply control
    missing_safety_handler: bool = False  # safety control has no listener bound
    undefined_filter_id: bool = False  # script reads a non-existent element id
    missing_apply_btn: bool = False  # apply/verify button absent from the HTML

    RENDER_ONLY: ClassVar[tuple[str, ...]] = ("overflow_draft_btn", "clipped_verify_btn")
    SOURCE_VISIBLE: ClassVar[tuple[str, ...]] = (
        "broken_verify_binding",
        "missing_safety_handler",
        "undefined_filter_id",
        "missing_apply_btn",
    )

    def active_list(self) -> list[str]:
        order = ("overflow_draft_btn", "broken_verify_binding", "missing_safety_handler", "clipped_verify_btn", "undefined_filter_id", "missing_apply_btn")
        return [k for k in order if getattr(self, k)]


class CodeRepairBackend(Protocol):
    """Pluggable repair backend (offline deterministic or external Coding LLM)."""

    mode_name: str

    def propose_repair(
        self,
        spec: SoftwareSpec,
        blueprint: StyleBlueprint,
        current_faults: FaultState,
        eval_summary: dict[str, Any] | None,
        repair_mode: RepairMode,
        app_source: str | None = None,
    ) -> RepairPatch: ...


MAX_FIXES_PER_ROUND = 2


@dataclass
class DeterministicRepairBackend:
    """Offline deterministic repair backend for reproducible smoke runs & unit tests.

    Mirrors SoftwareGym Section 4.3 ablation semantics with REAL differences in information:
    - `source_only`: parses the generated HTML/JS (`app_source`) with a static analyzer. It can find and
      fix undefined ids/selectors, missing controls and unbound handlers, but has no browser and no CSS
      engine, so computed-geometry defects (off-viewport overflow, parent clipping) are never surfaced.
    - `gui_guided`: same static analysis PLUS real Playwright evidence (failing cases, bbox, overflow
      targets), which additionally exposes render-only defects.
    """

    mode_name: str = "deterministic_offline"

    def propose_repair(
        self,
        spec: SoftwareSpec,
        blueprint: StyleBlueprint,
        current_faults: FaultState,
        eval_summary: dict[str, Any] | None,
        repair_mode: RepairMode,
        app_source: str | None = None,
    ) -> RepairPatch:
        diagnosed: list[str] = []
        evidence: list[str] = []

        if app_source:
            for finding in analyze_app_source(spec, app_source):
                fault = finding_to_fault(spec, finding)
                evidence.append(f"static:{finding.kind}:{finding.detail}")
                if fault and fault not in diagnosed:
                    diagnosed.append(fault)

        if repair_mode == "gui_guided" and eval_summary:
            reasons = [
                str(c.get("failure_reason", ""))
                for c in eval_summary.get("cases", [])
                if not c.get("passed", False)
            ]
            reasons += [f"VIEWPORT_OVERFLOW:{t}" for t in eval_summary.get("overflow_targets", [])]
            for reason in reasons:
                evidence.append(f"gui:{reason}")
                fault = None
                if reason.startswith("VIEWPORT_OVERFLOW"):
                    fault = "overflow_draft_btn"
                elif reason.startswith("ELEMENT_CLIPPED"):
                    fault = "clipped_verify_btn"
                if fault and fault not in diagnosed:
                    diagnosed.append(fault)

        fixed = [f for f in diagnosed if getattr(current_faults, f, False)][:MAX_FIXES_PER_ROUND]
        views = "source+gui_evidence" if repair_mode == "gui_guided" and eval_summary else "source_only"
        return RepairPatch(
            fixed_faults=fixed,
            notes=f"{repair_mode} ({views}) diagnosed {diagnosed}; applied {fixed}; evidence={evidence[:8]}",
            calls=0,
        )


def apply_repair_patch(faults: FaultState, patch: RepairPatch) -> FaultState:
    data = faults.model_dump()
    for key in patch.fixed_faults:
        if key in data:
            data[key] = False
    return FaultState(**data)


_SELECT_VERB = {
    "topbar_table_inline": "Select",
    "sidebar_kanban_drawer": "Open",
    "split_master_detail": "Inspect",
}


def _render_records_html(domain: DomainTemplate, archetype: str) -> str:
    items = domain.records
    verb = _SELECT_VERB.get(archetype, "Pick")

    def sel_btn(idx: int, rid: str) -> str:
        ctrl = 'data-ctrl="select-target"' if idx == 0 else ""
        return f'<button class="ctrl-btn sm" type="button" {ctrl} data-select="{rid}" data-factory-control="select-{rid}">{verb}</button>'

    if archetype == "topbar_table_inline":
        head = "".join(f"<th>{c}</th>" for c in domain.columns)
        rows = "".join(
            f"""<tr data-rec="{r[0]}"><td><code>{r[0]}</code></td><td>{r[1]}</td><td>{r[2]}</td><td>{r[3]}</td><td>{r[4]}</td><td>{sel_btn(i, r[0])}</td></tr>"""
            for i, r in enumerate(items)
        )
        return f"""<table class="data-table"><thead><tr>{head}<th>Action</th></tr></thead><tbody>{rows}</tbody></table>"""

    if archetype == "sidebar_kanban_drawer":
        cols = "".join(
            f"""<div class="lane"><h4>{r[4]}</h4>
                <div class="card-item" data-rec="{r[0]}">
                  <div class="card-id">{r[0]} · {r[1]}</div>
                  <div class="card-meta">{domain.record_meta(r)}</div>
                  {sel_btn(i, r[0])}
                </div></div>"""
            for i, r in enumerate(items)
        )
        return f"""<div class="kanban-grid">{cols}</div>"""

    if archetype == "split_master_detail":
        lis = "".join(
            f"""<li class="master-item" data-rec="{r[0]}">
              <div><strong>{r[0]}</strong> <span>{r[1]}</span></div>
              {sel_btn(i, r[0])}
            </li>"""
            for i, r in enumerate(items)
        )
        return f"""<ul class="master-list">{lis}</ul>"""

    cards = "".join(
        f"""<article class="grid-card" data-rec="{r[0]}">
          <div class="card-id">{r[0]}</div>
          <div class="card-sku">{r[1]}</div>
          <div class="card-meta">{domain.record_meta(r)} · {r[4]}</div>
          {sel_btn(i, r[0])}
        </article>"""
        for i, r in enumerate(items)
    )
    return f"""<div class="card-matrix">{cards}</div>"""


_CSS = """
  * { box-sizing: border-box; }
  html, body { margin: 0; padding: 0; width: 1440px; height: 900px; overflow-x: hidden; background: __BG__; color: #18181B; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; font-size: 14px; }
  .brand { font-weight: 700; font-size: 15px; color: __PC__; }
  .ic svg { width: 15px; height: 15px; display: inline-block; vertical-align: -2px; margin-right: 4px; }
  .ctrl-input { height: 34px; padding: 0 10px; border: 1px solid #CBD5E1; border-radius: 6px; background: #FFF; font-size: 13px; color: #18181B; width: 150px; }
  .ctrl-btn { height: 34px; padding: 0 12px; border: 1px solid #CBD5E1; border-radius: 6px; background: #FFF; color: #18181B; font-weight: 600; font-size: 13px; cursor: pointer; display: inline-flex; align-items: center; gap: 4px; white-space: nowrap; }
  .ctrl-btn.sm { height: 30px; padding: 0 10px; font-size: 12px; }
  .ctrl-btn.primary { background: __PC__; border-color: __PC__; color: #FFF; }
  .ctrl-btn.primary .ic svg path, .ctrl-btn.primary .ic svg rect, .ctrl-btn.primary .ic svg circle, .ctrl-btn.primary .ic svg line, .ctrl-btn.primary .ic svg polyline { stroke: #FFF !important; }
  .ctrl-btn.primary .ic svg polygon { fill: #FFF !important; stroke: #FFF !important; }
  .ctrl-btn.warn { background: #FFF7ED; border-color: #EA580C; color: #9A3412; }
  .ctrl-label { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; font-weight: 600; color: #475569; }
  .ctrl-group { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .ctrl-form { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
  .actions-row { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .status-chip { display: inline-block; padding: 3px 8px; border-radius: 999px; font-family: ui-monospace, monospace; font-size: 11.5px; background: #E2E8F0; color: #0F172A; }
  .search-wrap { display: inline-flex; align-items: center; gap: 4px; }
  /* Layout 1: Topbar Table */
  .shell-top { display: flex; flex-direction: column; height: 900px; padding: 18px; gap: 12px; }
  .top-nav { display: flex; align-items: center; justify-content: space-between; background: #FFF; border: 1px solid #CBD5E1; border-radius: 8px; padding: 12px 16px; }
  .inline-bar { display: flex; flex-wrap: wrap; gap: 14px; align-items: center; background: #FFF; border: 1px solid #CBD5E1; border-radius: 8px; padding: 12px 16px; }
  .table-pane { flex: 1; background: #FFF; border: 1px solid #CBD5E1; border-radius: 8px; padding: 16px; }
  .pane-row { display: flex; gap: 18px; align-items: flex-start; }
  .pane-row > :first-child { flex: 1; }
  .data-table { width: 100%; border-collapse: collapse; }
  .data-table th, .data-table td { padding: 12px; border-bottom: 1px solid #E2E8F0; text-align: left; }
  /* Layout 2: Sidebar Kanban */
  .shell-kanban { display: grid; grid-template-columns: 250px 1fr 360px; height: 900px; gap: 14px; padding: 14px; }
  .side-rail, .right-drawer { background: #FFF; border: 1px solid #D6D3D1; border-radius: 10px; padding: 16px; display: flex; flex-direction: column; gap: 12px; }
  .kanban-center { min-width: 0; }
  .kanban-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; height: 100%; }
  .lane { background: #F5F5F4; border: 1px solid #E7E5E4; border-radius: 10px; padding: 12px; }
  .card-item { background: #FFF; border: 1px solid #D6D3D1; border-radius: 8px; padding: 12px; display: flex; flex-direction: column; gap: 8px; }
  /* Layout 3: Split Master Detail */
  .shell-split { display: flex; flex-direction: column; height: 900px; padding: 14px; gap: 12px; }
  .split-body { display: grid; grid-template-columns: 420px 1fr; gap: 14px; flex: 1; }
  .master-pane, .detail-pane { background: #FFF; border: 1px solid #99F6E4; border-radius: 10px; padding: 18px; display: flex; flex-direction: column; gap: 12px; }
  .master-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 10px; }
  .master-item { display: flex; justify-content: space-between; align-items: center; border: 1px solid #E2E8F0; border-radius: 8px; padding: 12px; }
  .bottom-dock { background: #FFF; border: 1px solid #99F6E4; border-radius: 8px; padding: 10px 16px; display: flex; justify-content: space-between; font-size: 12px; color: #475569; }
  /* Layout 4: Command Tabs Grid */
  .shell-tabs { display: flex; flex-direction: column; height: 900px; padding: 14px; gap: 12px; }
  .primary-tabs, .secondary-pills, .sticky-bar { background: #FFF; border: 1px solid #C7D2FE; border-radius: 8px; padding: 12px 16px; display: flex; align-items: center; gap: 14px; flex-wrap: wrap; }
  .tab-item.active { color: __PC__; font-weight: 700; border-bottom: 2px solid __PC__; padding-bottom: 2px; }
  .grid-main { flex: 1; display: flex; flex-direction: column; gap: 14px; }
  .card-matrix { display: grid; grid-template-columns: repeat(3, 1fr); gap: 14px; }
  .grid-card { background: #FFF; border: 1px solid #C7D2FE; border-radius: 10px; padding: 16px; display: flex; flex-direction: column; gap: 8px; }
  .toast { position: fixed; top: 18px; right: 18px; background: #18181B; color: #FFF; padding: 10px 14px; border-radius: 8px; font-size: 12.5px; display: none; z-index: 40; }
  .modal { position: fixed; right: 24px; bottom: 24px; background: #FFF; border: 2px solid #EA580C; border-radius: 10px; padding: 14px 16px; display: none; z-index: 50; box-shadow: 0 8px 24px rgba(0,0,0,0.12); }
  /* Render-only defect carriers (computed geometry only; no literal pixel value appears next to the control markup) */
  .dock-end { position: relative; left: 1500px; }
  .clip-pocket { display: inline-block; width: 0; height: 0; overflow: hidden; }
"""

_JS = """
(function () {
  "use strict";
  var state = window.__LIVEOS_FACTORY_STATE = __STATE_INIT__;

  function bind(selector, evt, handler) {
    var el = document.querySelector(selector);
    if (el) el.addEventListener(evt, handler);
  }
  function bindAll(selector, evt, handler) {
    document.querySelectorAll(selector).forEach(function (el) { el.addEventListener(evt, handler); });
  }
  function bindDoc(evt, handler) {
    document.addEventListener(evt, handler);
  }

  function onSearchInput(ev) {
    var q = ev.target.value.trim().toUpperCase();
    state.search_query = q;
    var shown = 0;
    document.querySelectorAll("[data-rec]").forEach(function (el) {
      var match = !q || el.innerText.toUpperCase().indexOf(q) >= 0;
      el.style.display = match ? "" : "none";
      if (match) shown += 1;
    });
    document.getElementById("__FILTER_ID__").textContent = q ? ("filtered: " + shown) : ("all: " + shown);
  }
  function onSelectClick(ev) {
    var rid = ev.currentTarget.getAttribute("data-select");
    state.selected_id = rid;
    document.getElementById("selected-label").textContent = "Selected: " + rid;
  }
__HANDLERS__
  bind("[data-ctrl='search']", "input", onSearchInput);
  bindAll("[data-select]", "click", onSelectClick);
__BINDS__
})();
"""


def render_variant_html(spec: SoftwareSpec, blueprint: StyleBlueprint, faults: FaultState) -> str:
    """Render a clean, zero-debug-overlay 1440x900 runnable HTML app for (`spec`, `blueprint`)."""
    domain = get_domain(spec.spec_id)
    controls = f'<form class="ctrl-form" onsubmit="return false;">{domain.controls(blueprint, faults)}</form>'
    records = _render_records_html(domain, blueprint.archetype)
    panel = domain.panel(blueprint, faults)
    i_search = icon_svg(blueprint, "search")
    title = html.escape(f"{spec.title} - {blueprint.archetype}")
    ph = domain.search_placeholder
    search = (
        f'<label class="search-wrap"><span class="ic">{i_search}</span>'
        f'<input class="ctrl-input" type="text" data-ctrl="search" data-factory-control="search" placeholder="{ph}" aria-label="Search" /></label>'
    )
    status = '<span class="status-chip" id="filter-status">all: 3</span>'

    if blueprint.archetype == "topbar_table_inline":
        layout_html = f"""
        <div class="shell-top">
          <header class="top-nav">
            <div class="brand">{title}</div>
            {search}
            {status}
          </header>
          <section class="inline-bar">{controls}</section>
          <main class="table-pane"><div class="pane-row"><div>{records}</div>{panel}</div></main>
        </div>"""
    elif blueprint.archetype == "sidebar_kanban_drawer":
        layout_html = f"""
        <div class="shell-kanban">
          <aside class="side-rail">
            <div class="brand">{html.escape(spec.title)}</div>
            {search}
            {status}
            {panel}
          </aside>
          <main class="kanban-center">{records}</main>
          <aside class="right-drawer"><h3>Inspector</h3>{controls}</aside>
        </div>"""
    elif blueprint.archetype == "split_master_detail":
        layout_html = f"""
        <div class="shell-split">
          <div class="split-body">
            <aside class="master-pane">
              <div class="brand">{html.escape(spec.title)}</div>
              {search}
              {status}
              {records}
            </aside>
            <article class="detail-pane"><h3>Record Detail Editor</h3>{controls}{panel}</article>
          </div>
          <footer class="bottom-dock"><span>LiveOS Factory Workbench</span><span>{blueprint.variant_id}</span></footer>
        </div>"""
    else:
        layout_html = f"""
        <div class="shell-tabs">
          <nav class="primary-tabs"><div class="brand">{html.escape(spec.title)}</div><span class="tab-item active">Queue</span><span class="tab-item">Audit</span></nav>
          <nav class="secondary-pills">
            {search}
            {status}
          </nav>
          <main class="grid-main">{records}{panel}</main>
          <footer class="sticky-bar">{controls}</footer>
        </div>"""

    filter_id = "filter-stat" if faults.undefined_filter_id else "filter-status"
    state_init = domain.state_init.replace("__VID__", blueprint.variant_id)
    js = (
        _JS.replace("__STATE_INIT__", state_init)
        .replace("__FILTER_ID__", filter_id)
        .replace("__HANDLERS__", domain.handlers_js(faults))
        .replace("__BINDS__", domain.binds_js(faults))
    )
    css = _CSS.replace("__PC__", blueprint.primary_color).replace("__BG__", blueprint.surface_bg) + domain.extra_css

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=1440, initial-scale=1" />
<title>{title}</title>
<style>{css}</style>
</head>
<body>
  {layout_html}
  {domain.overlays}
<script>{js}</script>
</body>
</html>
"""


def build_variant_package(
    spec: SoftwareSpec,
    blueprint: StyleBlueprint,
    out_app_dir: Path,
    faults: FaultState | None = None,
) -> dict[str, Path]:
    """Write a runnable variant package (`index.html`, `spec.json`, `blueprint.json`, `functional_manual.json`)."""
    active_faults = faults or FaultState()
    out_app_dir.mkdir(parents=True, exist_ok=True)
    index_path = out_app_dir / "index.html"
    spec_path = out_app_dir / "spec.json"
    bp_path = out_app_dir / "blueprint.json"
    manual_path = out_app_dir / "functional_manual.json"

    index_path.write_text(render_variant_html(spec, blueprint, active_faults), encoding="utf-8")
    spec_path.write_text(spec.model_dump_json(indent=2), encoding="utf-8")
    bp_path.write_text(blueprint.model_dump_json(indent=2), encoding="utf-8")
    manual = {
        "spec_id": spec.spec_id,
        "variant_id": blueprint.variant_id,
        "archetype": blueprint.archetype,
        "active_faults": active_faults.active_list(),
        "functions": [fn.model_dump() for fn in spec.functions],
    }
    manual_path.write_text(json.dumps(manual, ensure_ascii=False, indent=2), encoding="utf-8")
    return {
        "index_html": index_path,
        "spec_json": spec_path,
        "blueprint_json": bp_path,
        "functional_manual": manual_path,
    }
