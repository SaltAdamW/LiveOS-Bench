"""Time × Intelligence (Anytime GUI AUC) & Two-Tax Decomposition for LiveOS-Bench v1.0.

Measures effective intelligence delivered per unit of physical wall-clock time:
    AUC@T = (1 / T) * integral_{0}^{T} P(t) dt

P(t) is the PENALTY-NET progress `net(t) = clamp(progress(t) - cumulative_penalty(t), 0, 1)`, so an
episode that ends with final score 0.0 (penalties wiped out all progress) can no longer collect a
high AUC from its gross milestone progress.

And decomposes total real-time loss into two orthogonal taxes:
- Latency / Desync Tax (reported both clamped and SIGNED, signed keeps the additive identity):
    signed_latency_tax(M) = S_Frozen(M) - S_Live(M)
    latency_tax(M)        = max(0, signed_latency_tax(M))         # legacy compatible field
- Intrinsic Streaming IQ Tax:
    Tax_IQ(M) = max(0, S_ref - S_Frozen(M))
  Additive identity (exact whenever S_Frozen(M) <= S_ref):
    S_ref - Tax_IQ - signed_latency_tax == S_Live

Every aggregate carries a deterministic 95% bootstrap CI (default 1000 resamples, seed 42) resampled over
distinct episode keys (task_id = seed_id x seed); `ci_reliable=False` is raised when n < 2.
"""

from __future__ import annotations

import random
from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, Field

from core.models import ClockMode, GradeResult


@dataclass
class ProgressPoint:
    """Single sample on an episode's objective milestone progress curve P(t)."""

    real_ts_ms: float
    virtual_ts_ms: float
    progress: float
    milestone_id: str | None = None
    # Accumulated failure penalty at this instant (same units as `progress`). Backward compatible: 0.0.
    cumulative_penalty: float = 0.0

    def net_score(self) -> float:
        """Penalty-net progress `max(0, min(1, progress - cumulative_penalty))` (the integrand of AUC)."""
        return max(0.0, min(1.0, float(self.progress) - float(self.cumulative_penalty)))

    def to_dict(self) -> dict[str, float]:
        return {
            "real_ts_ms": round(float(self.real_ts_ms), 2),
            "virtual_ts_ms": round(float(self.virtual_ts_ms), 2),
            "progress": round(max(0.0, min(1.0, float(self.progress))), 4),
            "cumulative_penalty": round(max(0.0, float(self.cumulative_penalty)), 4),
        }


class AnytimeMetrics(BaseModel):
    """Time × Intelligence metrics computed from an episode's progress curve P(t)."""

    final_progress: float = 0.0
    final_penalty: float = 0.0
    final_net_score: float = 0.0
    auc_basis: str = "net_of_penalty"
    auc_30s: float = 0.0
    auc_60s: float = 0.0
    auc_budget: float = 0.0
    virtual_auc_60s: float = 0.0
    effective_iq_per_sec: float = 0.0
    action_efficiency: float = 0.0
    grounding_miss_rate: float = 0.0
    grounding_attempts: int = 0
    grounding_misses: int = 0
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
    real_pts = [(p.real_ts_ms, p.net_score()) for p in curve]
    virt_pts = [(p.virtual_ts_ms, p.net_score()) for p in curve]

    final_p = round(max(0.0, min(1.0, curve[-1].progress)), 4) if curve else 0.0
    final_pen = round(max(0.0, float(curve[-1].cumulative_penalty)), 4) if curve else 0.0
    final_net = round(curve[-1].net_score(), 4) if curve else 0.0
    t_end_real = float(end_real_ms if end_real_ms is not None else (curve[-1].real_ts_ms if curve else 0.0))
    t_end_virt = float(end_virtual_ms if end_virtual_ms is not None else (curve[-1].virtual_ts_ms if curve else 0.0))

    if curve and t_end_real > curve[-1].real_ts_ms:
        real_pts.append((t_end_real, final_net))
    if curve and t_end_virt > curve[-1].virtual_ts_ms:
        virt_pts.append((t_end_virt, final_net))

    auc_30s = integrate_step_auc(real_pts, 30_000.0)
    auc_60s = integrate_step_auc(real_pts, 60_000.0)
    auc_budget = integrate_step_auc(real_pts, max(1000.0, budget_sec * 1000.0))
    virtual_auc_60s = integrate_step_auc(virt_pts, 60_000.0)

    eff_iq_s = round(final_net / max(1.0, t_end_real / 1000.0), 4)
    action_eff = round(final_net / max(1, total_hid_actions), 4)
    attempts = max(0, int(grounding_attempts))
    misses = max(0, min(int(grounding_misses), attempts))
    # NOTE: with zero attempts the per-episode rate is undefined; 0.0 here is only a placeholder.
    # Cross-episode aggregation MUST pool `grounding_misses / grounding_attempts` (see tax table).
    miss_rate = round(misses / attempts, 4) if attempts > 0 else 0.0

    return AnytimeMetrics(
        final_progress=final_p,
        final_penalty=final_pen,
        final_net_score=final_net,
        auc_30s=auc_30s,
        auc_60s=auc_60s,
        auc_budget=auc_budget,
        virtual_auc_60s=virtual_auc_60s,
        effective_iq_per_sec=eff_iq_s,
        action_efficiency=action_eff,
        grounding_miss_rate=miss_rate,
        grounding_attempts=attempts,
        grounding_misses=misses,
        early_commitment_count=int(early_commitment_count),
        stream_wash_forget=bool(stream_wash_forget),
        overshoot_ms_or_px=round(float(overshoot_ms_or_px), 2),
        clarification_asked=bool(clarification_asked),
        total_hid_actions=int(total_hid_actions),
        episode_end_real_ms=round(t_end_real, 2),
        episode_end_virtual_ms=round(t_end_virt, 2),
    )


DEFAULT_BOOTSTRAP_SAMPLES = 1000
DEFAULT_BOOTSTRAP_SEED = 42

CI = list[float]  # [lo, hi]


def bootstrap_mean_ci(
    values: list[float],
    n_boot: int = DEFAULT_BOOTSTRAP_SAMPLES,
    seed: int | str = DEFAULT_BOOTSTRAP_SEED,
    alpha: float = 0.05,
) -> CI | None:
    """Deterministic percentile-bootstrap CI of the mean. Returns None when `len(values) < 2`."""
    n = len(values)
    if n < 2:
        return None
    rng = random.Random(seed)
    means: list[float] = []
    for _ in range(max(1, int(n_boot))):
        means.append(sum(values[rng.randrange(n)] for _ in range(n)) / n)
    means.sort()
    b = len(means)
    lo = means[max(0, min(b - 1, int((alpha / 2.0) * b)))]
    hi = means[max(0, min(b - 1, int((1.0 - alpha / 2.0) * b) - 1))]
    return [round(lo, 4), round(hi, 4)]


class AgentTaxSummary(BaseModel):
    """Per-agent two-tax decomposition and Time x Intelligence summary (with 95% bootstrap CIs)."""

    agent_name: str
    n_live: int = 0
    n_frozen: int = 0
    n_episodes: int = 0  # distinct episode keys (task_id = seed_id x seed) over LIVE and FREEZE
    n_seeds: int = 0  # distinct seed mother-task ids
    n_paired: int = 0  # episode keys having BOTH a LIVE and a FREEZE run
    live_score: float = 0.0
    frozen_score: float = 0.0
    auc_30s_live: float = 0.0
    auc_60s_live: float = 0.0
    virtual_auc_60s_frozen: float = 0.0
    effective_iq_per_sec: float = 0.0
    latency_tax: float = 0.0  # legacy: max(0, frozen - live)
    signed_latency_tax: float = 0.0  # frozen - live, NOT clamped (additive decomposition)
    intrinsic_iq_tax: float = 0.0  # max(0, S_ref - frozen)
    signed_iq_tax: float = 0.0  # S_ref - frozen, NOT clamped
    additive_residual: float = 0.0  # S_ref - iq_tax - signed_latency_tax - live (0 unless frozen > S_ref)
    reference_score: float = 1.0
    has_frozen: bool = False
    has_live: bool = False
    rt_iq_retention: float = 0.0
    grounding_miss_rate: float = 0.0
    grounding_attempts_total: int | None = None  # None: legacy records without attempt counts
    grounding_misses_total: int | None = None
    early_commit_rate: float = 0.0
    stream_wash_forget_rate: float = 0.0
    frozen_ci: CI | None = None
    live_ci: CI | None = None
    signed_latency_tax_ci: CI | None = None
    auc_60s_ci: CI | None = None
    ci_reliable: bool = False
    bootstrap_samples: int = DEFAULT_BOOTSTRAP_SAMPLES
    bootstrap_seed: int = DEFAULT_BOOTSTRAP_SEED
    per_seed_live: dict[str, float] = Field(default_factory=dict)
    per_seed_frozen: dict[str, float] = Field(default_factory=dict)
    per_seed_auc60: dict[str, float] = Field(default_factory=dict)


class StreamingTaxReport(BaseModel):
    """Cross-agent two-tax decomposition table."""

    reference_offline_agent: str
    oracle_agent: str
    reference_source: Literal["fixed_external", "in_batch_agent"] = "fixed_external"
    reference_score: float = 1.0
    batch_max_bias: bool = False
    reference_note: str = ""
    oracle_in_batch: bool = False
    bootstrap_samples: int = DEFAULT_BOOTSTRAP_SAMPLES
    bootstrap_seed: int = DEFAULT_BOOTSTRAP_SEED
    agents: dict[str, AgentTaxSummary] = Field(default_factory=dict)


def _mean(vals: list[float]) -> float:
    return round(sum(vals) / len(vals), 4) if vals else 0.0


def _seed_of(task_id: str) -> str:
    return task_id.split("__")[0]


def _key_means(runs: list[GradeResult], fn: Any) -> dict[str, float]:
    """Collapse runs to one value per distinct episode key (cluster unit for bootstrap)."""
    acc: dict[str, list[float]] = defaultdict(list)
    for r in runs:
        acc[r.task_id].append(float(fn(r)))
    return {k: sum(v) / len(v) for k, v in acc.items()}


def compute_streaming_tax_table(
    results: list[GradeResult],
    reference_offline_agent: str = "high_iq_slow_vlm_sim",
    oracle_agent: str = "high_iq_200ms_oracle",
    reference_score: float | None = None,
    n_bootstrap: int = DEFAULT_BOOTSTRAP_SAMPLES,
    bootstrap_seed: int = DEFAULT_BOOTSTRAP_SEED,
) -> StreamingTaxReport:
    """Decompose real-time score loss into Latency Tax and Intrinsic Streaming IQ Tax with 95% CIs.

    Reference `S_ref`:
    - `reference_score` given: FIXED EXTERNAL upper bound (unbiased, same for every agent).
    - else the in-batch `reference_offline_agent` (or `oracle_agent`) FREEZE mean if present
      (`reference_source="in_batch_agent"`; `batch_max_bias=True` when that agent is the batch top
      scorer, whose IQ tax is then 0 by construction);
    - else the task score ceiling 1.0 (fixed external).
    """
    by_agent_live: dict[str, list[GradeResult]] = defaultdict(list)
    by_agent_frozen: dict[str, list[GradeResult]] = defaultdict(list)

    for r in results:
        if r.clock_mode == ClockMode.FREEZE:
            by_agent_frozen[r.agent_name].append(r)
        else:
            by_agent_live[r.agent_name].append(r)

    all_agents = sorted(set(by_agent_live.keys()) | set(by_agent_frozen.keys()))
    frozen_means = {a: _mean([float(r.score) for r in by_agent_frozen[a]]) for a in by_agent_frozen}

    ref_name = reference_offline_agent
    batch_bias = False
    if reference_score is not None:
        source: Literal["fixed_external", "in_batch_agent"] = "fixed_external"
        ref_frozen_score = round(float(reference_score), 4)
        note = f"S_ref = {ref_frozen_score:.4f}: fixed external reference upper bound (identical for all agents)."
    else:
        ref_runs_agent = (
            reference_offline_agent
            if by_agent_frozen.get(reference_offline_agent)
            else (oracle_agent if by_agent_frozen.get(oracle_agent) else None)
        )
        if ref_runs_agent is not None:
            source = "in_batch_agent"
            ref_name = ref_runs_agent
            ref_frozen_score = frozen_means[ref_runs_agent]
            batch_bias = ref_frozen_score >= max(frozen_means.values()) - 1e-9
            note = (
                f"S_ref = FREEZE mean of in-batch agent `{ref_runs_agent}` = {ref_frozen_score:.4f}."
                + (
                    " WARNING batch-max bias: the reference is the best agent of this batch, so its own "
                    "IQ tax is 0 by construction and other agents' IQ tax is relative to the batch, not absolute."
                    if batch_bias
                    else ""
                )
            )
        else:
            source = "fixed_external"
            ref_frozen_score = 1.0
            note = "S_ref = 1.0000: task score ceiling (fixed external reference; no in-batch reference agent found)."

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
        has_live, has_frozen = bool(live_runs), bool(frozen_runs)

        live_score = _mean([float(r.score) for r in live_runs])
        # Without FREEZE runs the tax is undefined: collapse to zero tax and flag `has_frozen=False`.
        frozen_score = _mean([float(r.score) for r in frozen_runs]) if has_frozen else live_score
        auc_30 = _mean([float(r.anytime.get("auc_30s", r.score)) for r in live_runs])
        auc_60 = _mean([float(r.anytime.get("auc_60s", r.score)) for r in live_runs])
        v_auc_60 = _mean([float(r.anytime.get("virtual_auc_60s", r.score)) for r in frozen_runs])
        eff_iq = _mean([float(r.anytime.get("effective_iq_per_sec", 0.0)) for r in live_runs])

        # Pooled grounding miss rate = sum(misses) / sum(attempts); episodes with no attempts do not dilute it.
        with_counts = [r for r in live_runs if "grounding_attempts" in r.anytime]
        if with_counts:
            att_total = sum(int(r.anytime.get("grounding_attempts", 0)) for r in with_counts)
            mis_total = sum(int(r.anytime.get("grounding_misses", 0)) for r in with_counts)
            g_miss = round(mis_total / att_total, 4) if att_total > 0 else 0.0
        else:
            att_total = mis_total = None
            rated = [float(r.anytime["grounding_miss_rate"]) for r in live_runs if "grounding_miss_rate" in r.anytime]
            g_miss = _mean(rated)  # legacy records only (per-episode mean)
        early_rate = _mean([1.0 if int(r.anytime.get("early_commitment_count", 0)) > 0 else 0.0 for r in live_runs])
        wash_rate = _mean([1.0 if bool(r.anytime.get("stream_wash_forget", False)) else 0.0 for r in live_runs])

        signed_latency = round(frozen_score - live_score, 4)
        latency_tax = round(max(0.0, signed_latency), 4)
        signed_iq = round(ref_frozen_score - frozen_score, 4)
        intrinsic_iq_tax = round(max(0.0, signed_iq), 4)
        residual = round(ref_frozen_score - intrinsic_iq_tax - signed_latency - live_score, 4)
        rt_retention = round(auc_60 / max(1e-6, oracle_auc60), 4) if oracle_auc60 > 0 else 0.0

        by_seed_live: dict[str, list[float]] = defaultdict(list)
        by_seed_auc60: dict[str, list[float]] = defaultdict(list)
        by_seed_frozen: dict[str, list[float]] = defaultdict(list)
        for r in live_runs:
            by_seed_live[_seed_of(r.task_id)].append(float(r.score))
            by_seed_auc60[_seed_of(r.task_id)].append(float(r.anytime.get("auc_60s", r.score)))
        for r in frozen_runs:
            by_seed_frozen[_seed_of(r.task_id)].append(float(r.score))

        # --- 95% bootstrap CIs (cluster = episode key, deterministic) ---
        live_km = _key_means(live_runs, lambda r: r.score)
        frozen_km = _key_means(frozen_runs, lambda r: r.score)
        auc_km = _key_means(live_runs, lambda r: r.anytime.get("auc_60s", r.score))
        paired_keys = sorted(set(live_km) & set(frozen_km))
        tax_vals = [frozen_km[k] - live_km[k] for k in paired_keys]

        def _ci(tag: str, vals: list[float]) -> CI | None:
            return bootstrap_mean_ci(vals, n_boot=n_bootstrap, seed=f"{bootstrap_seed}:{agent}:{tag}")

        frozen_ci = _ci("frozen", [frozen_km[k] for k in sorted(frozen_km)])
        live_ci = _ci("live", [live_km[k] for k in sorted(live_km)])
        tax_ci = _ci("signed_latency_tax", tax_vals)
        auc_ci = _ci("auc60", [auc_km[k] for k in sorted(auc_km)])
        all_keys = set(live_km) | set(frozen_km)

        summaries[agent] = AgentTaxSummary(
            agent_name=agent,
            n_live=len(live_runs),
            n_frozen=len(frozen_runs),
            n_episodes=len(all_keys),
            n_seeds=len({_seed_of(k) for k in all_keys}),
            n_paired=len(paired_keys),
            live_score=live_score,
            frozen_score=frozen_score,
            auc_30s_live=auc_30,
            auc_60s_live=auc_60,
            virtual_auc_60s_frozen=v_auc_60,
            effective_iq_per_sec=eff_iq,
            latency_tax=latency_tax,
            signed_latency_tax=signed_latency,
            intrinsic_iq_tax=intrinsic_iq_tax,
            signed_iq_tax=signed_iq,
            additive_residual=residual,
            reference_score=ref_frozen_score,
            has_frozen=has_frozen,
            has_live=has_live,
            rt_iq_retention=rt_retention,
            grounding_miss_rate=g_miss,
            grounding_attempts_total=att_total,
            grounding_misses_total=mis_total,
            early_commit_rate=early_rate,
            stream_wash_forget_rate=wash_rate,
            frozen_ci=frozen_ci,
            live_ci=live_ci,
            signed_latency_tax_ci=tax_ci,
            auc_60s_ci=auc_ci,
            ci_reliable=all(c is not None for c in (frozen_ci, live_ci, tax_ci, auc_ci)),
            bootstrap_samples=n_bootstrap,
            bootstrap_seed=bootstrap_seed,
            per_seed_live={k: _mean(v) for k, v in sorted(by_seed_live.items())},
            per_seed_frozen={k: _mean(v) for k, v in sorted(by_seed_frozen.items())},
            per_seed_auc60={k: _mean(v) for k, v in sorted(by_seed_auc60.items())},
        )

    return StreamingTaxReport(
        reference_offline_agent=ref_name,
        oracle_agent=oracle_agent,
        reference_source=source,
        reference_score=ref_frozen_score,
        batch_max_bias=batch_bias,
        reference_note=note,
        oracle_in_batch=bool(oracle_live_runs),
        bootstrap_samples=n_bootstrap,
        bootstrap_seed=bootstrap_seed,
        agents=summaries,
    )


def _fmt_ci(ci: CI | None, signed: bool = False) -> str:
    if ci is None:
        return "n/a"
    return f"[{ci[0]:+.3f}, {ci[1]:+.3f}]" if signed else f"[{ci[0]:.3f}, {ci[1]:.3f}]"


def render_streaming_tax_markdown(report: StreamingTaxReport, title: str | None = None) -> str:
    """Render the Time x Intelligence & Two-Tax table with 95% CIs, signed latency tax and sample sizes."""
    lines = [
        title or "# LiveOS-Bench v1.0: Time × Intelligence & Streaming Intelligence Tax",
        "",
        f"- Reference source: **{report.reference_source}** | S_ref = {report.reference_score:.3f}"
        + (f" | in-batch agent `{report.reference_offline_agent}`" if report.reference_source == "in_batch_agent" else "")
        + (" | **batch-max bias: yes**" if report.batch_max_bias else " | batch-max bias: no"),
        f"- {report.reference_note}",
        (
            f"- RT-IQ Ret = AUC@60s / oracle AUC@60s (oracle `{report.oracle_agent}`)"
            if report.oracle_in_batch
            else "- RT-IQ Ret = AUC@60s / 1.0 (no in-batch 200ms oracle; ideal-curve ceiling)"
        ),
        f"- CIs: 95% percentile bootstrap, {report.bootstrap_samples} resamples, seed {report.bootstrap_seed}, "
        "cluster = episode key (seed_id x seed); `n/a` = n < 2 (not statistically assessable).",
        "- AUC integrates the penalty-net score `max(0, progress - cumulative_penalty)`.",
        "- Decomposition: `S_ref - IQ Tax - Signed Latency Tax = Live` (exact when Frozen <= S_ref).",
        "",
        "| Agent | n (eps/seeds) | Frozen ↑ [95% CI] | Live ↑ [95% CI] | Intrinsic IQ Tax ↓ | Signed Latency Tax [95% CI] | "
        "AUC@30s ↑ | AUC@60s ↑ [95% CI] | Eff IQ/s ↑ | RT-IQ Ret ↑ | Grounding Miss ↓ |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for name, s in sorted(report.agents.items(), key=lambda kv: (-kv[1].auc_60s_live, -kv[1].live_score, kv[0])):
        if s.grounding_attempts_total == 0:
            gm = "n/a (0 attempts)"
        elif s.grounding_attempts_total is None:
            gm = f"{s.grounding_miss_rate:.3f} (legacy)"
        else:
            gm = f"{s.grounding_miss_rate:.3f} ({s.grounding_misses_total}/{s.grounding_attempts_total})"
        flag = "" if s.ci_reliable else " ⚠"
        tax = f"{s.signed_latency_tax:+.3f}" if (s.has_frozen and s.has_live) else "n/a (unpaired)"
        lines.append(
            f"| `{name}`{flag} | {s.n_episodes}/{s.n_seeds} | {s.frozen_score:.3f} {_fmt_ci(s.frozen_ci)} | "
            f"{s.live_score:.3f} {_fmt_ci(s.live_ci)} | {s.intrinsic_iq_tax:.3f} | "
            f"{tax} {_fmt_ci(s.signed_latency_tax_ci, signed=True)} | {s.auc_30s_live:.3f} | "
            f"{s.auc_60s_live:.3f} {_fmt_ci(s.auc_60s_ci)} | {s.effective_iq_per_sec:.3f} | "
            f"{s.rt_iq_retention:.3f} | {gm} |"
        )
    if any(not s.ci_reliable for s in report.agents.values()):
        lines.extend(["", "⚠ `ci_reliable=False` (n < 2 episodes): point estimates only, no significance claim."])
    lines.append("")
    return "\n".join(lines)
