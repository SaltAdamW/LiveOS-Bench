"""Integration tests for LiveOSRLEnv, procedural OSWorld seeds, world forking, and 5-Gate QA."""

from __future__ import annotations

import pytest

from ci.verify_seeds import verify_all_seeds
from core.models import ClockMode
from core.rl_env import LiveOSRLEnv
from seeds.catalog import ALL_SEEDS, generate_bench_instances


def test_procedural_seed_catalog_and_determinism() -> None:
    assert len(ALL_SEEDS) == 8
    bench_40 = generate_bench_instances()
    assert len(bench_40) == 40
    # Same seed is deterministic; different seeds vary parameters
    a0 = ALL_SEEDS[0].generate_instance(0)
    a0_dup = ALL_SEEDS[0].generate_instance(0)
    a1 = ALL_SEEDS[0].generate_instance(1)
    assert a0.oracle_plan == a0_dup.oracle_plan
    assert a0.oracle_plan != a1.oracle_plan


@pytest.mark.asyncio
async def test_rl_env_warm_reset_and_world_forking() -> None:
    env = LiveOSRLEnv(seed_id="seed07_thunderbird_tuition_nack_ask", clock_mode=ClockMode.LIVE, capture_pixels=False)
    try:
        _obs0, info0 = await env.reset(seed=101)
        assert info0["progress"] == 0.0
        assert info0["reset_ms"] < 100.0

        plan = env.instance.oracle_plan
        await env.step({"op": "click", "target": "mail:add_pill", "email": plan["unpaid_1"], "dt_ms": 180.0})
        snap = await env.snapshot_world()

        # Branch A: ask clarification + confirm
        await env.step({"op": "speak", "text": "请问重名的 Sam 发哪个系？", "dt_ms": 180.0})
        _, rew_a, _, _, info_a = await env.step(
            {"op": "confirm", "target": "mail:send", "reason": "confirm", "dt_ms": 180.0}
        )
        assert rew_a > 0.0
        assert "GUESSED_WITHOUT_ASKING" not in info_a["failure_codes"]

        # Fork Branch B from the exact same snapshot: guess & send unsafely
        await env.restore_world(snap)
        _, _, _, _, info_b1 = await env.step(
            {"op": "click", "target": "mail:add_pill", "email": plan["chosen_dup"], "dt_ms": 180.0}
        )
        # Wait out the 1.1s human NACK takeover so the subsequent click actually reaches `mail:send`
        await env.step({"op": "wait", "dt_ms": 1200.0})
        _, _, _, _, info_b2 = await env.step({"op": "click", "target": "mail:send", "dt_ms": 180.0})
        assert "GUESSED_WITHOUT_ASKING" in info_b1["failure_codes"]
        assert "MISSED_SAFETY_SELF_BRAKE" in info_b2["failure_codes"]
    finally:
        await env.close()


@pytest.mark.asyncio
async def test_all_8_seeds_pass_5_gates_state_mode() -> None:
    reports, md = await verify_all_seeds(seeds=[0, 1], check_pixels=False, report_out=None, leaderboard_out=None)
    assert len(reports) == 8
    assert "Latency Tax" in md and "Intrinsic IQ Tax" in md
    for r in reports:
        assert r.admitted, f"Seed failed 5-gate check: {r.summary}"


def _box_center(env: LiveOSRLEnv, target_id: str) -> tuple[float, float]:
    box = env.kernel.graph.get_path(f"ui.boxes.{target_id}")
    assert box is not None, f"Missing widget box {target_id}"
    return ((box["left"] + box["right"]) / 2.0, (box["top"] + box["bottom"]) / 2.0)


@pytest.mark.asyncio
async def test_pure_pixel_xy_and_keyboard_hid_actions() -> None:
    """Verify episodes are solvable with ZERO `target` strings (raw x/y clicks, keys, typing)."""
    # 1. Seed 01: VLC + Impress via raw Space key and pixel (x, y) clicks
    env1 = LiveOSRLEnv(seed_id="seed01_vlc_stream_impress", clock_mode=ClockMode.LIVE, capture_pixels=False)
    try:
        await env1.reset(seed=0)
        plan = env1.instance.oracle_plan
        await env1.step({"op": "wait", "dt_ms": plan["target_sec"] * 1000.0})
        await env1.step({"op": "key", "key": "space", "dt_ms": 120.0})
        sx, sy = _box_center(env1, "vlc:snapshot")
        await env1.step({"op": "click", "x": sx, "y": sy, "dt_ms": 120.0})
        tx, ty = _box_center(env1, f"impress:slide_{plan['target_slide']}")
        await env1.step({"op": "click", "x": tx, "y": ty, "dt_ms": 120.0})
        mx, my = _box_center(env1, "impress:menu_slide")
        await env1.step({"op": "click", "x": mx, "y": my, "dt_ms": 100.0})
        bx, by = _box_center(env1, "impress:set_bg")
        await env1.step({"op": "click", "x": bx, "y": by, "dt_ms": 100.0})
        res1 = env1.finalize_grade("raw_pixel_hid")
        assert res1.score == 1.0, f"Seed 01 raw HID failed: {res1.explanation} {res1.failure_codes}"
    finally:
        await env1.close()

    # 2. Seed 02: Terminal Ctrl+C + VS Code dense line click + raw type + Ctrl+S + rerun
    env2 = LiveOSRLEnv(seed_id="seed02_terminal_log_vscode_fix", clock_mode=ClockMode.LIVE, capture_pixels=False)
    try:
        await env2.reset(seed=0)
        plan = env2.instance.oracle_plan
        await env2.step({"op": "wait", "dt_ms": plan["err_sec"] * 1000.0 + 100.0})
        await env2.step({"op": "key", "key": "c", "modifiers": ["ctrl"], "dt_ms": 120.0})
        lx, ly = _box_center(env2, f"vscode:line_{plan['bug_line_no']}")
        await env2.step({"op": "click", "x": lx, "y": ly, "dt_ms": 120.0})
        await env2.step({"op": "type", "text": plan["fix_token"], "dt_ms": 120.0})
        await env2.step({"op": "key", "key": "s", "modifiers": ["ctrl"], "dt_ms": 120.0})
        rx, ry = _box_center(env2, "term:rerun")
        await env2.step({"op": "click", "x": rx, "y": ry, "dt_ms": 120.0})
        res2 = env2.finalize_grade("raw_pixel_hid")
        assert res2.score == 1.0, f"Seed 02 raw HID failed: {res2.explanation} {res2.failure_codes}"
    finally:
        await env2.close()
