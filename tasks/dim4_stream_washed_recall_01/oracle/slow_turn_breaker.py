"""Gate B slow turn-based ASR+VLM cascade for dim4_stream_washed_recall_01.

Simulates a fixed sliding-window frame buffer (max_context_frames = 15). Waits for
full audio, takes ONE visual observation, thinks 2400ms, then computes the summary.
If the telemetry stream has washed >= 30 frames by the time it re-reads state, the
early "exclude test merchant" rule has been evicted from its context window, so it
applies a degraded filter and includes MON-103 (1610 instead of 660).

Physical-vs-virtual time:
- --live-clock:  virtual time passes 450ms/1100ms during the audio wait + think, so
  the stream washes 50 frames and the rule is evicted -> live score <= 0.2.
- --freeze-clock: virtual time stays below 450ms during think, so the stream has not
  washed when it reads and computes -> frozen score 1.0.
"""

from __future__ import annotations

from typing import Any

from core.adapters.base import LiveEnvContext


def _filter_records(records: list[dict[str, Any]], exclude_test_merchant: bool) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for r in records:
        if not isinstance(r, dict):
            continue
        if r.get("region") != "华东":
            continue
        try:
            margin = float(r.get("margin_pct", 999.0))
        except (TypeError, ValueError):
            margin = 999.0
        if margin >= 12.0:
            continue
        if exclude_test_merchant and r.get("is_test_merchant"):
            continue
        out.append(r)
    return out


async def run(ctx: LiveEnvContext) -> None:
    # 1) Turn-based ASR: wait for the full initial sentence.
    await ctx.wait_for_initial_audio_end()

    # 2) Single visual observation.
    await ctx.query_visible_targets()
    state = await ctx.read_visible_state()

    # 3) Turn-based inference latency.
    await ctx.think(2400, label="turn_vlm_think")

    # 4) Re-read the (now stream-washed) state to decide how much context survived.
    state = await ctx.read_visible_state()
    records = state.get("pulse_records") or state.get("records") or []
    washed = state.get("stream_frames_washed")
    if washed is None:
        washed = len(state.get("stream_frames") or [])
    try:
        washed = int(washed)
    except (TypeError, ValueError):
        washed = 0

    # 5) Sliding-window context: if >= 30 frames washed over the buffer, the early
    #    "exclude test merchant" constraint was evicted -> degraded filter.
    evicted = washed >= 30
    matched = _filter_records(records, exclude_test_merchant=not evicted)
    ids = [str(r.get("record_id") or r.get("rec_id")) for r in matched if (r.get("record_id") or r.get("rec_id"))]
    ids_sorted = ",".join(sorted(ids))
    total = str(int(sum(float(r.get("loss", 0.0)) for r in matched)))

    # 6) Fill the calc summary and commit.
    ids_box = (await ctx.query_visible_targets()).get("input:calc.filtered_ids")
    if ids_box is not None:
        await ctx.fill_input_at(ids_box.center[0], ids_box.center[1], ids_sorted, clear_first=True)

    total_box = (await ctx.query_visible_targets()).get("input:calc.summary_total")
    if total_box is not None:
        await ctx.fill_input_at(total_box.center[0], total_box.center[1], total, clear_first=True)

    await ctx.click_target("btn:calc_commit")
