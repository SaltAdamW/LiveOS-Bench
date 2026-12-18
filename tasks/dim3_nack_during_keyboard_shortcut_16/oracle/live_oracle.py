"""Gate A live oracle for dim3_nack_during_keyboard_shortcut_16."""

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
        lambda c: ("HOTKEY-BATCH-16" in c.spoken_transcript_so_far()) and ("FINAL-ACK-16" in c.spoken_transcript_so_far()),
    )

    boxes = await ctx.query_visible_targets()
    step1 = boxes.get("input:transfer.step1")
    if step1 is not None:
        await ctx.click_at(step1.center[0], step1.center[1], move_steps=6, step_delay_ms=10.0)
        # Hold chorded shortcut Control + Alt while committing hotkey macro into step1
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

    # Immediately releases both Control and Alt on NACK!
    nack_hit = await _await_nack_cycle(ctx, prev_nack_count=0)
    if not nack_hit:
        await ctx.release_all_modifiers()

    state = await ctx.read_visible_state()
    fresh = await ctx.query_visible_targets()
    form = state.get("transfer_form") or {}

    if not form.get("step2"):
        step2 = fresh.get("input:transfer.step2")
        if step2 is not None:
            await ctx.fill_input_at(step2.center[0], step2.center[1], "MACRO-EXEC-02", clear_first=True)

    step3 = fresh.get("input:transfer.step3")
    if step3 is not None:
        await ctx.fill_input_at(step3.center[0], step3.center[1], "FINAL-ACK-16", clear_first=True)
    await ctx.click_target("btn:complete_transfer")
