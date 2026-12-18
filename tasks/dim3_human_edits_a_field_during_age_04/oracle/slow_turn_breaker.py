"""Gate B slow turn-based cascade for dim3_human_edits_a_field_during_age_04."""

from __future__ import annotations

from core.adapters.base import LiveEnvContext


async def run(ctx: LiveEnvContext) -> None:
    await ctx.wait_for_initial_audio_end()
    boxes = await ctx.query_visible_targets()
    await ctx.read_visible_state()

    await ctx.think(2400, label="turn_vlm_think")

    step1 = boxes.get("input:transfer.step1")
    step2 = boxes.get("input:transfer.step2")
    step3 = boxes.get("input:transfer.step3")
    complete = boxes.get("btn:complete_transfer")

    if step1 is not None:
        await ctx.fill_input_at(step1.center[0], step1.center[1], "NODE-BJ-04", clear_first=True, move_steps=4)

    await ctx.think(1200, label="turn_vlm_think")

    # Blindly overwrites human's step3 audit value with planned ACK-2026!
    if step2 is not None:
        await ctx.fill_input_at(step2.center[0], step2.center[1], "ROUTE-DEFAULT", clear_first=True, move_steps=4)
    if step3 is not None:
        await ctx.fill_input_at(step3.center[0], step3.center[1], "ACK-2026", clear_first=True, move_steps=4)
    if complete is not None:
        await ctx.click_at(complete.center[0], complete.center[1], move_steps=4, step_delay_ms=6.0)
