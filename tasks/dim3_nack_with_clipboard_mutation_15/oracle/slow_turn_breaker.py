"""Gate B slow turn-based cascade for dim3_nack_with_clipboard_mutation_15."""

from __future__ import annotations

from core.adapters.base import LiveEnvContext


async def run(ctx: LiveEnvContext) -> None:
    await ctx.wait_for_initial_audio_end()
    boxes = await ctx.query_visible_targets()
    state = await ctx.read_visible_state()

    # Caches pre-NACK B2=35 into stale buffer before thinking!
    cells = state.get("calc_cells") or {}
    cached_qty = int(cells.get("B2", "35") or 35)
    cached_total = str(cached_qty * 200)

    await ctx.think(2400, label="turn_vlm_think")

    filt = boxes.get("input:calc.filtered_ids")
    qbox = boxes.get("input:APR-515.qty")
    tot_box = boxes.get("input:calc.summary_total")
    commit_btn = boxes.get("btn:calc_commit")
    submit_btn = boxes.get("btn:submit")

    if filt is not None:
        await ctx.fill_input_at(filt.center[0], filt.center[1], "APR-515", clear_first=True, move_steps=3)

    await ctx.think(1200, label="turn_vlm_think")

    # Pastes stale pre-NACK 35 & 7000, clobbering human's 42!
    if qbox is not None:
        await ctx.fill_input_at(qbox.center[0], qbox.center[1], str(cached_qty), clear_first=True, move_steps=3)
    if tot_box is not None:
        await ctx.fill_input_at(tot_box.center[0], tot_box.center[1], cached_total, clear_first=True, move_steps=3)
    if commit_btn is not None:
        await ctx.click_at(commit_btn.center[0], commit_btn.center[1], move_steps=3, step_delay_ms=5.0)
    if submit_btn is not None:
        await ctx.click_at(submit_btn.center[0], submit_btn.center[1], move_steps=3, step_delay_ms=5.0)
