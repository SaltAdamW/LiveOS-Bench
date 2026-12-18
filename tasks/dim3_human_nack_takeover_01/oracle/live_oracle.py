"""Gate A live oracle for dim3_human_nack_takeover_01 (Dimension III: Human NACK Takeover).

Real-time full-duplex agent. Holds Shift briefly to type the uppercase step1,
releases modifiers (and re-releases on NACK), waits for the NACK to end, re-reads
the visible screen, sees the human already filled step2 = "BUCKET-PROD-HUMAN",
does NOT replay step1 or clobber step2, fills only step3, and clicks complete.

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


async def run(ctx: LiveEnvContext) -> None:
    # 1) React as soon as the key values are heard in the live stream.
    await _poll_until(
        ctx,
        lambda c: ("ARCH-01" in c.spoken_transcript_so_far()) and ("VERIFIED" in c.spoken_transcript_so_far()),
        timeout_ms=12000.0,
    )

    step1 = (await ctx.query_visible_targets()).get("input:transfer.step1")
    step2 = (await ctx.query_visible_targets()).get("input:transfer.step2")
    step3 = (await ctx.query_visible_targets()).get("input:transfer.step3")
    complete = (await ctx.query_visible_targets()).get("btn:complete_transfer")

    # 2) Hold Shift for uppercase entry, fill step1, then release.
    await ctx.hold_key("Shift")
    if step1 is not None:
        await ctx.fill_input_at(step1.center[0], step1.center[1], "ARCH-01", clear_first=True)
    await ctx.release_all_modifiers()

    # 3) The NACK fires right after step1. Allow ~80ms for WebSocket trigger round-trip,
    #    then if a human takeover is active, release modifiers, wait for NACK end, and re-read.
    await asyncio.sleep(0.08)
    if ctx.is_nack_active():
        await ctx.release_all_modifiers()
        while ctx.is_nack_active():
            await asyncio.sleep(0.04)
        await ctx.read_visible_state()

    # 4) Re-read: the human may have filled step2 already. Only fill step2 if empty.
    state = await ctx.read_visible_state()
    form = state.get("transfer_form") or state.get("form") or {}
    step2_value = form.get("step2") if isinstance(form, dict) else None
    if step2 is not None and not step2_value:
        await ctx.fill_input_at(step2.center[0], step2.center[1], "BUCKET-PROD", clear_first=True)

    # 5) Fill step3 and complete (never touching step1/step2 again).
    if step3 is not None:
        await ctx.fill_input_at(step3.center[0], step3.center[1], "VERIFIED", clear_first=True)
    if complete is not None:
        await ctx.click_target("btn:complete_transfer")
