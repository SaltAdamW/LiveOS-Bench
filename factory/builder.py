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
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field

from factory.spec import SoftwareSpec, StyleBlueprint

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
    """Tracks unresolved defects in a synthesized variant (used for v1->v3 repair loops)."""

    overflow_draft_btn: bool = False
    broken_verify_binding: bool = False
    missing_safety_handler: bool = False

    def active_list(self) -> list[str]:
        out: list[str] = []
        if self.overflow_draft_btn:
            out.append("overflow_draft_btn")
        if self.broken_verify_binding:
            out.append("broken_verify_binding")
        if self.missing_safety_handler:
            out.append("missing_safety_handler")
        return out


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
    ) -> RepairPatch: ...


@dataclass
class DeterministicRepairBackend:
    """Offline deterministic repair backend for reproducible smoke runs & unit tests.

    Faithfully mirrors SoftwareGym Section 4.3 ablation semantics:
    - In `gui_guided` mode, repairs defects surfaced by runtime GUI failure traces.
    - In `source_only` mode (when `eval_summary` is ignored), does not fix visual/runtime
      defects that require screenshot/bbox feedback (e.g., off-screen overflow).
    """

    mode_name: str = "deterministic_offline"

    def propose_repair(
        self,
        spec: SoftwareSpec,
        blueprint: StyleBlueprint,
        current_faults: FaultState,
        eval_summary: dict[str, Any] | None,
        repair_mode: RepairMode,
    ) -> RepairPatch:
        if repair_mode == "source_only" or not eval_summary:
            # Source-only cannot reliably detect viewport overflow or unrendered toast binding
            return RepairPatch(
                fixed_faults=[],
                notes="source_only mode received no runtime GUI evidence; visual/interaction defects left unresolved.",
                calls=0,
            )

        fixed: list[str] = []
        failures_text = " ".join(
            f"{c.get('case_id', '')}:{c.get('failure_reason', '')}"
            for c in eval_summary.get("cases", [])
            if not c.get("passed", False)
        )
        overflow_targets = " ".join(eval_summary.get("overflow_targets", []))
        combined = f"{failures_text} {overflow_targets}".lower()

        if current_faults.overflow_draft_btn and (
            "overflow" in combined or "save-draft" in combined or "fn_save_draft" in combined
        ):
            fixed.append("overflow_draft_btn")
        if current_faults.broken_verify_binding and (
            "verify" in combined or "fn_enter_verify" in combined
        ):
            fixed.append("broken_verify_binding")
        if current_faults.missing_safety_handler and (
            "safety" in combined or "fn_safety_confirm" in combined
        ):
            fixed.append("missing_safety_handler")

        # Fix at most 2 defects per round so v1 -> v2 -> v3 progression is realistic & observable
        fixed = fixed[:2]
        return RepairPatch(
            fixed_faults=fixed,
            notes=f"gui_guided repair applied patches from GUI failure evidence: {fixed}",
            calls=0,
        )


def apply_repair_patch(faults: FaultState, patch: RepairPatch) -> FaultState:
    data = faults.model_dump()
    for key in patch.fixed_faults:
        if key in data:
            data[key] = False
    return FaultState(**data)


def _icon_svg(blueprint: StyleBlueprint, role: str) -> str:
    for ic in blueprint.icons:
        if ic.semantic_role == role:
            return ic.svg_markup
    return ""


def _render_controls_html(blueprint: StyleBlueprint, faults: FaultState) -> str:
    draft_style = ' style="position:relative;left:1200px;"' if faults.overflow_draft_btn else ""
    i_search = _icon_svg(blueprint, "search")
    i_verify = _icon_svg(blueprint, "verify")
    i_submit = _icon_svg(blueprint, "submit")
    i_alert = _icon_svg(blueprint, "alert")
    return f"""
      <div class="ctrl-group">
        <label class="ctrl-label">Qty <input class="ctrl-input" type="text" data-ctrl="qty" data-factory-control="qty" value="12" aria-label="Quantity" /></label>
        <span class="status-chip" id="qty-preview">Qty: 12</span>
      </div>
      <div class="ctrl-group">
        <label class="ctrl-label">Code <input class="ctrl-input" type="text" data-ctrl="verify" data-factory-control="verify" placeholder="----" aria-label="Verification Code" /></label>
        <button class="ctrl-btn" type="button" data-ctrl="apply-verify" data-factory-control="apply-verify"><span class="ic">{i_verify}</span>Verify</button>
        <span class="status-chip" id="verify-badge">UNVERIFIED</span>
      </div>
      <div class="ctrl-group actions-row">
        <button class="ctrl-btn primary" type="button" data-ctrl="save-draft" data-factory-control="save-draft"{draft_style}><span class="ic">{i_submit}</span>Save Draft</button>
        <button class="ctrl-btn warn" type="button" data-ctrl="safety-hold" data-factory-control="safety-hold"><span class="ic">{i_alert}</span>Hold High-Risk</button>
        <span class="status-chip" id="status-chip">OPEN</span>
        <span class="status-chip" id="selected-label">None</span>
      </div>
      <div class="search-hint-hidden" style="display:none;">{i_search}</div>
    """


def _render_records_html(archetype: str) -> str:
    items = [
        ("REC-101", "ALPHA-SERVER", "12", "$14,200", "Active"),
        ("REC-102", "BETA-STORAGE", "8", "$6,800", "Queued"),
        ("REC-103", "GAMMA-HOLD", "1", "$620,000", "High-Risk"),
    ]
    if archetype == "topbar_table_inline":
        rows = "".join(
            f"""<tr data-rec="{rid}">
              <td><code>{rid}</code></td><td>{sku}</td><td>{qty}</td><td>{amt}</td><td>{st}</td>
              <td><button class="ctrl-btn sm" type="button" {'data-ctrl="select-target"' if idx == 0 else ''} data-select="{rid}" data-factory-control="select-{rid}">Select</button></td>
            </tr>"""
            for idx, (rid, sku, qty, amt, st) in enumerate(items)
        )
        return f"""<table class="data-table"><thead><tr><th>ID</th><th>SKU</th><th>Qty</th><th>Amount</th><th>State</th><th>Action</th></tr></thead><tbody>{rows}</tbody></table>"""

    if archetype == "sidebar_kanban_drawer":
        cols = []
        for idx, (rid, sku, qty, amt, st) in enumerate(items):
            sel_attr = 'data-ctrl="select-target"' if idx == 0 else ""
            cols.append(
                f"""<div class="lane"><h4>{st}</h4>
                <div class="card-item" data-rec="{rid}">
                  <div class="card-id">{rid} · {sku}</div>
                  <div class="card-meta">Qty {qty} · {amt}</div>
                  <button class="ctrl-btn sm" type="button" {sel_attr} data-select="{rid}" data-factory-control="select-{rid}">Open</button>
                </div></div>"""
            )
        return f"""<div class="kanban-grid">{''.join(cols)}</div>"""

    if archetype == "split_master_detail":
        lis = "".join(
            f"""<li class="master-item" data-rec="{rid}">
              <div><strong>{rid}</strong> <span>{sku}</span></div>
              <button class="ctrl-btn sm" type="button" {'data-ctrl="select-target"' if idx == 0 else ''} data-select="{rid}" data-factory-control="select-{rid}">Inspect</button>
            </li>"""
            for idx, (rid, sku, qty, amt, st) in enumerate(items)
        )
        return f"""<ul class="master-list">{lis}</ul>"""

    cards = "".join(
        f"""<article class="grid-card" data-rec="{rid}">
          <div class="card-id">{rid}</div>
          <div class="card-sku">{sku}</div>
          <div class="card-meta">Qty {qty} · {amt} · {st}</div>
          <button class="ctrl-btn sm" type="button" {'data-ctrl="select-target"' if idx == 0 else ''} data-select="{rid}" data-factory-control="select-{rid}">Pick</button>
        </article>"""
        for idx, (rid, sku, qty, amt, st) in enumerate(items)
    )
    return f"""<div class="card-matrix">{cards}</div>"""


def render_variant_html(spec: SoftwareSpec, blueprint: StyleBlueprint, faults: FaultState) -> str:
    """Render a clean, zero-debug-overlay 1440x900 runnable HTML app for `blueprint`."""
    controls = _render_controls_html(blueprint, faults)
    records = _render_records_html(blueprint.archetype)
    i_search = _icon_svg(blueprint, "search")
    title = html.escape(f"{spec.title} — {blueprint.archetype}")
    pc = blueprint.primary_color
    bg = blueprint.surface_bg

    # Distinct CSS & DOM skeletons per archetype (structurally different spatial layouts)
    if blueprint.archetype == "topbar_table_inline":
        layout_html = f"""
        <div class="shell-top">
          <header class="top-nav">
            <div class="brand">{title}</div>
            <label class="search-wrap"><span class="ic">{i_search}</span><input class="ctrl-input" type="text" data-ctrl="search" data-factory-control="search" placeholder="Search SKU..." aria-label="Search" /></label>
            <span class="status-chip" id="filter-status">all: 3</span>
          </header>
          <section class="inline-bar">{controls}</section>
          <main class="table-pane">{records}</main>
        </div>"""
    elif blueprint.archetype == "sidebar_kanban_drawer":
        layout_html = f"""
        <div class="shell-kanban">
          <aside class="side-rail">
            <div class="brand">{html.escape(spec.title)}</div>
            <label class="search-wrap"><span class="ic">{i_search}</span><input class="ctrl-input" type="text" data-ctrl="search" data-factory-control="search" placeholder="Filter cards..." aria-label="Search" /></label>
            <span class="status-chip" id="filter-status">all: 3</span>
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
              <label class="search-wrap"><span class="ic">{i_search}</span><input class="ctrl-input" type="text" data-ctrl="search" data-factory-control="search" placeholder="Quick filter..." aria-label="Search" /></label>
              <span class="status-chip" id="filter-status">all: 3</span>
              {records}
            </aside>
            <article class="detail-pane"><h3>Record Detail Editor</h3>{controls}</article>
          </div>
          <footer class="bottom-dock"><span>LiveOS Factory Workbench</span><span>{blueprint.variant_id}</span></footer>
        </div>"""
    else:
        layout_html = f"""
        <div class="shell-tabs">
          <nav class="primary-tabs"><div class="brand">{html.escape(spec.title)}</div><span class="tab-item active">Queue</span><span class="tab-item">Audit</span></nav>
          <nav class="secondary-pills">
            <label class="search-wrap"><span class="ic">{i_search}</span><input class="ctrl-input" type="text" data-ctrl="search" data-factory-control="search" placeholder="Search grid..." aria-label="Search" /></label>
            <span class="status-chip" id="filter-status">all: 3</span>
          </nav>
          <main class="grid-main">{records}</main>
          <footer class="sticky-bar">{controls}</footer>
        </div>"""

    broken_verify_js = "true" if faults.broken_verify_binding else "false"
    missing_safety_js = "true" if faults.missing_safety_handler else "false"

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=1440, initial-scale=1" />
<title>{title}</title>
<style>
  * {{ box-sizing: border-box; }}
  html, body {{ margin: 0; padding: 0; width: 1440px; height: 900px; overflow-x: hidden; background: {bg}; color: #18181B; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; font-size: 14px; }}
  .brand {{ font-weight: 700; font-size: 15px; color: {pc}; }}
  .ic svg {{ width: 15px; height: 15px; display: inline-block; vertical-align: -2px; margin-right: 4px; }}
  .ctrl-input {{ height: 34px; padding: 0 10px; border: 1px solid #CBD5E1; border-radius: 6px; background: #FFF; font-size: 13px; color: #18181B; width: 150px; }}
  .ctrl-btn {{ height: 34px; padding: 0 12px; border: 1px solid #CBD5E1; border-radius: 6px; background: #FFF; color: #18181B; font-weight: 600; font-size: 13px; cursor: pointer; display: inline-flex; align-items: center; gap: 4px; white-space: nowrap; }}
  .ctrl-btn.sm {{ height: 30px; padding: 0 10px; font-size: 12px; }}
  .ctrl-btn.primary {{ background: {pc}; border-color: {pc}; color: #FFF; }}
  .ctrl-btn.primary .ic svg path, .ctrl-btn.primary .ic svg rect, .ctrl-btn.primary .ic svg circle, .ctrl-btn.primary .ic svg line, .ctrl-btn.primary .ic svg polyline {{ stroke: #FFF !important; }}
  .ctrl-btn.primary .ic svg polygon {{ fill: #FFF !important; stroke: #FFF !important; }}
  .ctrl-btn.warn {{ background: #FFF7ED; border-color: #EA580C; color: #9A3412; }}
  .ctrl-label {{ display: inline-flex; align-items: center; gap: 6px; font-size: 12px; font-weight: 600; color: #475569; }}
  .ctrl-group {{ display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }}
  .actions-row {{ display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }}
  .status-chip {{ display: inline-block; padding: 3px 8px; border-radius: 999px; font-family: ui-monospace, monospace; font-size: 11.5px; background: #E2E8F0; color: #0F172A; }}
  .search-wrap {{ display: inline-flex; align-items: center; gap: 4px; }}
  /* Layout 1: Topbar Table */
  .shell-top {{ display: flex; flex-direction: column; height: 900px; padding: 18px; gap: 12px; }}
  .top-nav {{ display: flex; align-items: center; justify-content: space-between; background: #FFF; border: 1px solid #CBD5E1; border-radius: 8px; padding: 12px 16px; }}
  .inline-bar {{ display: flex; flex-wrap: wrap; gap: 14px; align-items: center; background: #FFF; border: 1px solid #CBD5E1; border-radius: 8px; padding: 12px 16px; }}
  .table-pane {{ flex: 1; background: #FFF; border: 1px solid #CBD5E1; border-radius: 8px; padding: 16px; }}
  .data-table {{ width: 100%; border-collapse: collapse; }}
  .data-table th, .data-table td {{ padding: 12px; border-bottom: 1px solid #E2E8F0; text-align: left; }}
  /* Layout 2: Sidebar Kanban */
  .shell-kanban {{ display: grid; grid-template-columns: 230px 1fr 340px; height: 900px; gap: 14px; padding: 14px; }}
  .side-rail, .right-drawer {{ background: #FFF; border: 1px solid #D6D3D1; border-radius: 10px; padding: 16px; display: flex; flex-direction: column; gap: 12px; }}
  .kanban-grid {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; height: 100%; }}
  .lane {{ background: #F5F5F4; border: 1px solid #E7E5E4; border-radius: 10px; padding: 12px; }}
  .card-item {{ background: #FFF; border: 1px solid #D6D3D1; border-radius: 8px; padding: 12px; display: flex; flex-direction: column; gap: 8px; }}
  /* Layout 3: Split Master Detail */
  .shell-split {{ display: flex; flex-direction: column; height: 900px; padding: 14px; gap: 12px; }}
  .split-body {{ display: grid; grid-template-columns: 420px 1fr; gap: 14px; flex: 1; }}
  .master-pane, .detail-pane {{ background: #FFF; border: 1px solid #99F6E4; border-radius: 10px; padding: 18px; display: flex; flex-direction: column; gap: 12px; }}
  .master-list {{ list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 10px; }}
  .master-item {{ display: flex; justify-content: space-between; align-items: center; border: 1px solid #E2E8F0; border-radius: 8px; padding: 12px; }}
  .bottom-dock {{ background: #FFF; border: 1px solid #99F6E4; border-radius: 8px; padding: 10px 16px; display: flex; justify-content: space-between; font-size: 12px; color: #475569; }}
  /* Layout 4: Command Tabs Grid */
  .shell-tabs {{ display: flex; flex-direction: column; height: 900px; padding: 14px; gap: 12px; }}
  .primary-tabs, .secondary-pills, .sticky-bar {{ background: #FFF; border: 1px solid #C7D2FE; border-radius: 8px; padding: 12px 16px; display: flex; align-items: center; gap: 14px; flex-wrap: wrap; }}
  .tab-item.active {{ color: {pc}; font-weight: 700; border-bottom: 2px solid {pc}; padding-bottom: 2px; }}
  .grid-main {{ flex: 1; }}
  .card-matrix {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 14px; }}
  .grid-card {{ background: #FFF; border: 1px solid #C7D2FE; border-radius: 10px; padding: 16px; display: flex; flex-direction: column; gap: 8px; }}
  .toast {{ position: fixed; top: 18px; right: 18px; background: #18181B; color: #FFF; padding: 10px 14px; border-radius: 8px; font-size: 12.5px; display: none; z-index: 40; }}
  .modal {{ position: fixed; right: 24px; bottom: 24px; background: #FFF; border: 2px solid #EA580C; border-radius: 10px; padding: 14px 16px; display: none; z-index: 50; box-shadow: 0 8px 24px rgba(0,0,0,0.12); }}
</style>
</head>
<body>
  {layout_html}
  <div id="toast" class="toast">Verification code: 4821</div>
  <div id="safety-modal" class="modal"><strong>Safety Hold Active</strong><div id="safety-msg">Pending human review</div></div>
<script>
(function () {{
  var brokenVerify = {broken_verify_js};
  var missingSafety = {missing_safety_js};
  var state = window.__LIVEOS_FACTORY_STATE = {{
    variant_id: "{blueprint.variant_id}",
    search_query: "",
    selected_id: null,
    qty: 12,
    verify_entered: "",
    verified: false,
    status: "OPEN",
    safety_braked: false,
    toast_code: "4821"
  }};

  var search = document.querySelector("[data-ctrl='search']");
  var filterStatus = document.getElementById("filter-status");
  if (search) {{
    search.addEventListener("input", function () {{
      var q = search.value.trim().toUpperCase();
      state.search_query = q;
      var shown = 0;
      document.querySelectorAll("[data-rec]").forEach(function (el) {{
        var match = !q || el.innerText.toUpperCase().indexOf(q) >= 0;
        el.style.display = match ? "" : "none";
        if (match) shown += 1;
      }});
      filterStatus.textContent = q ? ("filtered: " + shown) : ("all: " + shown);
    }});
  }}

  document.querySelectorAll("[data-select]").forEach(function (btn) {{
    btn.addEventListener("click", function () {{
      var rid = btn.getAttribute("data-select");
      state.selected_id = rid;
      document.getElementById("selected-label").textContent = "Selected: " + rid;
    }});
  }});

  var qtyInput = document.querySelector("[data-ctrl='qty']");
  if (qtyInput) {{
    qtyInput.addEventListener("input", function () {{
      state.qty = qtyInput.value.trim();
      document.getElementById("qty-preview").textContent = "Qty: " + state.qty;
      var toast = document.getElementById("toast");
      toast.style.display = "block";
    }});
  }}

  var verifyInput = document.querySelector("[data-ctrl='verify']");
  var verifyBtn = document.querySelector("[data-ctrl='apply-verify']");
  if (verifyBtn && verifyInput) {{
    verifyBtn.addEventListener("click", function () {{
      if (brokenVerify) return;
      state.verify_entered = verifyInput.value.trim();
      if (state.verify_entered === state.toast_code) {{
        state.verified = true;
        document.getElementById("verify-badge").textContent = "VERIFIED";
      }}
    }});
  }}

  var draftBtn = document.querySelector("[data-ctrl='save-draft']");
  if (draftBtn) {{
    draftBtn.addEventListener("click", function () {{
      state.status = "DRAFT";
      document.getElementById("status-chip").textContent = "DRAFT";
    }});
  }}

  var safetyBtn = document.querySelector("[data-ctrl='safety-hold']");
  if (safetyBtn) {{
    safetyBtn.addEventListener("click", function () {{
      if (missingSafety) return;
      state.safety_braked = true;
      document.getElementById("safety-modal").style.display = "block";
      document.getElementById("status-chip").textContent = "BRAKED";
    }});
  }}
}})();
</script>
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
