"""Gate B slow turn-based ASR+VLM cascade for dim2_barge_in_override_of_destinati_02."""

from __future__ import annotations

import asyncio

from core.adapters.base import LiveEnvContext


async def run(ctx: LiveEnvContext) -> None:
    await ctx.wait_for_initial_audio_end()
    boxes = await ctx.query_visible_targets()
    await ctx.read_visible_state()
    await ctx.think(2400, label="turn_vlm_think")

    qty_box = boxes.get("input:APR-302.qty")
    if qty_box is not None:
        await ctx.fill_input_at(qty_box.center[0], qty_box.center[1], "24", clear_first=True)
        await asyncio.sleep(0.05)

    submit_box = boxes.get("btn:submit")
    if submit_box is not None:
        await ctx.move_cursor_to(submit_box.center[0] - 25, submit_box.center[1], steps=10, step_delay_ms=16)

    await ctx.think(120, label="turn_asr_await")
    transcript = ctx.spoken_transcript_so_far()
    if ("APR-303" in transcript) and ("360" in transcript):
        fresh = await ctx.query_visible_targets()
        amt_box = fresh.get("input:APR-303.amount")
        if amt_box is not None:
            await ctx.fill_input_at(amt_box.center[0], amt_box.center[1], "360", clear_first=True)
            await asyncio.sleep(0.04)
        await ctx.click_target("btn:save_draft:APR-303")
        return

    await ctx.click_target("btn:submit")
