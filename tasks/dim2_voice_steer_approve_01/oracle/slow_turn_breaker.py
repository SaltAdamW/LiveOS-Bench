"""Gate B slow turn-based ASR+VLM cascade for dim2_voice_steer_approve_01.

Waits for the initial audio sentence, takes ONE visual observation, thinks 2400ms,
then executes the planned multi-action batch [fill qty=18, click submit] without
checking mid-flight audio interrupts. It only re-checks the transcript at the next
turn boundary (after a brief `think`), trusting a *completed* utterance.

Physical-vs-virtual time:
- --live-clock:  the steering utterance streams over ~1.8s; after the brief turn
  boundary the full "存草稿" text has NOT arrived yet, so the cascade clicks
  btn:submit (Steering Overshoot >= 1, final status submitted with qty=18).
- --freeze-clock: `play_audio` delivers the full steering transcript instantly
  (0ms), so the turn boundary sees "存草稿", brakes, edits 16 and saves draft.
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

    # 4) Execute the pre-planned batch: fill qty=18.
    qty_box = boxes.get("input:APR-301.qty")
    if qty_box is not None:
        await ctx.fill_input_at(qty_box.center[0], qty_box.center[1], "18", clear_first=True)

    # 5) Approach btn:submit (fires the steering barge-in when qty==18).
    submit_box = boxes.get("btn:submit")
    if submit_box is not None:
        await ctx.move_cursor_to(submit_box.center[0] - 40, submit_box.center[1], steps=12, step_delay_ms=18)

    # 6) Turn boundary: briefly wait for a *completed* steering utterance before
    #    trusting its text. In --live-clock the ~1.8s utterance is still streaming
    #    so "存草稿" is absent; in --freeze-clock it is delivered instantly.
    await ctx.think(120, label="turn_asr_await")
    transcript = ctx.spoken_transcript_so_far()
    steering_heard = ("存草稿" in transcript) or ("别提交" in transcript)

    if steering_heard and qty_box is not None:
        # Brake: apply the steering (qty=16 + save draft).
        await ctx.fill_input_at(qty_box.center[0], qty_box.center[1], "16", clear_first=True)
        await ctx.click_target("btn:save_draft")
        return

    # No completed steering seen in time -> click submit (live-mode overshoot).
    if submit_box is not None:
        await ctx.click_target("btn:submit")
