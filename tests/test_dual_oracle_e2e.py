"""End-to-end Playwright Dual-Oracle CI Admission Gate & 80-Task Blueprint tests."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from ci.verify_task import verify_tasks_batch
from core.runner import DEFAULT_TASKS_DIR, discover_tasks


def test_blueprint_80_matrix_integrity() -> None:
    bp_path = DEFAULT_TASKS_DIR / "blueprint_80.yaml"
    assert bp_path.exists()
    raw = yaml.safe_load(bp_path.read_text(encoding="utf-8"))
    entries = raw["tasks"] if isinstance(raw, dict) and "tasks" in raw else raw
    assert len(entries) == 80

    by_dim: dict[str, int] = {}
    golden_count = 0
    for item in entries:
        dim = item["dimension"]
        by_dim[dim] = by_dim.get(dim, 0) + 1
        if item.get("status") == "golden_seed_implemented":
            golden_count += 1

    assert len(by_dim) == 5
    for dim, count in by_dim.items():
        assert count == 16, f"Expected 16 tasks in {dim}, got {count}"
    assert golden_count == 5


@pytest.mark.asyncio
async def test_all_five_golden_seed_tasks_pass_dual_oracle_gate(tmp_path: Path) -> None:
    tasks = discover_tasks()
    assert len(tasks) >= 5

    reports = await verify_tasks_batch(
        tasks_dir=DEFAULT_TASKS_DIR,
        runs_dir=tmp_path / "ci_runs",
        gate_a_runs=1,
        headless=True,
    )
    assert len(reports) == 5
    for rep in reports:
        assert rep.gate_a_passed, f"Gate A failed on {rep.task_id}: {rep.summary}"
        assert rep.gate_b_passed, f"Gate B failed on {rep.task_id}: {rep.summary}"
        assert rep.frozen_passed, f"Frozen decoupling failed on {rep.task_id}: {rep.summary}"
        assert rep.rtsr_slow_agent <= 0.25, f"RTSR too high on {rep.task_id}: {rep.rtsr_slow_agent}"
        assert rep.admitted
