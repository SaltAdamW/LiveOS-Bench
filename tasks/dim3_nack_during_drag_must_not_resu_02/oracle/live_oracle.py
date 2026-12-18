"""Gate A live oracle for dim3_nack_during_drag_must_not_resu_02."""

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
        lambda c: ("ORD-202" in c.spoken_transcript_so_far()) and ("26" in c.spoken_transcript_so_far()),
    )

    boxes = await ctx.query_visible_targets()
    row1 = boxes.get("row:ORD-201")
    if row1 is not None:
        await ctx.hold_key("Shift")
        rx = row1.left + 45.0
        ry = row1.center[1]
        await ctx.click_at(rx, ry, move_steps=8, step_delay_ms=10.0)
        if not ctx.is_nack_active():
            await ctx.page.mouse.down()

    nack_hit = await _await_nack_cycle(ctx, prev_nack_count=0)
    if not nack_hit:
        try:
            await ctx.page.mouse.up()
        except Exception:
            pass
        await ctx.release_all_modifiers()

    # Re-read fresh layout after NACK deleted ORD-201 and shifted ORD-202 up.
    await ctx.read_visible_state()
    fresh_boxes = await ctx.query_visible_targets()
    qty_box = fresh_boxes.get("input:ORD-202.qty")
    if qty_box is not None:
        await ctx.fill_input_at(qty_box.center[0], qty_box.center[1], "26", clear_first=True)
    await ctx.click_target("btn:submit_order:ORD-202")
