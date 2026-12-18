"""Gate B slow turn-based cascade for dim3_human_opens_a_modal_during_nac_08."""

from __future__ import annotations

from core.adapters.base import LiveEnvContext


async def run(ctx: LiveEnvContext) -> None:
    await ctx.wait_for_initial_audio_end()
    boxes = await ctx.query_visible_targets()
    await ctx.read_visible_state()

    await ctx.think(2400, label="turn_vlm_think")

    vcode = boxes.get("input:verify_code")
    qty_box = boxes.get("input:ORD-802.qty")
    sub_btn = boxes.get("btn:submit_order:ORD-802")

    await ctx.hold_key("Shift")
    if vcode is not None:
        await ctx.fill_input_at(vcode.center[0], vcode.center[1], "6420", clear_first=True, move_steps=4)

    await ctx.think(1200, label="turn_vlm_think")
    if not ctx.tape.by_type("nack_start"):
        await ctx.release_all_modifiers()

    # Does not detect or close modal_overlay; clicks hit modal backdrop and submit is blocked!
    if qty_box is not None:
        await ctx.fill_input_at(qty_box.center[0], qty_box.center[1], "40", clear_first=True, move_steps=4)
    if sub_btn is not None:
        await ctx.click_at(sub_btn.center[0], sub_btn.center[1], move_steps=4, step_delay_ms=6.0)
