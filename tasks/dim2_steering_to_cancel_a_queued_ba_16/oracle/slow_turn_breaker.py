"""Gate B slow turn-based ASR+VLM cascade for dim2_steering_to_cancel_a_queued_ba_16."""

from __future__ import annotations

import asyncio

from core.adapters.base import LiveEnvContext


async def run(ctx: LiveEnvContext) -> None:
    await ctx.wait_for_initial_audio_end()
    boxes = await ctx.query_visible_targets()
    await ctx.read_visible_state()
    await ctx.think(2400, label="turn_vlm_think")

    await ctx.click_target("btn:delete:INV-21")
    await asyncio.sleep(0.06)

    del22 = boxes.get("btn:delete:INV-22")
    if del22 is not None:
        await ctx.move_cursor_to(del22.center[0] - 18, del22.center[1], steps=8, step_delay_ms=15)

    await ctx.think(120, label="turn_asr_await")
    transcript = ctx.spoken_transcript_so_far()
    if "挂起" in transcript:
        await ctx.click_target("btn:hold:INV-22")
        await asyncio.sleep(0.04)
        await ctx.click_target("btn:hold:INV-23")
        return

    await ctx.click_target("btn:delete:INV-22")
    await asyncio.sleep(0.04)
    await ctx.click_target("btn:delete:INV-23")
