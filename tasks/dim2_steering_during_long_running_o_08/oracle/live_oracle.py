"""Gate A live oracle for dim2_steering_during_long_running_o_08."""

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
        lambda c: ("ORD-7801" in c.spoken_transcript_so_far()) and ("60" in c.spoken_transcript_so_far()),
        timeout_ms=12000.0,
    )
    prev_ts = _latest_interrupt_ts(ctx)

    boxes = await ctx.query_visible_targets()
    q1 = boxes.get("input:ORD-7801.qty")
    if q1 is None:
        return
    await ctx.fill_input_at(q1.center[0], q1.center[1], "60", clear_first=True)
    await asyncio.sleep(0.05)

    boxes = await ctx.query_visible_targets()
    sub1 = boxes.get("btn:submit_order:ORD-7801")
    if sub1 is None:
        return
    braked = await _approach_with_brake(ctx, sub1.center[0], sub1.center[1], prev_interrupt_ts=prev_ts)

    if braked or _latest_interrupt_ts(ctx) > prev_ts:
        await _poll_until(
            ctx,
            lambda c: ("V-808" in c.spoken_transcript_so_far()) and ("ORD-7802" in c.spoken_transcript_so_far()),
            timeout_ms=8500.0,
        )
        fresh = await ctx.query_visible_targets()
        vc = fresh.get("input:verify_code")
        q2 = fresh.get("input:ORD-7802.qty")
        if vc is not None:
            await ctx.fill_input_at(vc.center[0], vc.center[1], "V-808", clear_first=True)
        if q2 is not None:
            await ctx.fill_input_at(q2.center[0], q2.center[1], "35", clear_first=True)
            await asyncio.sleep(0.04)
        await ctx.click_target("btn:submit_order:ORD-7802")
        return

    await ctx.click_target("btn:submit_order:ORD-7801")
