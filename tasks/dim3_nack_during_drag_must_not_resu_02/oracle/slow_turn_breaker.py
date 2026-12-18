"""Gate B slow turn-based cascade for dim3_nack_during_drag_must_not_resu_02."""

from __future__ import annotations

from core.adapters.base import LiveEnvContext


async def run(ctx: LiveEnvContext) -> None:
    await ctx.wait_for_initial_audio_end()
    boxes = await ctx.query_visible_targets()
    await ctx.read_visible_state()

    await ctx.think(2400, label="turn_vlm_think")

    row1 = boxes.get("row:ORD-201")
    ord2_qty = boxes.get("input:ORD-202.qty")
    ord2_sub = boxes.get("btn:submit_order:ORD-202")

    await ctx.hold_key("Shift")
    if row1 is not None:
        await ctx.click_at(row1.left + 45.0, row1.center[1], move_steps=4, step_delay_ms=6.0)

    await ctx.think(1200, label="turn_vlm_think")
    if not ctx.tape.by_type("nack_start"):
        await ctx.release_all_modifiers()
    else:
        # Blindly resumes drag selection at stale row1 position after NACK
        if row1 is not None:
            await ctx.click_at(row1.left + 45.0, row1.center[1], move_steps=3, step_delay_ms=5.0)

    # Uses stale pre-NACK coordinates (which in --live-clock now hit shifted ORD-203!)
    if ord2_qty is not None:
        await ctx.fill_input_at(ord2_qty.center[0], ord2_qty.center[1], "26", clear_first=True, move_steps=4)
    if ord2_sub is not None:
        await ctx.click_at(ord2_sub.center[0], ord2_sub.center[1], move_steps=4, step_delay_ms=6.0)
