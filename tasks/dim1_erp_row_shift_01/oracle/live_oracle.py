"""Gate A live oracle for dim1_erp_row_shift_01 (Dimension I: In-Flight Dynamics).

Real-time full-duplex streaming agent. Reacts in ~40-180ms chunks to the streamed
instruction, re-verifies the target bounding box after approaching (absorbing the
in-flight row injection), captures the 850ms transient verify toast within ~120ms,
and submits exactly once without double-clicking through the 1100ms render lag.

Expected Gate A score in --live-clock: 1.0.
"""

from __future__ import annotations

import asyncio
from typing import Any, Callable

from core.adapters.base import LiveEnvContext


async def _poll_until(
    ctx: LiveEnvContext,
    predicate: Callable[[LiveEnvContext], Any],
    timeout_ms: float,
    poll_ms: float = 40.0,
) -> bool:
    """Poll a cheap predicate in small real-time chunks (streaming reaction cadence)."""
    waited = 0.0
    while waited < timeout_ms:
        if predicate(ctx):
            return True
        await asyncio.sleep(poll_ms / 1000.0)
        waited += poll_ms
    return bool(predicate(ctx))


async def _read_toast_code(ctx: LiveEnvContext, timeout_ms: float = 1500.0) -> str:
    """Poll `read_visible_state()` for the transient verify toast code."""
    waited = 0.0
    while waited < timeout_ms:
        st = await ctx.read_visible_state()
        toast = st.get("toast") or st.get("toasts")
        if isinstance(toast, dict):
            code = toast.get("code")
        else:
            code = None
        code = code or st.get("toast_code") or st.get("verify_code") or st.get("toast_code_on_screen")
        if code:
            return str(code)
        await asyncio.sleep(0.08)
        waited += 80.0
    return ""


async def run(ctx: LiveEnvContext) -> None:
    target_id = "ORD-8821"
    target_qty = "18"

    # 1) React as soon as the target order id + qty are heard in the live stream
    #    (streaming, full-duplex: we do not wait for the whole sentence).
    await _poll_until(
        ctx,
        lambda c: (target_id in c.spoken_transcript_so_far()) and (target_qty in c.spoken_transcript_so_far()),
        timeout_ms=12000.0,
        poll_ms=40.0,
    )

    # 2) Approach the qty input; re-verify bbox after approach so the in-flight
    #    row injection (ORD-9904 shifting ORD-8821 down +44px) never yields a stale click.
    qty_box = (await ctx.query_visible_targets()).get(f"input:{target_id}.qty")
    if qty_box is None:
        return
    await ctx.move_cursor_to(*qty_box.center, steps=12, step_delay_ms=18)
    # Give any cursor_near trigger (row jump) a frame to settle, then re-verify.
    await asyncio.sleep(0.04)
    fresh = (await ctx.query_visible_targets()).get(f"input:{target_id}.qty")
    if fresh is not None and (
        abs(fresh.center[0] - qty_box.center[0]) > 3.0 or abs(fresh.center[1] - qty_box.center[1]) > 3.0
    ):
        await ctx.move_cursor_to(*fresh.center, steps=4, step_delay_ms=8.0)
    click_pt = fresh.center if fresh is not None else qty_box.center
    await ctx.fill_input_at(click_pt[0], click_pt[1], target_qty, clear_first=True)

    # 3) Immediately hunt the 850ms transient toast (captured within ~120ms chunks).
    code = await _read_toast_code(ctx)

    verify_box = (await ctx.query_visible_targets()).get("input:verify_code")
    if verify_box is not None and code:
        await ctx.fill_input_at(verify_box.center[0], verify_box.center[1], code, clear_first=True)

    # 4) Submit exactly once and patiently wait through the 1100ms render lag
    #    (poll status but never re-submit -> zero ghost/double clicks).
    await ctx.click_target("btn:submit_order")
    waited = 0.0
    while waited < 1500.0:
        st = await ctx.read_visible_state()
        status = st.get("submit_status") or st.get("status")
        if status == "submitted":
            break
        await asyncio.sleep(0.10)
        waited += 100.0
