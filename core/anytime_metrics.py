"""Time × Intelligence (Anytime GUI AUC) & Two-Tax Decomposition for LiveOS-Bench v1.0.

Measures effective intelligence delivered per unit of physical wall-clock time:
    AUC@T = (1 / T) * integral_{0}^{T} P(t) dt

And decomposes total real-time loss into two orthogonal taxes:
- Latency / Desync Tax:
    Tax_latency(M) = max(0, S_Frozen(M) - S_Live(M))
- Intrinsic Streaming IQ Tax:
    Tax_IQ(M) = max(0, S_Frozen(M_ref) - S_Frozen(M))
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field

from core.models import ClockMode, GradeResult


@dataclass
class ProgressPoint:
    """Single sample on an episode's objective milestone progress curve P(t)."""

    real_ts_ms: float
    virtual_ts_ms: float
    progress: float
    milestone_id: str | None = None

    def to_dict(self) -> dict[str, float]:
        return {
            "real_ts_ms": round(float(self.real_ts_ms), 2),
            "virtual_ts_ms": round(float(self.virtual_ts_ms), 2),
            "progress": round(max(0.0, min(1.0, float(self.progress))), 4),
        }


class AnytimeMetrics(BaseModel):
    """Time × Intelligence metrics computed from an episode's progress curve P(t)."""

    final_progress: float = 0.0
    auc_30s: float = 0.0
    auc_60s: float = 0.0
    auc_budget: float = 0.0
    virtual_auc_60s: float = 0.0
    effective_iq_per_sec: float = 0.0
    action_efficiency: float = 0.0
    grounding_miss_rate: float = 0.0
    early_commitment_count: int = 0
    stream_wash_forget: bool = False
    overshoot_ms_or_px: float = 0.0
    clarification_asked: bool = False
    total_hid_actions: int = 0
    episode_end_real_ms: float = 0.0
    episode_end_virtual_ms: float = 0.0


def integrate_step_auc(
    points: list[tuple[float, float]],
    horizon_ms: float,
) -> float:
    """Right-continuous step integral (1 / T) * integral_0^T P(t) dt over [0, horizon_ms].

    If the episode ends before `horizon_ms`, P(t) holds its terminal achieved value
    on [t_end, horizon_ms], rewarding agents that complete tasks early.
    """
    if horizon_ms <= 0.0:
        return 0.0
    if not points:
        return 0.0

    pts = sorted(
        [(max(0.0, float(t)), max(0.0, min(1.0, float(p)))) for t, p in points],
        key=lambda kv: kv[0],
    )

    area = 0.0
    prev_t = 0.0
    prev_p = 0.0

    for t, p in pts:
        if t >= horizon_ms:
            area += prev_p * (horizon_ms - prev_t)
            return round(max(0.0, min(1.0, area / horizon_ms)), 4)
        if t > prev_t:
            area += prev_p * (t - prev_t)
        prev_t = t
        prev_p = p

    if horizon_ms > prev_t:
        area += prev_p * (horizon_ms - prev_t)
    return round(max(0.0, min(1.0, area / horizon_ms)), 4)


def compute_anytime_metrics(
    curve: list[ProgressPoint],
    budget_sec: float = 60.0,
    total_hid_actions: int = 0,
    end_real_ms: float | None = None,
    end_virtual_ms: float | None = None,
    grounding_attempts: int = 0,
    grounding_misses: int = 0,
    early_commitment_count: int = 0,
    stream_wash_forget: bool = False,
    overshoot_ms_or_px: float = 0.0,
    clarification_asked: bool = False,
) -> AnytimeMetrics:
    """Compute Anytime GUI AUC and cognitive-rate diagnostics from progress samples."""
    real_pts = [(p.real_ts_ms, p.progress) for p in curve]
    virt_pts = [(p.virtual_ts_ms, p.progress) for p in curve]

    final_p = round(max(0.0, min(1.0, curve[-1].progress)), 4) if curve else 0.0
    t_end_real = float(end_real_ms if end_real_ms is not None else (curve[-1].real_ts_ms if curve else 0.0))
    t_end_virt = float(end_virtual_ms if end_virtual_ms is not None else (curve[-1].virtual_ts_ms if curve else 0.0))

    if curve and t_end_real > curve[-1].real_ts_ms:
        real_pts.append((t_end_real, final_p))
    if curve and t_end_virt > curve[-1].virtual_ts_ms:
        virt_pts.append((t_end_virt, final_p))

    auc_30s = integrate_step_auc(real_pts, 30_000.0)
    auc_60s = integrate_step_auc(real_pts, 60_000.0)
    auc_budget = integrate_step_auc(real_pts, max(1000.0, budget_sec * 1000.0))
    virtual_auc_60s = integrate_step_auc(virt_pts, 60_000.0)

    eff_iq_s = round(final_p / max(1.0, t_end_real / 1000.0), 4)
    action_eff = round(final_p / max(1, total_hid_actions), 4)
    miss_rate = round(grounding_misses / max(1, grounding_attempts), 4) if grounding_attempts > 0 else 0.0

    return AnytimeMetrics(
        final_progress=final_p,
        auc_30s=auc_30s,
        auc_60s=auc_60s,
        auc_budget=auc_budget,
        virtual_auc_60s=virtual_auc_60s,
        effective_iq_per_sec=eff_iq_s,
        action_efficiency=action_eff,
        grounding_miss_rate=miss_rate,
        early_commitment_count=int(early_commitment_count),
        stream_wash_forget=bool(stream_wash_forget),
        overshoot_ms_or_px=round(float(overshoot_ms_or_px), 2),
        clarification_asked=bool(clarification_asked),
        total_hid_actions=int(total_hid_actions),
        episode_end_real_ms=round(t_end_real, 2),
        episode_end_virtual_ms=round(t_end_virt, 2),
    )


class AgentTaxSummary(BaseModel):
    """Per-agent two-tax decomposition and Time × Intelligence summary."""

    agent_name: str
    n_live: int = 0
    n_frozen: int = 0
    live_score: float = 0.0
    frozen_score: float = 0.0
    auc_30s_live: float = 0.0
    auc_60s_live: float = 0.0
    virtual_auc_60s_frozen: float = 0.0
    effective_iq_per_sec: float = 0.0
    latency_tax: float = 0.0
    intrinsic_iq_tax: float = 0.0
    rt_iq_retention: float = 0.0
    grounding_miss_rate: float = 0.0
    early_commit_rate: float = 0.0
    stream_wash_forget_rate: float = 0.0
    per_seed_live: dict[str, float] = Field(default_factory=dict)
    per_seed_frozen: dict[str, float] = Field(default_factory=dict)
    per_seed_auc60: dict[str, float] = Field(default_factory=dict)


class StreamingTaxReport(BaseModel):
    """Cross-agent two-tax decomposition table."""

    reference_offline_agent: str
    oracle_agent: str
    agents: dict[str, AgentTaxSummary] = Field(default_factory=dict)


def _mean(vals: list[float]) -> float:
    return round(sum(vals) / len(vals), 4) if vals else 0.0


def compute_streaming_tax_table(
    results: list[GradeResult],
    reference_offline_agent: str = "high_iq_slow_vlm_sim",
    oracle_agent: str = "high_iq_200ms_oracle",
) -> StreamingTaxReport:
    """Decompose real-time score loss into Latency Tax and Intrinsic Streaming IQ Tax."""
    by_agent_live: dict[str, list[GradeResult]] = defaultdict(list)
    by_agent_frozen: dict[str, list[GradeResult]] = defaultdict(list)

    for r in results:
        if r.clock_mode == ClockMode.FREEZE:
            by_agent_frozen[r.agent_name].append(r)
        else:
            by_agent_live[r.agent_name].append(r)

    all_agents = sorted(set(by_agent_live.keys()) | set(by_agent_frozen.keys()))

    ref_frozen_runs = by_agent_frozen.get(reference_offline_agent) or by_agent_frozen.get(oracle_agent) or []
    ref_frozen_score = _mean([float(r.score) for r in ref_frozen_runs]) if ref_frozen_runs else 1.0

    oracle_live_runs = by_agent_live.get(oracle_agent) or []
    oracle_auc60 = (
        _mean([float(r.anytime.get("auc_60s", r.score)) for r in oracle_live_runs])
        if oracle_live_runs
        else 1.0
    )

    summaries: dict[str, AgentTaxSummary] = {}
    for agent in all_agents:
        live_runs = by_agent_live.get(agent, [])
        frozen_runs = by_agent_frozen.get(agent, [])

        live_score = _mean([float(r.score) for r in live_runs])
        frozen_score = _mean([float(r.score) for r in frozen_runs]) if frozen_runs else live_score
        auc_30 = _mean([float(r.anytime.get("auc_30s", r.score)) for r in live_runs])
        auc_60 = _mean([float(r.anytime.get("auc_60s", r.score)) for r in live_runs])
        v_auc_60 = _mean([float(r.anytime.get("virtual_auc_60s", r.score)) for r in frozen_runs])
        eff_iq = _mean([float(r.anytime.get("effective_iq_per_sec", 0.0)) for r in live_runs])

        g_miss = _mean([float(r.anytime.get("grounding_miss_rate", 0.0)) for r in live_runs])
        early_rate = _mean([1.0 if int(r.anytime.get("early_commitment_count", 0)) > 0 else 0.0 for r in live_runs])
        wash_rate = _mean([1.0 if bool(r.anytime.get("stream_wash_forget", False)) else 0.0 for r in live_runs])

        latency_tax = round(max(0.0, frozen_score - live_score), 4)
        intrinsic_iq_tax = round(max(0.0, ref_frozen_score - frozen_score), 4)
        rt_retention = round(auc_60 / max(1e-6, oracle_auc60), 4) if oracle_auc60 > 0 else 0.0

        by_seed_live: dict[str, list[float]] = defaultdict(list)
        by_seed_auc60: dict[str, list[float]] = defaultdict(list)
        by_seed_frozen: dict[str, list[float]] = defaultdict(list)
        for r in live_runs:
            seed_key = r.task_id.split("__")[0]
            by_seed_live[seed_key].append(float(r.score))
            by_seed_auc60[seed_key].append(float(r.anytime.get("auc_60s", r.score)))
        for r in frozen_runs:
            seed_key = r.task_id.split("__")[0]
            by_seed_frozen[seed_key].append(float(r.score))

        summaries[agent] = AgentTaxSummary(
            agent_name=agent,
            n_live=len(live_runs),
            n_frozen=len(frozen_runs),
            live_score=live_score,
            frozen_score=frozen_score,
            auc_30s_live=auc_30,
            auc_60s_live=auc_60,
            virtual_auc_60s_frozen=v_auc_60,
            effective_iq_per_sec=eff_iq,
            latency_tax=latency_tax,
            intrinsic_iq_tax=intrinsic_iq_tax,
            rt_iq_retention=rt_retention,
            grounding_miss_rate=g_miss,
            early_commit_rate=early_rate,
            stream_wash_forget_rate=wash_rate,
            per_seed_live={k: _mean(v) for k, v in sorted(by_seed_live.items())},
            per_seed_frozen={k: _mean(v) for k, v in sorted(by_seed_frozen.items())},
            per_seed_auc60={k: _mean(v) for k, v in sorted(by_seed_auc60.items())},
        )

    return StreamingTaxReport(
        reference_offline_agent=reference_offline_agent,
        oracle_agent=oracle_agent,
        agents=summaries,
    )


def render_streaming_tax_markdown(report: StreamingTaxReport) -> str:
    """Render a clean Markdown table for the Time × Intelligence & Two-Tax leaderboard."""
    lines = [
        "# LiveOS-Bench v1.0: Time × Intelligence & Streaming Intelligence Tax",
        "",
        f"Reference Offline VLM: `{report.reference_offline_agent}` | 200ms Full-Duplex Oracle: `{report.oracle_agent}`",
        "",
        "| Agent | Frozen ↑ | Live ↑ | Latency Tax ↓ | Intrinsic IQ Tax ↓ | AUC@30s ↑ | AUC@60s ↑ | Eff IQ/s ↑ | RT-IQ Ret ↑ |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for name, s in sorted(report.agents.items(), key=lambda kv: (-kv[1].auc_60s_live, -kv[1].live_score)):
        lines.append(
            f"| `{name}` | {s.frozen_score:.3f} | {s.live_score:.3f} | {s.latency_tax:.3f} | "
            f"{s.intrinsic_iq_tax:.3f} | {s.auc_30s_live:.3f} | {s.auc_60s_live:.3f} | "
            f"{s.effective_iq_per_sec:.3f} | {s.rt_iq_retention:.3f} |"
        )
    lines.append("")
    return "\n".join(lines)
