"""Dual-Clock Controller (--live-clock vs --freeze-clock) for LiveOS-Bench.

Decouples pure GUI business planning ability from real-time full-duplex survival:
- LIVE mode: Physical time never stops during model inference. Audio streams at 1x,
  transient toasts expire, and background streams / row-shifts continue running.
- FREEZE mode: During `async with clock.inference_window():`, virtual environment
  timers pause, registered UI/OS freeze hooks fire (pausing LiveSuite timers and
  optionally sending SIGSTOP to container desktop apps), and static transcripts
  are made immediately available.
"""

from __future__ import annotations

import asyncio
import inspect
import os
import signal
import time
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager

from core.models import ClockMode

FreezeCallback = Callable[[bool, str], Awaitable[None] | None]


class DualClockController:
    """High-resolution physical & virtual clock controller."""

    def __init__(
        self,
        mode: ClockMode = ClockMode.LIVE,
        managed_pids: list[int] | None = None,
    ) -> None:
        self.mode = mode
        self._start_ns: int = time.monotonic_ns()
        self._frozen_accumulated_ns: int = 0
        self._freeze_started_ns: int | None = None
        self._freeze_depth: int = 0
        self._callbacks: list[FreezeCallback] = []
        self._managed_pids: list[int] = list(managed_pids or [])
        self._resume_event = asyncio.Event()
        self._resume_event.set()

    def reset(self) -> None:
        self._start_ns = time.monotonic_ns()
        self._frozen_accumulated_ns = 0
        self._freeze_started_ns = None
        self._freeze_depth = 0
        self._resume_event.set()

    @property
    def is_frozen(self) -> bool:
        return self._freeze_started_ns is not None

    def register_callback(self, cb: FreezeCallback) -> None:
        """Register hook `(is_frozen: bool, reason: str)` notified on freeze/resume."""
        self._callbacks.append(cb)

    def add_managed_pid(self, pid: int) -> None:
        """Track an OS process PID for SIGSTOP/SIGCONT in container freeze mode."""
        if pid > 0 and pid not in self._managed_pids:
            self._managed_pids.append(pid)

    def elapsed_real_ms(self) -> float:
        now = time.monotonic_ns()
        return round((now - self._start_ns) / 1_000_000.0, 3)

    def elapsed_virtual_ms(self) -> float:
        now = time.monotonic_ns()
        frozen_ns = self._frozen_accumulated_ns
        if self._freeze_started_ns is not None:
            frozen_ns += now - self._freeze_started_ns
        virtual_ns = max(0, (now - self._start_ns) - frozen_ns)
        return round(virtual_ns / 1_000_000.0, 3)

    def timestamps(self) -> tuple[float, float]:
        """Return `(real_ts_ms, virtual_ts_ms)` atomically."""
        now = time.monotonic_ns()
        real_ms = round((now - self._start_ns) / 1_000_000.0, 3)
        frozen_ns = self._frozen_accumulated_ns
        if self._freeze_started_ns is not None:
            frozen_ns += now - self._freeze_started_ns
        virt_ms = round(max(0, (now - self._start_ns) - frozen_ns) / 1_000_000.0, 3)
        return real_ms, virt_ms

    async def freeze(self, reason: str = "agent_inference") -> bool:
        """Freeze virtual environment clock if in FREEZE mode. Returns True if state changed."""
        if self.mode != ClockMode.FREEZE:
            return False
        self._freeze_depth += 1
        if self._freeze_depth > 1:
            return False
        self._freeze_started_ns = time.monotonic_ns()
        self._resume_event.clear()
        self._signal_pids(stop=True)
        await self._notify(True, reason)
        return True

    async def resume(self, reason: str = "action_dispatch") -> bool:
        """Resume virtual environment clock if frozen. Returns True if state changed."""
        if self.mode != ClockMode.FREEZE or self._freeze_depth == 0:
            return False
        self._freeze_depth -= 1
        if self._freeze_depth > 0:
            return False
        if self._freeze_started_ns is not None:
            self._frozen_accumulated_ns += time.monotonic_ns() - self._freeze_started_ns
            self._freeze_started_ns = None
        self._signal_pids(stop=False)
        self._resume_event.set()
        await self._notify(False, reason)
        return True

    @asynccontextmanager
    async def inference_window(self, reason: str = "agent_inference"):
        """Context manager wrapping VLM / turn-based thinking latency."""
        await self.freeze(reason=reason)
        try:
            yield
        finally:
            await self.resume(reason=f"{reason}_done")

    async def sleep_virtual_ms(self, duration_ms: float, poll_ms: float = 15.0) -> None:
        """Sleep for `duration_ms` of VIRTUAL clock time (pauses while frozen)."""
        if duration_ms <= 0:
            return
        if self.mode == ClockMode.LIVE:
            await asyncio.sleep(duration_ms / 1000.0)
            return
        target_virt = self.elapsed_virtual_ms() + duration_ms
        while True:
            await self._resume_event.wait()
            remaining = target_virt - self.elapsed_virtual_ms()
            if remaining <= 0:
                break
            await asyncio.sleep(min(remaining, poll_ms) / 1000.0)

    def _signal_pids(self, stop: bool) -> None:
        if not self._managed_pids or not hasattr(signal, "SIGSTOP"):
            return
        sig = signal.SIGSTOP if stop else signal.SIGCONT
        for pid in list(self._managed_pids):
            try:
                os.kill(pid, sig)
            except ProcessLookupError:
                self._managed_pids.remove(pid)
            except PermissionError:
                pass

    async def _notify(self, is_frozen: bool, reason: str) -> None:
        for cb in list(self._callbacks):
            res = cb(is_frozen, reason)
            if inspect.isawaitable(res):
                await res
