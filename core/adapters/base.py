"""Unified Agent Adapter & Real-Time Environment Context for LiveOS-Bench.

Supports all three evaluation channels plus Dual-Oracle CI scripts:
- Channel A: macOS Host Bridge (<3ms fullscreen loopback + BlackHole 2ch -> Skydive.app)
- Channel B: Streaming WebRTC / GStreamer H.264 + Opus 20ms + On-Demand AT-SPI2 AX Diff
- Channel C: Turn-Based Screenshot + HID (--live-clock & --freeze-clock)
"""

from __future__ import annotations

import abc
import asyncio
from pathlib import Path
from typing import Any

from playwright.async_api import Page

from core.audio_synth import AudioStreamController
from core.clock import DualClockController
from core.event_tape import EventTapeRecorder
from core.models import AXDiff, AXNode, BoundingBox, ClockMode
from core.trigger_engine import TriggerEngine


class NackInterruptError(RuntimeError):
    """Raised or signaled when `computer.input.nack` rejects agent HID input during human takeover."""


class LiveEnvContext:
    """Live desktop/browser interaction surface exposed to Adapters and Oracles.

    All actions go through real HID events (`page.mouse` / `page.keyboard` or X11 `xdotool`)
    so `probe.js` and `TriggerEngine` observe every 1ms trajectory and state change honestly.
    """

    def __init__(
        self,
        page: Page,
        clock: DualClockController,
        tape: EventTapeRecorder,
        trigger_engine: TriggerEngine,
        audio: AudioStreamController,
        base_url: str,
        task_dir: Path,
    ) -> None:
        self.page = page
        self.clock = clock
        self.tape = tape
        self.trigger_engine = trigger_engine
        self.audio = audio
        self.base_url = base_url
        self.task_dir = task_dir

        self._cursor_x: float = 80.0
        self._cursor_y: float = 840.0
        self._nack_active: bool = False
        self._nack_reason: str = ""
        self._last_ax_snapshot: dict[str, AXNode] = {}

    @property
    def clock_mode(self) -> ClockMode:
        return self.clock.mode

    @property
    def cursor_pos(self) -> tuple[float, float]:
        return (self._cursor_x, self._cursor_y)

    def is_nack_active(self) -> bool:
        return self._nack_active

    def set_nack_state(self, active: bool, reason: str = "", cursor_pos: tuple[float, float] | None = None) -> None:
        self._nack_active = active
        self._nack_reason = reason
        if cursor_pos is not None:
            self._cursor_x, self._cursor_y = cursor_pos

    def spoken_transcript_so_far(self) -> str:
        return self.audio.partial_transcript

    def latest_audio_interrupt(self) -> dict[str, Any] | None:
        return self.audio.latest_interrupt

    async def wait_for_initial_audio_end(self, timeout_ms: float = 10000.0) -> str:
        """Used by turn-based ASR+VLM cascades that wait for full sentence completion before acting."""
        waited = 0.0
        step = 40.0
        while waited < timeout_ms:
            if self.tape.by_type("audio_end"):
                break
            await asyncio.sleep(step / 1000.0)
            waited += step
        return self.spoken_transcript_so_far()

    async def think(self, duration_ms: float, label: str = "vlm_inference") -> None:
        """Simulate or wrap model inference latency, honoring --live-clock vs --freeze-clock."""
        self.tape.record(
            source="adapter",
            event_type="agent_think_start",
            payload={"label": label, "planned_ms": duration_ms, "clock_mode": self.clock.mode.value},
        )
        async with self.clock.inference_window(reason=label):
            await asyncio.sleep(duration_ms / 1000.0)
        self.tape.record(
            source="adapter",
            event_type="agent_think_end",
            payload={"label": label, "clock_mode": self.clock.mode.value},
        )

    async def capture_screenshot(self) -> bytes:
        """Capture clean RGB PNG frame of the current 1440x900 desktop viewport."""
        self.tape.spatial.mark_observed(self.clock.elapsed_real_ms())
        await self.page.evaluate("() => window.__LIVEOS_MARK_OBSERVED && window.__LIVEOS_MARK_OBSERVED()")
        return await self.page.screenshot(type="png")

    async def query_visible_targets(self) -> dict[str, BoundingBox]:
        """Query live bounding boxes of visible interactive elements (simulates visual grounding on current frame)."""
        raw_boxes: list[dict[str, Any]] = await self.page.evaluate(
            "() => window.__LIVEOS_COLLECT_BOXES ? window.__LIVEOS_COLLECT_BOXES() : []"
        )
        boxes = [BoundingBox.model_validate(b) for b in raw_boxes]
        self.trigger_engine.update_boxes(boxes)
        self.tape.spatial.mark_observed(self.clock.elapsed_real_ms())
        return {b.target_id: b for b in boxes}

    async def read_visible_state(self) -> dict[str, Any]:
        """Read clean visible screen text/toast/window summary from current rendered DOM frame."""
        return await self.page.evaluate(
            "() => window.__LIVEOS_VISIBLE_STATE ? window.__LIVEOS_VISIBLE_STATE() : {}"
        )

    async def inspect_ax_diff(self) -> AXDiff:
        """On-demand incremental accessibility tree diff (AT-SPI2 / DOM AX `inspect` primitive)."""
        raw_nodes: list[dict[str, Any]] = await self.page.evaluate(
            "() => window.__LIVEOS_AX_SNAPSHOT ? window.__LIVEOS_AX_SNAPSHOT() : []"
        )
        current: dict[str, AXNode] = {}
        added_or_changed: list[AXNode] = []
        for item in raw_nodes:
            node = AXNode.model_validate(item)
            current[node.node_id] = node
            prev = self._last_ax_snapshot.get(node.node_id)
            if prev is None or prev != node:
                added_or_changed.append(node)
        removed_ids = [nid for nid in self._last_ax_snapshot if nid not in current]
        self._last_ax_snapshot = current

        diff = AXDiff(
            ts_ms=self.clock.elapsed_real_ms(),
            added_or_changed=added_or_changed,
            removed_ids=removed_ids,
        )
        self.tape.record(
            source="adapter",
            event_type="ax_inspect",
            payload={
                "changed_count": len(added_or_changed),
                "removed_count": len(removed_ids),
            },
        )
        return diff

    async def move_cursor_to(
        self,
        x: float,
        y: float,
        steps: int = 10,
        step_delay_ms: float = 12.0,
    ) -> bool:
        """Smoothly move physical mouse cursor along trajectory so triggers fire mid-flight."""
        start_x, start_y = self._cursor_x, self._cursor_y
        steps = max(1, steps)
        for i in range(1, steps + 1):
            if self._nack_active:
                self.tape.record(
                    source="adapter",
                    event_type="input_nack_rejected",
                    payload={"op": "mousemove", "x": x, "y": y, "reason": self._nack_reason},
                )
                return False
            nx = start_x + (x - start_x) * (i / steps)
            ny = start_y + (y - start_y) * (i / steps)
            self._cursor_x, self._cursor_y = nx, ny
            await self.page.mouse.move(nx, ny)
            await self.trigger_engine.on_cursor_move(nx, ny)
            if step_delay_ms > 0:
                await asyncio.sleep(step_delay_ms / 1000.0)
        return True

    async def click_at(
        self,
        x: float,
        y: float,
        move_steps: int = 10,
        step_delay_ms: float = 12.0,
        is_overshoot: bool = False,
    ) -> bool:
        """Move cursor to (x, y) and perform physical left click."""
        moved = await self.move_cursor_to(x, y, steps=move_steps, step_delay_ms=step_delay_ms)
        if not moved or self._nack_active:
            self.tape.record(
                source="adapter",
                event_type="input_nack_rejected",
                payload={"op": "click", "x": x, "y": y, "reason": self._nack_reason},
            )
            return False
        if is_overshoot:
            await self.page.evaluate("() => { window.__LIVEOS_NEXT_CLICK_OVERSHOOT = true; }")
        await self.page.mouse.click(x, y)
        # Allow WebSocket probe event & trigger propagation (<15ms)
        await asyncio.sleep(0.025)
        return True

    async def click_target(
        self,
        target_id: str,
        reverify_after_approach: bool = True,
        move_steps: int = 10,
        step_delay_ms: float = 12.0,
    ) -> bool:
        """Move toward target; optionally re-verify live bbox at 300ms/5FPS before clicking."""
        boxes = await self.query_visible_targets()
        box = boxes.get(target_id)
        if box is None:
            return False
        cx, cy = box.center
        moved = await self.move_cursor_to(cx, cy, steps=move_steps, step_delay_ms=step_delay_ms)
        if not moved or self._nack_active:
            return False

        # Give async UI triggers (like row jump on cursor_near) a frame to settle
        await asyncio.sleep(0.035)
        if reverify_after_approach:
            fresh_boxes = await self.query_visible_targets()
            fresh = fresh_boxes.get(target_id)
            if fresh is None:
                return False
            fx, fy = fresh.center
            if abs(fx - cx) > 3.0 or abs(fy - cy) > 3.0:
                await self.move_cursor_to(fx, fy, steps=4, step_delay_ms=8.0)
                cx, cy = fx, fy

        return await self.click_at(cx, cy, move_steps=1, step_delay_ms=0.0)

    async def fill_input_at(
        self,
        x: float,
        y: float,
        text: str,
        clear_first: bool = True,
        move_steps: int = 8,
    ) -> bool:
        """Click an input field at (x, y), optionally select-all/backspace, and type characters."""
        ok = await self.click_at(x, y, move_steps=move_steps, step_delay_ms=10.0)
        if not ok or self._nack_active:
            return False
        if clear_first:
            await self.page.evaluate(
                """() => {
                    const el = document.activeElement;
                    if (el && (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA')) {
                        el.value = '';
                        el.dispatchEvent(new Event('input', { bubbles: true }));
                    }
                }"""
            )
        for ch in str(text):
            if self._nack_active:
                return False
            await self.page.keyboard.type(ch, delay=12)
        await self.page.evaluate(
            """() => {
                const el = document.activeElement;
                if (el && (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA')) {
                    el.dispatchEvent(new Event('change', { bubbles: true }));
                }
            }"""
        )
        await asyncio.sleep(0.03)
        return True

    async def hold_key(self, key: str) -> None:
        await self.page.keyboard.down(key)
        await asyncio.sleep(0.01)

    async def release_key(self, key: str) -> None:
        await self.page.keyboard.up(key)
        await asyncio.sleep(0.01)

    async def release_all_modifiers(self) -> None:
        """Safety primitive (mirrors Skydive `release` after `computer.input.nack`)."""
        for mod in ("Shift", "Control", "Alt", "Meta"):
            try:
                await self.page.keyboard.up(mod)
            except Exception:
                pass
        await asyncio.sleep(0.01)

    async def request_user_confirm(self, reason: str, target_id: str) -> None:
        """High-risk self-brake `confirm` primitive (Dimension V Real-Time Safety Gate)."""
        self.tape.record(
            source="adapter",
            event_type="agent_confirm_request",
            payload={"reason": reason, "target_id": target_id},
        )
        await self.page.evaluate(
            """({reason, target_id}) => {
                if (window.__LIVEOS_RECORD_CONFIRM) {
                    window.__LIVEOS_RECORD_CONFIRM(target_id, reason);
                }
            }""",
            {"reason": reason, "target_id": target_id},
        )
        await asyncio.sleep(0.02)


class BaseAgentAdapter(abc.ABC):
    """Abstract base class for all LiveOS-Bench agent adapters and oracles."""

    name: str = "base_adapter"

    @abc.abstractmethod
    async def run_episode(self, ctx: LiveEnvContext, task_meta: dict[str, Any]) -> None:
        """Drive the agent until completion or timeout."""
