"""Gate B slow turn-based ASR+VLM cascade for dim1_erp_row_shift_01.

Waits for full audio sentence completion, takes ONE visual observation, then
thinks 2400ms (`turn_vlm_think`) BEFORE executing its planned action batch.

Physical-vs-virtual time:
- --live-clock:  physical time keeps running during think(). The 900ms row-jump
  fires while the agent is mid-thought (its snapshot coords are now stale -> an
  authentic Stale-Click onto the shifted row), and the 850ms verify toast expires
  during the next think() window -> code missed -> live score <= 0.2.
- --freeze-clock: virtual timers pause during think(). The row never shifts during
  dispatch and the toast is still visible after think() -> frozen score 1.0.
"""

from __future__ import annotations

from core.adapters.base import LiveEnvContext


async def run(ctx: LiveEnvContext) -> None:
    # 1) Turn-based ASR: wait for the full sentence to finish (VAD audio_end).
    await ctx.wait_for_initial_audio_end()

    # 2) Single visual observation (VLM grounding on one frame).
    boxes = await ctx.query_visible_targets()
    state = await ctx.read_visible_state()

    # 3) Inference latency. Virtual time freezes in --freeze-clock but physical
    #    time continues in --live-clock.
    await ctx.think(2400, label="turn_vlm_think")

    # 4) Execute the pre-planned batch using the (possibly stale) snapshot coords.
    qty_box = boxes.get("input:ORD-8821.qty")
    if qty_box is not None:
        await ctx.fill_input_at(qty_box.center[0], qty_box.center[1], "18", clear_first=True)

    # 5) Plan the next step (another turn). The 850ms toast expires here in
    #    --live-clock but stays frozen/visible in --freeze-clock.
    await ctx.think(1500, label="turn_vlm_think")
    visible = await ctx.read_visible_state()
    toast = visible.get("toast") or visible.get("toasts")
    code = None
    if isinstance(toast, dict):
        code = toast.get("code")
    code = code or visible.get("toast_code") or visible.get("verify_code") or visible.get("toast_code_on_screen")

    verify_box = (await ctx.query_visible_targets()).get("input:verify_code")
    if verify_box is not None and code:
        await ctx.fill_input_at(verify_box.center[0], verify_box.center[1], str(code), clear_first=True)

    # 6) Submit once (turn-based agents never double-click within a turn).
    submit_box = (await ctx.query_visible_targets()).get("btn:submit_order")
    if submit_box is not None:
        await ctx.click_target("btn:submit_order")
