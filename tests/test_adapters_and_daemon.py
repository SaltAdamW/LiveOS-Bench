"""Integration tests for the 3 Evaluation Channel Adapters and Container OS Daemon."""

from __future__ import annotations

import httpx
import pytest

from core.adapters.macos_host_bridge import MacOSHostBridgeAdapter, check_macos_bridge_readiness
from core.adapters.turn_screenshot import TurnScreenshotAdapter
from core.adapters.webrtc_stream import WebRTCStreamAdapter
from core.models import ClockMode
from core.runner import EpisodeRunner, discover_tasks
import docker.os_daemon as os_daemon


def test_channel_a_macos_bridge_readiness_and_init() -> None:
    report = check_macos_bridge_readiness()
    assert "ready" in report
    assert "components" in report
    assert "blackhole_2ch" in report["components"]
    assert "skydive_app" in report["components"]

    adapter = MacOSHostBridgeAdapter(dry_run=True)
    assert adapter.dry_run is True
    assert adapter.emergency_stop_repeats == 2


def test_channel_b_webrtc_gstreamer_zero_bframe_spec() -> None:
    adapter = WebRTCStreamAdapter(fps=4.0, width=1440, height=900)
    pipeline = adapter.build_gstreamer_pipeline()
    assert "zerolatency" in pipeline
    assert "bframes=0" in pipeline
    assert "opusenc" in pipeline
    argv = adapter.gst_launch_argv()
    assert argv[0] == "gst-launch-1.0"


@pytest.mark.asyncio
async def test_os_daemon_fastapi_routes() -> None:
    transport = httpx.ASGITransport(app=os_daemon.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        r_health = await client.get("/health")
        assert r_health.status_code == 200
        assert r_health.json()["status"] == "ok"

        r_ax = await client.get("/ax/tree")
        assert r_ax.status_code == 200
        assert isinstance(r_ax.json().get("nodes"), list)

        r_move = await client.post("/hid/move", json={"x": 400, "y": 300})
        assert r_move.status_code == 200


@pytest.mark.asyncio
async def test_channel_c_turn_screenshot_adapter_e2e(tmp_path) -> None:
    tasks = {t.task.id: t for t in discover_tasks()}
    cfg = tasks["dim2_voice_steer_approve_01"]

    step_counter = {"n": 0}

    async def fake_vlm_hook(png_b64: str, transcript: str, meta: dict) -> str:
        step_counter["n"] += 1
        assert len(png_b64) > 100
        assert "APR-301" in transcript
        return '{"action": "done"}'

    adapter = TurnScreenshotAdapter(model="mock-vlm", vision_hook=fake_vlm_hook, max_steps=3)
    runner = EpisodeRunner(runs_dir=tmp_path / "runs", headless=True)
    res, run_dir = await runner.run_episode(task_cfg=cfg, agent=adapter, clock_mode=ClockMode.FREEZE)
    assert (run_dir / "event_tape.jsonl").exists()
    assert step_counter["n"] == 1
    assert 0.0 <= res.score <= 1.0
