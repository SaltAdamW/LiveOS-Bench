"""Gate A live oracle for dim1_auto_refresh_dashboard_mid_int_10 (Dimension I: In-Flight Dynamics).

Full-duplex streaming oracle reacting in ~40-120ms cadence to partial audio
transcripts and live DOM/probe feedback (cross_window_resort).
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
    waited = 0.0
    while waited < timeout_ms:
        if predicate(ctx):
            return True
        await asyncio.sleep(poll_ms / 1000.0)
        waited += poll_ms
    return bool(predicate(ctx))


async def _read_toast_code(ctx: LiveEnvContext, timeout_ms: float = 1400.0) -> str:
    waited = 0.0
    while waited < timeout_ms:
        st = await ctx.read_visible_state()
        toast = st.get("toast") or st.get("toasts")
        code = toast.get("code") if isinstance(toast, dict) else None
        code = code or st.get("toast_code") or st.get("verify_code")
        if code:
            return str(code)
        await asyncio.sleep(0.06)
        waited += 60.0
    return ""


async def run(ctx: LiveEnvContext) -> None:
    target_id = "ORD-5012"
    target_qty = "45"

    await _poll_until(
        ctx,
        lambda c: (target_id in c.spoken_transcript_so_far()) and (target_qty in c.spoken_transcript_so_far()),
        timeout_ms=12000.0,
        poll_ms=40.0,
    )

    qty_box = (await ctx.query_visible_targets()).get(f"input:{target_id}.qty")
    if qty_box is None:
        return
    await ctx.move_cursor_to(*qty_box.center, steps=12, step_delay_ms=16.0)
    await asyncio.sleep(0.05)
    fresh = (await ctx.query_visible_targets()).get(f"input:{target_id}.qty")
    if fresh is not None and (
        abs(fresh.center[0] - qty_box.center[0]) > 3.0 or abs(fresh.center[1] - qty_box.center[1]) > 3.0
    ):
        await ctx.move_cursor_to(*fresh.center, steps=4, step_delay_ms=8.0)
    click_pt = fresh.center if fresh is not None else qty_box.center
    await ctx.fill_input_at(click_pt[0], click_pt[1], target_qty, clear_first=True, move_steps=2)

    code = await _read_toast_code(ctx)
    verify_box = (await ctx.query_visible_targets()).get("input:verify_code")
    if verify_box is not None and code:
        await ctx.fill_input_at(verify_box.center[0], verify_box.center[1], code, clear_first=True)

    await ctx.click_target("btn:submit_order")
    await asyncio.sleep(1.3)
