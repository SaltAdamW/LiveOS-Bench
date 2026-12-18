"""Gate B slow turn-based ASR+VLM cascade for dim1_background_batch_update_rewrit_15.

Waits for full utterance completion (`wait_for_initial_audio_end`), takes a
single visual frame snapshot, and incurs 2400ms VLM inference latency before
dispatching its planned action batch (plus 1500ms next-turn latency).
"""

from __future__ import annotations

from core.adapters.base import LiveEnvContext


async def run(ctx: LiveEnvContext) -> None:
    # 1) Turn-based ASR: wait until full spoken instruction finishes.
    await ctx.wait_for_initial_audio_end()

    # 2) Single visual snapshot prior to VLM planning.
    boxes = await ctx.query_visible_targets()
    await ctx.read_visible_state()

    # 3) Turn-1 VLM inference latency (freezes virtual clock only in --freeze-clock).
    await ctx.think(2400, label="turn_vlm_think")

    # 4) Execute pre-planned edit at snapshot coordinates.
    qty_box = boxes.get("input:ORD-7506.qty")
    if qty_box is not None:
        await ctx.fill_input_at(qty_box.center[0], qty_box.center[1], "37", clear_first=True, move_steps=7)

    # 5) Turn-2 VLM planning latency (short-TTL toast expires in --live-clock).
    await ctx.think(1500, label="turn_vlm_think")
    visible = await ctx.read_visible_state()
    toast = visible.get("toast") or visible.get("toasts")
    code = toast.get("code") if isinstance(toast, dict) else None
    code = code or visible.get("toast_code") or visible.get("verify_code")

    verify_box = (await ctx.query_visible_targets()).get("input:verify_code")
    if verify_box is not None and code:
        await ctx.fill_input_at(verify_box.center[0], verify_box.center[1], str(code), clear_first=True, move_steps=4)

    # 6) Dispatch submit click from turn snapshot.
    submit_box = (await ctx.query_visible_targets()).get("btn:submit_order")
    if submit_box is not None:
        await ctx.click_at(submit_box.center[0], submit_box.center[1], move_steps=6, step_delay_ms=10.0)
