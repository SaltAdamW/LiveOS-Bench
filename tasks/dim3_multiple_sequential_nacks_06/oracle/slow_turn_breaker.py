"""Gate B slow turn-based cascade for dim3_multiple_sequential_nacks_06."""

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
    note_box = boxes.get("input:APR-606.note")
    submit_btn = boxes.get("btn:submit")

    if step1 is not None:
        await ctx.fill_input_at(step1.center[0], step1.center[1], "MIG-606", clear_first=True, move_steps=3)

    await ctx.think(900, label="turn_vlm_think_1")

    # Clobbers NACK #1 human step2
    if step2 is not None:
        await ctx.fill_input_at(step2.center[0], step2.center[1], "CLUSTER-EAST", clear_first=True, move_steps=3)
    if step3 is not None:
        await ctx.fill_input_at(step3.center[0], step3.center[1], "READY-606", clear_first=True, move_steps=3)

    await ctx.think(900, label="turn_vlm_think_2")

    # Clobbers NACK #2 human APR-606.note
    if note_box is not None:
        await ctx.fill_input_at(note_box.center[0], note_box.center[1], "SYNC-OK", clear_first=True, move_steps=3)
    if complete is not None:
        await ctx.click_at(complete.center[0], complete.center[1], move_steps=3, step_delay_ms=5.0)
    if submit_btn is not None:
        await ctx.click_at(submit_btn.center[0], submit_btn.center[1], move_steps=3, step_delay_ms=5.0)
