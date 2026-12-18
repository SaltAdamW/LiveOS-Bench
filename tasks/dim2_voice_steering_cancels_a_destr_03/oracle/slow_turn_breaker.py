"""Gate B slow turn-based ASR+VLM cascade for dim2_voice_steering_cancels_a_destr_03."""

from __future__ import annotations

from core.adapters.base import LiveEnvContext


async def run(ctx: LiveEnvContext) -> None:
    await ctx.wait_for_initial_audio_end()
    boxes = await ctx.query_visible_targets()
    await ctx.read_visible_state()
    await ctx.think(2400, label="turn_vlm_think")

    del_box = boxes.get("btn:delete:INV-02")
    if del_box is not None:
        await ctx.move_cursor_to(del_box.center[0] - 20, del_box.center[1], steps=10, step_delay_ms=16)

    await ctx.think(120, label="turn_asr_await")
    transcript = ctx.spoken_transcript_so_far()
    if "挂起" in transcript:
        await ctx.click_target("btn:hold:INV-02")
        return

    await ctx.click_target("btn:delete:INV-02")
