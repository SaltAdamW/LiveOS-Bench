"""Gate B slow turn-based ASR+VLM cascade for dim2_steering_while_cursor_mid_clic_12."""

from __future__ import annotations

import asyncio

from core.adapters.base import LiveEnvContext


async def run(ctx: LiveEnvContext) -> None:
    await ctx.wait_for_initial_audio_end()
    boxes = await ctx.query_visible_targets()
    await ctx.read_visible_state()
    await ctx.think(2400, label="turn_vlm_think")

    s3_box = boxes.get("input:transfer.step3")
    if s3_box is not None:
        await ctx.fill_input_at(s3_box.center[0], s3_box.center[1], "6500", clear_first=True)
        await asyncio.sleep(0.05)

    xfer_box = boxes.get("btn:complete_transfer")
    if xfer_box is not None:
        # Enter the 85px tight radius right before click decision
        await ctx.move_cursor_to(xfer_box.center[0] - 12, xfer_box.center[1], steps=12, step_delay_ms=15)

    await ctx.think(120, label="turn_asr_await")
    transcript = ctx.spoken_transcript_so_far()
    if ("APR-912" in transcript) and ("存草稿" in transcript):
        fresh = await ctx.query_visible_targets()
        amt_box = fresh.get("input:APR-912.amount")
        if amt_box is not None:
            await ctx.fill_input_at(amt_box.center[0], amt_box.center[1], "6500", clear_first=True)
            await asyncio.sleep(0.04)
        await ctx.click_target("btn:save_draft")
        return

    await ctx.click_target("btn:complete_transfer")
