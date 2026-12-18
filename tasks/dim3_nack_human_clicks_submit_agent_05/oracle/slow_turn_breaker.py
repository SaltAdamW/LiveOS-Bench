"""Gate B slow turn-based cascade for dim3_nack_human_clicks_submit_agent_05."""

from __future__ import annotations

from core.adapters.base import LiveEnvContext


async def run(ctx: LiveEnvContext) -> None:
    await ctx.wait_for_initial_audio_end()
    boxes = await ctx.query_visible_targets()
    await ctx.read_visible_state()

    await ctx.think(2400, label="turn_vlm_think")

    note_box = boxes.get("input:APR-505.note")
    qty_box = boxes.get("input:APR-505.qty")
    submit_btn = boxes.get("btn:submit")

    if note_box is not None:
        await ctx.fill_input_at(note_box.center[0], note_box.center[1], "COLD-URGENT", clear_first=True, move_steps=4)

    await ctx.think(1200, label="turn_vlm_think")

    # Fails to re-read status == 'submitted'; overwrites human qty=24 with 30 and double-submits!
    if qty_box is not None:
        await ctx.fill_input_at(qty_box.center[0], qty_box.center[1], "30", clear_first=True, move_steps=4)
    if submit_btn is not None:
        await ctx.click_at(submit_btn.center[0], submit_btn.center[1], move_steps=4, step_delay_ms=6.0)
