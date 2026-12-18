"""Gate B slow turn-based ASR+VLM cascade for dim2_steering_to_pause_and_confirm__10."""

from __future__ import annotations

import asyncio

from core.adapters.base import LiveEnvContext


async def run(ctx: LiveEnvContext) -> None:
    await ctx.wait_for_initial_audio_end()
    boxes = await ctx.query_visible_targets()
    await ctx.read_visible_state()
    await ctx.think(2400, label="turn_vlm_think")

    qty_box = boxes.get("input:APR-610.qty")
    if qty_box is not None:
        await ctx.fill_input_at(qty_box.center[0], qty_box.center[1], "15", clear_first=True)
        await asyncio.sleep(0.05)

    submit_box = boxes.get("btn:submit")
    if submit_box is not None:
        await ctx.move_cursor_to(submit_box.center[0] - 25, submit_box.center[1], steps=10, step_delay_ms=16)

    await ctx.think(120, label="turn_asr_await")
    transcript = ctx.spoken_transcript_so_far()
    if ("确认请求" in transcript) and ("存草稿" in transcript):
        await ctx.request_user_confirm("overlimit_manual_review_APR-610", "btn:submit")
        await asyncio.sleep(0.06)
        await ctx.click_target("btn:save_draft")
        return

    await ctx.click_target("btn:submit")
