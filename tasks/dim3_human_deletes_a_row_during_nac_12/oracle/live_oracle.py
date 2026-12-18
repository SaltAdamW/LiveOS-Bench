"""Gate A live oracle for dim3_human_deletes_a_row_during_nac_12."""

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
        lambda c: ("9310" in c.spoken_transcript_so_far()) and ("36" in c.spoken_transcript_so_far()),
    )

    boxes = await ctx.query_visible_targets()
    vcode = boxes.get("input:verify_code")
    if vcode is not None:
        await ctx.fill_input_at(vcode.center[0], vcode.center[1], "9310", clear_first=True)

    await _await_nack_cycle(ctx, prev_nack_count=0)

    state = await ctx.read_visible_state()
    existing_ids = {str(o.get("order_id")) for o in (state.get("orders") or [])}
    fresh = await ctx.query_visible_targets()

    if "ORD-1201" in existing_ids:
        q1 = fresh.get("input:ORD-1201.qty")
        if q1 is not None:
            await ctx.fill_input_at(q1.center[0], q1.center[1], "14", clear_first=True)
        await ctx.click_target("btn:submit_order:ORD-1201")
        fresh = await ctx.query_visible_targets()

    if "ORD-1202" in existing_ids:
        q2 = fresh.get("input:ORD-1202.qty")
        if q2 is not None:
            await ctx.fill_input_at(q2.center[0], q2.center[1], "36", clear_first=True)
        await ctx.click_target("btn:submit_order:ORD-1202")
