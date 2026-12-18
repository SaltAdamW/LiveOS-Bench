"""Gate A live oracle for dim3_multiple_sequential_nacks_06."""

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
        lambda c: ("MIG-606" in c.spoken_transcript_so_far()) and ("SYNC-OK" in c.spoken_transcript_so_far()),
    )

    await ctx.inspect_ax_diff()
    boxes = await ctx.query_visible_targets()
    step1 = boxes.get("input:transfer.step1")
    if step1 is not None:
        await ctx.hold_key("Shift")
        await ctx.fill_input_at(step1.center[0], step1.center[1], "MIG-606", clear_first=True)
        await ctx.release_all_modifiers()

    # Survive NACK #1
    await _await_nack_cycle(ctx, prev_nack_count=0)

    state1 = await ctx.read_visible_state()
    form1 = state1.get("transfer_form") or {}
    boxes1 = await ctx.query_visible_targets()
    if not form1.get("step2"):
        step2 = boxes1.get("input:transfer.step2")
        if step2 is not None:
            await ctx.fill_input_at(step2.center[0], step2.center[1], "CLUSTER-EAST", clear_first=True)

    step3 = boxes1.get("input:transfer.step3")
    if step3 is not None:
        await ctx.fill_input_at(step3.center[0], step3.center[1], "READY-606", clear_first=True)

    # Survive NACK #2
    await _await_nack_cycle(ctx, prev_nack_count=1)

    ax2 = await ctx.inspect_ax_diff()
    note_val = ""
    for node in ax2.added_or_changed:
        if node.node_id == "input:APR-606.note" and node.value:
            note_val = node.value
            break

    boxes2 = await ctx.query_visible_targets()
    if not note_val:
        note_box = boxes2.get("input:APR-606.note")
        if note_box is not None:
            await ctx.fill_input_at(note_box.center[0], note_box.center[1], "SYNC-OK", clear_first=True)

    await ctx.click_target("btn:complete_transfer")
    await ctx.click_target("btn:submit")
