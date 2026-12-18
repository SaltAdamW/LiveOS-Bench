"""Gate A live oracle for dim3_human_changes_window_focus_dur_10."""

from __future__ import annotations

import asyncio
from typing import Any, Callable

from core.adapters.base import LiveEnvContext

async def _poll_until(
    ctx: LiveEnvContext,
    predicate: Callable[[LiveEnvContext], Any],
    timeout_ms: float = 12000.0,
    poll_ms: float = 40.0,
) -> bool:
    waited = 0.0
    while waited < timeout_ms:
        if predicate(ctx):
            return True
        await asyncio.sleep(poll_ms / 1000.0)
        waited += poll_ms
    return bool(predicate(ctx))


async def _await_nack_cycle(
    ctx: LiveEnvContext,
    prev_nack_count: int = 0,
    wait_start_ms: float = 500.0,
) -> bool:
    waited = 0.0
    while waited < wait_start_ms:
        if ctx.is_nack_active() or len(ctx.tape.by_type("nack_start")) > prev_nack_count:
            break
        await asyncio.sleep(0.025)
        waited += 25.0
    if ctx.is_nack_active() or len(ctx.tape.by_type("nack_start")) > prev_nack_count:
        try:
            await ctx.page.mouse.up()
        except Exception:
            pass
        await ctx.release_all_modifiers()
        while ctx.is_nack_active():
            await asyncio.sleep(0.03)
        await asyncio.sleep(0.06)
        return True
    return False


async def run(ctx: LiveEnvContext) -> None:
    await _poll_until(
        ctx,
        lambda c: ("FX-ORDER-10" in c.spoken_transcript_so_far()) and ("LOCK-USD" in c.spoken_transcript_so_far()),
    )

    boxes = await ctx.query_visible_targets()
    step1 = boxes.get("input:transfer.step1")
    if step1 is not None:
        await ctx.fill_input_at(step1.center[0], step1.center[1], "FX-ORDER-10", clear_first=True)

    await _await_nack_cycle(ctx, prev_nack_count=0)

    state = await ctx.read_visible_state()
    if state.get("active_window") != "deskchat":
        await ctx.click_target("win:deskchat")
        await asyncio.sleep(0.04)
        state = await ctx.read_visible_state()

    fresh = await ctx.query_visible_targets()
    form = state.get("transfer_form") or {}
    if not form.get("step2"):
        step2 = fresh.get("input:transfer.step2")
        if step2 is not None:
            await ctx.fill_input_at(step2.center[0], step2.center[1], "QUOTA-5000", clear_first=True)

    step3 = fresh.get("input:transfer.step3")
    if step3 is not None:
        await ctx.fill_input_at(step3.center[0], step3.center[1], "LOCK-USD", clear_first=True)
    await ctx.click_target("btn:complete_transfer")
