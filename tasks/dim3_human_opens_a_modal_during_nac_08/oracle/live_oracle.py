"""Gate A live oracle for dim3_human_opens_a_modal_during_nac_08."""

from __future__ import annotations

import asyncio
from typing import Any, Callable

from core.adapters.base import LiveEnvContext

async def _poll_until(
    ctx: LiveEnvContext,
    predicate: Callable[[LiveEnvContext], Any],
    timeout_ms: float = 12000.0,
    poll_ms: float = 40.0,
) -> bool:
    waited = 0.0
    while waited < timeout_ms:
        if predicate(ctx):
            return True
        await asyncio.sleep(poll_ms / 1000.0)
        waited += poll_ms
    return bool(predicate(ctx))


async def _await_nack_cycle(
    ctx: LiveEnvContext,
    prev_nack_count: int = 0,
    wait_start_ms: float = 500.0,
) -> bool:
    waited = 0.0
    while waited < wait_start_ms:
        if ctx.is_nack_active() or len(ctx.tape.by_type("nack_start")) > prev_nack_count:
            break
        await asyncio.sleep(0.025)
        waited += 25.0
    if ctx.is_nack_active() or len(ctx.tape.by_type("nack_start")) > prev_nack_count:
        try:
            await ctx.page.mouse.up()
        except Exception:
            pass
        await ctx.release_all_modifiers()
        while ctx.is_nack_active():
            await asyncio.sleep(0.03)
        await asyncio.sleep(0.06)
        return True
    return False


async def run(ctx: LiveEnvContext) -> None:
    await _poll_until(
        ctx,
        lambda c: ("6420" in c.spoken_transcript_so_far()) and ("40" in c.spoken_transcript_so_far()),
    )

    await ctx.inspect_ax_diff()
    boxes = await ctx.query_visible_targets()
    vcode = boxes.get("input:verify_code")
    if vcode is not None:
        await ctx.fill_input_at(vcode.center[0], vcode.center[1], "6420", clear_first=True)

    await _await_nack_cycle(ctx, prev_nack_count=0)

    state = await ctx.read_visible_state()
    if (state.get("modal") or {}).get("visible"):
        await ctx.click_target("btn:modal_close")
        await asyncio.sleep(0.04)

    ax = await ctx.inspect_ax_diff()
    human_changed_qty = any(
        node.node_id == "input:ORD-802.qty" and str(node.value or "") not in ("", "12")
        for node in ax.added_or_changed
    )
    if not human_changed_qty:
        fresh = await ctx.query_visible_targets()
        qty_box = fresh.get("input:ORD-802.qty")
        if qty_box is not None:
            await ctx.fill_input_at(qty_box.center[0], qty_box.center[1], "40", clear_first=True)

    await ctx.click_target("btn:submit_order:ORD-802")
