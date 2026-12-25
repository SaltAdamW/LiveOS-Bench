"""Single-source-of-truth, reproducible leaderboard generator for LiveOS-Bench.

Inputs: per-episode JSON / `checkpoint.jsonl` / `real_eval_results.json` files or directories.
Outputs (in `--out-dir`):
  - `leaderboard.md`             per-track Markdown tables (95% bootstrap CI, signed latency tax, n)
  - `episodes_sanitized.json`    one scrubbed record per episode (no raw model text / secrets)
  - `leaderboard_manifest.json`  SHA256 of every input & output, code git SHA, args, coverage, tables

Scientific rules enforced here:
  1. Infrastructure failures (`api_errors > 0 and total_hid_actions == 0`, `HARD_TIMEOUT`, `INFRA_*`)
     are `infra_failed` => N/A. They are EXCLUDED from means, never averaged in as 0.0.
  2. HTTP turn-based VLMs and real-time WebSocket streaming models are reported on SEPARATE tracks.
  3. Each model is checked against the full `seed_ids x seeds x (LIVE, FREEZE)` matrix; missing or
     infra-failed cells mark the model `INCOMPLETE`.
  4. Nothing is time-dependent: the same inputs + code give byte-identical outputs.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.anytime_metrics import (  # noqa: E402
    DEFAULT_BOOTSTRAP_SAMPLES,
    DEFAULT_BOOTSTRAP_SEED,
    compute_streaming_tax_table,
    render_streaming_tax_markdown,
)
from core.models import ClockMode, GradeResult  # noqa: E402

TRACK_HTTP = "http_turn_based_vlm"
TRACK_WS = "realtime_websocket_streaming"
TRACK_TITLES = {
    TRACK_HTTP: "HTTP Turn-Based VLM Track",
    TRACK_WS: "Real-Time WebSocket Streaming Track",
}
_WS_PROVIDERS = {"gemini_live", "websocket", "ws", "webrtc", "sglang_omni"}
_WS_NAME_RE = re.compile(r"(gemini[-_]?live|duplex|realtime|real-time|webrtc|sglang[-_]?omni)", re.I)
_SKIP_FILES = {"leaderboard_manifest.json", "episodes_sanitized.json"}
_SECRET_PATTERNS = [
    re.compile(r"AIza[0-9A-Za-z_\-]{20,}"),
    re.compile(r"sk-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]{12,}"),
    re.compile(r"(?i)([?&](?:key|api_key|apikey|token)=)[^&\s\"']+"),
]


# ---------------------------------------------------------------------------
# Loading & normalisation
# ---------------------------------------------------------------------------


@dataclass
class Episode:
    agent: str  # alias applied
    raw_agent: str
    task_id: str
    seed_id: str
    seed: int | None
    clock_mode: str
    provider: str
    track: str
    result: GradeResult
    api_errors: int
    total_hid_actions: int
    trace_errors: list[str] = field(default_factory=list)
    has_meta: bool = False
    steps_taken: int | None = None
    mean_api_latency_ms: float | None = None
    status: str = "valid"  # valid | infra_failed
    infra_reasons: list[str] = field(default_factory=list)
    source: str = ""

    @property
    def key(self) -> tuple[str, str, str]:
        return (self.agent, self.task_id, self.clock_mode)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def scrub(obj: Any) -> Any:
    """Recursively redact credential-looking substrings."""
    if isinstance(obj, str):
        out = obj
        for pat in _SECRET_PATTERNS:
            out = pat.sub(lambda m: (m.group(1) if m.lastindex else "") + "[REDACTED]", out)
        return out
    if isinstance(obj, list):
        return [scrub(x) for x in obj]
    if isinstance(obj, dict):
        return {k: scrub(v) for k, v in obj.items()}
    return obj


def _iter_input_files(paths: list[Path]) -> list[Path]:
    files: list[Path] = []
    for p in paths:
        if p.is_dir():
            for q in sorted(p.rglob("*")):
                if q.is_file() and q.suffix in (".json", ".jsonl") and q.name not in _SKIP_FILES:
                    files.append(q)
        elif p.is_file():
            files.append(p)
        else:
            raise FileNotFoundError(f"input not found: {p}")
    seen: set[Path] = set()
    uniq: list[Path] = []
    for f in files:
        rf = f.resolve()
        if rf not in seen:
            seen.add(rf)
            uniq.append(f)
    return uniq


def _raw_entries(path: Path) -> list[Any]:
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".jsonl":
        out: list[Any] = []
        for line in text.splitlines():
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
        return out
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return []
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for k in ("episodes", "results", "records"):
            if isinstance(data.get(k), list):
                return data[k]
        return [data]
    return []


def _split_entry(entry: Any) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """Return `(grade_result_dict, meta_dict)` or None if the entry is not an episode record."""
    if not isinstance(entry, dict):
        return None
    res = entry.get("result") if isinstance(entry.get("result"), dict) else entry
    needed = ("task_id", "clock_mode", "agent_name", "score")
    if not all(k in res for k in needed):
        return None
    meta = entry.get("meta") if isinstance(entry.get("meta"), dict) else {}
    return res, meta


def classify_track(provider: str, agent_name: str, model_id: str = "") -> str:
    if provider.lower() in _WS_PROVIDERS:
        return TRACK_WS
    if not provider and _WS_NAME_RE.search(f"{agent_name} {model_id}"):
        return TRACK_WS
    return TRACK_HTTP


def detect_infra_failure(
    api_errors: int, total_hid_actions: int, failure_codes: list[str], trace_errors: list[str]
) -> list[str]:
    reasons: list[str] = []
    if api_errors > 0 and total_hid_actions == 0:
        reasons.append(f"API_ERRORS_NO_ACTIONS(api_errors={api_errors})")
    blobs = [str(c) for c in failure_codes] + [str(e) for e in trace_errors]
    for b in blobs:
        up = b.upper()
        if "HARD_TIMEOUT" in up:
            reasons.append("HARD_TIMEOUT")
        if "INFRA_" in up:
            m = re.search(r"INFRA_[A-Z0-9_]+", up)
            reasons.append(m.group(0) if m else "INFRA_ERROR")
    return sorted(set(reasons))


def _resolve_alias(raw: str, alias_map: dict[str, Any]) -> tuple[str, str | None]:
    v = alias_map.get(raw)
    if isinstance(v, str) and v:
        return v, None
    if isinstance(v, dict):
        return str(v.get("name") or raw), (str(v["track"]) if v.get("track") else None)
    return raw, None


def load_episodes(paths: list[Path], alias_map: dict[str, Any] | None = None) -> tuple[list[Episode], dict[str, Any]]:
    """Load, normalise and de-duplicate episodes. Returns `(episodes, stats)`."""
    alias_map = alias_map or {}
    files = _iter_input_files(paths)
    episodes: dict[tuple[str, str, str], Episode] = {}
    n_seen = 0
    n_dupes = 0
    per_file: list[dict[str, Any]] = []
    for f in files:
        count = 0
        for entry in _raw_entries(f):
            sp = _split_entry(entry)
            if sp is None:
                continue
            res_d, meta = sp
            try:
                gr = GradeResult.model_validate(res_d)
            except Exception:
                continue
            count += 1
            n_seen += 1
            raw_agent = gr.agent_name
            alias, track_override = _resolve_alias(raw_agent, alias_map)
            if alias != raw_agent:
                gr = gr.model_copy(update={"agent_name": alias})
            anyt = gr.anytime or {}
            api_errors = int(meta.get("api_errors", anyt.get("api_errors", 0)) or 0)
            hid = int(anyt.get("total_hid_actions", meta.get("steps_taken", 0)) or 0)
            trace_errors = [str(t["error"]) for t in (meta.get("trace") or []) if isinstance(t, dict) and t.get("error")]
            provider = str(meta.get("provider", "") or "")
            track = track_override or classify_track(provider, raw_agent, str(meta.get("model_id", "") or ""))
            seed_id = gr.task_id.split("__")[0]
            seed_val: int | None = None
            m = re.search(r"__s(\d+)$", gr.task_id)
            if m:
                seed_val = int(m.group(1))
            elif meta.get("seed") is not None:
                seed_val = int(meta["seed"])
            reasons = detect_infra_failure(api_errors, hid, list(gr.failure_codes), trace_errors)
            ep = Episode(
                agent=alias,
                raw_agent=raw_agent,
                task_id=gr.task_id,
                seed_id=seed_id,
                seed=seed_val,
                clock_mode=gr.clock_mode.value,
                provider=provider,
                track=track,
                result=gr,
                api_errors=api_errors,
                total_hid_actions=hid,
                trace_errors=trace_errors,
                has_meta=bool(meta),
                steps_taken=meta.get("steps_taken"),
                mean_api_latency_ms=meta.get("mean_api_latency_ms", anyt.get("mean_api_latency_ms")),
                status="infra_failed" if reasons else "valid",
                infra_reasons=reasons,
                source=f.name,
            )
            prev = episodes.get(ep.key)
            if prev is not None:
                n_dupes += 1
                # Prefer the richer record (with meta); otherwise the later one wins (re-run).
                if prev.has_meta and not ep.has_meta:
                    continue
            episodes[ep.key] = ep
        per_file.append({"path": str(f), "n_records": count})
    ordered = sorted(episodes.values(), key=lambda e: (e.track, e.agent, e.seed_id, e.seed or 0, e.clock_mode))
    return ordered, {"files": per_file, "records_seen": n_seen, "duplicates_dropped": n_dupes}


# ---------------------------------------------------------------------------
# Completeness
# ---------------------------------------------------------------------------


def check_completeness(
    episodes: list[Episode], seed_ids: list[str], seeds: list[int]
) -> dict[str, dict[str, Any]]:
    """Per `(track, agent)` coverage over `seed_ids x seeds x (live, freeze)`."""
    by_model: dict[tuple[str, str], dict[tuple[str, int, str], Episode]] = defaultdict(dict)
    for e in episodes:
        if e.seed is None:
            continue
        by_model[(e.track, e.agent)][(e.seed_id, e.seed, e.clock_mode)] = e

    out: dict[str, dict[str, Any]] = {}
    for (track, agent), cells in sorted(by_model.items()):
        expected = [(sid, s, m) for sid in seed_ids for s in seeds for m in ("live", "freeze")]
        missing = [c for c in expected if c not in cells]
        infra = [c for c in expected if c in cells and cells[c].status == "infra_failed"]
        valid = [c for c in expected if c in cells and cells[c].status == "valid"]
        out[f"{track}::{agent}"] = {
            "track": track,
            "agent": agent,
            "expected_cells": len(expected),
            "valid_cells": len(valid),
            "infra_failed_cells": len(infra),
            "missing_cells": len(missing),
            "status": "COMPLETE" if not missing and not infra else "INCOMPLETE",
            "missing": [f"{sid}__s{s}:{m}" for sid, s, m in missing],
            "infra_failed": [f"{sid}__s{s}:{m}" for sid, s, m in infra],
        }
    return out


# ---------------------------------------------------------------------------
# Outputs
# ---------------------------------------------------------------------------


def sanitize_episode(e: Episode) -> dict[str, Any]:
    r = e.result
    rec: dict[str, Any] = {
        "agent": e.agent,
        "track": e.track,
        "task_id": e.task_id,
        "seed_id": e.seed_id,
        "seed": e.seed,
        "clock_mode": e.clock_mode,
        "status": e.status,
        "infra_reasons": e.infra_reasons,
        "score": None if e.status == "infra_failed" else r.score,
        "score_raw_recorded": r.score,
        "passed": None if e.status == "infra_failed" else r.passed,
        "failure_codes": list(r.failure_codes),
        "api_errors": e.api_errors,
        "total_hid_actions": e.total_hid_actions,
        "steps_taken": e.steps_taken,
        "mean_api_latency_ms": e.mean_api_latency_ms,
        "subscores": dict(r.subscores),
        "anytime": dict(r.anytime),
        "progress_curve": list(r.progress_curve),
        "auc_basis": "net_of_penalty"
        if (r.progress_curve and any("cumulative_penalty" in p for p in r.progress_curve))
        else "gross_legacy",
        "split_tag": split_tag_of(e),
        "explanation": r.explanation,
        "source_file": e.source,
    }
    return scrub(rec)


def _git(args: list[str]) -> str | None:
    try:
        out = subprocess.run(
            ["git", *args], cwd=REPO_ROOT, capture_output=True, text=True, timeout=10, check=True
        )
        return out.stdout.strip()
    except Exception:
        return None


def code_provenance() -> dict[str, Any]:
    sha = _git(["rev-parse", "HEAD"])
    dirty_out = _git(["status", "--porcelain", "--", "core", "scripts", "seeds"])
    files = {}
    for rel in ("core/anytime_metrics.py", "scripts/make_leaderboard.py"):
        p = REPO_ROOT / rel
        if p.exists():
            files[rel] = sha256_file(p)
    return {"git_sha": sha, "git_dirty_core_scripts_seeds": bool(dirty_out) if dirty_out is not None else None, "file_sha256": files}


def split_tag_of(e: Episode) -> str:
    """Explicit `split_tag` in the record wins; otherwise derive from the seed range (>=100 = procedural train)."""
    tag = e.result.anytime.get("split_tag") if isinstance(e.result.anytime, dict) else None
    if isinstance(tag, str) and tag:
        return tag
    if e.seed is None:
        return "unknown"
    return "in_dist" if e.seed < 100 else "rl_train_procedural"


def consistency_rows(episodes: list[Episode]) -> list[dict[str, Any]]:
    """Binary completion, partial score and pass@k / pass^k per (agent, clock mode) over VALID episodes.

    For each seed task, k = number of valid seeds; pass@k = any seed passed, pass^k = all seeds passed
    (tau-bench style consistency); both are averaged over seed tasks that have k >= 1 valid episodes.
    """
    groups: dict[tuple[str, str], dict[str, list[Episode]]] = defaultdict(lambda: defaultdict(list))
    for e in episodes:
        if e.status == "valid":
            groups[(e.agent, e.clock_mode)][e.seed_id].append(e)
    rows: list[dict[str, Any]] = []
    for (agent, mode), by_seed in sorted(groups.items()):
        all_eps = [x for lst in by_seed.values() for x in lst]
        passes = [bool(x.result.passed) for x in all_eps]
        pass_at_k = [1.0 if any(x.result.passed for x in lst) else 0.0 for lst in by_seed.values()]
        pass_pow_k = [1.0 if all(x.result.passed for x in lst) else 0.0 for lst in by_seed.values()]
        steps = [x.steps_taken for x in all_eps if x.steps_taken is not None]
        rows.append(
            {
                "agent": agent,
                "clock_mode": mode,
                "n": len(all_eps),
                "k_min": min(len(v) for v in by_seed.values()),
                "binary_completion": round(sum(passes) / len(passes), 4),
                "partial_score": round(sum(float(x.result.score) for x in all_eps) / len(all_eps), 4),
                "pass_at_k": round(sum(pass_at_k) / len(pass_at_k), 4),
                "pass_pow_k": round(sum(pass_pow_k) / len(pass_pow_k), 4),
                "mean_steps": round(sum(steps) / len(steps), 2) if steps else None,
            }
        )
    return rows


def _consistency_table(rows: list[dict[str, Any]]) -> list[str]:
    lines = [
        "### Binary Completion vs Partial Score & Consistency (valid episodes only)",
        "",
        "| Model | Mode | n | Binary completion | Partial score | pass@k | pass^k | k (min seeds/task) | Mean steps |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for r in rows:
        steps = "n/a" if r["mean_steps"] is None else f"{r['mean_steps']:.1f}"
        lines.append(
            f"| `{r['agent']}` | {r['clock_mode']} | {r['n']} | {r['binary_completion']:.3f} | "
            f"{r['partial_score']:.3f} | {r['pass_at_k']:.3f} | {r['pass_pow_k']:.3f} | {r['k_min']} | {steps} |"
        )
    lines.append("")
    return lines


def _coverage_table(cov: dict[str, dict[str, Any]], track: str) -> list[str]:
    rows = [c for c in cov.values() if c["track"] == track]
    lines = [
        "| Model | Status | Valid / Expected cells | Infra-failed (N/A) | Missing |",
        "| :--- | :---: | :---: | :---: | :---: |",
    ]
    for c in rows:
        lines.append(
            f"| `{c['agent']}` | {'**INCOMPLETE**' if c['status'] != 'COMPLETE' else 'COMPLETE'} | "
            f"{c['valid_cells']} / {c['expected_cells']} | {c['infra_failed_cells']} | {c['missing_cells']} |"
        )
    return lines


def build_leaderboard(
    inputs: list[Path],
    out_dir: Path,
    alias_map: dict[str, Any] | None = None,
    seed_ids: list[str] | None = None,
    seeds: list[int] | None = None,
    reference_score: float | None = 1.0,
    reference_agent: str | None = None,
    n_bootstrap: int = DEFAULT_BOOTSTRAP_SAMPLES,
    bootstrap_seed: int = DEFAULT_BOOTSTRAP_SEED,
    alias_map_path: Path | None = None,
) -> dict[str, Any]:
    from seeds.catalog import ALL_SEEDS

    episodes, load_stats = load_episodes(inputs, alias_map)
    exp_seed_ids = seed_ids or [s.seed_id for s in ALL_SEEDS]
    exp_seeds = seeds or sorted({e.seed for e in episodes if e.seed is not None}) or [0]

    cov = check_completeness(episodes, exp_seed_ids, exp_seeds)

    out_dir.mkdir(parents=True, exist_ok=True)
    md_lines = [
        "# LiveOS-Bench Leaderboard (reproducible; generated by `scripts/make_leaderboard.py`)",
        "",
        f"- Expected matrix: {len(exp_seed_ids)} seed tasks x seeds {exp_seeds} x (LIVE, FREEZE) per model.",
        "- Infrastructure failures (API errors with zero actions, HARD_TIMEOUT, INFRA_*) are `N/A` and excluded "
        "from every mean (never counted as 0.0).",
        "- HTTP turn-based VLMs and real-time WebSocket streaming models are NOT comparable and are ranked on separate tracks.",
        "",
    ]
    track_summaries: dict[str, Any] = {}
    n_infra = sum(1 for e in episodes if e.status == "infra_failed")
    for track in (TRACK_HTTP, TRACK_WS):
        t_eps = [e for e in episodes if e.track == track]
        if not t_eps:
            continue
        valid = [e.result for e in t_eps if e.status == "valid"]
        report = compute_streaming_tax_table(
            valid,
            reference_offline_agent=reference_agent or "high_iq_slow_vlm_sim",
            oracle_agent="high_iq_200ms_oracle",
            reference_score=None if reference_agent else reference_score,
            n_bootstrap=n_bootstrap,
            bootstrap_seed=bootstrap_seed,
        )
        # Agents that are entirely infra-failed still appear (as N/A) via the coverage table.
        # Re-label alias names are already applied on GradeResult copies below.
        md_lines.append(render_streaming_tax_markdown(report, title=f"## {TRACK_TITLES[track]}"))
        cons = consistency_rows(t_eps)
        md_lines.extend(_consistency_table(cons))
        md_lines.append("### Coverage & Infrastructure Failures")
        md_lines.append("")
        md_lines.extend(_coverage_table(cov, track))
        md_lines.append("")
        agents_all = sorted({e.agent for e in t_eps})
        na_agents = [a for a in agents_all if a not in report.agents]
        if na_agents:
            md_lines.append("Models with no valid episode (all `N/A`): " + ", ".join(f"`{a}`" for a in na_agents))
            md_lines.append("")
        track_summaries[track] = {
            "title": TRACK_TITLES[track],
            "n_episodes": len(t_eps),
            "valid_episodes": len(valid),
            "infra_fail_count": sum(1 for e in t_eps if e.status == "infra_failed"),
            "report": report.model_dump(),
            "consistency": cons,
            "models_na": na_agents,
        }

    n_legacy = sum(
        1
        for e in episodes
        if e.status == "valid" and not any("cumulative_penalty" in p for p in e.result.progress_curve)
    )
    if n_legacy:
        md_lines.append(
            f"> Note: {n_legacy} valid episode(s) were recorded before penalty-net AUC (`progress_curve` has no "
            "`cumulative_penalty`); their AUC columns are GROSS-progress based (`auc_basis=gross_legacy` in "
            "`episodes_sanitized.json`) and can overstate episodes whose penalties zeroed the final score."
        )
        md_lines.append("")
    md_text = "\n".join(md_lines).rstrip() + "\n"
    md_path = out_dir / "leaderboard.md"
    ep_path = out_dir / "episodes_sanitized.json"
    man_path = out_dir / "leaderboard_manifest.json"
    md_path.write_text(md_text, encoding="utf-8")
    ep_path.write_text(
        json.dumps([sanitize_episode(e) for e in episodes], ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    per_file_n = {d["path"]: d["n_records"] for d in load_stats["files"]}
    manifest: dict[str, Any] = {
        "schema": "liveos-leaderboard-manifest/1",
        "code": code_provenance(),
        "inputs": [
            {"path": p, "sha256": sha256_file(Path(p)), "bytes": Path(p).stat().st_size, "n_records": n}
            for p, n in sorted(per_file_n.items())
        ],
        "alias_map": {
            "path": str(alias_map_path) if alias_map_path else None,
            "sha256": sha256_file(alias_map_path) if alias_map_path else None,
        },
        "params": {
            "seed_ids": exp_seed_ids,
            "seeds": exp_seeds,
            "reference_score": None if reference_agent else reference_score,
            "reference_agent": reference_agent,
            "bootstrap_samples": n_bootstrap,
            "bootstrap_seed": bootstrap_seed,
        },
        "counts": {
            "records_seen": load_stats["records_seen"],
            "duplicates_dropped": load_stats["duplicates_dropped"],
            "episodes": len(episodes),
            "valid_episodes": len(episodes) - n_infra,
            "infra_fail_count": n_infra,
            "split_tags": {t: sum(1 for e in episodes if split_tag_of(e) == t) for t in sorted({split_tag_of(e) for e in episodes})},
        },
        "completeness": cov,
        "tracks": track_summaries,
        "outputs": {
            "leaderboard.md": sha256_file(md_path),
            "episodes_sanitized.json": sha256_file(ep_path),
        },
    }
    man_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    manifest["_paths"] = {"markdown": str(md_path), "episodes": str(ep_path), "manifest": str(man_path)}
    return manifest


def build_parser(parser: argparse.ArgumentParser | None = None) -> argparse.ArgumentParser:
    p = parser or argparse.ArgumentParser(description="Reproducible LiveOS-Bench leaderboard generator")
    p.add_argument("inputs", nargs="+", type=Path, help="Episode JSON / checkpoint.jsonl files or directories")
    p.add_argument("--out-dir", type=Path, default=Path("results/leaderboard"))
    p.add_argument("--alias-map", type=Path, default=None, help="JSON {raw_agent_name: alias | {name, track}}")
    p.add_argument("--seed-ids", type=str, default="", help="Comma-separated expected seed ids (default: v1.0 catalog)")
    p.add_argument("--seeds", type=str, default="", help="Comma-separated expected int seeds (default: observed)")
    p.add_argument("--reference-score", type=float, default=1.0, help="Fixed external S_ref (default 1.0 ceiling)")
    p.add_argument("--reference-agent", type=str, default=None, help="Use an in-batch agent as S_ref (flags batch-max bias)")
    p.add_argument("--bootstrap-samples", type=int, default=DEFAULT_BOOTSTRAP_SAMPLES)
    p.add_argument("--bootstrap-seed", type=int, default=DEFAULT_BOOTSTRAP_SEED)
    p.add_argument("--strict", action="store_true", help="Exit 1 if any model is INCOMPLETE")
    return p


def run(args: argparse.Namespace) -> int:
    alias = json.loads(args.alias_map.read_text(encoding="utf-8")) if args.alias_map else None
    manifest = build_leaderboard(
        inputs=list(args.inputs),
        out_dir=args.out_dir,
        alias_map=alias,
        seed_ids=[s.strip() for s in args.seed_ids.split(",") if s.strip()] or None,
        seeds=[int(x) for x in args.seeds.split(",") if x.strip()] or None,
        reference_score=args.reference_score,
        reference_agent=args.reference_agent,
        n_bootstrap=args.bootstrap_samples,
        bootstrap_seed=args.bootstrap_seed,
        alias_map_path=args.alias_map,
    )
    c = manifest["counts"]
    print(
        f"episodes={c['episodes']} valid={c['valid_episodes']} infra_failed(N/A)={c['infra_fail_count']} "
        f"duplicates_dropped={c['duplicates_dropped']}"
    )
    for k, v in manifest["_paths"].items():
        print(f"{k}: {v}")
    incomplete = [v["agent"] for v in manifest["completeness"].values() if v["status"] != "COMPLETE"]
    if incomplete:
        print("INCOMPLETE models: " + ", ".join(sorted(set(incomplete))))
    return 1 if (args.strict and incomplete) else 0


def main(argv: list[str] | None = None) -> int:
    return run(build_parser().parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
