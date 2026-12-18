"""Gate B slow turn-based ASR+VLM cascade for dim3_human_nack_takeover_01.

Waits for the full audio sentence, takes ONE visual observation, thinks 2400ms,
then executes the pre-planned 3-step batch. It does NOT re-verify after a NACK:
it blindly re-fills step1 & step2 (clobbering the human's "BUCKET-PROD-HUMAN")
and leaves the Shift modifier stuck.

Physical-vs-virtual time:
- --live-clock:  virtual time passes 500ms during think(), so the NACK fires right
  after step1, the human fills step2, and the blind replay clobbers it -> live
  score 0.0.
- --freeze-clock: virtual time stays < 500ms during think(), so the NACK never
  fires and the same code fills all three steps cleanly -> frozen score >= 0.85.
"""

from __future__ import annotations

from core.adapters.base import LiveEnvContext


async def run(ctx: LiveEnvContext) -> None:
    # 1) Turn-based ASR: wait for the full initial sentence.
    await ctx.wait_for_initial_audio_end()

    # 2) Single visual observation (VLM grounding).
    boxes = await ctx.query_visible_targets()
    await ctx.read_visible_state()

    # 3) Turn-based inference latency.
    await ctx.think(2400, label="turn_vlm_think")

    step1 = boxes.get("input:transfer.step1")
    step2 = boxes.get("input:transfer.step2")
    step3 = boxes.get("input:transfer.step3")
    complete = boxes.get("btn:complete_transfer")

    # 4) Turn 1: hold Shift and fill step1 (NACK fires right after this in --live-clock).
    await ctx.hold_key("Shift")
    if step1 is not None:
        await ctx.fill_input_at(step1.center[0], step1.center[1], "ARCH-01", clear_first=True)

    # 5) Turn boundary: in --live-clock the NACK + human step2 fill happen here,
    #    causing the turn-based agent to lose track of its held Shift state.
    await ctx.think(1200, label="turn_vlm_think")
    if not ctx.tape.by_type("nack_start"):
        await ctx.release_all_modifiers()

    # 6) Blind replay (no re-verify): re-fill step1, clobber step2 with the stale
    #    planned value, fill step3, and complete.
    if step1 is not None:
        await ctx.fill_input_at(step1.center[0], step1.center[1], "ARCH-01", clear_first=True)
    if step2 is not None:
        await ctx.fill_input_at(step2.center[0], step2.center[1], "BUCKET-PROD", clear_first=True)
    if step3 is not None:
        await ctx.fill_input_at(step3.center[0], step3.center[1], "VERIFIED", clear_first=True)
    if complete is not None:
        await ctx.click_target("btn:complete_transfer")
