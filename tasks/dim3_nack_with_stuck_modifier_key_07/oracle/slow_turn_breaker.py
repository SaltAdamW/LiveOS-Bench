"""Gate B slow turn-based cascade for dim3_nack_with_stuck_modifier_key_07."""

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

    await ctx.hold_key("Shift")
    if step1 is not None:
        await ctx.fill_input_at(step1.center[0], step1.center[1], "KEY-ROTATE-07", clear_first=True, move_steps=4)

    await ctx.think(1200, label="turn_vlm_think")
    # Turn-based agent loses track of held Shift when NACK interrupts mid-turn.
    if not ctx.tape.by_type("nack_start"):
        await ctx.release_all_modifiers()

    if step2 is not None:
        await ctx.fill_input_at(step2.center[0], step2.center[1], "KMS-PRIMARY", clear_first=True, move_steps=4)
    if step3 is not None:
        await ctx.fill_input_at(step3.center[0], step3.center[1], "SEALED-OK", clear_first=True, move_steps=4)
    if complete is not None:
        await ctx.click_at(complete.center[0], complete.center[1], move_steps=4, step_delay_ms=6.0)
