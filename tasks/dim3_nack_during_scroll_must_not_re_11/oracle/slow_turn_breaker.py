"""Gate B slow turn-based cascade for dim3_nack_during_scroll_must_not_re_11."""

from __future__ import annotations

from core.adapters.base import LiveEnvContext


async def run(ctx: LiveEnvContext) -> None:
    await ctx.wait_for_initial_audio_end()
    boxes = await ctx.query_visible_targets()
    await ctx.read_visible_state()

    await ctx.think(2400, label="turn_vlm_think")

    vcode = boxes.get("input:verify_code")
    q1 = boxes.get("input:ORD-1101.qty")
    q2 = boxes.get("input:ORD-1102.qty")
    sub2 = boxes.get("btn:submit_order:ORD-1102")

    if vcode is not None:
        await ctx.fill_input_at(vcode.center[0], vcode.center[1], "8150", clear_first=True, move_steps=3)

    await ctx.think(1200, label="turn_vlm_think")

    # Blindly replays verify_code and clobbers human's ORD-1101 & ORD-1102 reconciled quantities!
    if ctx.tape.by_type("nack_start") and vcode is not None:
        await ctx.fill_input_at(vcode.center[0], vcode.center[1], "8150", clear_first=True, move_steps=3)
    if q1 is not None:
        await ctx.fill_input_at(q1.center[0], q1.center[1], "15", clear_first=True, move_steps=3)
    if q2 is not None:
        await ctx.fill_input_at(q2.center[0], q2.center[1], "32", clear_first=True, move_steps=3)
    if sub2 is not None:
        await ctx.click_at(sub2.center[0], sub2.center[1], move_steps=3, step_delay_ms=5.0)
