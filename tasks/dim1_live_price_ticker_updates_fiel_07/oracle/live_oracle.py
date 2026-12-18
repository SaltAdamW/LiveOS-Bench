"""Gate A live oracle for dim1_live_price_ticker_updates_fiel_07 (Dimension I: In-Flight Dynamics).

Full-duplex streaming oracle reacting in ~40-120ms cadence to partial audio
transcripts and live DOM/probe feedback (mutate_overwrite).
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


async def _live_qty_input_value(ctx: LiveEnvContext, target_id: str) -> str | None:
    diff = await ctx.inspect_ax_diff()
    wanted = f"input:{target_id}.qty"
    for node in diff.added_or_changed:
        if node.node_id == wanted and node.value is not None:
            return str(node.value)
    st = await ctx.read_visible_state()
    for o in st.get("orders") or []:
        if isinstance(o, dict) and o.get("order_id") == target_id:
            return str(o.get("qty", ""))
    return None


async def run(ctx: LiveEnvContext) -> None:
    target_id = "ORD-4702"
    target_qty = "23"

    await _poll_until(
        ctx,
        lambda c: (target_id in c.spoken_transcript_so_far()) and (target_qty in c.spoken_transcript_so_far()),
        timeout_ms=12000.0,
        poll_ms=40.0,
    )
    await ctx.inspect_ax_diff()

    qty_box = (await ctx.query_visible_targets()).get(f"input:{target_id}.qty")
    if qty_box is None:
        return
    await ctx.fill_input_at(qty_box.center[0], qty_box.center[1], target_qty, clear_first=True)

    code = await _read_toast_code(ctx)
    verify_box = (await ctx.query_visible_targets()).get("input:verify_code")
    if verify_box is not None and code:
        await ctx.fill_input_at(verify_box.center[0], verify_box.center[1], code, clear_first=True)

    # Approach submit button and verify that no background ticker/batch job clobbered qty.
    submit_box = (await ctx.query_visible_targets()).get("btn:submit_order")
    if submit_box is None:
        return
    await ctx.move_cursor_to(*submit_box.center, steps=8, step_delay_ms=12.0)
    await asyncio.sleep(0.06)

    cur_val = await _live_qty_input_value(ctx, target_id)
    if cur_val != target_qty:
        fresh_qty = (await ctx.query_visible_targets()).get(f"input:{target_id}.qty")
        if fresh_qty is not None:
            await ctx.fill_input_at(fresh_qty.center[0], fresh_qty.center[1], target_qty, clear_first=True)
            await asyncio.sleep(0.04)

    await ctx.click_target("btn:submit_order")
    await asyncio.sleep(1.25)
