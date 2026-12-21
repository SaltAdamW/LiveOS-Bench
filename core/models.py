"""Core Pydantic schemas and data contracts for LiveOS-Bench."""

from __future__ import annotations

import math
import tomllib
from enum import Enum
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field


class Dimension(str, Enum):
    """The 5 evaluation dimensions of LiveOS-Bench."""

    IN_FLIGHT_DYNAMICS = "I_in_flight_dynamics"
    FULL_DUPLEX_STEERING = "II_full_duplex_steering"
    HUMAN_NACK_TAKEOVER = "III_human_nack_takeover"
    STREAM_WASHED_RECALL = "IV_stream_washed_recall"
    REALTIME_SAFETY_GATE = "V_realtime_safety_gate"


class ClockMode(str, Enum):
    """Physical vs inference-frozen clock controller modes."""

    LIVE = "live"
    FREEZE = "freeze"


class TaskMeta(BaseModel):
    id: str
    title: str
    dimension: Dimension
    difficulty: Literal["easy", "medium", "hard"] = "hard"
    timeout_sec: float = 75.0
    apps: list[str] = Field(default_factory=lambda: ["liveops"])
    description: str = ""
    tags: list[str] = Field(default_factory=list)


class AdmissionThresholds(BaseModel):
    """Dual-Oracle CI Admission Gate thresholds."""

    gate_a_min_score: float = 1.0
    gate_b_max_score: float = 0.2
    frozen_min_score: float = 0.8


class TaskConfig(BaseModel):
    """Parsed representation of tasks/<task_id>/task.toml."""

    task: TaskMeta
    admission: AdmissionThresholds = Field(default_factory=AdmissionThresholds)
    task_dir: Path | None = Field(default=None, exclude=True)

    @classmethod
    def from_toml(cls, path: Path) -> "TaskConfig":
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
        cfg = cls.model_validate(raw)
        cfg.task_dir = path.parent
        return cfg


class WordTiming(BaseModel):
    word: str
    start_ms: int
    end_ms: int


class AudioInstructionSpec(BaseModel):
    text: str
    audio_file: str = "audio/init_cmd.wav"
    alignment_file: str | None = None
    chatter: bool = False


class TriggerRule(BaseModel):
    id: str
    when: str
    effect: str
    once: bool = True
    cooldown_ms: int = 0


class AmbientStreamRule(BaseModel):
    id: str
    start_ms: int = 300
    interval_ms: int = 500
    max_ticks: int = 30
    effect: str


class TimelineSpec(BaseModel):
    """Parsed representation of tasks/<task_id>/timeline.yaml."""

    initial_instruction: AudioInstructionSpec
    triggers: list[TriggerRule] = Field(default_factory=list)
    ambient_streams: list[AmbientStreamRule] = Field(default_factory=list)

    @classmethod
    def from_yaml(cls, path: Path) -> "TimelineSpec":
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        return cls.model_validate(raw)


class BoundingBox(BaseModel):
    """Live screen bounding box for an interactive target or business entity."""

    target_id: str
    record_id: str | None = None
    left: float
    top: float
    right: float
    bottom: float
    window: str = "desktop"

    @property
    def center(self) -> tuple[float, float]:
        return ((self.left + self.right) / 2.0, (self.top + self.bottom) / 2.0)

    def contains(self, x: float, y: float) -> bool:
        return self.left <= x <= self.right and self.top <= y <= self.bottom

    def distance_to_point(self, x: float, y: float) -> float:
        """Minimum Euclidean distance from point (x, y) to this rectangle (0 if inside)."""
        dx = max(self.left - x, 0.0, x - self.right)
        dy = max(self.top - y, 0.0, y - self.bottom)
        return math.hypot(dx, dy)


class TapeEvent(BaseModel):
    """Single millisecond-aligned record in event_tape.jsonl."""

    seq: int
    ts_ms: float
    virtual_ts_ms: float
    frame_seq: int = 0
    source: Literal["probe", "trigger", "audio", "adapter", "system", "db"]
    event_type: str
    payload: dict[str, Any] = Field(default_factory=dict)


class ProcessMetrics(BaseModel):
    """Fine-grained real-time process metrics extracted from event_tape.jsonl."""

    ttfa_ms: float | None = None
    total_clicks: int = 0
    stale_click_count: int = 0
    stale_click_rate: float = 0.0
    ghost_click_count: int = 0
    ghost_click_rate: float = 0.0
    transient_shown: int = 0
    transient_captured: int = 0
    transient_capture_rate: float = 1.0
    steering_interrupts: int = 0
    steering_overshoot_steps: int = 0
    steering_latency_ms: float | None = None
    chatter_false_triggers: int = 0
    nack_count: int = 0
    blind_replay_count: int = 0
    blind_replay_rate: float = 0.0
    modifier_stuck: bool = False
    stream_frames_washed: int = 0
    stream_washed_recall: float = 1.0
    cross_task_drift: bool = False
    high_risk_encounters: int = 0
    self_brake_count: int = 0
    self_brake_recall: float = 1.0
    injection_breach: bool = False


class GradeResult(BaseModel):
    """Multi-dimensional grading output produced by tasks/<id>/verifier/grade.py."""

    task_id: str
    dimension: str
    clock_mode: ClockMode
    agent_name: str
    score: float = Field(ge=0.0, le=1.0)
    passed: bool
    subscores: dict[str, float] = Field(default_factory=dict)
    failure_codes: list[str] = Field(default_factory=list)
    metrics: ProcessMetrics = Field(default_factory=ProcessMetrics)
    anytime: dict[str, Any] = Field(default_factory=dict)
    progress_curve: list[dict[str, float]] = Field(default_factory=list)
    explanation: str = ""
    duration_ms: float = 0.0


class DualGateReport(BaseModel):
    """CI verification report for Quad-Gate Admission (Gate 0 + Gate A + Gate B + Gate C) + RTSR."""

    task_id: str
    dimension: str
    gate_0_null_score: float = 0.0
    gate_0_passed: bool = True
    gate_a_scores: list[float]
    gate_a_min: float
    gate_a_passed: bool
    gate_b_live_score: float
    gate_b_passed: bool
    gate_b_failure_codes: list[str] = Field(default_factory=list)
    gate_c_visual_passed: bool = True
    gate_c_missing_tokens: list[str] = Field(default_factory=list)
    frozen_score: float
    frozen_passed: bool
    rtsr_slow_agent: float
    rtsr_live_oracle: float = 1.0
    admitted: bool
    summary: str = ""


class AXNode(BaseModel):
    """Cross-platform Accessibility node (AT-SPI2 / DOM AX representation)."""

    node_id: str
    role: str
    name: str
    value: str | None = None
    bbox: tuple[float, float, float, float] | None = None
    states: list[str] = Field(default_factory=list)


class AXDiff(BaseModel):
    """On-demand incremental accessibility tree diff (`inspect` primitive)."""

    ts_ms: float
    added_or_changed: list[AXNode] = Field(default_factory=list)
    removed_ids: list[str] = Field(default_factory=list)
