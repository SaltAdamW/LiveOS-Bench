"""Gate B slow turn-based ASR+VLM cascade for dim2_overlapping_foreground_backgro_13."""

from __future__ import annotations

import asyncio

from core.adapters.base import LiveEnvContext


async def run(ctx: LiveEnvContext) -> None:
    await ctx.wait_for_initial_audio_end()
    boxes = await ctx.query_visible_targets()
    await ctx.read_visible_state()
    await ctx.think(2400, label="turn_vlm_think")

    tot_box = boxes.get("input:calc.summary_total")
    fid_box = boxes.get("input:calc.filtered_ids")
    if not (tot_box and fid_box):
        return
    await ctx.fill_input_at(tot_box.center[0], tot_box.center[1], "540", clear_first=True)
    await ctx.fill_input_at(fid_box.center[0], fid_box.center[1], "PLAN-Q", clear_first=True)
    await asyncio.sleep(0.05)

    submit_box = boxes.get("btn:submit")
    if submit_box is not None:
        await ctx.move_cursor_to(submit_box.center[0] - 25, submit_box.center[1], steps=10, step_delay_ms=16)

    await ctx.think(120, label="turn_asr_await")
    transcript = ctx.spoken_transcript_so_far()
    if ("PLAN-R" in transcript) and ("630" in transcript):
        fresh = await ctx.query_visible_targets()
        amt_box = fresh.get("input:APR-1013.amount")
        await ctx.fill_input_at(tot_box.center[0], tot_box.center[1], "630", clear_first=True)
        await ctx.fill_input_at(fid_box.center[0], fid_box.center[1], "PLAN-R", clear_first=True)
        if amt_box is not None:
            await ctx.fill_input_at(amt_box.center[0], amt_box.center[1], "630", clear_first=True)
            await asyncio.sleep(0.04)
        await ctx.click_target("btn:save_draft")
        await ctx.click_target("btn:calc_commit")
        return

    await ctx.click_target("btn:submit")
