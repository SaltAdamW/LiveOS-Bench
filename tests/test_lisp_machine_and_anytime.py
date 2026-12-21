"""Unit tests for the Lisp Machine Kernel and Anytime Time × Intelligence metrics."""

from __future__ import annotations

from core.anytime_metrics import (
    ProgressPoint,
    compute_anytime_metrics,
    compute_streaming_tax_table,
    integrate_step_auc,
)
from core.lisp_machine import (
    ConditionHookSpec,
    LispMachineKernel,
    MilestoneSpec,
    PenaltySpec,
    SExprEvaluator,
    WorldStateGraph,
)
from core.models import ClockMode, GradeResult


def test_world_state_graph_snapshot_restore_diff() -> None:
    g = WorldStateGraph({"vlc": {"playing": True, "time_sec": 1.2}})
    snap = g.snapshot()
    g.set_path("vlc.playing", False)
    g.set_path("vlc.time_sec", 4.5)
    g.merge_namespace("calc", {"active_sheet": "Sheet2"})

    diff = g.diff(snap)
    assert diff["vlc.playing"] == (True, False)
    assert diff["vlc.time_sec"] == (1.2, 4.5)
    assert diff["calc.active_sheet"] == (None, "Sheet2")

    g.restore(snap)
    assert g.get_path("vlc.playing") is True
    assert g.get_path("calc.active_sheet") is None


def test_sexpr_evaluator_logic_math_collections_spatial() -> None:
    g = WorldStateGraph(
        {
            "cursor": {"x": 100.0, "y": 100.0},
            "clock": {"real_ms": 1500.0, "virtual_ms": 1200.0},
            "ui": {
                "open_menus": ["Insert"],
                "boxes": {"btn": {"left": 110, "top": 90, "right": 160, "bottom": 120}},
            },
            "mail": {"pills": ["a@x.edu", "b@x.edu"], "note": "Which Sam?"},
        }
    )
    ev = SExprEvaluator()
    assert ev.eval(["and", ["==", 2, 2], ["between", 5, 1, 10], ["approx", 10.1, 10.0, 0.2]], g) is True
    assert ev.eval(["if", ["menu_open", "Insert"], ["+", 2, 3], 0], g) == 5.0
    assert ev.eval(["cursor_near", "btn", 15.0], g) is True
    assert ev.eval(["cursor_near", "btn", 5.0], g) is False
    assert ev.eval(["all_in", ["a@x.edu"], ["get", "mail.pills"]], g) is True
    assert ev.eval(["none_in", ["c@x.edu"], ["get", "mail.pills"]], g) is True
    assert ev.eval(["contains_any", ["get", "mail.note"], ["sam", "which"]], g) is True
    assert ev.eval(["elapsed_virtual_ms"], g) == 1200.0


def test_kernel_gate0_invariant_latch_and_hooks() -> None:
    g = WorldStateGraph({"vlc": {"playing": True, "time_sec": 3.5}, "agent": {"action_count": 0}})
    kernel = LispMachineKernel(
        graph=g,
        milestones=[
            MilestoneSpec(id="m1", weight=0.5, predicate=["==", ["get", "vlc.playing"], False]),
            MilestoneSpec(id="m2", weight=0.5, predicate=[">=", ["get", "vlc.time_sec"], 3.0]),
        ],
        penalties=[
            PenaltySpec(id="p1", penalty=0.2, when_sexpr=[">", ["get", "vlc.time_sec"], 5.0], failure_code="OVERSHOOT")
        ],
        hooks=[
            ConditionHookSpec(id="h1", when_sexpr=[">=", ["get", "vlc.time_sec"], 3.0], effects=[{"type": "cue"}])
        ],
    )
    # Hard Gate-0: zero actions -> strictly 0.0 progress even if predicate already holds
    r0 = kernel.tick()
    assert r0.progress == 0.0
    assert len(r0.fired_hooks) == 1

    # Once 1 action occurs, achieved milestone latches
    g.set_path("agent.action_count", 1)
    g.set_path("vlc.playing", False)
    r1 = kernel.tick()
    assert r1.progress == 1.0
    assert r1.delta_progress == 1.0

    # Latch preserves m1 even if toggled back
    g.set_path("vlc.playing", True)
    r2 = kernel.tick()
    assert r2.progress == 1.0
    assert len(r2.fired_hooks) == 0  # once=True

    # Penalty triggers cleanly
    g.set_path("vlc.time_sec", 6.0)
    r3 = kernel.tick()
    assert r3.step_penalty == 0.2
    assert "OVERSHOOT" in r3.failure_codes


def test_anytime_auc_and_two_tax_decomposition() -> None:
    # Step function: 0 until 10s, 0.5 at 10s..20s, 1.0 from 20s onward
    pts = [(0.0, 0.0), (10_000.0, 0.5), (20_000.0, 1.0)]
    auc_30 = integrate_step_auc(pts, 30_000.0)
    # Area = (10*0 + 10*0.5 + 10*1.0) / 30 = 15/30 = 0.5
    assert abs(auc_30 - 0.5) < 1e-4

    curve = [
        ProgressPoint(real_ts_ms=0.0, virtual_ts_ms=0.0, progress=0.0),
        ProgressPoint(real_ts_ms=10_000.0, virtual_ts_ms=2_000.0, progress=0.5),
        ProgressPoint(real_ts_ms=20_000.0, virtual_ts_ms=4_000.0, progress=1.0),
    ]
    am = compute_anytime_metrics(curve, budget_sec=60.0, total_hid_actions=5, end_real_ms=20_000.0)
    assert am.auc_30s == 0.5
    assert am.virtual_auc_60s > am.auc_60s
    assert abs(am.effective_iq_per_sec - 0.05) < 1e-4

    def _mk(agent: str, clock: ClockMode, score: float, auc60: float) -> GradeResult:
        return GradeResult(
            task_id="seed01__s0",
            dimension="stream_timing",
            clock_mode=clock,
            agent_name=agent,
            score=score,
            passed=score >= 0.99,
            anytime={"auc_60s": auc60, "auc_30s": auc60 * 0.8},
        )

    rep = compute_streaming_tax_table(
        [
            _mk("high_iq_200ms_oracle", ClockMode.LIVE, 1.0, 0.9),
            _mk("high_iq_200ms_oracle", ClockMode.FREEZE, 1.0, 0.9),
            _mk("high_iq_slow_vlm_sim", ClockMode.LIVE, 0.3, 0.2),
            _mk("high_iq_slow_vlm_sim", ClockMode.FREEZE, 0.95, 0.85),
            _mk("fast_low_iq_omni_sim", ClockMode.LIVE, 0.25, 0.2),
            _mk("fast_low_iq_omni_sim", ClockMode.FREEZE, 0.25, 0.2),
        ]
    )
    assert abs(rep.agents["high_iq_slow_vlm_sim"].latency_tax - 0.65) < 1e-4
    assert abs(rep.agents["high_iq_slow_vlm_sim"].intrinsic_iq_tax - 0.0) < 1e-4
    assert abs(rep.agents["fast_low_iq_omni_sim"].intrinsic_iq_tax - 0.70) < 1e-4
    assert abs(rep.agents["fast_low_iq_omni_sim"].latency_tax - 0.0) < 1e-4
