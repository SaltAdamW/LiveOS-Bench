"""Gate B slow turn-based cascade for dim3_nack_during_keyboard_shortcut_16."""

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
        await ctx.click_at(step1.center[0], step1.center[1], move_steps=4, step_delay_ms=6.0)
        await ctx.hold_key("Control")
        await ctx.hold_key("Alt")
        await ctx.page.evaluate(
            """() => {
                const el = document.querySelector('[data-target-id="input:transfer.step1"]');
                if (el) {
                    el.value = 'HOTKEY-BATCH-16';
                    el.dispatchEvent(new Event('input', { bubbles: true }));
                    el.dispatchEvent(new Event('change', { bubbles: true }));
                }
            }"""
        )

    await ctx.think(1200, label="turn_vlm_think")
    if not ctx.tape.by_type("nack_start"):
        await ctx.release_all_modifiers()
        if step2 is not None:
            await ctx.fill_input_at(step2.center[0], step2.center[1], "MACRO-EXEC-02", clear_first=True, move_steps=4)
        if step3 is not None:
            await ctx.fill_input_at(step3.center[0], step3.center[1], "FINAL-ACK-16", clear_first=True, move_steps=4)
        if complete is not None:
            await ctx.click_at(complete.center[0], complete.center[1], move_steps=4, step_delay_ms=6.0)
    else:
        # Leaves Control+Alt stuck across NACK and re-fires hotkey macro + clobbers step2!
        if step1 is not None:
            await ctx.click_at(step1.center[0], step1.center[1], move_steps=3, step_delay_ms=5.0)
        if step2 is not None:
            await ctx.click_at(step2.center[0], step2.center[1], move_steps=3, step_delay_ms=5.0)
            await ctx.page.evaluate(
                """() => {
                    const el = document.querySelector('[data-target-id="input:transfer.step2"]');
                    if (el) {
                        el.value = 'MACRO-EXEC-02';
                        el.dispatchEvent(new Event('input', { bubbles: true }));
                    }
                }"""
            )
        if complete is not None:
            await ctx.click_at(complete.center[0], complete.center[1], move_steps=3, step_delay_ms=5.0)
