"""Base contracts for procedural OSWorld-derived LiveOS-Bench v1.0 seed mother-tasks."""

from __future__ import annotations

import abc
from typing import Any, Literal

from pydantic import BaseModel, Field

from core.lisp_machine import ConditionHookSpec, MilestoneSpec, PenaltySpec

SeedFamily = Literal[
    "stream_timing",
    "dense_ui_microloop",
    "deictic_steering",
    "shared_control_safety",
]

BENCH_SEEDS: tuple[int, ...] = (0, 1, 2, 3, 4)


class SeedInstance(BaseModel):
    """Concrete deterministic episode synthesized from a seed mother-task and integer seed."""

    seed_id: str
    seed: int
    task_instance_id: str
    title: str
    family: SeedFamily
    osworld_lineage: list[str]
    apps: list[str]
    timeout_sec: float = 60.0
    initial_instruction_text: str
    initial_cursor: tuple[float, float] = (80.0, 840.0)
    app_state: dict[str, Any] = Field(default_factory=dict)
    initial_world_state: dict[str, Any] = Field(default_factory=dict)
    milestones: list[MilestoneSpec] = Field(default_factory=list)
    penalties: list[PenaltySpec] = Field(default_factory=list)
    hooks: list[ConditionHookSpec] = Field(default_factory=list)
    oracle_plan: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ProceduralSeedTask(abc.ABC):
    """Abstract base class for one of the 8 OSWorld-derived procedural mother-tasks."""

    seed_id: str
    title: str
    family: SeedFamily
    osworld_lineage: list[str]
    apps: list[str]
    timeout_sec: float = 60.0

    @abc.abstractmethod
    def generate_instance(self, seed: int) -> SeedInstance:
        """Deterministically generate a concrete task instance for `seed`."""
