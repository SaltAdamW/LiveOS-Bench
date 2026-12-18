"""Unit tests for DualClockController, SpatialEntityTracker, TriggerEngine & AudioSynth."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from core.audio_synth import AudioStreamController, synthesize_wav_and_alignment, tokenize_with_alignment
from core.clock import DualClockController
from core.event_tape import EventTapeRecorder, compute_process_metrics
from core.models import AudioInstructionSpec, BoundingBox, ClockMode, TimelineSpec, TriggerRule
from core.trigger_engine import TriggerEngine


@pytest.mark.asyncio
async def test_dual_clock_freeze_vs_live() -> None:
    # LIVE mode does not pause virtual time during inference_window
    live_clock = DualClockController(mode=ClockMode.LIVE)
    async with live_clock.inference_window():
        await asyncio.sleep(0.08)
    assert live_clock.elapsed_virtual_ms() >= 65.0

    # FREEZE mode pauses virtual time during inference_window
    freeze_clock = DualClockController(mode=ClockMode.FREEZE)
    events: list[tuple[bool, str]] = []
    freeze_clock.register_callback(lambda frozen, reason: events.append((frozen, reason)))

    await asyncio.sleep(0.03)
    v_before = freeze_clock.elapsed_virtual_ms()
    async with freeze_clock.inference_window("vlm_think"):
        await asyncio.sleep(0.12)
        assert freeze_clock.is_frozen
    v_after = freeze_clock.elapsed_virtual_ms()

    assert not freeze_clock.is_frozen
    assert (v_after - v_before) < 25.0
    assert freeze_clock.elapsed_real_ms() >= 140.0
    assert events[0][0] is True and events[1][0] is False


def test_spatial_entity_tracker_stale_vs_compensated_click(tmp_path: Path) -> None:
    clock = DualClockController(mode=ClockMode.LIVE)
    tape = EventTapeRecorder(clock=clock, tape_path=tmp_path / "tape.jsonl")

    # Agent observes frame at t=100ms where ORD-8821 is at y=[150, 194]
    tape.spatial.update_layout(
        100.0,
        [
            BoundingBox(target_id="row:ORD-8819", record_id="ORD-8819", left=100, top=106, right=800, bottom=150),
            BoundingBox(target_id="row:ORD-8821", record_id="ORD-8821", left=100, top=150, right=800, bottom=194),
            BoundingBox(target_id="row:ORD-8825", record_id="ORD-8825", left=100, top=194, right=800, bottom=238),
        ],
    )
    tape.spatial.mark_observed(100.0)

    # Top row ORD-9904 injects at t=220ms, shifting everything down +44px
    tape.spatial.update_layout(
        220.0,
        [
            BoundingBox(target_id="row:ORD-9904", record_id="ORD-9904", left=100, top=106, right=800, bottom=150),
            BoundingBox(target_id="row:ORD-8819", record_id="ORD-8819", left=100, top=150, right=800, bottom=194),
            BoundingBox(target_id="row:ORD-8821", record_id="ORD-8821", left=100, top=194, right=800, bottom=238),
        ],
    )

    # Case 1: Uncompensated click at old coords (300, 170) without fresh observation -> STALE_CLICK!
    diag_stale = tape.spatial.diagnose_click(260.0, 300.0, 170.0)
    assert diag_stale["is_stale_click"] is True
    assert diag_stale["hit_business_record_id"] == "ORD-8819"
    assert diag_stale["historical_record_at_point"] == "ORD-8821"

    # Case 2: Streaming agent observes fresh frame at t=280ms and clicks new coords (300, 215) -> NOT stale!
    tape.spatial.mark_observed(280.0)
    diag_fresh = tape.spatial.diagnose_click(310.0, 300.0, 215.0)
    assert diag_fresh["is_stale_click"] is False
    assert diag_fresh["hit_business_record_id"] == "ORD-8821"


@pytest.mark.asyncio
async def test_trigger_engine_dsl_and_metrics(tmp_path: Path) -> None:
    timeline = TimelineSpec(
        initial_instruction=AudioInstructionSpec(text="把单号 ORD-8821 数量改成 18 并提交"),
        triggers=[
            TriggerRule(
                id="steer_on_submit_approach",
                when="field_changed(target='ORD-8821.qty', val='18') and cursor_near(target='btn:submit', radius_px=100)",
                once=True,
                effect="play_audio('audio/steer.wav', transcript='等等改存草稿')",
            )
        ],
    )
    clock = DualClockController(mode=ClockMode.LIVE)
    tape = EventTapeRecorder(clock=clock)
    fired_effects: list[tuple[str, dict]] = []

    engine = TriggerEngine(
        timeline=timeline,
        clock=clock,
        tape=tape,
        effect_handler=lambda name, kw, _rule: fired_effects.append((name, kw)),
    )
    engine.update_boxes(
        [BoundingBox(target_id="btn:submit", left=600, top=500, right=700, bottom=540)]
    )

    # Before field_changed, approaching button does not fire
    assert await engine.on_cursor_move(550, 520) == []
    # Field changed to 18 while cursor is 50px <= 100px from btn:submit -> FIRES once!
    assert await engine.on_field_change("ORD-8821.qty", "18") == ["steer_on_submit_approach"]
    assert len(fired_effects) == 1
    assert fired_effects[0][0] == "play_audio"
    # Does not fire a second time (`once=True`)
    assert await engine.on_cursor_move(610, 520) == []


@pytest.mark.asyncio
async def test_audio_synth_and_word_alignment(tmp_path: Path) -> None:
    text = "看单号 ORD-8821 改成 18 提交。"
    timings = tokenize_with_alignment(text)
    words = [t.word for t in timings]
    assert "ORD-8821" in words
    assert "18" in words

    wav_path = tmp_path / "cmd.wav"
    align_path = tmp_path / "cmd.alignment.json"
    out = synthesize_wav_and_alignment(text, wav_path, align_path, use_macos_say=False)
    assert wav_path.exists() and wav_path.stat().st_size > 1000
    assert align_path.exists() and len(out) == len(timings)

    clock = DualClockController(mode=ClockMode.FREEZE)
    tape = EventTapeRecorder(clock=clock)
    ctrl = AudioStreamController(clock=clock, tape=tape)
    task = await ctrl.play_segment(text=text, wav_path=wav_path, alignment_path=align_path)
    await task
    assert "ORD-8821" in ctrl.partial_transcript
    metrics = compute_process_metrics(tape.events)
    assert metrics.total_clicks == 0
