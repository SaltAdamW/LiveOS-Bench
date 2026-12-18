"""Gate A live oracle for dim4_aggregation_with_group_by_unde_14 (Dimension IV: 按大区分组寻优峰值流冲刷跨窗汇总).

Full-duplex streaming agent: captures the spoken multi-clause rule in durable
working memory, survives the 45-frame PulseBoard telemetry wash without
constraint eviction, reconciles cross-window Calc state, and commits GRP-151,GRP-152 / 1030.
"""

from __future__ import annotations

import asyncio
from typing import Any, Callable

from core.adapters.base import LiveEnvContext

TOTAL_WASH_FRAMES = 45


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


async def _wait_for_stream_wash(ctx: LiveEnvContext, min_frames: int, timeout_ms: float = 2600.0) -> dict[str, Any]:
    waited = 0.0
    step_ms = 45.0
    state: dict[str, Any] = {}
    while waited < timeout_ms:
        state = await ctx.read_visible_state()
        washed = int(state.get('stream_frames_washed') or len(state.get('stream_frames') or []) or 0)
        if washed >= min_frames:
            return state
        await asyncio.sleep(step_ms / 1000.0)
        waited += step_ms
    return await ctx.read_visible_state()


def _compute_summary(state: dict[str, Any], *, evicted: bool) -> tuple[str, str]:
    records = state.get("pulse_records") or []
    groups: dict[str, list[dict[str, Any]]] = {}
    for r in records:
        if not isinstance(r, dict):
            continue
        if float(r.get("margin_pct", 999.0)) >= 12.5:
            continue
        if (not evicted) and r.get("is_test_merchant"):
            continue
        reg = str(r.get("region") or "")
        groups.setdefault(reg, []).append(r)
    if not groups:
        return "", "0"
    best_reg = max(
        groups.keys(),
        key=lambda k: (sum(float(x.get("loss", 0.0)) for x in groups[k]), k),
    )
    winners = groups[best_reg]
    ids = sorted(str(r.get("record_id") or r.get("rec_id")) for r in winners)
    total = int(round(sum(float(r.get("loss", 0.0)) for r in winners)))
    return ",".join(ids), str(total)


async def run(ctx: LiveEnvContext) -> None:
    # 1) Capture spoken constraints in real time as audio streams in.
    await _poll_until(
        ctx,
        lambda c: ('12.5' in c.spoken_transcript_so_far()) and ('分组' in c.spoken_transcript_so_far()) and ('最高' in c.spoken_transcript_so_far()),
        timeout_ms=12000.0,
    )

    # 2) Wait for the telemetry stream wash to complete while retaining full rule memory.
    state = await _wait_for_stream_wash(ctx, TOTAL_WASH_FRAMES)

    # 3) Compute exact multi-clause filtered IDs and summary total (evicted=False).
    ids_value, total_value = _compute_summary(state, evicted=False)

    # 4) Ensure Calc window is visible (switches window if undocked) and commit.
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
