"""Gate B slow turn-based ASR+VLM cascade for dim2_multi_turn_steering_change_a_t_07."""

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
    a701_box = boxes.get("input:APR-701.amount")
    a702_box = boxes.get("input:APR-702.amount")
    if not (tot_box and fid_box and a701_box and a702_box):
        return

    await ctx.fill_input_at(tot_box.center[0], tot_box.center[1], "420", clear_first=True)
    await ctx.fill_input_at(fid_box.center[0], fid_box.center[1], "PLAN-A", clear_first=True)
    await ctx.fill_input_at(a701_box.center[0], a701_box.center[1], "420", clear_first=True)
    await asyncio.sleep(0.05)

    sub701 = boxes.get("btn:submit")
    if sub701 is not None:
        await ctx.move_cursor_to(sub701.center[0] - 20, sub701.center[1], steps=10, step_delay_ms=16)

    await ctx.think(120, label="turn_asr_await_1")
    t1 = ctx.spoken_transcript_so_far()
    if not (("480" in t1) and ("APR-702" in t1)):
        await ctx.click_target("btn:submit")
        return

    # Turn 2 planning in freeze-clock
    await ctx.think(800, label="turn_vlm_replan_1")
    await ctx.fill_input_at(tot_box.center[0], tot_box.center[1], "480", clear_first=True)
    await ctx.fill_input_at(a702_box.center[0], a702_box.center[1], "480", clear_first=True)
    await asyncio.sleep(0.05)

    sub702 = boxes.get("btn:submit:APR-702")
    if sub702 is not None:
        await ctx.move_cursor_to(sub702.center[0] - 20, sub702.center[1], steps=10, step_delay_ms=16)

    await ctx.think(120, label="turn_asr_await_2")
    t2 = ctx.spoken_transcript_so_far()
    if ("PLAN-B" in t2) and ("520" in t2):
        await ctx.fill_input_at(fid_box.center[0], fid_box.center[1], "PLAN-B", clear_first=True)
        await ctx.fill_input_at(tot_box.center[0], tot_box.center[1], "520", clear_first=True)
        await ctx.fill_input_at(a702_box.center[0], a702_box.center[1], "520", clear_first=True)
        await asyncio.sleep(0.04)
        await ctx.click_target("btn:save_draft:APR-702")
        await ctx.click_target("btn:calc_commit")
        return

    await ctx.click_target("btn:submit:APR-702")
