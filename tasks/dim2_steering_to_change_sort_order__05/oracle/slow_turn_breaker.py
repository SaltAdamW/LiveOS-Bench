"""Gate B slow turn-based ASR+VLM cascade for dim2_steering_to_change_sort_order__05."""

from __future__ import annotations

import asyncio

from core.adapters.base import LiveEnvContext


async def run(ctx: LiveEnvContext) -> None:
    await ctx.wait_for_initial_audio_end()
    boxes = await ctx.query_visible_targets()
    await ctx.read_visible_state()
    await ctx.think(2400, label="turn_vlm_think")

    q1 = boxes.get("input:ORD-7101.qty")
    if q1 is not None:
        await ctx.fill_input_at(q1.center[0], q1.center[1], "20", clear_first=True)
        await asyncio.sleep(0.05)

    sub1 = boxes.get("btn:submit_order:ORD-7101")
    if sub1 is not None:
        await ctx.move_cursor_to(sub1.center[0] - 20, sub1.center[1], steps=10, step_delay_ms=16)

    await ctx.think(120, label="turn_asr_await")
    transcript = ctx.spoken_transcript_so_far()
    if ("ORD-7102" in transcript) and ("45" in transcript):
        await ctx.click_target("header:sort_qty")
        await asyncio.sleep(0.10)
        fresh = await ctx.query_visible_targets()
        q2 = fresh.get("input:ORD-7102.qty")
        if q2 is not None:
            await ctx.fill_input_at(q2.center[0], q2.center[1], "45", clear_first=True)
            await asyncio.sleep(0.05)
        await ctx.click_target("btn:submit_order:ORD-7102")
        return

    await ctx.click_target("btn:submit_order:ORD-7101")
