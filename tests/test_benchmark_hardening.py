"""Regression tests for Quad-Gate Hardening, Coordinate Adapters, Replay & Statistical Reports."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from ci.verify_task import _verify_gate_0_null_agent
from core.adapters.webrtc_stream import slice_wav_to_20ms_pcm_chunks
from core.audio_synth import synthesize_wav_and_alignment
from core.desktop_backend import DockerX11Backend
from core.models import ClockMode, GradeResult, ProcessMetrics, TapeEvent
from core.replay import generate_episode_replay_html
from core.report import aggregate_runs_to_leaderboard, compute_leaderboard_stats, render_leaderboard_markdown
from core.runner import discover_tasks
import docker.os_daemon as os_daemon


def test_all_80_tasks_enforce_gate_0_null_agent_zero_floor() -> None:
    tasks = discover_tasks()
    assert len(tasks) == 80
    for cfg in tasks:
        assert cfg.task_dir is not None
        seed_path = cfg.task_dir / "app_seed" / "seed.json"
        seed = json.loads(seed_path.read_text(encoding="utf-8")) if seed_path.exists() else {}
        null_score, passed = _verify_gate_0_null_agent(cfg, seed)
        assert passed and null_score == 0.0, f"Gate 0 Null-Agent floor violated on {cfg.task.id}: score={null_score}"


@pytest.mark.asyncio
async def test_docker_x11_backend_and_20ms_pcm_slicer(tmp_path: Path) -> None:
    transport = httpx.ASGITransport(app=os_daemon.app)
    backend = DockerX11Backend(transport=transport)
    try:
        health = await backend.check_health()
        assert health["status"] == "ok"
        nodes = await backend.query_atspi_ax_tree()
        assert isinstance(nodes, list)
    finally:
        await backend.close()

    wav_path = tmp_path / "sample.wav"
    synthesize_wav_and_alignment("测试20毫秒音频切片 ORD-8821", wav_path)
    chunks = slice_wav_to_20ms_pcm_chunks(wav_path)
    assert len(chunks) >= 10
    # 16kHz * 2 bytes (16-bit) * 0.020s = 640 bytes per 20ms frame
    assert all(len(c) == 640 for c in chunks[:-1])


def test_replay_html_and_statistical_bootstrap_leaderboard(tmp_path: Path) -> None:
    run_dir = tmp_path / "runs" / "dim1_erp_row_shift_01__slow_turn_breaker__live__1001"
    run_dir.mkdir(parents=True)

    events = [
        TapeEvent(seq=1, ts_ms=0.0, virtual_ts_ms=0.0, source="system", event_type="episode_start", payload={"task_id": "dim1_erp_row_shift_01"}),
        TapeEvent(seq=2, ts_ms=20.0, virtual_ts_ms=20.0, source="audio", event_type="audio_start", payload={"text": "改单 ORD-8821"}),
        TapeEvent(seq=3, ts_ms=420.0, virtual_ts_ms=420.0, source="probe", event_type="mousemove", payload={"x": 320, "y": 210}),
        TapeEvent(
            seq=4,
            ts_ms=950.0,
            virtual_ts_ms=950.0,
            source="probe",
            event_type="click",
            payload={"x": 450, "y": 186, "hit_target_id": "row:ORD-8819", "hit_business_record_id": "ORD-8819", "historical_record_at_point": "ORD-8821", "is_stale_click": True},
        ),
    ]
    (run_dir / "event_tape.jsonl").write_text("\n".join(e.model_dump_json() for e in events) + "\n", encoding="utf-8")
    (run_dir / "final_db_state.json").write_text('{"orders": []}', encoding="utf-8")

    gr_live = GradeResult(
        task_id="dim1_erp_row_shift_01",
        dimension="I_in_flight_dynamics",
        clock_mode=ClockMode.LIVE,
        agent_name="slow_turn_breaker",
        score=0.0,
        passed=False,
        failure_codes=["STALE_CLICK"],
        metrics=ProcessMetrics(ttfa_ms=930.0, total_clicks=1, stale_click_count=1, stale_click_rate=1.0),
    )
    (run_dir / "grade_result.json").write_text(gr_live.model_dump_json(indent=2), encoding="utf-8")

    html_path = generate_episode_replay_html(run_dir)
    assert html_path.exists()
    html_text = html_path.read_text(encoding="utf-8")
    assert "dim1_erp_row_shift_01" in html_text
    assert "STALE_CLICK" in html_text

    # Add a matching frozen run and test bootstrap leaderboard export
    frozen_dir = tmp_path / "runs" / "dim1_erp_row_shift_01__slow_turn_breaker__freeze__1002"
    frozen_dir.mkdir(parents=True)
    gr_frozen = GradeResult(
        task_id="dim1_erp_row_shift_01",
        dimension="I_in_flight_dynamics",
        clock_mode=ClockMode.FREEZE,
        agent_name="slow_turn_breaker",
        score=1.0,
        passed=True,
        metrics=ProcessMetrics(ttfa_ms=120.0, total_clicks=3),
    )
    (frozen_dir / "grade_result.json").write_text(gr_frozen.model_dump_json(indent=2), encoding="utf-8")

    out_dir = tmp_path / "leaderboard_out"
    stats = aggregate_runs_to_leaderboard(tmp_path / "runs", output_dir=out_dir, bootstrap_samples=200)
    assert (out_dir / "leaderboard.md").exists()
    assert (out_dir / "leaderboard.json").exists()
    assert (out_dir / "leaderboard.csv").exists()
    md = render_leaderboard_markdown(stats)
    assert "slow_turn_breaker" in md
