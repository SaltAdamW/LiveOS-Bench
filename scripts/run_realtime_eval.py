"""Run Real-Time Full-Duplex (Gemini Live) + Open-Weight / Omni (OpenRouter) evals on LiveOS-Bench v1.0.

Safely loads API keys from `.env` (or environment variables) strictly in-process without printing secrets.
Supports merging prior result JSON files (e.g., closed-source GPT-6.x Daytona runs) into one unified
multi-paradigm Time x Intelligence & Two-Tax leaderboard.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path

from core.anytime_metrics import compute_streaming_tax_table, render_streaming_tax_markdown
from core.models import ClockMode, GradeResult
from core.real_model_runner import RealModelSpec, run_real_model_suite
from seeds.catalog import ALL_SEEDS


def _load_dotenv(paths: list[Path]) -> None:
    for p in paths:
        if not p.exists():
            continue
        for raw in p.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k and v and k not in os.environ:
                os.environ[k] = v


def build_realtime_and_open_specs(selected: list[str] | None = None) -> list[RealModelSpec]:
    env_paths = [Path(".env")]
    custom_env = os.environ.get("LIVEOS_ENV_FILE", "").strip()
    if custom_env:
        env_paths.append(Path(custom_env))
    _load_dotenv(env_paths)
    or_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    gm_key = os.environ.get("GEMINI_API_KEY", "").strip()

    catalog: list[RealModelSpec] = []

    # 1. TRUE Real-Time Stateful WebSocket Streaming Models (Google Gemini Live API v1beta)
    if gm_key:
        catalog.extend(
            [
                RealModelSpec(
                    name="gemini-live-1",
                    provider="gemini_live",
                    model_id="gemini-live-1",
                    base_url="https://generativelanguage.googleapis.com",
                    api_key=gm_key,
                    coord_space="norm_1000",
                    thinking_level="minimal",
                ),
                RealModelSpec(
                    name="gemini-live-duplex-1",
                    provider="gemini_live",
                    model_id="gemini-live-duplex-1",
                    base_url="https://generativelanguage.googleapis.com",
                    api_key=gm_key,
                    coord_space="norm_1000",
                    thinking_level="low",
                ),
            ]
        )

    # 2. Omni Flash & Fast Open-Weight MoE / Native GUI CUA Models (OpenRouter)
    if or_key:
        catalog.extend(
            [
                RealModelSpec(
                    name="qwen3.8-omni-flash",
                    provider="openai",
                    model_id="qwen/qwen3.8-omni-flash",
                    base_url="https://openrouter.ai/api/v1",
                    api_key=or_key,
                    max_tokens=220,
                    coord_space="pixel_1440x900",
                ),
                RealModelSpec(
                    name="qwen3-vl-235b-a22b",
                    provider="openai",
                    model_id="qwen/qwen3-vl-235b-a22b-instruct",
                    base_url="https://openrouter.ai/api/v1",
                    api_key=or_key,
                    max_tokens=220,
                    coord_space="norm_1000",
                ),
                RealModelSpec(
                    name="qwen3-vl-30b-a3b",
                    provider="openai",
                    model_id="qwen/qwen3-vl-30b-a3b-instruct",
                    base_url="https://openrouter.ai/api/v1",
                    api_key=or_key,
                    max_tokens=220,
                    coord_space="norm_1000",
                ),
                RealModelSpec(
                    name="ui-tars-1.5-7b",
                    provider="openai",
                    model_id="bytedance/ui-tars-1.5-7b",
                    base_url="https://openrouter.ai/api/v1",
                    api_key=or_key,
                    max_tokens=220,
                    coord_space="norm_1000",
                ),
                RealModelSpec(
                    name="qwen4-35b-a3b",
                    provider="openai",
                    model_id="qwen/qwen4-35b-a3b",
                    base_url="https://openrouter.ai/api/v1",
                    api_key=or_key,
                    max_tokens=512,
                    coord_space="norm_1000",
                ),
            ]
        )

    if selected:
        wanted = set(selected)
        catalog = [sp for sp in catalog if sp.name in wanted]
    return catalog


def merge_leaderboards(result_files: list[Path], out_md: Path, exclude_models: set[str] | None = None) -> str:
    """Merge multiple `real_eval_results.json` runs into one unified Time x Intelligence leaderboard."""
    excl = exclude_models or set()
    merged: list[GradeResult] = []
    seen: set[tuple[str, str, str]] = set()
    for rf in result_files:
        if not rf.exists():
            continue
        raw_list = json.loads(rf.read_text(encoding="utf-8"))
        for item in raw_list:
            gr = GradeResult.model_validate(item)
            if gr.agent_name in excl:
                continue
            key = (gr.agent_name, gr.task_id, gr.clock_mode.value)
            if key not in seen:
                seen.add(key)
                merged.append(gr)

    agents = sorted({r.agent_name for r in merged})
    best_ref = max(
        agents,
        key=lambda n: sum(r.score for r in merged if r.agent_name == n and r.clock_mode == ClockMode.FREEZE),
        default=agents[0] if agents else "reference",
    )
    tax = compute_streaming_tax_table(merged, reference_offline_agent=best_ref, oracle_agent=best_ref)
    md = render_streaming_tax_markdown(tax)
    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text(md, encoding="utf-8")
    return md


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Real-Time + Open-Weight LiveOS-Bench v1.0 evaluation")
    parser.add_argument(
        "--models",
        type=str,
        default="gemini-live-1,qwen3.8-omni-flash,qwen3-vl-235b-a22b,qwen3-vl-30b-a3b,ui-tars-1.5-7b",
        help="Comma-separated model names",
    )
    parser.add_argument("--seed-ids", type=str, default="", help="Comma-separated seed IDs (default: all 8)")
    parser.add_argument("--seeds", type=str, default="0", help="Comma-separated integer seeds (default: 0)")
    parser.add_argument("--max-steps", type=int, default=16, help="Max steps per episode")
    parser.add_argument("--concurrency", type=int, default=4, help="Concurrent evaluation episodes")
    parser.add_argument("--backend", type=str, default="local", choices=["local", "docker"])
    parser.add_argument("--docker-url", type=str, default="http://127.0.0.1:8765")
    parser.add_argument("--out-dir", type=str, default="results/realtime_and_open_v1")
    args = parser.parse_args()

    selected = [m.strip() for m in args.models.split(",") if m.strip()] or None
    specs = build_realtime_and_open_specs(selected)
    if not specs:
        raise SystemExit("No models configured. Check OPENROUTER_API_KEY / GEMINI_API_KEY in .env.")

    seed_ids = [s.strip() for s in args.seed_ids.split(",") if s.strip()] or [s.seed_id for s in ALL_SEEDS]
    seeds = [int(x.strip()) for x in args.seeds.split(",") if x.strip()]

    print(
        f"LiveOS-Bench v1.0 Real-Time & Open-Weight Eval | models={[s.name for s in specs]} | "
        f"seeds={len(seed_ids)}x{len(seeds)}x2 modes = {len(specs) * len(seed_ids) * len(seeds) * 2} episodes | "
        f"backend={args.backend} | concurrency={args.concurrency}",
        flush=True,
    )

    _, md = asyncio.run(
        run_real_model_suite(
            specs=specs,
            seed_ids=seed_ids,
            seeds=seeds,
            max_steps=args.max_steps,
            concurrency=args.concurrency,
            out_dir=Path(args.out_dir),
            backend=args.backend,
            docker_url=args.docker_url,
        )
    )
    print("\n" + md, flush=True)


if __name__ == "__main__":
    main()
