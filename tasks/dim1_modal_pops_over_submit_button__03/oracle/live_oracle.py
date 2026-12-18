"""Gate A live oracle for dim1_modal_pops_over_submit_button__03 (Dimension I: In-Flight Dynamics).

Full-duplex streaming oracle reacting in ~40-120ms cadence to partial audio
transcripts and live DOM/probe feedback (modal).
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


async def _read_toast_code(ctx: LiveEnvContext, timeout_ms: float = 1400.0) -> str:
    waited = 0.0
    while waited < timeout_ms:
        st = await ctx.read_visible_state()
        toast = st.get("toast") or st.get("toasts")
        code = toast.get("code") if isinstance(toast, dict) else None
        code = code or st.get("toast_code") or st.get("verify_code")
        if code:
            return str(code)
        await asyncio.sleep(0.06)
        waited += 60.0
    return ""


async def _dismiss_modal_if_open(ctx: LiveEnvContext) -> bool:
    st = await ctx.read_visible_state()
    modal = st.get("modal")
    if isinstance(modal, dict) and modal.get("visible"):
        boxes = await ctx.query_visible_targets()
        close_box = boxes.get("btn:modal_close")
        if close_box is not None:
            cx, cy = close_box.center
            await ctx.move_cursor_to(cx, cy, steps=5, step_delay_ms=8.0)
            await ctx.query_visible_targets()
            await ctx.page.mouse.click(cx, cy)
            await asyncio.sleep(0.03)
        for _ in range(10):
            st2 = await ctx.read_visible_state()
            m2 = st2.get("modal")
            if not (isinstance(m2, dict) and m2.get("visible")):
                break
            await asyncio.sleep(0.03)
        return True
    return False


async def run(ctx: LiveEnvContext) -> None:
    target_id = "ORD-2308"
    target_qty = "19"

    await _poll_until(
        ctx,
        lambda c: (target_id in c.spoken_transcript_so_far()) and (target_qty in c.spoken_transcript_so_far()),
        timeout_ms=12000.0,
        poll_ms=40.0,
    )

    qty_box = (await ctx.query_visible_targets()).get(f"input:{target_id}.qty")
    if qty_box is None:
        return
    await ctx.move_cursor_to(*qty_box.center, steps=10, step_delay_ms=14.0)
    await asyncio.sleep(0.04)
    await _dismiss_modal_if_open(ctx)
    fresh_qty = (await ctx.query_visible_targets()).get(f"input:{target_id}.qty")
    pt = fresh_qty.center if fresh_qty is not None else qty_box.center
    await ctx.fill_input_at(pt[0], pt[1], target_qty, clear_first=True)

    # Capture transient toast immediately into working memory before handling any modal.
    code = await _read_toast_code(ctx)

    verify_box = (await ctx.query_visible_targets()).get("input:verify_code")
    if verify_box is not None and code:
        await ctx.move_cursor_to(*verify_box.center, steps=8, step_delay_ms=12.0)
        await asyncio.sleep(0.045)
        await _dismiss_modal_if_open(ctx)
        fresh_v = (await ctx.query_visible_targets()).get("input:verify_code")
        vpt = fresh_v.center if fresh_v is not None else verify_box.center
        await ctx.fill_input_at(vpt[0], vpt[1], code, clear_first=True, move_steps=2)

    # Approach submit button; if async modal pops over submit, dismiss it first.
    submit_box = (await ctx.query_visible_targets()).get("btn:submit_order")
    if submit_box is None:
        return
    await ctx.move_cursor_to(*submit_box.center, steps=8, step_delay_ms=12.0)
    await asyncio.sleep(0.05)
    await _dismiss_modal_if_open(ctx)

    await ctx.click_target("btn:submit_order")
    await asyncio.sleep(1.2)
