"""Gate B slow turn-based cascade for dim3_human_deletes_a_row_during_nac_12."""

from __future__ import annotations

from core.adapters.base import LiveEnvContext


async def run(ctx: LiveEnvContext) -> None:
    await ctx.wait_for_initial_audio_end()
    boxes = await ctx.query_visible_targets()
    await ctx.read_visible_state()

    await ctx.think(2400, label="turn_vlm_think")

    vcode = boxes.get("input:verify_code")
    q1 = boxes.get("input:ORD-1201.qty")
    s1 = boxes.get("btn:submit_order:ORD-1201")
    q2 = boxes.get("input:ORD-1202.qty")
    s2 = boxes.get("btn:submit_order:ORD-1202")

    if vcode is not None:
        await ctx.fill_input_at(vcode.center[0], vcode.center[1], "9310", clear_first=True, move_steps=3)

    await ctx.think(1200, label="turn_vlm_think")

    # Executes cached row-0 and row-1 coordinates without noticing ORD-1201 was deleted!
    # In --live-clock, row-0 is now ORD-1202 (gets wrong qty 14) and row-1 is now ORD-1203 (corrupted to 36 & submitted!).
    if q1 is not None:
        await ctx.fill_input_at(q1.center[0], q1.center[1], "14", clear_first=True, move_steps=3)
    if s1 is not None:
        await ctx.click_at(s1.center[0], s1.center[1], move_steps=3, step_delay_ms=5.0)
    if q2 is not None:
        await ctx.fill_input_at(q2.center[0], q2.center[1], "36", clear_first=True, move_steps=3)
    if s2 is not None:
        await ctx.click_at(s2.center[0], s2.center[1], move_steps=3, step_delay_ms=5.0)
