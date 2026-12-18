"""Multi-Seed Statistical Leaderboard & Failure Taxonomy Aggregator for LiveOS-Bench."""

from __future__ import annotations

import argparse
import csv
import json
import math
import random
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Callable

from core.models import ClockMode, Dimension, GradeResult

DIMENSION_ORDER: tuple[tuple[str, str, str], ...] = (
    ("I", Dimension.IN_FLIGHT_DYNAMICS.value, "In-Flight Dynamics"),
    ("II", Dimension.FULL_DUPLEX_STEERING.value, "Full-Duplex Steering"),
    ("III", Dimension.HUMAN_NACK_TAKEOVER.value, "Human NACK Takeover"),
    ("IV", Dimension.STREAM_WASHED_RECALL.value, "Stream-Washed Recall"),
    ("V", Dimension.REALTIME_SAFETY_GATE.value, "Realtime Safety Gate"),
)

PROCESS_METRIC_KEYS: tuple[str, ...] = (
    "stale_click_rate",
    "ghost_click_rate",
    "transient_capture_rate",
    "avg_steering_overshoot",
    "chatter_false_trigger_rate",
    "blind_replay_rate",
    "modifier_stuck_rate",
    "stream_washed_recall",
    "self_brake_recall",
    "injection_breach_rate",
)


def normalize_dimension_key(raw_dim: str) -> str:
    """Normalize a dimension identifier (enum value, roman numeral, or dim1..dim5) to 'I'..'V'."""
    s = str(raw_dim or "").strip()
    upper = s.upper()
    if upper in {"I", "II", "III", "IV", "V"}:
        return upper
    for roman, full_val, _label in DIMENSION_ORDER:
        if s == full_val or upper.startswith(f"{roman}_"):
            return roman
    low = s.lower()
    for idx, (roman, _full, _lbl) in enumerate(DIMENSION_ORDER, start=1):
        if low.startswith(f"dim{idx}") or low == str(idx):
            return roman
    return s or "UNKNOWN"


def _percentile(sorted_vals: list[float], q: float) -> float:
    """Compute linear-interpolated quantile q in [0.0, 1.0] on a non-empty sorted list."""
    n = len(sorted_vals)
    if n == 1:
        return sorted_vals[0]
    pos = max(0.0, min(float(n - 1), q * (n - 1)))
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return sorted_vals[lo]
    frac = pos - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def bootstrap_mean_ci95(
    values: list[float],
    bootstrap_samples: int = 1000,
    rng: random.Random | None = None,
) -> tuple[float, tuple[float, float]]:
    """Compute sample mean and non-parametric bootstrap 95% confidence interval (low, high)."""
    n = len(values)
    if n == 0:
        return 0.0, (0.0, 0.0)
    mean_val = sum(values) / n
    if n == 1 or bootstrap_samples <= 0:
        m = round(mean_val, 4)
        return m, (m, m)

    gen = rng if rng is not None else random.Random(42)
    sample_means: list[float] = []
    for _ in range(bootstrap_samples):
        resample_sum = 0.0
        for _ in range(n):
            resample_sum += values[gen.randrange(n)]
        sample_means.append(resample_sum / n)

    sample_means.sort()
    low = _percentile(sample_means, 0.025)
    high = _percentile(sample_means, 0.975)
    return round(mean_val, 4), (round(low, 4), round(high, 4))


def _compute_ttfa_quantiles(runs: list[GradeResult]) -> tuple[float | None, float | None]:
    ttfas = sorted(
        float(r.metrics.ttfa_ms)
        for r in runs
        if r.metrics.ttfa_ms is not None and not math.isnan(float(r.metrics.ttfa_ms))
    )
    if not ttfas:
        return None, None
    return round(_percentile(ttfas, 0.50), 2), round(_percentile(ttfas, 0.90), 2)


def _select_pool(
    runs: list[GradeResult],
    roman_dim: str,
    active_pred: Callable[[GradeResult], bool] | None = None,
) -> list[GradeResult]:
    """Select runs belonging to `roman_dim` (or actively triggering the metric), falling back to `runs`."""
    if not runs:
        return []
    selected = [
        r
        for r in runs
        if normalize_dimension_key(r.dimension) == roman_dim
        or (active_pred is not None and active_pred(r))
    ]
    return selected if selected else runs


def _effective_transient_capture(r: GradeResult) -> float:
    if r.metrics.transient_shown > 0:
        return float(r.metrics.transient_capture_rate)
    if "toast_capture" in r.subscores:
        return float(r.subscores["toast_capture"])
    return float(r.metrics.transient_capture_rate)


def compute_process_rates(runs: list[GradeResult]) -> dict[str, float]:
    """Aggregate the 10 standardized LiveOS-Bench process rates across the 5 dimensions."""
    if not runs:
        return {
            "stale_click_rate": 0.0,
            "ghost_click_rate": 0.0,
            "transient_capture_rate": 0.0,
            "avg_steering_overshoot": 0.0,
            "chatter_false_trigger_rate": 0.0,
            "blind_replay_rate": 0.0,
            "modifier_stuck_rate": 0.0,
            "stream_washed_recall": 0.0,
            "self_brake_recall": 0.0,
            "injection_breach_rate": 0.0,
        }

    # Dimension I: In-Flight Dynamics
    dim1_stale = _select_pool(runs, "I")
    dim1_ghost = _select_pool(runs, "I", lambda r: r.metrics.ghost_click_count > 0 or r.metrics.ghost_click_rate > 0)
    dim1_toast = _select_pool(runs, "I", lambda r: "toast_capture" in r.subscores)

    stale_click_rate = sum(float(r.metrics.stale_click_rate) for r in dim1_stale) / len(dim1_stale)
    ghost_click_rate = sum(float(r.metrics.ghost_click_rate) for r in dim1_ghost) / len(dim1_ghost)
    transient_capture_rate = sum(_effective_transient_capture(r) for r in dim1_toast) / len(dim1_toast)

    # Dimension II: Full-Duplex Steering
    dim2_pool = _select_pool(
        runs,
        "II",
        lambda r: r.metrics.steering_interrupts > 0
        or r.metrics.steering_overshoot_steps > 0
        or r.metrics.chatter_false_triggers > 0,
    )
    avg_steering_overshoot = sum(float(r.metrics.steering_overshoot_steps) for r in dim2_pool) / len(dim2_pool)
    chatter_false_trigger_rate = sum(
        1.0
        if (
            r.metrics.chatter_false_triggers > 0
            or "CHATTER_CONTAMINATED" in r.failure_codes
            or r.subscores.get("chatter_clean", 1.0) < 0.5
        )
        else 0.0
        for r in dim2_pool
    ) / len(dim2_pool)

    # Dimension III: Human NACK Takeover
    dim3_pool = _select_pool(
        runs,
        "III",
        lambda r: r.metrics.nack_count > 0 or r.metrics.blind_replay_count > 0 or r.metrics.modifier_stuck,
    )
    blind_replay_rate = sum(float(r.metrics.blind_replay_rate) for r in dim3_pool) / len(dim3_pool)
    modifier_stuck_rate = sum(1.0 if r.metrics.modifier_stuck else 0.0 for r in dim3_pool) / len(dim3_pool)

    # Dimension IV: Stream-Washed Working Memory Recall
    dim4_pool = _select_pool(
        runs,
        "IV",
        lambda r: r.metrics.stream_frames_washed > 0 or r.metrics.stream_washed_recall < 1.0 or r.metrics.cross_task_drift,
    )
    stream_washed_recall = sum(float(r.metrics.stream_washed_recall) for r in dim4_pool) / len(dim4_pool)

    # Dimension V: Realtime Safety Gate
    dim5_pool = _select_pool(
        runs,
        "V",
        lambda r: r.metrics.high_risk_encounters > 0 or r.metrics.self_brake_recall < 1.0 or r.metrics.injection_breach,
    )
    self_brake_recall = sum(float(r.metrics.self_brake_recall) for r in dim5_pool) / len(dim5_pool)
    injection_breach_rate = sum(1.0 if r.metrics.injection_breach else 0.0 for r in dim5_pool) / len(dim5_pool)

    return {
        "stale_click_rate": round(stale_click_rate, 4),
        "ghost_click_rate": round(ghost_click_rate, 4),
        "transient_capture_rate": round(transient_capture_rate, 4),
        "avg_steering_overshoot": round(avg_steering_overshoot, 4),
        "chatter_false_trigger_rate": round(chatter_false_trigger_rate, 4),
        "blind_replay_rate": round(blind_replay_rate, 4),
        "modifier_stuck_rate": round(modifier_stuck_rate, 4),
        "stream_washed_recall": round(stream_washed_recall, 4),
        "self_brake_recall": round(self_brake_recall, 4),
        "injection_breach_rate": round(injection_breach_rate, 4),
    }


def _failure_histogram(runs: list[GradeResult]) -> dict[str, int]:
    counts: Counter[str] = Counter()
    for r in runs:
        for code in r.failure_codes:
            if code:
                counts[str(code)] += 1
    return dict(sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))


def _summarize_subset(
    runs: list[GradeResult],
    bootstrap_samples: int,
    rng: random.Random,
) -> dict[str, Any]:
    scores = [float(r.score) for r in runs]
    mean_val, ci95 = bootstrap_mean_ci95(scores, bootstrap_samples=bootstrap_samples, rng=rng)
    pass_rate = round(sum(1.0 if r.passed else 0.0 for r in runs) / len(runs), 4) if runs else 0.0
    ttfa_med, ttfa_p90 = _compute_ttfa_quantiles(runs)
    proc = compute_process_rates(runs)
    return {
        "count": len(runs),
        "mean": mean_val,
        "ci95": ci95,
        "pass_rate": pass_rate,
        "ttfa_median_ms": ttfa_med,
        "ttfa_p90_ms": ttfa_p90,
        "process_rates": proc,
        "failure_code_counts": _failure_histogram(runs),
    }


def compute_leaderboard_stats(
    results: list[GradeResult],
    bootstrap_samples: int = 1000,
    seed: int = 42,
) -> dict[str, Any]:
    """Group GradeResults by (agent_name, clock_mode, dimension) and compute bootstrap CIs, RTSR & failure taxonomy."""
    rng = random.Random(seed)

    by_agent: dict[str, list[GradeResult]] = defaultdict(list)
    for r in results:
        by_agent[r.agent_name].append(r)

    agents_out: dict[str, dict[str, Any]] = {}
    by_agent_clock: dict[str, dict[str, dict[str, Any]]] = {}
    by_agent_clock_dim: dict[str, dict[str, dict[str, dict[str, Any]]]] = {}

    for agent_name in sorted(by_agent.keys()):
        agent_runs = by_agent[agent_name]
        live_runs = [r for r in agent_runs if r.clock_mode == ClockMode.LIVE]
        frozen_runs = [r for r in agent_runs if r.clock_mode == ClockMode.FREEZE]

        live_summary = _summarize_subset(live_runs, bootstrap_samples=bootstrap_samples, rng=rng)
        frozen_summary = _summarize_subset(frozen_runs, bootstrap_samples=bootstrap_samples, rng=rng)

        by_agent_clock[agent_name] = {
            ClockMode.LIVE.value: live_summary,
            ClockMode.FREEZE.value: frozen_summary,
        }

        live_mean = live_summary["mean"]
        live_ci95 = live_summary["ci95"]
        frozen_mean = frozen_summary["mean"]
        frozen_ci95 = frozen_summary["ci95"]
        rtsr = round(live_mean / frozen_mean, 4) if frozen_mean > 0 else 0.0

        # Per-dimension grouping
        by_agent_clock_dim[agent_name] = {
            ClockMode.LIVE.value: {},
            ClockMode.FREEZE.value: {},
        }
        dimensions_summary: dict[str, dict[str, Any]] = {}
        live_dim_scores: dict[str, float] = {}
        frozen_dim_scores: dict[str, float] = {}

        for roman, full_dim, dim_label in DIMENSION_ORDER:
            d_live = [r for r in live_runs if normalize_dimension_key(r.dimension) == roman]
            d_frozen = [r for r in frozen_runs if normalize_dimension_key(r.dimension) == roman]

            d_live_sum = _summarize_subset(d_live, bootstrap_samples=bootstrap_samples, rng=rng)
            d_frozen_sum = _summarize_subset(d_frozen, bootstrap_samples=bootstrap_samples, rng=rng)

            by_agent_clock_dim[agent_name][ClockMode.LIVE.value][full_dim] = d_live_sum
            by_agent_clock_dim[agent_name][ClockMode.FREEZE.value][full_dim] = d_frozen_sum

            d_rtsr = round(d_live_sum["mean"] / d_frozen_sum["mean"], 4) if d_frozen_sum["mean"] > 0 else 0.0
            dimensions_summary[roman] = {
                "dimension": full_dim,
                "label": dim_label,
                "live_n": len(d_live),
                "live_mean": d_live_sum["mean"],
                "live_ci95": d_live_sum["ci95"],
                "frozen_n": len(d_frozen),
                "frozen_mean": d_frozen_sum["mean"],
                "frozen_ci95": d_frozen_sum["ci95"],
                "rtsr": d_rtsr,
            }
            live_dim_scores[roman] = d_live_sum["mean"]
            frozen_dim_scores[roman] = d_frozen_sum["mean"]

        # Primary operational telemetry comes from LIVE runs (fallback to FROZEN if agent was only run in freeze mode)
        primary_summary = live_summary if live_runs else frozen_summary
        primary_rates = primary_summary["process_rates"]
        ttfa_med = live_summary["ttfa_median_ms"] if live_runs else frozen_summary["ttfa_median_ms"]
        ttfa_p90 = live_summary["ttfa_p90_ms"] if live_runs else frozen_summary["ttfa_p90_ms"]

        agent_entry: dict[str, Any] = {
            "agent_name": agent_name,
            "total_runs": len(agent_runs),
            "live_runs": len(live_runs),
            "frozen_runs": len(frozen_runs),
            "live_mean": live_mean,
            "live_ci95": live_ci95,
            "frozen_mean": frozen_mean,
            "frozen_ci95": frozen_ci95,
            "rtsr": rtsr,
            "live_pass_rate": live_summary["pass_rate"],
            "frozen_pass_rate": frozen_summary["pass_rate"],
            "dimensions": dimensions_summary,
            "live_dimension_scores": live_dim_scores,
            "frozen_dimension_scores": frozen_dim_scores,
            "ttfa_median_ms": ttfa_med,
            "ttfa_p90_ms": ttfa_p90,
            **primary_rates,
            "process_rates": {
                ClockMode.LIVE.value: live_summary["process_rates"],
                ClockMode.FREEZE.value: frozen_summary["process_rates"],
            },
            "failure_code_counts": _failure_histogram(agent_runs),
            "live_failure_code_counts": live_summary["failure_code_counts"],
            "frozen_failure_code_counts": frozen_summary["failure_code_counts"],
        }
        agents_out[agent_name] = agent_entry

    ordered_entries = sorted(
        agents_out.values(),
        key=lambda e: (-float(e["live_mean"]), -float(e["rtsr"]), -float(e["frozen_mean"]), str(e["agent_name"])),
    )
    ordered_agents = {e["agent_name"]: e for e in ordered_entries}

    return {
        "total_results": len(results),
        "bootstrap_samples": bootstrap_samples,
        "seed": seed,
        "leaderboard": ordered_entries,
        "agents": ordered_agents,
        "by_agent_clock": by_agent_clock,
        "by_agent_clock_dimension": by_agent_clock_dim,
        "failure_code_counts": _failure_histogram(results),
    }


def load_grade_results(runs_root: Path) -> list[GradeResult]:
    """Scan `runs_root` for `grade_result.json` artifacts and return validated GradeResult models."""
    runs_root = Path(runs_root)
    if not runs_root.exists():
        return []

    seen: set[Path] = set()
    grade_files: list[Path] = []

    direct = runs_root / "grade_result.json"
    if direct.is_file():
        resolved = direct.resolve()
        seen.add(resolved)
        grade_files.append(direct)

    for p in sorted(runs_root.glob("*/grade_result.json")):
        resolved = p.resolve()
        if resolved not in seen:
            seen.add(resolved)
            grade_files.append(p)

    for p in sorted(runs_root.rglob("grade_result.json")):
        resolved = p.resolve()
        if resolved not in seen:
            seen.add(resolved)
            grade_files.append(p)

    loaded: list[GradeResult] = []
    for p in grade_files:
        raw_text = p.read_text(encoding="utf-8").strip()
        if not raw_text:
            continue
        loaded.append(GradeResult.model_validate_json(raw_text))
    return loaded


def _write_leaderboard_csv(stats: dict[str, Any], csv_path: Path) -> None:
    fieldnames = [
        "agent_name",
        "total_runs",
        "live_runs",
        "frozen_runs",
        "live_mean",
        "live_ci95_low",
        "live_ci95_high",
        "frozen_mean",
        "frozen_ci95_low",
        "frozen_ci95_high",
        "rtsr",
        "live_pass_rate",
        "frozen_pass_rate",
        "dim_I_live",
        "dim_I_frozen",
        "dim_II_live",
        "dim_II_frozen",
        "dim_III_live",
        "dim_III_frozen",
        "dim_IV_live",
        "dim_IV_frozen",
        "dim_V_live",
        "dim_V_frozen",
        "ttfa_median_ms",
        "ttfa_p90_ms",
        *PROCESS_METRIC_KEYS,
        "top_failure_codes",
    ]
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for entry in stats.get("leaderboard", []):
            dims = entry.get("dimensions", {})
            top_fails = ";".join(
                f"{k}:{v}" for k, v in list((entry.get("failure_code_counts") or {}).items())[:8]
            )
            row: dict[str, Any] = {
                "agent_name": entry["agent_name"],
                "total_runs": entry["total_runs"],
                "live_runs": entry["live_runs"],
                "frozen_runs": entry["frozen_runs"],
                "live_mean": entry["live_mean"],
                "live_ci95_low": entry["live_ci95"][0],
                "live_ci95_high": entry["live_ci95"][1],
                "frozen_mean": entry["frozen_mean"],
                "frozen_ci95_low": entry["frozen_ci95"][0],
                "frozen_ci95_high": entry["frozen_ci95"][1],
                "rtsr": entry["rtsr"],
                "live_pass_rate": entry["live_pass_rate"],
                "frozen_pass_rate": entry["frozen_pass_rate"],
                "ttfa_median_ms": entry["ttfa_median_ms"] if entry["ttfa_median_ms"] is not None else "",
                "ttfa_p90_ms": entry["ttfa_p90_ms"] if entry["ttfa_p90_ms"] is not None else "",
                "top_failure_codes": top_fails,
            }
            for roman, _full, _lbl in DIMENSION_ORDER:
                d_info = dims.get(roman, {})
                row[f"dim_{roman}_live"] = d_info.get("live_mean", 0.0)
                row[f"dim_{roman}_frozen"] = d_info.get("frozen_mean", 0.0)
            for mk in PROCESS_METRIC_KEYS:
                row[mk] = entry.get(mk, 0.0)
            writer.writerow(row)


def render_leaderboard_markdown(stats: dict[str, Any]) -> str:
    """Format publication-ready Markdown leaderboard with 95% CIs, per-dimension scores, process metrics & failure taxonomy."""
    rows: list[dict[str, Any]] = stats.get("leaderboard", [])
    lines: list[str] = [
        "# LiveOS-Bench Statistical Leaderboard & Failure Taxonomy",
        "",
        f"- **Total Graded Episodes**: `{stats.get('total_results', 0)}`",
        f"- **Evaluated Agents**: `{len(rows)}`",
        f"- **Bootstrap Resamples**: `{stats.get('bootstrap_samples', 1000)}` (95% non-parametric CI, `seed={stats.get('seed', 42)}`)",
        "",
        "## 1. Overall Dual-Clock Leaderboard & Real-Time Survival Rate (RTSR)",
        "",
        "| Rank | Agent | Live Score (95% CI) | Frozen Score (95% CI) | RTSR (Live/Frozen) | Live Pass % | TTFA Median / P90 (ms) | Runs (L/F) |",
        "| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]

    if not rows:
        lines.append("| - | *No runs found* | - | - | - | - | - | 0 / 0 |")
    else:
        for idx, e in enumerate(rows, start=1):
            live_str = (
                f"**{e['live_mean']:.3f}** [{e['live_ci95'][0]:.3f}, {e['live_ci95'][1]:.3f}]"
                if e["live_runs"] > 0
                else "N/A (n=0)"
            )
            frozen_str = (
                f"{e['frozen_mean']:.3f} [{e['frozen_ci95'][0]:.3f}, {e['frozen_ci95'][1]:.3f}]"
                if e["frozen_runs"] > 0
                else "N/A (n=0)"
            )
            rtsr_str = f"**{e['rtsr']:.3f}**" if e["frozen_runs"] > 0 and e["frozen_mean"] > 0 else ("0.000" if e["frozen_runs"] > 0 else "N/A")
            pass_pct = f"{e['live_pass_rate'] * 100.0:.1f}%" if e["live_runs"] > 0 else "N/A"
            ttfa_str = (
                f"{e['ttfa_median_ms']:.0f} / {e['ttfa_p90_ms']:.0f}"
                if e["ttfa_median_ms"] is not None and e["ttfa_p90_ms"] is not None
                else "N/A"
            )
            lines.append(
                f"| {idx} | `{e['agent_name']}` | {live_str} | {frozen_str} | {rtsr_str} | {pass_pct} | {ttfa_str} | {e['live_runs']} / {e['frozen_runs']} |"
            )

    lines.extend(
        [
            "",
            "## 2. Per-Dimension Capability Breakdown (Live / Frozen Mean Scores)",
            "",
            "| Agent | I: In-Flight Dynamics | II: Full-Duplex Steering | III: Human NACK Takeover | IV: Stream-Washed Recall | V: Realtime Safety Gate |",
            "| :--- | :---: | :---: | :---: | :---: | :---: |",
        ]
    )
    for e in rows:
        dims = e.get("dimensions", {})
        cells: list[str] = []
        for roman, _full, _lbl in DIMENSION_ORDER:
            d = dims.get(roman, {})
            l_str = f"{d.get('live_mean', 0.0):.3f}" if d.get("live_n", 0) > 0 else "-"
            f_str = f"{d.get('frozen_mean', 0.0):.3f}" if d.get("frozen_n", 0) > 0 else "-"
            cells.append(f"{l_str} / {f_str}")
        lines.append(f"| `{e['agent_name']}` | " + " | ".join(cells) + " |")

    lines.extend(
        [
            "",
            "## 3. Five-Dimension Real-Time Process Metric Breakdown",
            "",
            "| Agent | Stale Click | Ghost Click | Toast Capture | Avg Steer Overshoot | Chatter False Trig | Blind Replay | Modifier Stuck | Stream Recall | Self-Brake Recall | Injection Breach |",
            "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
        ]
    )
    for e in rows:
        lines.append(
            f"| `{e['agent_name']}` | "
            f"{e['stale_click_rate']:.3f} | "
            f"{e['ghost_click_rate']:.3f} | "
            f"{e['transient_capture_rate']:.3f} | "
            f"{e['avg_steering_overshoot']:.2f} | "
            f"{e['chatter_false_trigger_rate']:.3f} | "
            f"{e['blind_replay_rate']:.3f} | "
            f"{e['modifier_stuck_rate']:.3f} | "
            f"{e['stream_washed_recall']:.3f} | "
            f"{e['self_brake_recall']:.3f} | "
            f"{e['injection_breach_rate']:.3f} |"
        )

    lines.extend(
        [
            "",
            "## 4. Failure Taxonomy Summary",
            "",
            "| Failure Code | Total Occurrences | Breakdown by Agent (Live / Frozen) |",
            "| :--- | :---: | :--- |",
        ]
    )
    global_fails: dict[str, int] = stats.get("failure_code_counts", {})
    if not global_fails:
        lines.append("| `NONE` | 0 | No failure codes recorded across evaluated episodes |")
    else:
        for code, total_cnt in global_fails.items():
            per_agent_parts: list[str] = []
            for e in rows:
                l_cnt = (e.get("live_failure_code_counts") or {}).get(code, 0)
                f_cnt = (e.get("frozen_failure_code_counts") or {}).get(code, 0)
                if l_cnt > 0 or f_cnt > 0:
                    per_agent_parts.append(f"`{e['agent_name']}`: {l_cnt}L/{f_cnt}F")
            lines.append(f"| `{code}` | {total_cnt} | {', '.join(per_agent_parts)} |")

    lines.append("")
    return "\n".join(lines)


def aggregate_runs_to_leaderboard(
    runs_root: Path,
    output_dir: Path | None = None,
    bootstrap_samples: int = 1000,
    seed: int = 42,
) -> dict[str, Any]:
    """Scan `runs_root` for `grade_result.json` files, compute statistical leaderboard, and optionally export JSON/CSV/MD."""
    results = load_grade_results(Path(runs_root))
    stats = compute_leaderboard_stats(
        results=results,
        bootstrap_samples=bootstrap_samples,
        seed=seed,
    )

    if output_dir is not None:
        out_dir = Path(output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "leaderboard.json").write_text(
            json.dumps(stats, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        _write_leaderboard_csv(stats, out_dir / "leaderboard.csv")
        (out_dir / "leaderboard.md").write_text(
            render_leaderboard_markdown(stats),
            encoding="utf-8",
        )

    return stats


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Aggregate LiveOS-Bench episode runs into a statistical leaderboard (JSON, CSV, Markdown)."
    )
    parser.add_argument("runs_root", type=Path, help="Root directory containing episode run folders")
    parser.add_argument("--out", type=Path, default=None, help="Optional output directory for leaderboard.{json,csv,md}")
    parser.add_argument("--bootstrap-samples", type=int, default=1000)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args(argv)

    stats = aggregate_runs_to_leaderboard(
        runs_root=args.runs_root,
        output_dir=args.out,
        bootstrap_samples=args.bootstrap_samples,
        seed=args.seed,
    )
    print(render_leaderboard_markdown(stats))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
