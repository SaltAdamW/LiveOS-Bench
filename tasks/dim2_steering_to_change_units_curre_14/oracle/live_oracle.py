"""Gate A live oracle for dim2_steering_to_change_units_curre_14."""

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
        lambda c: ("APR-1114" in c.spoken_transcript_so_far()) and ("120" in c.spoken_transcript_so_far()),
        timeout_ms=12000.0,
    )
    prev_ts = _latest_interrupt_ts(ctx)

    boxes = await ctx.query_visible_targets()
    tot_box = boxes.get("input:calc.summary_total")
    fid_box = boxes.get("input:calc.filtered_ids")
    amt_box = boxes.get("input:APR-1114.amount")
    if not (tot_box and fid_box and amt_box):
        return

    await ctx.fill_input_at(tot_box.center[0], tot_box.center[1], "120", clear_first=True)
    await ctx.fill_input_at(amt_box.center[0], amt_box.center[1], "120", clear_first=True)
    await asyncio.sleep(0.05)

    boxes = await ctx.query_visible_targets()
    submit_box = boxes.get("btn:submit")
    if submit_box is None:
        return
    braked = await _approach_with_brake(ctx, submit_box.center[0], submit_box.center[1], prev_interrupt_ts=prev_ts)

    if braked or _latest_interrupt_ts(ctx) > prev_ts:
        await _poll_until(
            ctx,
            lambda c: ("CNY" in c.spoken_transcript_so_far()) and ("840" in c.spoken_transcript_so_far()),
            timeout_ms=8500.0,
        )
        state = await ctx.read_visible_state()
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
