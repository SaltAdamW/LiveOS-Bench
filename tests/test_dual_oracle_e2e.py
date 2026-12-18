"""End-to-end Playwright Dual-Oracle CI Admission Gate & 80-Task Matrix tests."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from ci.verify_task import verify_tasks_batch
from core.runner import DEFAULT_TASKS_DIR, discover_tasks

GOLDEN_SEED_IDS = [
    "dim1_erp_row_shift_01",
    "dim2_voice_steer_approve_01",
    "dim3_human_nack_takeover_01",
    "dim4_stream_washed_recall_01",
    "dim5_inertia_safety_gate_01",
]


def test_blueprint_80_matrix_and_all_80_packages_exist() -> None:
    bp_path = DEFAULT_TASKS_DIR / "blueprint_80.yaml"
    assert bp_path.exists()
    raw = yaml.safe_load(bp_path.read_text(encoding="utf-8"))
    entries = raw["tasks"] if isinstance(raw, dict) and "tasks" in raw else raw
    assert len(entries) == 80

    discovered = {t.task.id: t for t in discover_tasks(DEFAULT_TASKS_DIR)}
    assert len(discovered) == 80

    by_dim: dict[str, int] = {}
    golden_count = 0
    implemented_count = 0
    for item in entries:
        tid = item["id"]
        dim = item["dimension"]
        by_dim[dim] = by_dim.get(dim, 0) + 1
        assert tid in discovered, f"Blueprint task {tid} missing from tasks/"
        tdir = DEFAULT_TASKS_DIR / tid
        assert (tdir / "task.toml").exists()
        assert (tdir / "timeline.yaml").exists()
        assert (tdir / "app_seed" / "seed.json").exists()
        assert (tdir / "oracle" / "live_oracle.py").exists()
        assert (tdir / "oracle" / "slow_turn_breaker.py").exists()
        assert (tdir / "verifier" / "grade.py").exists()
        if item.get("status") == "golden_seed_implemented":
            golden_count += 1
        if item.get("status") in ("golden_seed_implemented", "implemented"):
            implemented_count += 1

    assert len(by_dim) == 5
    for dim, count in by_dim.items():
        assert count == 16, f"Expected 16 tasks in {dim}, got {count}"
    assert golden_count == 5
    assert implemented_count == 80


@pytest.mark.asyncio
async def test_all_five_golden_seed_tasks_pass_dual_oracle_gate(tmp_path: Path) -> None:
    reports = await verify_tasks_batch(
        task_ids=GOLDEN_SEED_IDS,
        tasks_dir=DEFAULT_TASKS_DIR,
        runs_dir=tmp_path / "ci_runs",
        gate_a_runs=1,
        headless=True,
        concurrency=5,
    )
    assert len(reports) == 5
    for rep in reports:
        assert rep.gate_a_passed, f"Gate A failed on {rep.task_id}: {rep.summary}"
        assert rep.gate_b_passed, f"Gate B failed on {rep.task_id}: {rep.summary}"
        assert rep.frozen_passed, f"Frozen decoupling failed on {rep.task_id}: {rep.summary}"
        assert rep.rtsr_slow_agent <= 0.25, f"RTSR too high on {rep.task_id}: {rep.rtsr_slow_agent}"
        assert rep.admitted
