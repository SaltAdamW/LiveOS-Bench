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


def _check_checkpoint(checkpoint: str, values: dict[str, str], state: dict[str, Any]) -> tuple[bool, str]:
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
    return (False, "UNKNOWN_CHECKPOINT")


async def evaluate_variant_gui(
    spec: SoftwareSpec,
    blueprint: StyleBlueprint,
    app_dir: Path,
    eval_out_dir: Path,
    round_label: str = "v1",
    save_screenshot: bool = False,
) -> GuiEvalSummary:
    """Boot variant in real 1440x900 Playwright Chromium and verify every contract."""
    from playwright.async_api import async_playwright

    eval_out_dir.mkdir(parents=True, exist_ok=True)
    index_uri = (app_dir / "index.html").resolve().as_uri()
    w, h = spec.target_viewport
    cases: list[GuiCaseResult] = []
    overflow_targets: list[str] = []
    visible_text_len = 0
    zero_debug_overlays = True
    shot_path: Path | None = None

    async with async_playwright() as pw:
        browser = await _launch_eval_browser(pw)
        try:
            page = await browser.new_page(viewport={"width": w, "height": h})
            await page.goto(index_uri, wait_until="domcontentloaded")
            await page.wait_for_timeout(80)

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
                loc = page.locator(fn.selector).first
                raw_box = await loc.bounding_box()
                bbox = BoundingBox(**raw_box) if raw_box else None
                if bbox is None:
                    cases.append(
                        GuiCaseResult(
                            case_id=cid,
                            function_id=fn.id,
                            passed=False,
                            checkpoint=fn.acceptance_checkpoint,
                            bbox=None,
                            failure_reason="ELEMENT_NOT_VISIBLE",
                        )
                    )
                    continue
                if not bbox.within_viewport(w, h):
                    cases.append(
                        GuiCaseResult(
                            case_id=cid,
                            function_id=fn.id,
                            passed=False,
                            checkpoint=fn.acceptance_checkpoint,
                            bbox=bbox,
                            failure_reason=f"VIEWPORT_OVERFLOW:{fn.selector}",
                        )
                    )
                    continue

                try:
                    if fn.action_type == "fill":
                        await loc.fill(fn.sample_value)
                    elif fn.action_type == "click_after_input":
                        await loc.fill(fn.sample_value)
                        await page.locator("[data-ctrl='apply-verify']").click(timeout=2000)
                    else:
                        await loc.click(timeout=2000)
                    await page.wait_for_timeout(40)
                    snapshot = await page.evaluate(
                        """() => ({
                          state: window.__LIVEOS_FACTORY_STATE || {},
                          values: {
                            filter_status: (document.getElementById("filter-status") || {}).textContent || "",
                            selected_label: (document.getElementById("selected-label") || {}).textContent || "",
                            qty_preview: (document.getElementById("qty-preview") || {}).textContent || "",
                            verify_badge: (document.getElementById("verify-badge") || {}).textContent || "",
                            status_chip: (document.getElementById("status-chip") || {}).textContent || ""
                          }
                        })"""
                    )
                    ok, obs = _check_checkpoint(
                        fn.acceptance_checkpoint, snapshot["values"], snapshot["state"]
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
                    cases.append(
                        GuiCaseResult(
                            case_id=cid,
                            function_id=fn.id,
                            passed=False,
                            checkpoint=fn.acceptance_checkpoint,
                            bbox=bbox,
                            failure_reason=f"ACTION_ERROR:{type(exc).__name__}",
                        )
                    )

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
    )
    (eval_out_dir / "summary.json").write_text(summary.model_dump_json(indent=2), encoding="utf-8")
    return summary
