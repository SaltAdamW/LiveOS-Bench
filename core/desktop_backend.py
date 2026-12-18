"""Unified Desktop Backend for LiveOS-Bench (Local Playwright & Container X11 `os_daemon`).

Provides a single async interface across:
1. ``LocalPlaywrightBackend`` — wraps a local ``1440x900`` Playwright Chromium
   context/page for fast macOS/Linux host execution and CI verification.
2. ``DockerX11Backend`` — drives the Ubuntu 24.04 X11 desktop container through
   ``docker/os_daemon.py`` (default ``http://127.0.0.1:8766``) and ``LiveSuite``
   (default ``http://127.0.0.1:8765``), supporting real ``xdotool`` HID events,
   Linux ``SIGSTOP``/``SIGCONT`` process freezing, native ``dunst`` OS toasts,
   physical cursor NACK takeover, and merged OS AT-SPI2 + DOM accessibility trees.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any, Literal, Protocol, runtime_checkable

import httpx
from playwright.async_api import Browser, BrowserContext, Page, Playwright, async_playwright

from core.models import AXNode

_X11_BUTTON_TO_PW: dict[int, Literal["left", "middle", "right"]] = {
    1: "left",
    2: "middle",
    3: "right",
}

_MODIFIER_MAP: dict[str, str] = {
    "ctrl": "Control",
    "control": "Control",
    "control_l": "Control",
    "control_r": "Control",
    "shift": "Shift",
    "shift_l": "Shift",
    "shift_r": "Shift",
    "alt": "Alt",
    "alt_l": "Alt",
    "alt_r": "Alt",
    "meta": "Meta",
    "cmd": "Meta",
    "command": "Meta",
    "super": "Meta",
    "super_l": "Meta",
    "super_r": "Meta",
}


def _normalize_pw_key(key: str) -> str:
    lowered = key.strip().lower()
    if lowered in _MODIFIER_MAP:
        return _MODIFIER_MAP[lowered]
    special = {
        "return": "Enter",
        "enter": "Enter",
        "esc": "Escape",
        "escape": "Escape",
        "space": " ",
        "bksp": "Backspace",
        "backspace": "Backspace",
        "del": "Delete",
        "delete": "Delete",
        "tab": "Tab",
        "up": "ArrowUp",
        "down": "ArrowDown",
        "left": "ArrowLeft",
        "right": "ArrowRight",
    }
    if lowered in special:
        return special[lowered]
    return key.strip()


def _coerce_ax_node(raw: AXNode | dict[str, Any]) -> AXNode:
    if isinstance(raw, AXNode):
        return raw
    payload = dict(raw)
    bbox = payload.get("bbox")
    if isinstance(bbox, list) and len(bbox) == 4:
        payload["bbox"] = (float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3]))
    return AXNode.model_validate(payload)


@runtime_checkable
class DesktopBackend(Protocol):
    """Protocol shared by local Playwright and containerized X11 desktop backends."""

    width: int
    height: int

    async def check_health(self) -> dict[str, Any]: ...
    async def hid_move(self, x: float, y: float) -> dict[str, Any]: ...
    async def hid_click(self, x: float, y: float, button: int = 1, repeat: int = 1) -> dict[str, Any]: ...
    async def hid_key(self, key: str, modifiers: list[str] | None = None) -> dict[str, Any]: ...
    async def hid_release_all(self) -> dict[str, Any]: ...
    async def freeze_processes(self, reason: str = "agent_inference") -> dict[str, Any]: ...
    async def resume_processes(self) -> dict[str, Any]: ...
    async def send_native_toast(
        self,
        title: str,
        body: str = "",
        timeout_ms: int = 3000,
    ) -> dict[str, Any]: ...
    async def trigger_os_nack_hijack(
        self,
        duration_ms: int = 2000,
        x: float | None = None,
        y: float | None = None,
    ) -> dict[str, Any]: ...
    async def query_atspi_ax_tree(self) -> list[AXNode]: ...
    async def close(self) -> None: ...


class LocalPlaywrightBackend:
    """Wraps a local ``1440x900`` Playwright Chromium context as a ``DesktopBackend``."""

    def __init__(
        self,
        page: Page | None = None,
        context: BrowserContext | None = None,
        browser: Browser | None = None,
        width: int = 1440,
        height: int = 900,
        headless: bool = True,
    ) -> None:
        self.width = int(width)
        self.height = int(height)
        self.headless = headless

        self.page: Page | None = page
        self.context: BrowserContext | None = context
        self.browser: Browser | None = browser

        self._own_pw: Playwright | None = None
        self._own_browser: Browser | None = None
        self._own_context: BrowserContext | None = None
        self._frozen: bool = False
        self._frozen_reason: str = ""
        self._cursor_x: float = 80.0
        self._cursor_y: float = 840.0

    async def __aenter__(self) -> "LocalPlaywrightBackend":
        if self.page is None:
            await self.start()
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        await self.close()

    def attach_page(self, page: Page, context: BrowserContext | None = None) -> None:
        """Bind an already-created ``1440x900`` Playwright page to this backend."""
        self.page = page
        if context is not None:
            self.context = context

    async def start(self, base_url: str | None = None) -> Page:
        """Launch or reuse a Chromium ``1440x900`` context and optionally open ``base_url``."""
        if self.page is None:
            if self.context is None:
                if self.browser is None:
                    self._own_pw = await async_playwright().start()
                    try:
                        self._own_browser = await self._own_pw.chromium.launch(
                            channel="chrome",
                            headless=self.headless,
                        )
                    except Exception:
                        self._own_browser = await self._own_pw.chromium.launch(headless=self.headless)
                    self.browser = self._own_browser
                self._own_context = await self.browser.new_context(
                    viewport={"width": self.width, "height": self.height}
                )
                self.context = self._own_context
            self.page = await self.context.new_page()

        if base_url:
            await self.page.goto(base_url, wait_until="domcontentloaded")
        return self.page

    async def close(self) -> None:
        if self._own_context is not None:
            await self._own_context.close()
            self._own_context = None
            self.context = None
            self.page = None
        if self._own_browser is not None:
            await self._own_browser.close()
            self._own_browser = None
            self.browser = None
        if self._own_pw is not None:
            await self._own_pw.stop()
            self._own_pw = None

    def _require_page(self) -> Page:
        if self.page is None:
            raise RuntimeError("LocalPlaywrightBackend has no active Playwright Page; call start() or attach_page().")
        return self.page

    async def capture_screenshot(self) -> bytes:
        page = self._require_page()
        await page.evaluate("() => window.__LIVEOS_MARK_OBSERVED && window.__LIVEOS_MARK_OBSERVED()")
        return await page.screenshot(type="png")

    async def check_health(self) -> dict[str, Any]:
        return {
            "status": "ok",
            "backend": "local_playwright",
            "ts_ms": round(time.monotonic() * 1000.0, 3),
            "resolution": f"{self.width}x{self.height}",
            "page_attached": self.page is not None,
            "frozen": self._frozen,
            "frozen_reason": self._frozen_reason,
        }

    async def hid_move(self, x: float, y: float) -> dict[str, Any]:
        page = self._require_page()
        cx = max(0.0, min(float(self.width), float(x)))
        cy = max(0.0, min(float(self.height), float(y)))
        await page.mouse.move(cx, cy)
        self._cursor_x, self._cursor_y = cx, cy
        return {"ok": True, "op": "move", "x": int(cx), "y": int(cy)}

    async def hid_click(
        self,
        x: float,
        y: float,
        button: int = 1,
        repeat: int = 1,
    ) -> dict[str, Any]:
        page = self._require_page()
        cx = max(0.0, min(float(self.width), float(x)))
        cy = max(0.0, min(float(self.height), float(y)))
        pw_btn = _X11_BUTTON_TO_PW.get(int(button), "left")
        await page.mouse.click(cx, cy, button=pw_btn, click_count=max(1, int(repeat)))
        self._cursor_x, self._cursor_y = cx, cy
        return {
            "ok": True,
            "op": "click",
            "x": int(cx),
            "y": int(cy),
            "button": int(button),
            "repeat": max(1, int(repeat)),
        }

    async def hid_key(self, key: str, modifiers: list[str] | None = None) -> dict[str, Any]:
        page = self._require_page()
        mods = [_normalize_pw_key(m) for m in (modifiers or []) if m]
        norm_key = _normalize_pw_key(key)
        combo = "+".join([*mods, norm_key]) if mods else norm_key
        await page.keyboard.press(combo)
        return {"ok": True, "op": "key", "sequence": combo}

    async def hid_release_all(self) -> dict[str, Any]:
        page = self._require_page()
        released: list[str] = []
        for mod in ("Shift", "Control", "Alt", "Meta"):
            try:
                await page.keyboard.up(mod)
                released.append(mod)
            except Exception:
                pass
        try:
            await page.mouse.up()
        except Exception:
            pass
        return {"ok": True, "op": "release_all", "released": released}

    async def freeze_processes(self, reason: str = "agent_inference") -> dict[str, Any]:
        self._frozen = True
        self._frozen_reason = reason
        if self.page is not None:
            try:
                await self.page.evaluate(
                    "(frozen) => { window.__LIVEOS_CLOCK_FROZEN = frozen; }",
                    True,
                )
            except Exception:
                pass
        return {"ok": True, "op": "freeze", "frozen": True, "reason": reason}

    async def resume_processes(self) -> dict[str, Any]:
        self._frozen = False
        self._frozen_reason = ""
        if self.page is not None:
            try:
                await self.page.evaluate(
                    "(frozen) => { window.__LIVEOS_CLOCK_FROZEN = frozen; }",
                    False,
                )
            except Exception:
                pass
        return {"ok": True, "op": "resume", "frozen": False}

    async def send_native_toast(
        self,
        title: str,
        body: str = "",
        timeout_ms: int = 3000,
    ) -> dict[str, Any]:
        page = self._require_page()
        await page.evaluate(
            """({title, body, timeout_ms}) => {
                if (typeof window.__LIVEOS_SHOW_TOAST === 'function') {
                    window.__LIVEOS_SHOW_TOAST({ title, body, duration_ms: timeout_ms });
                    return;
                }
                const el = document.createElement('div');
                el.setAttribute('role', 'alert');
                el.setAttribute('data-liveos-toast', '1');
                el.style.cssText = 'position:fixed;top:16px;right:16px;z-index:99999;padding:10px 14px;background:#1e293b;color:#f8fafc;border-radius:8px;font:13px sans-serif;box-shadow:0 6px 20px rgba(0,0,0,0.3);';
                el.textContent = body ? `${title}: ${body}` : title;
                document.body.appendChild(el);
                setTimeout(() => el.remove(), Math.max(200, timeout_ms));
            }""",
            {"title": title, "body": body, "timeout_ms": int(timeout_ms)},
        )
        return {"ok": True, "op": "notify", "tool": "dom_toast", "summary": title, "timeout_ms": int(timeout_ms)}

    async def trigger_os_nack_hijack(
        self,
        duration_ms: int = 2000,
        x: float | None = None,
        y: float | None = None,
    ) -> dict[str, Any]:
        page = self._require_page()
        tx = float(x if x is not None else self.width * 0.5)
        ty = float(y if y is not None else self.height * 0.5)
        duration_s = max(0.05, min(10.0, float(duration_ms) / 1000.0))
        steps = max(4, int(duration_s * 8))
        started_ms = round(time.monotonic() * 1000.0, 3)
        for i in range(1, steps + 1):
            jx = max(0.0, min(float(self.width), tx + (3.0 if i % 2 else -3.0)))
            jy = max(0.0, min(float(self.height), ty + (2.0 if i % 2 == 0 else -2.0)))
            await page.mouse.move(jx, jy)
            await asyncio.sleep(duration_s / steps)
        await page.mouse.move(tx, ty)
        self._cursor_x, self._cursor_y = tx, ty
        finished_ms = round(time.monotonic() * 1000.0, 3)
        return {
            "ok": True,
            "op": "nack_hijack",
            "duration_ms": int(duration_ms),
            "started_ms": started_ms,
            "finished_ms": finished_ms,
            "cursor": [int(tx), int(ty)],
        }

    async def query_atspi_ax_tree(self) -> list[AXNode]:
        page = self._require_page()
        raw_nodes: list[dict[str, Any]] = await page.evaluate(
            """() => {
                if (typeof window.__LIVEOS_AX_SNAPSHOT === 'function') {
                    return window.__LIVEOS_AX_SNAPSHOT();
                }
                const out = [];
                const els = document.querySelectorAll('button, a, input, select, textarea, [role], [data-target-id]');
                els.forEach((el, idx) => {
                    const r = el.getBoundingClientRect();
                    if (r.width <= 0 || r.height <= 0) return;
                    const tid = el.getAttribute('data-target-id') || el.id || `dom_${idx}`;
                    out.push({
                        node_id: `dom/${tid}`,
                        role: el.getAttribute('role') || el.tagName.toLowerCase(),
                        name: (el.getAttribute('aria-label') || el.innerText || el.getAttribute('placeholder') || tid).trim().slice(0, 120),
                        value: ('value' in el && el.value !== undefined) ? String(el.value) : null,
                        bbox: [Math.round(r.left), Math.round(r.top), Math.round(r.right), Math.round(r.bottom)],
                        states: el.disabled ? ['DISABLED'] : ['ENABLED', 'VISIBLE']
                    });
                });
                return out;
            }"""
        )
        return [_coerce_ax_node(item) for item in raw_nodes]


class DockerX11Backend:
    """Connects to ``docker/os_daemon.py`` (:8766) & ``LiveSuite`` (:8765) over async HTTP.

    Provides OS-level ``xdotool`` HID actions, real Linux ``SIGSTOP``/``SIGCONT``
    process freezing, native ``dunst`` notifications, physical NACK cursor hijack,
    and unified OS AT-SPI2 + DOM accessibility tree queries.
    """

    def __init__(
        self,
        daemon_url: str = "http://127.0.0.1:8766",
        livesuite_url: str = "http://127.0.0.1:8765",
        page: Page | None = None,
        client: httpx.AsyncClient | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout_s: float = 10.0,
        width: int = 1440,
        height: int = 900,
    ) -> None:
        self.daemon_url = daemon_url.rstrip("/")
        self.livesuite_url = livesuite_url.rstrip("/")
        self.page: Page | None = page
        self.width = int(width)
        self.height = int(height)
        self.timeout_s = float(timeout_s)

        self._external_client = client is not None
        self._client: httpx.AsyncClient = client or httpx.AsyncClient(
            transport=transport,
            timeout=self.timeout_s,
        )

    async def __aenter__(self) -> "DockerX11Backend":
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        await self.close()

    def attach_page(self, page: Page | None) -> None:
        """Optionally attach the Chromium ``Page`` inside/connected to LiveSuite for DOM AX merging."""
        self.page = page

    async def close(self) -> None:
        if not self._external_client and not self._client.is_closed:
            await self._client.aclose()

    def make_clock_freeze_callback(self):
        """Return an async ``(is_frozen, reason)`` hook compatible with ``DualClockController``."""

        async def _on_clock_toggle(is_frozen: bool, reason: str) -> None:
            if is_frozen:
                await self.freeze_processes(reason=reason)
            else:
                await self.resume_processes()

        return _on_clock_toggle

    # ------------------------------------------------------------------ daemon endpoints

    async def check_health(self) -> dict[str, Any]:
        """``GET /health`` on ``os_daemon.py`` (plus optional LiveSuite reachability)."""
        resp = await self._client.get(f"{self.daemon_url}/health")
        resp.raise_for_status()
        data: dict[str, Any] = dict(resp.json())
        data.setdefault("daemon_url", self.daemon_url)
        data.setdefault("livesuite_url", self.livesuite_url)
        return data

    async def hid_move(self, x: float, y: float, sync: bool = True) -> dict[str, Any]:
        """``POST /hid/move`` — OS-level X11 absolute pointer movement via ``xdotool``."""
        resp = await self._client.post(
            f"{self.daemon_url}/hid/move",
            json={"x": float(x), "y": float(y), "sync": bool(sync)},
        )
        resp.raise_for_status()
        return dict(resp.json())

    async def hid_click(
        self,
        x: float,
        y: float,
        button: int = 1,
        repeat: int = 1,
    ) -> dict[str, Any]:
        """``POST /hid/click`` — OS-level X11 click at ``(x, y)``."""
        resp = await self._client.post(
            f"{self.daemon_url}/hid/click",
            json={
                "x": float(x),
                "y": float(y),
                "button": int(button),
                "repeat": max(1, int(repeat)),
            },
        )
        resp.raise_for_status()
        return dict(resp.json())

    async def hid_key(
        self,
        key: str,
        modifiers: list[str] | None = None,
        repeat: int = 1,
    ) -> dict[str, Any]:
        """``POST /hid/key`` — OS-level X11 key / modifier chord press."""
        resp = await self._client.post(
            f"{self.daemon_url}/hid/key",
            json={
                "key": str(key),
                "modifiers": [str(m) for m in (modifiers or []) if m],
                "repeat": max(1, int(repeat)),
            },
        )
        resp.raise_for_status()
        return dict(resp.json())

    async def hid_release_all(self) -> dict[str, Any]:
        """``POST /hid/release_all`` — release every modifier key and mouse button."""
        resp = await self._client.post(f"{self.daemon_url}/hid/release_all")
        resp.raise_for_status()
        return dict(resp.json())

    async def freeze_processes(
        self,
        reason: str = "os_daemon_freeze",
        pids: list[int] | None = None,
    ) -> dict[str, Any]:
        """``POST /clock/freeze`` — real Linux ``SIGSTOP`` on managed desktop app PIDs."""
        resp = await self._client.post(
            f"{self.daemon_url}/clock/freeze",
            json={"reason": str(reason), "pids": [int(p) for p in (pids or [])]},
        )
        resp.raise_for_status()
        return dict(resp.json())

    async def resume_processes(self) -> dict[str, Any]:
        """``POST /clock/resume`` — real Linux ``SIGCONT`` on frozen desktop app PIDs."""
        resp = await self._client.post(f"{self.daemon_url}/clock/resume")
        resp.raise_for_status()
        return dict(resp.json())

    async def send_native_toast(
        self,
        title: str,
        body: str = "",
        timeout_ms: int = 3000,
        urgency: Literal["low", "normal", "critical"] = "normal",
    ) -> dict[str, Any]:
        """``POST /notify`` — trigger native transient OS toast via ``dunst`` / ``notify-send``."""
        resp = await self._client.post(
            f"{self.daemon_url}/notify",
            json={
                "summary": str(title),
                "body": str(body),
                "timeout_ms": int(timeout_ms),
                "urgency": urgency,
            },
        )
        resp.raise_for_status()
        return dict(resp.json())

    async def trigger_os_nack_hijack(
        self,
        duration_ms: int = 2000,
        x: float | None = None,
        y: float | None = None,
        reason: str = "computer.input.nack",
    ) -> dict[str, Any]:
        """``POST /nack/hijack`` — physical X11 cursor hijack + window focus switch."""
        resp = await self._client.post(
            f"{self.daemon_url}/nack/hijack",
            json={
                "duration_ms": int(duration_ms),
                "target_x": float(x) if x is not None else None,
                "target_y": float(y) if y is not None else None,
                "reason": str(reason),
            },
        )
        resp.raise_for_status()
        return dict(resp.json())

    async def query_atspi_ax_tree(
        self,
        dom_nodes: list[AXNode | dict[str, Any]] | None = None,
        max_depth: int = 12,
        max_nodes: int = 1500,
    ) -> list[AXNode]:
        """``GET /ax/tree`` — merge OS-level AT-SPI2 nodes (LibreOffice Calc / XFCE Terminal / Openbox) with DOM AX nodes."""
        resp = await self._client.get(
            f"{self.daemon_url}/ax/tree",
            params={"max_depth": int(max_depth), "max_nodes": int(max_nodes)},
        )
        resp.raise_for_status()
        payload = resp.json()

        merged: dict[str, AXNode] = {}
        for raw_os_node in payload.get("nodes") or []:
            node = _coerce_ax_node(raw_os_node)
            merged[node.node_id] = node

        extra_dom_sources: list[AXNode | dict[str, Any]] = []
        if dom_nodes is not None:
            extra_dom_sources.extend(dom_nodes)
        elif self.page is not None:
            try:
                raw_dom = await self.page.evaluate(
                    "() => window.__LIVEOS_AX_SNAPSHOT ? window.__LIVEOS_AX_SNAPSHOT() : []"
                )
                if isinstance(raw_dom, list):
                    extra_dom_sources.extend(raw_dom)
            except Exception:
                pass
        else:
            # Best-effort query against LiveSuite HTTP surface when running out-of-process.
            try:
                ls_resp = await self._client.get(f"{self.livesuite_url}/api/state")
                if ls_resp.status_code == 200:
                    ls_json = ls_resp.json()
                    if isinstance(ls_json, dict) and isinstance(ls_json.get("ax_nodes"), list):
                        extra_dom_sources.extend(ls_json["ax_nodes"])
            except Exception:
                pass

        for raw_dom_node in extra_dom_sources:
            node = _coerce_ax_node(raw_dom_node)
            if node.node_id not in merged:
                merged[node.node_id] = node

        return list(merged.values())
