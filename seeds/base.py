"""Base contracts for procedural OSWorld-derived LiveOS-Bench v1.0 seed mother-tasks."""

from __future__ import annotations

import abc
import random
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


def derive_layout_config(
    seed_id: str,
    seed: int,
    *,
    split_range: tuple[float, float] = (0.43, 0.57),
) -> dict[str, Any]:
    """Deterministically derive randomized 1440x900 layout geometry per `(seed_id, seed)`.

    Consumed identically by `livesuite/osworld_apps.py` (CSS/HTML rendering) and
    `core/rl_env.py` (`_default_boxes_for_seed`) to guarantee exact pixel-box sync
    and anti-coordinate-memorization across seeds (and OOD layout splits for seed >= 200).
    """
    rng = random.Random(f"layout:{seed_id}:{seed}")
    if seed >= 200:
        layout_family = "ood_banner_sidebar"
    else:
        layout_family = rng.choice(["split_standard", "split_compact", "split_wide"])

    topbar_h = rng.choice([24, 28, 32, 36])
    pad_x = rng.choice([8, 12, 16, 20, 24])
    pad_y = rng.choice([8, 12, 16, 20])
    win_gap = rng.choice([8, 12, 16, 20])
    win_title_h = rng.choice([28, 30, 32, 34])
    menubar_h = rng.choice([26, 28, 30])
    body_pad = rng.choice([8, 10, 12, 14])
    if layout_family == "ood_banner_sidebar":
        banner_h = rng.choice([32, 38, 44])
    else:
        banner_h = rng.choice([0, 22, 28, 36])

    lo, hi = split_range
    split_ratio = round(rng.uniform(lo, hi), 3)
    usable_w = 1440 - 2 * pad_x - win_gap
    left_w = int(round(usable_w * split_ratio))
    right_w = usable_w - left_w

    win_top = topbar_h + pad_y
    win_h = 900 - topbar_h - 2 * pad_y
    left_x = pad_x
    right_x = pad_x + left_w + win_gap
    single_w = 1440 - 2 * pad_x

    dialog_dx = rng.choice([-72, -36, 0, 36, 72])
    dialog_top = rng.choice([76, 94, 112, 130, 148])

    return {
        "layout_family": layout_family,
        "topbar_h": topbar_h,
        "pad_x": pad_x,
        "pad_y": pad_y,
        "win_gap": win_gap,
        "win_title_h": win_title_h,
        "menubar_h": menubar_h,
        "body_pad": body_pad,
        "banner_h": banner_h,
        "split_ratio": split_ratio,
        "left_x": left_x,
        "left_w": left_w,
        "right_x": right_x,
        "right_w": right_w,
        "win_top": win_top,
        "win_h": win_h,
        "single_w": single_w,
        "dialog_dx": dialog_dx,
        "dialog_top": dialog_top,
    }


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
