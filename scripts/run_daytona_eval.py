"""Run LiveOS-Bench v1.0 real multimodal model comparisons on the Daytona server.

Loads configured closed-source API credentials from standard local runtime configs
on the server (never prints or logs any key) and optionally attaches OpenAI-compatible
open-source VLM endpoints (e.g., local vLLM / SGLang / Ollama / DashScope).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sqlite3
from pathlib import Path
from typing import Any

from core.real_model_runner import RealModelSpec, run_real_model_suite
from seeds.catalog import ALL_SEEDS


def _read_openai_credentials() -> tuple[str, str]:
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    base = os.environ.get("OPENAI_BASE_URL", "https://timicc.com/v1").strip()
    if not key:
        codex_auth = Path("/root/.codex/auth.json")
        if codex_auth.exists():
            data = json.loads(codex_auth.read_text(encoding="utf-8"))
            key = str(data.get("OPENAI_API_KEY", "")).strip()
    return base, key


def _read_anthropic_credentials() -> tuple[str, str]:
    key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    base = os.environ.get("ANTHROPIC_BASE_URL", "https://timicc.com").strip()
    if not key:
        claude_cfg = Path("/root/.claude/settings.json")
        if claude_cfg.exists():
            data = json.loads(claude_cfg.read_text(encoding="utf-8"))
            env = data.get("env") or {}
            key = str(env.get("ANTHROPIC_AUTH_TOKEN") or env.get("ANTHROPIC_API_KEY") or "").strip()
            if env.get("ANTHROPIC_BASE_URL"):
                base = str(env["ANTHROPIC_BASE_URL"]).strip()
    if not key:
        db_path = Path("/root/.cc-switch/cc-switch.db")
        if db_path.exists():
            con = sqlite3.connect(str(db_path))
            try:
                rows = con.execute(
                    "SELECT settings_config FROM providers WHERE app_type='claude' ORDER BY is_current DESC"
                ).fetchall()
                for (cfg_raw,) in rows:
                    cfg = json.loads(cfg_raw)
                    env = cfg.get("env") or {}
                    tok = str(env.get("ANTHROPIC_AUTH_TOKEN") or env.get("ANTHROPIC_API_KEY") or "").strip()
                    if tok:
                        key = tok
                        if env.get("ANTHROPIC_BASE_URL"):
                            base = str(env["ANTHROPIC_BASE_URL"]).strip()
                        break
            finally:
                con.close()
    return base.rstrip("/"), key


def build_default_specs(selected_names: list[str] | None = None) -> list[RealModelSpec]:
    oa_base, oa_key = _read_openai_credentials()
    an_base, an_key = _read_anthropic_credentials()

    catalog: list[RealModelSpec] = []
    if oa_key:
        for mid in ("gpt-6.1-terra", "gpt-6.1-sol", "gpt-6.2-astra"):
            catalog.append(
                RealModelSpec(
                    name=mid,
                    provider="openai",
                    model_id=mid,
                    base_url=oa_base,
                    api_key=oa_key,
                    max_tokens=180,
                    temperature=0.0,
                    timeout_s=50.0,
                )
            )
    if an_key:
        for mid in ("claude-haiku-5-5", "claude-sonnet-5-5"):
            catalog.append(
                RealModelSpec(
                    name=mid,
                    provider="anthropic",
                    model_id=mid,
                    base_url=an_base,
                    api_key=an_key,
                    max_tokens=180,
                    temperature=0.0,
                    timeout_s=50.0,
                )
            )

    if selected_names:
        wanted = set(selected_names)
        catalog = [sp for sp in catalog if sp.name in wanted]
    return catalog


def main() -> None:
    parser = argparse.ArgumentParser(description="Run LiveOS-Bench v1.0 real VLM evaluation on Daytona")
    parser.add_argument("--models", type=str, default="", help="Comma-separated model names (default: all configured)")
    parser.add_argument("--seed-ids", type=str, default="", help="Comma-separated seed IDs (default: all 8 seeds)")
    parser.add_argument("--seeds", type=str, default="0", help="Comma-separated integer seeds (default: 0)")
    parser.add_argument("--max-steps", type=int, default=16, help="Max steps per episode")
    parser.add_argument("--concurrency", type=int, default=5, help="Concurrent evaluation episodes")
    parser.add_argument("--out-dir", type=str, default="results/real_models", help="Output directory")
    parser.add_argument("--extra-openai-model", type=str, default="", help="Optional extra OpenAI-compatible model ID")
    parser.add_argument("--extra-openai-base", type=str, default="", help="Base URL for extra OpenAI-compatible model")
    parser.add_argument("--extra-openai-key-env", type=str, default="", help="Env var holding key for extra model")
    args = parser.parse_args()

    selected_models = [m.strip() for m in args.models.split(",") if m.strip()] or None
    specs = build_default_specs(selected_models)

    if args.extra_openai_model and args.extra_openai_base:
        extra_key = os.environ.get(args.extra_openai_key_env, "EMPTY") if args.extra_openai_key_env else "EMPTY"
        specs.append(
            RealModelSpec(
                name=args.extra_openai_model,
                provider="openai",
                model_id=args.extra_openai_model,
                base_url=args.extra_openai_base,
                api_key=extra_key,
                max_tokens=180,
                temperature=0.0,
                timeout_s=60.0,
            )
        )

    if not specs:
        raise SystemExit("No configured vision models found. Set OPENAI_API_KEY / ANTHROPIC_API_KEY or --extra-openai-model.")

    seed_ids = [s.strip() for s in args.seed_ids.split(",") if s.strip()] or [s.seed_id for s in ALL_SEEDS]
    seeds = [int(x.strip()) for x in args.seeds.split(",") if x.strip()]

    print(
        f"LiveOS-Bench v1.0 Real VLM Eval | models={[s.name for s in specs]} | "
        f"seeds={len(seed_ids)}x{len(seeds)}x2 modes = {len(specs) * len(seed_ids) * len(seeds) * 2} episodes | "
        f"max_steps={args.max_steps} | concurrency={args.concurrency}",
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
        )
    )
    print("\n" + md, flush=True)


if __name__ == "__main__":
    main()
