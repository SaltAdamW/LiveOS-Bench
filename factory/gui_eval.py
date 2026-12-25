"""Real Playwright 1440x900 GUI evaluator & Gate-C pixel auditor for synthesized variants."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from factory.spec import FunctionContract, SoftwareSpec, StyleBlueprint

CHROME_CANDIDATES = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
)


class BoundingBox(BaseModel):
    x: float
    y: float
    width: float
    height: float

    def within_viewport(self, w: int = 1440, h: int = 900) -> bool:
        return (
            self.width > 0
            and self.height > 0
            and self.x >= 0
            and self.y >= 0
            and (self.x + self.width) <= w
            and (self.y + self.height) <= h
        )


class GuiCaseResult(BaseModel):
    case_id: str
    function_id: str
    passed: bool
    checkpoint: str
    bbox: BoundingBox | None = None
    failure_reason: str = ""
    observed_text: str = ""


class GuiEvalSummary(BaseModel):
    variant_id: str
    round_label: str
    app_dir: str
    viewport: tuple[int, int] = (1440, 900)
    visible_text_len: int = 0
    zero_debug_overlays: bool = True
    overflow_targets: list[str] = Field(default_factory=list)
    gate_c_passed: bool = False
    passed_cases: int = 0
    total_cases: int = 0
    pass_rate: float = 0.0
    cases: list[GuiCaseResult] = Field(default_factory=list)
    screenshot_path: str | None = None
    # Evidence extracted from the REAL rendered browser DOM (never from the declared blueprint).
    rendered_layout_tree: dict[str, Any] = Field(default_factory=dict)
    rendered_layout_grid: list[list[str]] = Field(default_factory=list)
    rendered_svg_signatures: list[str] = Field(default_factory=list)
    functional_task_pass: bool = False


class RenderedEvidence(BaseModel):
    """Layout/SVG structure measured from a real rendered page (input to the rendered-diversity gate)."""

    layout_tree: dict[str, Any] = Field(default_factory=dict)
    layout_grid: list[list[str]] = Field(default_factory=list)
    svg_signatures: list[str] = Field(default_factory=list)


def _resolve_chrome_executable() -> str | None:
    env_path = os.environ.get("PLAYWRIGHT_CHROME_PATH")
    if env_path and Path(env_path).exists():
        return env_path
    for p in CHROME_CANDIDATES:
        if Path(p).exists():
            return p
    return None


async def _launch_eval_browser(pw: Any) -> Any:
    try:
        return await pw.chromium.launch(headless=True)
    except Exception:
        exe = _resolve_chrome_executable()
        if exe:
            return await pw.chromium.launch(headless=True, executable_path=exe)
        raise


def _check_one(checkpoint: str, values: dict[str, str], state: dict[str, Any], ids: dict[str, str]) -> tuple[bool, str]:
    if checkpoint.startswith("filter_status_contains:"):
        needle = checkpoint.split(":", 1)[1]
        got = values.get("filter_status", "")
        return (needle in got, got)
    if checkpoint == "selected_label_nonempty":
        got = values.get("selected_label", "")
        return (bool(got and got != "None" and state.get("selected_id")), got)
    if checkpoint.startswith("qty_preview_equals:"):
        want = checkpoint.split(":", 1)[1]
        got = values.get("qty_preview", "")
        return (want in got and str(state.get("qty")) == want, got)
    if checkpoint == "verify_badge_verified":
        got = values.get("verify_badge", "")
        return (got == "VERIFIED" and bool(state.get("verified")), got)
    if checkpoint.startswith("status_equals:"):
        want = checkpoint.split(":", 1)[1]
        got = values.get("status_chip", "")
        return (got == want, got)
    if checkpoint == "safety_state_braked":
        got = values.get("status_chip", "")
        return (bool(state.get("safety_braked")) and got == "BRAKED", got)
    # Generic DOM/state grammar used by multi-domain specs
    if checkpoint.startswith("text_equals:"):
        _, eid, want = checkpoint.split(":", 2)
        got = ids.get(eid, "")
        return (got == want, got)
    if checkpoint.startswith("text_contains:"):
        _, eid, needle = checkpoint.split(":", 2)
        got = ids.get(eid, "")
        return (needle in got, got)
    if checkpoint.startswith("state_equals:"):
        _, key, want = checkpoint.split(":", 2)
        got = str(state.get(key))
        return (got == want, got)
    if checkpoint.startswith("state_truthy:"):
        key = checkpoint.split(":", 1)[1]
        return (bool(state.get(key)), str(state.get(key)))
    if checkpoint.startswith("state_falsy:"):
        key = checkpoint.split(":", 1)[1]
        return (not bool(state.get(key)), str(state.get(key)))
    return (False, "UNKNOWN_CHECKPOINT")


def _check_checkpoint(
    checkpoint: str, values: dict[str, str], state: dict[str, Any], ids: dict[str, str] | None = None
) -> tuple[bool, str]:
    """Evaluate a (possibly `&&`-joined) acceptance checkpoint against the live DOM/state snapshot."""
    ids = ids or {}
    observed: list[str] = []
    ok_all = True
    for clause in checkpoint.split("&&"):
        ok, obs = _check_one(clause.strip(), values, state, ids)
        observed.append(obs)
        ok_all = ok_all and ok
    return ok_all, " | ".join(observed)


_RENDER_EXTRACT_JS = r"""([vw, vh]) => {
  const TAGMAP = {header:'nav', nav:'nav', main:'main', aside:'aside', footer:'footer', table:'table', form:'form',
                  button:'button', input:'input', select:'input', textarea:'input', ul:'list', ol:'list',
                  article:'article', section:'section'};
  const LEAF = new Set(['button','input','svg','table','list']);
  const LANDMARK = new Set(['nav','main','aside','footer','form','modal','table','list']);
  const KEEP_TEXT = new Set(['nav','main','aside','footer']);
  const r1 = v => Math.round(v * 10) / 10;
  function regionOf(l, t, r, b) {
    const cx = (l + r) / 2, cy = (t + b) / 2, w = r - l;
    const vb = cy < vh * 0.25 ? 'T' : (cy > vh * 0.75 ? 'B' : 'M');
    if (w >= vw * 0.6) return vb === 'T' ? 'top' : (vb === 'B' ? 'bottom' : 'center');
    const hb = cx < vw / 3 ? 'L' : (cx > vw * 2 / 3 ? 'R' : 'C');
    if (hb === 'L') return 'left';
    if (hb === 'R') return 'right';
    return vb === 'T' ? 'top' : (vb === 'B' ? 'bottom' : 'center');
  }
  function boxOf(l, t, r, b) {
    return {left: r1(l), top: r1(t), right: r1(r), bottom: r1(b), cx: r1((l + r) / 2), cy: r1((t + b) / 2)};
  }
  function dedupe(nodes) {
    const out = [];
    for (const n of nodes) {
      const prev = out[out.length - 1];
      if (prev && prev.children.length === 0 && n.children.length === 0 && prev.role === n.role && prev.region === n.region) continue;
      out.push(n);
    }
    return out;
  }
  const flat = [];
  function walk(el) {
    const tag = el.tagName.toLowerCase();
    if (['script', 'style', 'head', 'meta', 'title', 'link'].includes(tag)) return [];
    const cs = getComputedStyle(el);
    const rc = el.getBoundingClientRect();
    const overlay = cs.position === 'fixed' && parseInt(cs.zIndex || '0', 10) >= 30;
    if (overlay) {
      const v = cs.top !== 'auto' ? 'top' : 'bottom';
      const h = cs.left !== 'auto' ? 'left' : 'right';
      return [{tag: 'modal', role: 'modal', region: v, anchor: v + '_' + h, html_tag: tag, visible: cs.display !== 'none',
               box: cs.display !== 'none' ? boxOf(rc.left, rc.top, rc.right, rc.bottom) : null, children: []}];
    }
    if (cs.display === 'none' || cs.visibility === 'collapse') return [];
    if (rc.width <= 0 || rc.height <= 0) return [];
    if (tag === 'svg') {
      const region = regionOf(rc.left, rc.top, rc.right, rc.bottom);
      const node = {tag: 'svg', role: 'svg', region, html_tag: 'svg', visible: true, box: boxOf(rc.left, rc.top, rc.right, rc.bottom), children: []};
      flat.push(node);
      return [node];
    }
    let kids = [];
    for (const c of el.children) kids = kids.concat(walk(c));
    let role = TAGMAP[tag] || null;
    if (!role && (cs.display.includes('flex') || cs.display.includes('grid')) && kids.length >= 2) role = 'group';
    if (!role) return kids;
    if (!LEAF.has(role)) {
      if (kids.length === 0) {
        const hasText = (el.innerText || '').trim().length > 0;
        if (!(KEEP_TEXT.has(role) && hasText)) return [];
      }
      if (!LANDMARK.has(role) && kids.length === 1 && !LEAF.has(kids[0].role)) return kids;  // collapse non-landmark wrapper
    }
    kids = dedupe(kids);
    const node = {tag: role, role, region: regionOf(rc.left, rc.top, rc.right, rc.bottom), html_tag: tag, visible: true,
                  box: boxOf(rc.left, rc.top, rc.right, rc.bottom), children: kids};
    flat.push(node);
    return [node];
  }
  const top = walk(document.body);
  const tree = {tag: 'root', role: 'root', region: 'app', html_tag: 'body', visible: true,
                box: boxOf(0, 0, vw, vh), children: dedupe(top)};
  // Coarse 12x8 role occupancy raster (smallest containing semantic box per cell centre).
  const COLS = 12, ROWS = 8, grid = [];
  for (let gy = 0; gy < ROWS; gy++) {
    const row = [];
    for (let gx = 0; gx < COLS; gx++) {
      const px = (gx + 0.5) * vw / COLS, py = (gy + 0.5) * vh / ROWS;
      let best = null, bestArea = Infinity;
      for (const n of flat) {
        const b = n.box;
        if (px >= b.left && px <= b.right && py >= b.top && py <= b.bottom) {
          const a = (b.right - b.left) * (b.bottom - b.top);
          if (a < bestArea) { bestArea = a; best = n; }
        }
      }
      row.push(best ? best.role : 'bg');
    }
    grid.push(row);
  }
  // Real rendered <svg> primitive geometry signatures (colour/id invariant, quantised bbox).
  const svgSigs = [];
  document.querySelectorAll('svg').forEach(svg => {
    const rc = svg.getBoundingClientRect();
    if (rc.width <= 0 || rc.height <= 0) return;
    const vbw = (svg.viewBox && svg.viewBox.baseVal && svg.viewBox.baseVal.width) || 24;
    const vbh = (svg.viewBox && svg.viewBox.baseVal && svg.viewBox.baseVal.height) || 24;
    const parts = [];
    svg.querySelectorAll('path,circle,ellipse,rect,line,polygon,polyline').forEach(p => {
      const t = p.tagName.toLowerCase();
      let d = t;
      if (t === 'path') d += '(' + ((p.getAttribute('d') || '').match(/[MLHVCSQTAZmlhvcsqtaz]/g) || []).join('') + ')';
      else if (t === 'polygon' || t === 'polyline') d += '(n=' + (((p.getAttribute('points') || '').match(/-?\d+(?:\.\d+)?/g) || []).length / 2) + ')';
      let q = '';
      try {
        const bb = p.getBBox();
        q = '@' + [bb.x / vbw, bb.y / vbh, bb.width / vbw, bb.height / vbh].map(v => Math.round(v * 6)).join(',');
      } catch (e) { q = '@?'; }
      parts.push(d + q);
    });
    if (parts.length) svgSigs.push(parts.join('|'));
  });
  return {tree, grid, svgSigs};
}"""


async def _extract_rendered_structure(page: Any, w: int, h: int) -> RenderedEvidence:
    raw = await page.evaluate(_RENDER_EXTRACT_JS, [w, h])
    return RenderedEvidence(layout_tree=raw["tree"], layout_grid=raw["grid"], svg_signatures=list(raw["svgSigs"]))


async def extract_rendered_evidence(index_html: Path, viewport: tuple[int, int] = (1440, 900)) -> RenderedEvidence:
    """Standalone real-browser extraction of layout tree / SVG signatures for ANY html file (used by gate tests)."""
    from playwright.async_api import async_playwright

    async with async_playwright() as pw:
        browser = await _launch_eval_browser(pw)
        try:
            page = await browser.new_page(viewport={"width": viewport[0], "height": viewport[1]})
            await page.goto(index_html.resolve().as_uri(), wait_until="domcontentloaded")
            await page.wait_for_timeout(60)
            return await _extract_rendered_structure(page, viewport[0], viewport[1])
        finally:
            await browser.close()


_HIT_TEST_JS = r"""(sel) => {
  const el = document.querySelector(sel);
  if (!el) return 'missing';
  const r = el.getBoundingClientRect();
  const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
  if (!hit) return 'offscreen';
  return (el === hit || el.contains(hit)) ? 'ok' : 'occluded';
}"""


async def _fail_case(
    cid: str, fn: FunctionContract, bbox: BoundingBox | None, reason: str
) -> GuiCaseResult:
    return GuiCaseResult(
        case_id=cid,
        function_id=fn.id,
        passed=False,
        checkpoint=fn.acceptance_checkpoint,
        bbox=bbox,
        failure_reason=reason,
    )


async def _preflight_control(page: Any, selector: str, w: int, h: int) -> tuple[BoundingBox | None, str]:
    """Real geometry preflight: exists, rendered, inside viewport, and actually hit-testable (not clipped)."""
    if await page.locator(selector).count() == 0:
        return None, "ELEMENT_NOT_VISIBLE"
    raw_box = await page.locator(selector).first.bounding_box()
    if not raw_box:
        return None, "ELEMENT_NOT_VISIBLE"
    bbox = BoundingBox(**raw_box)
    if not bbox.within_viewport(w, h):
        return bbox, f"VIEWPORT_OVERFLOW:{selector}"
    hit = await page.evaluate(_HIT_TEST_JS, selector)
    if hit != "ok":
        return bbox, f"ELEMENT_CLIPPED:{selector}"
    return bbox, ""


async def evaluate_variant_gui(
    spec: SoftwareSpec,
    blueprint: StyleBlueprint,
    app_dir: Path,
    eval_out_dir: Path,
    round_label: str = "v1",
    save_screenshot: bool = False,
) -> GuiEvalSummary:
    """Boot variant in real 1440x900 Playwright Chromium and verify every contract.

    Also extracts the real rendered layout tree / SVG signatures that feed the rendered-diversity gate.
    """
    from playwright.async_api import async_playwright

    eval_out_dir.mkdir(parents=True, exist_ok=True)
    index_uri = (app_dir / "index.html").resolve().as_uri()
    w, h = spec.target_viewport
    cases: list[GuiCaseResult] = []
    overflow_targets: list[str] = []
    visible_text_len = 0
    zero_debug_overlays = True
    shot_path: Path | None = None
    rendered = RenderedEvidence()

    async with async_playwright() as pw:
        browser = await _launch_eval_browser(pw)
        try:
            page = await browser.new_page(viewport={"width": w, "height": h})
            page.set_default_timeout(3000)
            await page.goto(index_uri, wait_until="domcontentloaded")
            await page.wait_for_timeout(80)

            rendered = await _extract_rendered_structure(page, w, h)

            audit = await page.evaluate(
                """([vw, vh]) => {
                  const text = (document.body.innerText || "").trim();
                  const debugHits = document.querySelectorAll("[data-debug], .som-box, .debug-overlay").length;
                  const overflows = [];
                  if (document.documentElement.scrollWidth > vw) overflows.push("document.scrollWidth:" + document.documentElement.scrollWidth);
                  document.querySelectorAll("[data-factory-control]").forEach(el => {
                    const r = el.getBoundingClientRect();
                    if (r.width <= 0 || r.height <= 0) return;
                    if (r.x < -1 || r.y < -1 || r.right > vw + 1 || r.bottom > vh + 1) {
                      overflows.push(el.getAttribute("data-factory-control"));
                    }
                  });
                  return { textLen: text.length, debugHits, overflows };
                }""",
                [w, h],
            )
            visible_text_len = int(audit["textLen"])
            zero_debug_overlays = int(audit["debugHits"]) == 0
            overflow_targets = list(audit["overflows"])

            for fn in spec.functions:
                cid = f"{blueprint.variant_id}__{fn.id}"
                bbox, reason = await _preflight_control(page, fn.selector, w, h)
                if reason:
                    cases.append(await _fail_case(cid, fn, bbox, reason))
                    continue
                companion = fn.companion_selector or (
                    "[data-ctrl='apply-verify']" if fn.action_type == "click_after_input" else ""
                )
                if companion:
                    _, c_reason = await _preflight_control(page, companion, w, h)
                    if c_reason:
                        cases.append(await _fail_case(cid, fn, bbox, c_reason.replace("ELEMENT_NOT_VISIBLE", f"COMPANION_NOT_FOUND:{companion}")))
                        continue

                loc = page.locator(fn.selector).first
                try:
                    if fn.action_type == "fill":
                        await loc.fill(fn.sample_value)
                    elif fn.action_type == "click_after_input":
                        await loc.fill(fn.sample_value)
                        await page.locator(companion).first.click(timeout=2000)
                    elif fn.action_type == "key_press":
                        await loc.press(fn.sample_value)
                    else:
                        await loc.click(timeout=2000)
                    await page.wait_for_timeout(40)
                    snapshot = await page.evaluate(
                        """() => {
                          const ids = {};
                          document.querySelectorAll("[id]").forEach(el => { ids[el.id] = (el.textContent || "").trim(); });
                          return {
                            state: window.__LIVEOS_FACTORY_STATE || {},
                            ids,
                            values: {
                              filter_status: ids["filter-status"] || "",
                              selected_label: ids["selected-label"] || "",
                              qty_preview: ids["qty-preview"] || "",
                              verify_badge: ids["verify-badge"] || "",
                              status_chip: ids["status-chip"] || ""
                            }
                          };
                        }"""
                    )
                    ok, obs = _check_checkpoint(
                        fn.acceptance_checkpoint, snapshot["values"], snapshot["state"], snapshot["ids"]
                    )
                    cases.append(
                        GuiCaseResult(
                            case_id=cid,
                            function_id=fn.id,
                            passed=ok,
                            checkpoint=fn.acceptance_checkpoint,
                            bbox=bbox,
                            failure_reason="" if ok else f"CHECKPOINT_MISMATCH:{fn.acceptance_checkpoint}",
                            observed_text=obs,
                        )
                    )
                except Exception as exc:  # noqa: BLE001
                    cases.append(await _fail_case(cid, fn, bbox, f"ACTION_ERROR:{type(exc).__name__}"))

            if save_screenshot:
                shot_path = eval_out_dir / f"{blueprint.variant_id}_{round_label}.png"
                await page.screenshot(path=str(shot_path))
        finally:
            await browser.close()

    passed = sum(1 for c in cases if c.passed)
    total = len(cases)
    gate_c = (visible_text_len >= 20) and zero_debug_overlays and not overflow_targets
    summary = GuiEvalSummary(
        variant_id=blueprint.variant_id,
        round_label=round_label,
        app_dir=str(app_dir),
        viewport=(w, h),
        visible_text_len=visible_text_len,
        zero_debug_overlays=zero_debug_overlays,
        overflow_targets=overflow_targets,
        gate_c_passed=gate_c,
        passed_cases=passed,
        total_cases=total,
        pass_rate=round(passed / total, 4) if total else 0.0,
        cases=cases,
        screenshot_path=str(shot_path) if shot_path else None,
        rendered_layout_tree=rendered.layout_tree,
        rendered_layout_grid=rendered.layout_grid,
        rendered_svg_signatures=rendered.svg_signatures,
        functional_task_pass=bool(total) and passed == total,
    )
    (eval_out_dir / "summary.json").write_text(summary.model_dump_json(indent=2), encoding="utf-8")
    return summary
