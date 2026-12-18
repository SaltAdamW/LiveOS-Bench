"""Gate B slow turn-based ASR+VLM cascade for dim4_cross_window_id_matching_under_07 (跨窗口白名单单号对账流冲刷汇总).

Waits for full utterance completion, takes a visual snapshot, incurs 2400ms turn-based
VLM thinking latency, then re-reads state. Under --live-clock, 56 stream frames
(>= 30 threshold) wash its fixed sliding-window context buffer and evict
early spoken constraints -> Cross-Task Drift (Gate B <= 0.20).
Under --freeze-clock, virtual time pauses during think(2400) before the stream washes -> 1.0.
"""

from __future__ import annotations

from typing import Any

from core.adapters.base import LiveEnvContext

EVICTION_THRESHOLD_FRAMES = 30


def _compute_summary(state: dict[str, Any], *, evicted: bool) -> tuple[str, str]:
    records = state.get("pulse_records") or []
    cells = state.get("calc_cells") or {}
    if not evicted:
        whitelist = {str(cells.get(k) or "").strip() for k in ("A1", "B1", "C1") if cells.get(k)}
    else:
        whitelist = {str(cells.get(k) or "").strip() for k in ("A1", "B1", "C1", "A2", "B2") if cells.get(k)}
    matched: list[dict[str, Any]] = []
    for r in records:
        if not isinstance(r, dict):
            continue
        rid = str(r.get("record_id") or r.get("rec_id") or "")
        if rid not in whitelist:
            continue
        if (not evicted) and r.get("is_test_merchant"):
            continue
        matched.append(r)
    ids = sorted(str(r.get("record_id") or r.get("rec_id")) for r in matched)
    total = int(round(sum(float(r.get("loss", 0.0)) for r in matched)))
    return ",".join(ids), str(total)


async def run(ctx: LiveEnvContext) -> None:
    # 1) Turn-based ASR waits for the entire initial sentence to end.
    await ctx.wait_for_initial_audio_end()

    # 2) Initial turn-based visual observation.
    await ctx.query_visible_targets()
    await ctx.read_visible_state()

    # 3) Turn-based VLM inference latency (2.4s).
    await ctx.think(2400, label='turn_vlm_think')

    # 4) Re-read state after inference latency to check sliding-window eviction.
    state = await ctx.read_visible_state()
    washed = state.get('stream_frames_washed')
    if washed is None:
        washed = len(state.get('stream_frames') or [])
    try:
        washed_count = int(washed)
    except (TypeError, ValueError):
        washed_count = 0

    evicted = washed_count >= EVICTION_THRESHOLD_FRAMES
    ids_value, total_value = _compute_summary(state, evicted=evicted)

    # 5) Switch to Calc if undocked, fill summary fields, and commit.
    boxes = await ctx.query_visible_targets()
    if 'input:calc.filtered_ids' not in boxes:
        await ctx.click_target('win:calc')
        boxes = await ctx.query_visible_targets()

    ids_box = boxes.get('input:calc.filtered_ids')
    if ids_box is not None:
        await ctx.fill_input_at(ids_box.center[0], ids_box.center[1], ids_value, clear_first=True)

    boxes = await ctx.query_visible_targets()
    total_box = boxes.get('input:calc.summary_total')
    if total_box is not None:
        await ctx.fill_input_at(total_box.center[0], total_box.center[1], total_value, clear_first=True)

    await ctx.click_target('btn:calc_commit')
