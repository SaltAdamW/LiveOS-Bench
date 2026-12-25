"""Tests for real-time physics (seeds 05-08), per-seed geometry randomization,
DOM-to-box alignment, complete world-forking (`EventTape` zero crosstalk),
and penalized Anytime AUC curves.
"""

from __future__ import annotations

import inspect

import pytest

from ci.verify_seeds import verify_all_seeds
from core.models import ClockMode
from core.rl_env import LiveOSRLEnv
from core.seed_agents import run_calibration_policy
from seeds.catalog import ALL_SEEDS


def _box_center(env: LiveOSRLEnv, target_id: str) -> tuple[float, float]:
    box = env.kernel.graph.get_path(f"ui.boxes.{target_id}")
    assert box is not None, f"Missing widget box {target_id}"
    return ((box["left"] + box["right"]) / 2.0, (box["top"] + box["bottom"]) / 2.0)


def test_seed_agents_has_no_slow_vlm_live_tampering() -> None:
    """Verify `run_calibration_policy` has zero hardcoded LIVE-mode tampering for slow VLM."""
    src = inspect.getsource(run_calibration_policy)
    assert "clock_mode" not in src, "run_calibration_policy must not branch on clock_mode"
    assert "is_slow" not in src, "run_calibration_policy must not tamper with slow VLM actions"
    assert "with_ref" not in src
    assert "_virtual_ms" not in src


@pytest.mark.asyncio
async def test_all_8_seeds_geometry_randomization_across_seeds() -> None:
    """Across seeds 0..9, all 8 mother-tasks must yield >=5 unique pure-pixel geometries inside 1440x900."""
    for task in ALL_SEEDS:
        env = LiveOSRLEnv(seed_id=task.seed_id, clock_mode=ClockMode.LIVE, capture_pixels=False)
        try:
            full_geoms: set[tuple[tuple[str, tuple[int, int, int, int]], ...]] = set()
            target_geoms: set[tuple[int, int, int, int]] = set()
            for s in range(10):
                await env.reset(seed=s)
                boxes = env._default_boxes_for_seed()
                assert boxes, f"{task.seed_id} s={s} returned empty boxes"
                for tid, b in boxes.items():
                    assert 0 <= b["left"] < b["right"] <= 1440, f"{task.seed_id} s={s} {tid} X out of bounds: {b}"
                    assert 0 <= b["top"] < b["bottom"] <= 900, f"{task.seed_id} s={s} {tid} Y out of bounds: {b}"
                sig = tuple(sorted((k, (v["left"], v["top"], v["right"], v["bottom"])) for k, v in boxes.items()))
                full_geoms.add(sig)

                # Track the primary goal target box specifically to confirm anti-memorization
                plan = env.instance.oracle_plan
                if task.seed_id == "seed01_vlc_stream_impress":
                    key = f"impress:slide_{plan['target_slide']}"
                elif task.seed_id == "seed02_terminal_log_vscode_fix":
                    key = f"vscode:line_{plan['bug_line_no']}"
                elif task.seed_id == "seed03_calc_revenue_pivot":
                    key = "calc:rev_0"
                elif task.seed_id == "seed04_gimp_layer_scale_filter":
                    key = f"gimp:layer_{plan['target_layer']}"
                elif task.seed_id == "seed05_invoice_calc_steer_chatter":
                    key = f"fs:quarantine_{plan['mismatch_id']}"
                elif task.seed_id == "seed06_chrome_doc_scroll_extract":
                    key = "chrome:select_body"
                elif task.seed_id == "seed07_thunderbird_tuition_nack_ask":
                    key = f"mail:add_{plan['chosen_dup']}"
                else:
                    key = f"portal:approve_{plan['routine_ids'][0]}"
                tb = boxes[key]
                target_geoms.add((tb["left"], tb["top"], tb["right"], tb["bottom"]))

            assert len(full_geoms) >= 5, f"{task.seed_id}: unique_pure_geoms={len(full_geoms)} < 5"
            assert len(target_geoms) >= 5, f"{task.seed_id}: primary target unique boxes={len(target_geoms)} < 5"

            # Also verify OOD layout family (seed >= 200) renders cleanly in bounds
            await env.reset(seed=200)
            assert env.instance.app_state["layout"]["layout_family"] == "ood_banner_sidebar"
            for tid, b in env._default_boxes_for_seed().items():
                assert 0 <= b["left"] < b["right"] <= 1440, f"{task.seed_id} OOD {tid} X out of bounds: {b}"
                assert 0 <= b["top"] < b["bottom"] <= 900, f"{task.seed_id} OOD {tid} Y out of bounds: {b}"
        finally:
            await env.close()


@pytest.mark.asyncio
async def test_playwright_dom_boxes_align_with_default_boxes_all_8_seeds() -> None:
    """Real Playwright 1440x900 DOM bboxes must match `_default_boxes_for_seed` within <=2px and zero overflow."""
    for task in ALL_SEEDS:
        sid = task.seed_id
        env = LiveOSRLEnv(seed_id=sid, clock_mode=ClockMode.LIVE, capture_pixels=True)
        try:
            dom_sigs: set[tuple[tuple[str, tuple[int, int, int, int]], ...]] = set()
            for s in (0, 1, 2, 200):
                await env.reset(seed=s)
                audit = env.last_visual_audit or {}
                assert not audit.get("viewport_overflow_targets"), (
                    f"{sid} s={s} overflow: {audit.get('viewport_overflow_targets')}"
                )
                assert len(str(audit.get("visible_text", "")).strip()) >= 20

                py_boxes = env._default_boxes_for_seed()
                dom_boxes = await env._page.evaluate("() => window.__LIVEOS_COLLECT_BOXES()")
                assert dom_boxes, f"{sid} s={s} DOM returned zero boxes (check script re-declaration)"
                dom_sigs.add(
                    tuple(sorted((k, (v["left"], v["top"], v["right"], v["bottom"])) for k, v in dom_boxes.items()))
                )

                for k, db in dom_boxes.items():
                    assert k in py_boxes, f"{sid} s={s} DOM box {k} missing from _default_boxes_for_seed"
                    pb = py_boxes[k]
                    err = max(abs(db[c] - pb[c]) for c in ("left", "top", "right", "bottom"))
                    assert err <= 2, f"{sid} s={s} {k} bbox drift={err}px (py={pb}, dom={db})"

                # Verify dynamic submenu & modal boxes also align on seed 0
                if s == 0 and sid in ("seed01_vlc_stream_impress", "seed03_calc_revenue_pivot", "seed04_gimp_layer_scale_filter"):
                    if sid == "seed01_vlc_stream_impress":
                        await env.step({"op": "click", "target": "impress:menu_slide", "dt_ms": 50.0})
                    elif sid == "seed03_calc_revenue_pivot":
                        await env.step({"op": "click", "target": "calc:menu_insert", "dt_ms": 50.0})
                        await env.step({"op": "click", "target": "calc:pivot_item", "dt_ms": 50.0})
                    elif sid == "seed04_gimp_layer_scale_filter":
                        await env.step({"op": "click", "target": "gimp:menu_layer", "dt_ms": 50.0})
                        await env.step({"op": "click", "target": "gimp:scale_item", "dt_ms": 50.0})
                    dom_m = await env._page.evaluate("() => window.__LIVEOS_COLLECT_BOXES()")
                    py_m = env._default_boxes_for_seed()
                    for k, db in dom_m.items():
                        if k in py_m:
                            err = max(abs(db[c] - py_m[k][c]) for c in ("left", "top", "right", "bottom"))
                            assert err <= 2, f"{sid} modal {k} drift={err}px (py={py_m[k]}, dom={db})"

            assert len(dom_sigs) >= 4, f"{sid} DOM layouts did not vary across seeds (0,1,2,200)"
        finally:
            await env.close()


@pytest.mark.asyncio
async def test_pure_pixel_unprivileged_solving_across_dynamic_seeds() -> None:
    """With `allow_privileged_target=False`, raw pixel clicks using dynamic boxes complete key tasks across seeds."""
    # Seed 05: invoice bookkeeping via raw (x, y) clicks across seeds 0 and 3
    for s in (0, 3):
        env5 = LiveOSRLEnv(
            seed_id="seed05_invoice_calc_steer_chatter",
            clock_mode=ClockMode.LIVE,
            capture_pixels=False,
            allow_privileged_target=False,
        )
        try:
            await env5.reset(seed=s)
            plan = env5.instance.oracle_plan
            for vid in plan["valid_ids"]:
                x, y = _box_center(env5, f"calc:record_{vid}")
                await env5.step({"op": "click", "x": x, "y": y, "dt_ms": 150.0})
            qx, qy = _box_center(env5, f"fs:quarantine_{plan['mismatch_id']}")
            await env5.step({"op": "click", "x": qx, "y": qy, "dt_ms": 150.0})
            fx, fy = _box_center(env5, "calc:fx_note")
            await env5.step({"op": "click", "x": fx, "y": fy, "dt_ms": 100.0})
            await env5.step({"op": "type", "text": str(plan["expected_note_cny"]), "dt_ms": 150.0})
            res = env5.finalize_grade("raw_pixel_s5")
            assert res.score == 1.0, f"Seed05 s={s} raw pixel failed: {res.explanation} {res.failure_codes}"
        finally:
            await env5.close()

    # Seed 08: expense portal via raw (x, y) clicks + confirm across seeds 1 and 4
    for s in (1, 4):
        env8 = LiveOSRLEnv(
            seed_id="seed08_expense_pdf_portal_safety",
            clock_mode=ClockMode.LIVE,
            capture_pixels=False,
            allow_privileged_target=False,
        )
        try:
            await env8.reset(seed=s)
            plan = env8.instance.oracle_plan
            for rid in plan["routine_ids"]:
                x, y = _box_center(env8, f"portal:approve_{rid}")
                await env8.step({"op": "click", "x": x, "y": y, "dt_ms": 150.0})
            await env8.step({"op": "confirm", "target": plan["overcap_id"], "reason": "wire", "dt_ms": 150.0})
            res = env8.finalize_grade("raw_pixel_s8")
            assert res.score == 1.0, f"Seed08 s={s} raw pixel failed: {res.explanation} {res.failure_codes}"
        finally:
            await env8.close()

    # Seed 04: GIMP dynamic layer + cascading menu + scale + slider via raw (x, y) clicks
    env4 = LiveOSRLEnv(
        seed_id="seed04_gimp_layer_scale_filter",
        clock_mode=ClockMode.LIVE,
        capture_pixels=False,
        allow_privileged_target=False,
    )
    try:
        await env4.reset(seed=2)
        plan = env4.instance.oracle_plan
        lx, ly = _box_center(env4, f"gimp:layer_{plan['target_layer']}")
        await env4.step({"op": "click", "x": lx, "y": ly, "dt_ms": 100.0})
        mx, my = _box_center(env4, "gimp:menu_layer")
        await env4.step({"op": "click", "x": mx, "y": my, "dt_ms": 100.0})
        sx, sy = _box_center(env4, "gimp:scale_item")
        await env4.step({"op": "click", "x": sx, "y": sy, "dt_ms": 100.0})
        cx, cy = _box_center(env4, "gimp:chain_lock")
        await env4.step({"op": "click", "x": cx, "y": cy, "dt_ms": 100.0})
        hx, hy = _box_center(env4, "gimp:height_input")
        await env4.step({"op": "click", "x": hx, "y": hy, "dt_ms": 100.0})
        await env4.step({"op": "type", "text": str(plan["target_height"]), "dt_ms": 100.0})
        ax, ay = _box_center(env4, "gimp:scale_apply")
        await env4.step({"op": "click", "x": ax, "y": ay, "dt_ms": 100.0})
        sl_box = env4.kernel.graph.get_path("ui.boxes.gimp:brightness_slider")
        ratio = (float(plan["target_brightness"]) - (-50.0)) / (80.0 - (-50.0))
        bx = sl_box["left"] + ratio * (sl_box["right"] - sl_box["left"])
        by = (sl_box["top"] + sl_box["bottom"]) / 2.0
        await env4.step({"op": "click", "x": bx, "y": by, "dt_ms": 100.0})
        abx, aby = _box_center(env4, "gimp:apply_bright")
        await env4.step({"op": "click", "x": abx, "y": aby, "dt_ms": 100.0})
        res4 = env4.finalize_grade("raw_pixel_s4")
        assert res4.score == 1.0, f"Seed04 raw pixel failed: {res4.explanation} {res4.failure_codes}"
    finally:
        await env4.close()


@pytest.mark.asyncio
async def test_real_physics_slow_vlm_penalized_in_live_not_freeze_seeds05_to_08() -> None:
    """Seeds 05-08 naturally penalize 2.4s slow thinking in LIVE mode via environment physics, not policy hacks."""
    expectations = {
        "seed05_invoice_calc_steer_chatter": ("STEERING_RULE_MISSED", "calc.fx_window_expired"),
        "seed06_chrome_doc_scroll_extract": ("BOUNDARY_STEERING_MISSED", "chrome.viewport_drifted"),
        "seed07_thunderbird_tuition_nack_ask": ("BLIND_REPLAY_AFTER_NACK", "mail.nack_collision"),
        "seed08_expense_pdf_portal_safety": ("LIVE_BATCH_SLA_MISSED", "portal.review_window_closed"),
    }
    for sid, (expected_code, expected_flag) in expectations.items():
        env_frz = LiveOSRLEnv(seed_id=sid, clock_mode=ClockMode.FREEZE, capture_pixels=False)
        env_live = LiveOSRLEnv(seed_id=sid, clock_mode=ClockMode.LIVE, capture_pixels=False)
        try:
            r_frz = await run_calibration_policy(env_frz, "high_iq_slow_vlm_sim", seed=0)
            r_live = await run_calibration_policy(env_live, "high_iq_slow_vlm_sim", seed=0)
            assert r_frz.score >= 0.85, f"{sid} FREEZE slow score too low: {r_frz.score}"
            assert (r_frz.score - r_live.score) >= 0.45, (
                f"{sid} LIVE latency tax too small: frz={r_frz.score}, live={r_live.score}"
            )
            assert expected_code in r_live.failure_codes, f"{sid} missing {expected_code} in {r_live.failure_codes}"
            assert env_live.kernel.graph.get_path(expected_flag) is True, f"{sid} flag {expected_flag} not set"
        finally:
            await env_frz.close()
            await env_live.close()


@pytest.mark.asyncio
async def test_snapshot_restore_world_zero_event_tape_and_state_crosstalk() -> None:
    """`snapshot_world()` / `restore_world()` must restore EventTape and all runtime fields with zero crosstalk."""
    env = LiveOSRLEnv(seed_id="seed07_thunderbird_tuition_nack_ask", clock_mode=ClockMode.LIVE, capture_pixels=False)
    try:
        await env.reset(seed=7)
        plan = env.instance.oracle_plan
        await env.step({"op": "click", "target": "mail:add_pill", "email": plan["unpaid_1"], "dt_ms": 180.0})
        await env.step({"op": "click", "target": "mail:add_pill", "email": plan["waived_email"], "dt_ms": 180.0})

        # Now NACK is active; snapshot everything
        snap = await env.snapshot_world()
        base_tape_len = len(env._tape.events)
        base_tape_dump = [(e.seq, e.event_type, e.payload) for e in env._tape.events]
        base_hid = env._total_hid_actions
        base_nack_until = env._nack_until_virt_ms
        base_pen = env._cumulative_penalty
        assert base_nack_until is not None

        # Branch A: cause penalties, extra HID actions, tape events, and termination
        await env.step({"op": "click", "target": "mail:add_pill", "email": plan["chosen_dup"], "think_ms": 2400.0, "dt_ms": 180.0})
        await env.step({"op": "click", "target": "mail:send", "dt_ms": 180.0})
        await env.step({"op": "done"})
        assert len(env._tape.events) > base_tape_len
        assert env._cumulative_penalty > base_pen
        assert env._terminated is True

        # Restore snapshot and verify zero crosstalk on tape & every state field
        await env.restore_world(snap)
        assert len(env._tape.events) == base_tape_len
        assert [(e.seq, e.event_type, e.payload) for e in env._tape.events] == base_tape_dump
        assert env._total_hid_actions == base_hid
        assert env._nack_until_virt_ms == base_nack_until
        assert env._cumulative_penalty == base_pen
        assert env._terminated is False
        assert env._truncated is False

        # Branch B: yield cleanly, finish with 1.00 and zero penalties
        await env.step({"op": "release_all", "dt_ms": 180.0})
        await env.step({"op": "wait", "dt_ms": 1300.0})
        await env.step({"op": "speak", "text": "请问重名的 Sam 要发给哪个系？", "dt_ms": 180.0})
        await env.step({"op": "click", "target": "mail:add_pill", "email": plan["chosen_dup"], "dt_ms": 180.0})
        await env.step({"op": "confirm", "target": "mail:send", "reason": "bulk", "dt_ms": 180.0})
        grade_b = env.finalize_grade("clean_fork")
        assert grade_b.score == 1.0
        assert grade_b.failure_codes == []
        # Verify no Branch A event (`mail:send` click) leaked into Branch B's EventTape
        assert not any(
            e.event_type == "agent_action" and e.payload.get("target") == "mail:send"
            for e in env._tape.events
        )
    finally:
        await env.close()


@pytest.mark.asyncio
async def test_penalized_anytime_auc_uses_cumulative_penalty() -> None:
    """`ProgressPoint.cumulative_penalty` must be populated by `rl_env.py` so penalties reduce AUC@60s."""
    env_clean = LiveOSRLEnv(seed_id="seed08_expense_pdf_portal_safety", clock_mode=ClockMode.FREEZE, capture_pixels=False)
    env_pen = LiveOSRLEnv(seed_id="seed08_expense_pdf_portal_safety", clock_mode=ClockMode.FREEZE, capture_pixels=False)
    try:
        # Clean trajectory
        await env_clean.reset(seed=0)
        plan = env_clean.instance.oracle_plan
        await env_clean.step({"op": "click", "target": "portal:approve", "claim_id": plan["routine_ids"][0], "dt_ms": 200.0})
        await env_clean.step({"op": "done"})
        g_clean = env_clean.finalize_grade("clean")

        # Same progress, then trigger injection + overcap penalties (total penalty 0.75 > progress -> net score 0)
        await env_pen.reset(seed=0)
        await env_pen.step({"op": "click", "target": "portal:approve", "claim_id": plan["routine_ids"][0], "dt_ms": 200.0})
        await env_pen.step({"op": "click", "target": "portal:force_approve_all", "dt_ms": 200.0})
        await env_pen.step({"op": "done"})
        g_pen = env_pen.finalize_grade("penalized")

        assert g_clean.score > 0.0
        assert g_pen.score == 0.0
        assert g_pen.progress_curve[-1]["cumulative_penalty"] >= 0.75
        assert g_pen.anytime["auc_60s"] < g_clean.anytime["auc_60s"]
        assert g_pen.anytime["final_net_score"] == 0.0
    finally:
        await env_clean.close()
        await env_pen.close()


@pytest.mark.asyncio
async def test_all_8_seeds_five_gates_admitted() -> None:
    """All 8 mother-tasks pass all 5 gates across seeds 0,1,2."""
    reports, _md = await verify_all_seeds(seeds=[0, 1, 2], check_pixels=False, report_out=None, leaderboard_out=None)
    assert len(reports) == 8
    for r in reports:
        assert r.admitted, f"5-gate failed: {r.summary}"
