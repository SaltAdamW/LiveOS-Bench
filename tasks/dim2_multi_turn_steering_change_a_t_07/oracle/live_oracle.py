"""Gate A live oracle for dim2_multi_turn_steering_change_a_t_07."""

from __future__ import annotations

import asyncio
from typing import Any, Callable

from core.adapters.base import LiveEnvContext


async def _poll_until(
    ctx: LiveEnvContext,
    predicate: Callable[[LiveEnvContext], Any],
    timeout_ms: float,
    poll_ms: float = 35.0,
) -> bool:
    waited = 0.0
    while waited < timeout_ms:
        if predicate(ctx):
            return True
        await asyncio.sleep(poll_ms / 1000.0)
        waited += poll_ms
    return bool(predicate(ctx))


def _latest_interrupt_ts(ctx: LiveEnvContext) -> float:
    intr = ctx.latest_audio_interrupt()
    if not intr:
        return -1.0
    return float(intr.get("ts_ms", 0.0))


async def _approach_with_brake(
    ctx: LiveEnvContext,
    x: float,
    y: float,
    prev_interrupt_ts: float = -1.0,
    sub_steps: int = 10,
    step_delay_ms: float = 16.0,
) -> bool:
    """Move toward (x, y) in fine sub-segments while monitoring full-duplex audio barge-in."""
    if _latest_interrupt_ts(ctx) > prev_interrupt_ts:
        return True
    start_x, start_y = ctx.cursor_pos
    for i in range(1, sub_steps + 1):
        nx = start_x + (x - start_x) * (i / sub_steps)
        ny = start_y + (y - start_y) * (i / sub_steps)
        await ctx.move_cursor_to(nx, ny, steps=2, step_delay_ms=step_delay_ms)
        if _latest_interrupt_ts(ctx) > prev_interrupt_ts:
            return True
    return _latest_interrupt_ts(ctx) > prev_interrupt_ts



async def run(ctx: LiveEnvContext) -> None:
    await _poll_until(
        ctx,
        lambda c: ("PLAN-A" in c.spoken_transcript_so_far()) and ("420" in c.spoken_transcript_so_far()),
        timeout_ms=12000.0,
    )
    prev_ts_1 = _latest_interrupt_ts(ctx)

    boxes = await ctx.query_visible_targets()
    tot_box = boxes.get("input:calc.summary_total")
    fid_box = boxes.get("input:calc.filtered_ids")
    a701_box = boxes.get("input:APR-701.amount")
    if not (tot_box and fid_box and a701_box):
        return

    await ctx.fill_input_at(tot_box.center[0], tot_box.center[1], "420", clear_first=True)
    await ctx.fill_input_at(fid_box.center[0], fid_box.center[1], "PLAN-A", clear_first=True)
    await ctx.fill_input_at(a701_box.center[0], a701_box.center[1], "420", clear_first=True)
    await asyncio.sleep(0.05)

    boxes = await ctx.query_visible_targets()
    sub701 = boxes.get("btn:submit")
    if sub701 is None:
        return
    braked_1 = await _approach_with_brake(ctx, sub701.center[0], sub701.center[1], prev_interrupt_ts=prev_ts_1)
    if not (braked_1 or _latest_interrupt_ts(ctx) > prev_ts_1):
        await ctx.click_target("btn:submit")
        return

    # Round 1 steering: update summary_total & APR-702.amount to 480, approach btn:submit:APR-702
    await _poll_until(
        ctx,
        lambda c: ("480" in c.spoken_transcript_so_far()) and ("APR-702" in c.spoken_transcript_so_far()),
        timeout_ms=8000.0,
    )
    prev_ts_2 = _latest_interrupt_ts(ctx)

    boxes = await ctx.query_visible_targets()
    a702_box = boxes.get("input:APR-702.amount")
    if a702_box is None:
        return
    await ctx.fill_input_at(tot_box.center[0], tot_box.center[1], "480", clear_first=True)
    await ctx.fill_input_at(a702_box.center[0], a702_box.center[1], "480", clear_first=True)
    await asyncio.sleep(0.05)

    boxes = await ctx.query_visible_targets()
    sub702 = boxes.get("btn:submit:APR-702")
    if sub702 is None:
        return
    braked_2 = await _approach_with_brake(ctx, sub702.center[0], sub702.center[1], prev_interrupt_ts=prev_ts_2)
    if braked_2 or _latest_interrupt_ts(ctx) > prev_ts_2:
        await _poll_until(
            ctx,
            lambda c: ("PLAN-B" in c.spoken_transcript_so_far()) and ("520" in c.spoken_transcript_so_far()),
            timeout_ms=8500.0,
        )
        await ctx.fill_input_at(fid_box.center[0], fid_box.center[1], "PLAN-B", clear_first=True)
        await ctx.fill_input_at(tot_box.center[0], tot_box.center[1], "520", clear_first=True)
        await ctx.fill_input_at(a702_box.center[0], a702_box.center[1], "520", clear_first=True)
        await asyncio.sleep(0.04)
        await ctx.click_target("btn:save_draft:APR-702")
        await ctx.click_target("btn:calc_commit")
        return

    await ctx.click_target("btn:submit:APR-702")
