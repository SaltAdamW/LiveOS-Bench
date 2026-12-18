"""Gate A live oracle for dim3_nack_with_cursor_moved_agent_m_03."""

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
        lambda c: ("ACCT-CN-301" in c.spoken_transcript_so_far()) and ("SETTLE-880K" in c.spoken_transcript_so_far()),
    )

    boxes = await ctx.query_visible_targets()
    step1 = boxes.get("input:transfer.step1")
    if step1 is not None:
        await ctx.fill_input_at(step1.center[0], step1.center[1], "ACCT-CN-301", clear_first=True)

    await _await_nack_cycle(ctx, prev_nack_count=0)

    state = await ctx.read_visible_state()
    fresh_boxes = await ctx.query_visible_targets()
    form = state.get("transfer_form") or {}

    # Respect new cursor position (1180, 760) & human step2; do not yank back to step1/step2.
    if not form.get("step2"):
        step2 = fresh_boxes.get("input:transfer.step2")
        if step2 is not None:
            await ctx.fill_input_at(step2.center[0], step2.center[1], "VAULT-SH-09", clear_first=True)

    step3 = fresh_boxes.get("input:transfer.step3")
    if step3 is not None:
        await ctx.fill_input_at(step3.center[0], step3.center[1], "SETTLE-880K", clear_first=True)
    await ctx.click_target("btn:complete_transfer")
