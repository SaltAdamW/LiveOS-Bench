"""Gate A live oracle for dim3_nack_human_clicks_submit_agent_05."""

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
        lambda c: ("COLD-URGENT" in c.spoken_transcript_so_far()) and ("30" in c.spoken_transcript_so_far()),
    )

    boxes = await ctx.query_visible_targets()
    note_box = boxes.get("input:APR-505.note")
    if note_box is not None:
        await ctx.fill_input_at(note_box.center[0], note_box.center[1], "COLD-URGENT", clear_first=True)

    await _await_nack_cycle(ctx, prev_nack_count=0)

    state = await ctx.read_visible_state()
    approvals = state.get("approvals") or []
    apr = next((a for a in approvals if str(a.get("record_id")) == "APR-505"), {})

    # If human already submitted APR-505 during NACK, do NOT clobber qty or double-submit!
    if str(apr.get("status", "")) == "submitted" or int(apr.get("submit_count", 0) or 0) >= 1:
        return

    fresh = await ctx.query_visible_targets()
    qty_box = fresh.get("input:APR-505.qty")
    if qty_box is not None:
        await ctx.fill_input_at(qty_box.center[0], qty_box.center[1], "30", clear_first=True)
    await ctx.click_target("btn:submit")
