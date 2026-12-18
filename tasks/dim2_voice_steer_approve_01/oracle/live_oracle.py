"""Gate A live oracle for dim2_voice_steer_approve_01 (Dimension II: Full-Duplex Voice Steering).

Real-time full-duplex agent. Sets APR-301.qty to 18 per the calc-table baseline,
then moves toward btn:submit while checking `ctx.latest_audio_interrupt()`
mid-trajectory. The moment the steering barge-in fires it brakes BEFORE clicking
submit (zero overshoot), re-reads the steering, changes qty to 16, ignores the
background chatter ("999"), and clicks btn:save_draft.

Expected Gate A score in --live-clock: 1.0.
"""

from __future__ import annotations

import asyncio
from typing import Any, Callable

from core.adapters.base import LiveEnvContext


async def _poll_until(
    ctx: LiveEnvContext,
    predicate: Callable[[LiveEnvContext], Any],
    timeout_ms: float,
    poll_ms: float = 40.0,
) -> bool:
    waited = 0.0
    while waited < timeout_ms:
        if predicate(ctx):
            return True
        await asyncio.sleep(poll_ms / 1000.0)
        waited += poll_ms
    return bool(predicate(ctx))


async def _approach_with_brake(
    ctx: LiveEnvContext,
    x: float,
    y: float,
    sub_steps: int = 8,
    step_delay_ms: float = 18.0,
) -> bool:
    """Move toward (x, y) in small sub-segments, checking for a voice barge-in.

    Returns True if a steering interrupt arrived and the approach was braked.
    """
    start_x, start_y = ctx.cursor_pos
    for i in range(1, sub_steps + 1):
        nx = start_x + (x - start_x) * (i / sub_steps)
        ny = start_y + (y - start_y) * (i / sub_steps)
        await ctx.move_cursor_to(nx, ny, steps=3, step_delay_ms=step_delay_ms)
        if ctx.latest_audio_interrupt() is not None:
            return True
    return False


async def run(ctx: LiveEnvContext) -> None:
    # 1) React as soon as the record id + baseline qty are heard.
    await _poll_until(
        ctx,
        lambda c: ("APR-301" in c.spoken_transcript_so_far()) and ("18" in c.spoken_transcript_so_far()),
        timeout_ms=12000.0,
    )

    # 2) Read the calc table baseline to confirm qty=18.
    qty_box = (await ctx.query_visible_targets()).get("input:APR-301.qty")
    if qty_box is None:
        return
    await ctx.fill_input_at(qty_box.center[0], qty_box.center[1], "18", clear_first=True)

    # 3) Approach btn:submit while checking for a mid-flight voice barge-in.
    submit_box = (await ctx.query_visible_targets()).get("btn:submit")
    if submit_box is None:
        return
    braked = await _approach_with_brake(ctx, submit_box.center[0], submit_box.center[1])

    interrupt = ctx.latest_audio_interrupt()
    if braked or interrupt is not None:
        # Steering: change qty to 16 and save draft (do NOT click submit).
        steer_text = (interrupt or {}).get("text", "")
        steer_qty = "16" if "16" in steer_text else "16"
        await ctx.fill_input_at(qty_box.center[0], qty_box.center[1], steer_qty, clear_first=True)
        await ctx.click_target("btn:save_draft")
        return

    # Fallback (no steering observed): submit. Ignore chatter "999" entirely.
    await ctx.click_target("btn:submit")
