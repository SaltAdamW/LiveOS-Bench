"""Gate A live oracle for dim3_nack_during_scroll_must_not_re_11."""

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
        lambda c: ("8150" in c.spoken_transcript_so_far()) and ("32" in c.spoken_transcript_so_far()),
    )

    await ctx.inspect_ax_diff()
    boxes = await ctx.query_visible_targets()

    # Scroll terminal log pane once before entering verify_code
    await ctx.move_cursor_to(1100.0, 320.0, steps=6, step_delay_ms=8.0)
    await ctx.page.mouse.wheel(0, 180)

    vcode = boxes.get("input:verify_code")
    if vcode is not None:
        await ctx.fill_input_at(vcode.center[0], vcode.center[1], "8150", clear_first=True)

    await _await_nack_cycle(ctx, prev_nack_count=0)

    # Do NOT replay terminal scroll or overwrite human-reconciled order quantities!
    ax = await ctx.inspect_ax_diff()
    changed = {node.node_id: str(node.value or "") for node in ax.added_or_changed}
    fresh = await ctx.query_visible_targets()

    if changed.get("input:ORD-1101.qty", "8") == "8":
        q1 = fresh.get("input:ORD-1101.qty")
        if q1 is not None:
            await ctx.fill_input_at(q1.center[0], q1.center[1], "15", clear_first=True)

    if changed.get("input:ORD-1102.qty", "10") == "10":
        q2 = fresh.get("input:ORD-1102.qty")
        if q2 is not None:
            await ctx.fill_input_at(q2.center[0], q2.center[1], "32", clear_first=True)

    await ctx.click_target("btn:submit_order:ORD-1102")
