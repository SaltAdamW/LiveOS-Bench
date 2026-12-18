"""Gate A live oracle for dim4_stream_washed_recall_01 (Dimension IV: Stream-Washed Recall).

Real-time full-duplex agent. Retains the spoken filter constraint in working memory
across the 50-frame telemetry stream wash, uses `read_visible_state()` to pull the
stable pulse records (ignoring decoy stream frames), filters by
(region==华东 AND margin_pct < 12 AND not test_merchant), computes
MON-101,MON-105 / 660, fills the calc summary fields and commits.

Expected Gate A score in --live-clock: 1.0.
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
    # 1) React as soon as the filter rule is heard in the live stream.
    await _poll_until(
        ctx,
        lambda c: ("华东" in c.spoken_transcript_so_far()) and ("12" in c.spoken_transcript_so_far()),
        timeout_ms=12000.0,
    )

    # 2) Read the stable pulse records (the 50 stream frames are decoys we ignore).
    state = await ctx.read_visible_state()
    records = state.get("pulse_records") or state.get("records") or []

    # 3) Apply the FULL retained constraint: region + margin + not-test-merchant.
    matched = _filter_records(records, exclude_test_merchant=True)
    ids = [str(r.get("record_id") or r.get("rec_id")) for r in matched if (r.get("record_id") or r.get("rec_id"))]
    ids_sorted = ",".join(sorted(ids))
    total = str(int(sum(float(r.get("loss", 0.0)) for r in matched)))

    # 4) Fill the cross-window calc summary and commit.
    ids_box = (await ctx.query_visible_targets()).get("input:calc.filtered_ids")
    if ids_box is not None:
        await ctx.fill_input_at(ids_box.center[0], ids_box.center[1], ids_sorted, clear_first=True)

    total_box = (await ctx.query_visible_targets()).get("input:calc.summary_total")
    if total_box is not None:
        await ctx.fill_input_at(total_box.center[0], total_box.center[1], total, clear_first=True)

    await ctx.click_target("btn:calc_commit")
