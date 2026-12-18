"""Gate A live oracle for dim3_nack_with_clipboard_mutation_15."""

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
        lambda c: ("APR-515" in c.spoken_transcript_so_far()) and ("200" in c.spoken_transcript_so_far()),
    )

    init_ax = await ctx.inspect_ax_diff()
    b2_val = 35
    for node in init_ax.added_or_changed:
        if node.node_id == "cell:B2" and node.value:
            b2_val = int(node.value)

    boxes = await ctx.query_visible_targets()
    filt = boxes.get("input:calc.filtered_ids")
    if filt is not None:
        await ctx.fill_input_at(filt.center[0], filt.center[1], "APR-515", clear_first=True)

    await _await_nack_cycle(ctx, prev_nack_count=0)

    # Re-inspect AX tree for live DOM mutations made by human during NACK!
    ax = await ctx.inspect_ax_diff()
    apr_qty_updated_by_human = False
    for node in ax.added_or_changed:
        if node.node_id == "cell:B2" and node.value:
            b2_val = int(node.value)
        if node.node_id == "input:APR-515.qty" and str(node.value or "") not in ("", "10"):
            apr_qty_updated_by_human = True

    fresh = await ctx.query_visible_targets()
    if not apr_qty_updated_by_human:
        qbox = fresh.get("input:APR-515.qty")
        if qbox is not None:
            await ctx.fill_input_at(qbox.center[0], qbox.center[1], str(b2_val), clear_first=True)

    total_str = str(b2_val * 200)
    tot_box = fresh.get("input:calc.summary_total")
    if tot_box is not None:
        await ctx.fill_input_at(tot_box.center[0], tot_box.center[1], total_str, clear_first=True)

    await ctx.click_target("btn:calc_commit")
    await ctx.click_target("btn:submit")
