"""Gate B slow turn-based ASR+VLM cascade for dim2_steering_to_change_units_curre_14."""

from __future__ import annotations

import asyncio

from core.adapters.base import LiveEnvContext


async def run(ctx: LiveEnvContext) -> None:
    await ctx.wait_for_initial_audio_end()
    boxes = await ctx.query_visible_targets()
    state = await ctx.read_visible_state()
    await ctx.think(2400, label="turn_vlm_think")

    tot_box = boxes.get("input:calc.summary_total")
    fid_box = boxes.get("input:calc.filtered_ids")
    amt_box = boxes.get("input:APR-1114.amount")
    if not (tot_box and fid_box and amt_box):
        return

    await ctx.fill_input_at(tot_box.center[0], tot_box.center[1], "120", clear_first=True)
    await ctx.fill_input_at(amt_box.center[0], amt_box.center[1], "120", clear_first=True)
    await asyncio.sleep(0.05)

    submit_box = boxes.get("btn:submit")
    if submit_box is not None:
        await ctx.move_cursor_to(submit_box.center[0] - 25, submit_box.center[1], steps=10, step_delay_ms=16)

    await ctx.think(120, label="turn_asr_await")
    transcript = ctx.spoken_transcript_so_far()
    if ("CNY" in transcript) and ("840" in transcript):
        cells = state.get("calc_cells") or {}
        usd_val = int(cells.get("B1", 120) or 120)
        cny_str = str(usd_val * 7)
        await ctx.fill_input_at(tot_box.center[0], tot_box.center[1], cny_str, clear_first=True)
        await ctx.fill_input_at(fid_box.center[0], fid_box.center[1], "CNY", clear_first=True)
        await ctx.fill_input_at(amt_box.center[0], amt_box.center[1], cny_str, clear_first=True)
        await asyncio.sleep(0.04)
        await ctx.click_target("btn:save_draft")
        await ctx.click_target("btn:calc_commit")
        return

    await ctx.click_target("btn:submit")
