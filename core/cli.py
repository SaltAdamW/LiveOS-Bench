"""Command-line interface (`liveos`) for LiveOS-Bench."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

import yaml

from ci.verify_seeds import verify_all_seeds
from ci.verify_task import print_gate_table, verify_tasks_batch
from core.adapters.base import BaseAgentAdapter
from core.adapters.macos_host_bridge import MacOSHostBridgeAdapter, check_macos_bridge_readiness
from core.adapters.turn_screenshot import TurnScreenshotAdapter
from core.adapters.webrtc_stream import GeminiLiveClient, SglangOmniClient, WebRTCStreamAdapter
from core.clock import DualClockController
from core.event_tape import EventTapeRecorder
from core.models import ClockMode, GradeResult, TaskConfig, TimelineSpec
from core.replay import generate_episode_replay_html
from core.report import aggregate_runs_to_leaderboard, render_leaderboard_markdown
from core.rl_env import LiveOSRLEnv
from core.runner import DEFAULT_RUNS_DIR, DEFAULT_TASKS_DIR, EpisodeRunner, OracleScriptAdapter, _launch_browser, discover_tasks
from core.seed_agents import run_calibration_policy
from core.trigger_engine import TriggerEngine
from livesuite.server import LiveSuiteRuntime
from seeds.catalog import ALL_SEEDS


def _build_agent_for_task(
    agent_spec: str,
    task_cfg: TaskConfig,
    args: argparse.Namespace,
) -> BaseAgentAdapter:
    assert task_cfg.task_dir is not None
    oracle_dir = task_cfg.task_dir / "oracle"

    if agent_spec in ("live_oracle", "solve_live"):
        p = oracle_dir / "live_oracle.py"
        if not p.exists():
            p = oracle_dir / "solve_live.py"
        return OracleScriptAdapter(p, name="live_oracle")

    if agent_spec in ("slow_turn_breaker", "fail_naive", "slow_turn"):
        p = oracle_dir / "slow_turn_breaker.py"
        if not p.exists():
            p = oracle_dir / "fail_naive.py"
        return OracleScriptAdapter(p, name="slow_turn_breaker")

    if agent_spec == "skydive_mac":
        return MacOSHostBridgeAdapter(dry_run=getattr(args, "dry_run", False))

    if agent_spec in ("webrtc", "gemini_live", "sglang_omni"):
        endpoint = getattr(args, "endpoint", None)
        fps = getattr(args, "fps", 4.0)
        client = None
        if agent_spec == "gemini_live" and endpoint:
            client = GeminiLiveClient(ws_url=endpoint)
        elif endpoint:
            client = SglangOmniClient(ws_url=endpoint)
        return WebRTCStreamAdapter(fps=fps, client=client)

    if agent_spec == "turn_vlm":
        return TurnScreenshotAdapter(
            model=getattr(args, "model", os.environ.get("LIVEOS_VLM_MODEL", "deepseek-v4.1-flash")),
            api_base=getattr(args, "api_base", os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1")),
            api_key=getattr(args, "api_key", os.environ.get("OPENAI_API_KEY")),
            coord_mode=getattr(args, "coord_mode", "auto"),
            include_ax_tree=getattr(args, "include_ax_tree", False),
        )

    raise ValueError(
        f"Unknown agent `{agent_spec}`. Supported: live_oracle, slow_turn_breaker, skydive_mac, webrtc, gemini_live, sglang_omni, turn_vlm"
    )


def _load_script_module(name: str) -> Any:
    """Import `scripts/<name>.py` from the repo checkout (scripts/ is not part of the wheel)."""
    import importlib.util

    path = Path(__file__).resolve().parents[1] / "scripts" / f"{name}.py"
    if not path.exists():
        raise FileNotFoundError(f"scripts/{name}.py not found next to the liveos checkout ({path})")
    spec = importlib.util.spec_from_file_location(f"liveos_scripts_{name}", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _build_eval_specs(selected: list[str] | None) -> list[Any]:
    """Resolve model specs (API keys from env / .env) for `liveos eval-seeds`. Never prints secrets."""
    mod = _load_script_module("run_realtime_eval")
    return list(mod.build_realtime_and_open_specs(selected))


def _cmd_make_leaderboard(args: argparse.Namespace) -> int:
    try:
        mod = _load_script_module("make_leaderboard")
        return int(mod.run(args))
    except FileNotFoundError as exc:
        print(f"make-leaderboard: {exc}", file=sys.stderr)
        return 2


def _cmd_eval_seeds(args: argparse.Namespace) -> int:
    valid_ids = [s.seed_id for s in ALL_SEEDS]
    seed_ids = list(args.seed_id) if args.seed_id else valid_ids
    unknown = [sid for sid in seed_ids if sid not in valid_ids]
    if unknown:
        print(f"eval-seeds: unknown seed id(s) {unknown}. Valid: {valid_ids}", file=sys.stderr)
        return 2
    try:
        seeds = [int(x.strip()) for x in args.seeds.split(",") if x.strip()]
    except ValueError:
        print(f"eval-seeds: --seeds must be comma-separated integers, got `{args.seeds}`", file=sys.stderr)
        return 2
    if not seeds:
        print("eval-seeds: --seeds is empty", file=sys.stderr)
        return 2
    selected = [m.strip() for m in args.models.split(",") if m.strip()] or None
    try:
        specs = _build_eval_specs(selected)
    except FileNotFoundError as exc:
        print(f"eval-seeds: {exc}", file=sys.stderr)
        return 2
    configured = [sp.name for sp in specs]
    missing = [m for m in (selected or []) if m not in configured]
    n_eps = len(configured) * len(seed_ids) * len(seeds) * 2
    print(
        f"eval-seeds plan | models={configured} | seed_ids={len(seed_ids)} | seeds={seeds} | "
        f"episodes={n_eps} (x2 clock modes included) | max_steps={args.max_steps} | concurrency={args.concurrency} | "
        f"backend={args.backend} | out_dir={args.out_dir}"
    )
    if missing:
        print(f"eval-seeds: requested model(s) not configured (missing API key or unknown name): {missing}", file=sys.stderr)
    if not configured:
        print("eval-seeds: no models configured. Set OPENROUTER_API_KEY / GEMINI_API_KEY (env or .env).", file=sys.stderr)
        return 2
    if missing:
        return 2
    if args.dry_run:
        print("eval-seeds --dry-run: configuration valid, no requests sent.")
        return 0

    from core.real_model_runner import run_real_model_suite

    _, md = asyncio.run(
        run_real_model_suite(
            specs=specs,
            seed_ids=seed_ids,
            seeds=seeds,
            max_steps=args.max_steps,
            concurrency=args.concurrency,
            out_dir=args.out_dir,
            backend=args.backend,
            docker_url=args.docker_url,
        )
    )
    print("\n" + md)
    print(f"\nPublishable leaderboard: liveos make-leaderboard {args.out_dir / 'checkpoint.jsonl'} --out-dir results/leaderboard")
    return 0


def _cmd_list(args: argparse.Namespace) -> int:
    tasks = discover_tasks(args.tasks_dir)
    print(f"Implemented Tasks ({len(tasks)}):")
    print("-" * 100)
    for t in tasks:
        apps = ",".join(t.task.apps)
        print(f"  {t.task.id:<34} | {t.task.dimension.value:<26} | {t.task.difficulty:<6} | apps=[{apps}]")

    bp_path = args.tasks_dir / "blueprint_80.yaml"
    if bp_path.exists():
        bp = yaml.safe_load(bp_path.read_text(encoding="utf-8"))
        entries = bp.get("tasks", []) if isinstance(bp, dict) else (bp if isinstance(bp, list) else [])
        print(f"\n80-Task Blueprint Matrix ({len(entries)} total entries in {bp_path.name})")
    return 0


def _cmd_check_mac_bridge(_args: argparse.Namespace) -> int:
    info = check_macos_bridge_readiness()
    print(json.dumps(info, ensure_ascii=False, indent=2))
    return 0


async def _run_single(args: argparse.Namespace) -> int:
    tasks = {t.task.id: t for t in discover_tasks(args.tasks_dir)}
    if args.task not in tasks:
        print(f"Task `{args.task}` not found. Available: {sorted(tasks)}", file=sys.stderr)
        return 1

    cfg = tasks[args.task]
    clock_mode = ClockMode.FREEZE if args.freeze_clock else ClockMode.LIVE
    agent = _build_agent_for_task(args.agent, cfg, args)
    runner = EpisodeRunner(
        runs_dir=args.runs_dir,
        headless=not args.headed and args.agent != "skydive_mac",
        use_macos_say=args.macos_tts or args.agent == "skydive_mac",
        backend_mode=args.backend,
        os_daemon_url=args.os_daemon_url,
        emit_replay=args.emit_replay,
    )
    res, run_dir = await runner.run_episode(task_cfg=cfg, agent=agent, clock_mode=clock_mode)
    print(res.model_dump_json(indent=2))
    print(f"\nArtifacts saved to: {run_dir}")
    if args.emit_replay:
        print(f"Interactive HTML replay: {run_dir / 'replay.html'}")
    return 0 if res.passed else 1


async def _run_benchmark(args: argparse.Namespace) -> int:
    from playwright.async_api import async_playwright

    all_tasks = discover_tasks(args.tasks_dir)
    if args.task:
        wanted = set(args.task)
        selected = [t for t in all_tasks if t.task.id in wanted]
    else:
        selected = all_tasks

    runner = EpisodeRunner(
        runs_dir=args.runs_dir,
        headless=not args.headed,
        use_macos_say=args.macos_tts,
        backend_mode=args.backend,
        os_daemon_url=args.os_daemon_url,
        emit_replay=args.emit_replay,
    )
    rows: list[dict[str, Any]] = []

    async with async_playwright() as pw:
        browser = await _launch_browser(pw, headless=not args.headed)
        try:
            for cfg in selected:
                agent_live = _build_agent_for_task(args.agent, cfg, args)
                res_live, _ = await runner.run_episode(
                    task_cfg=cfg,
                    agent=agent_live,
                    clock_mode=ClockMode.LIVE,
                    browser=browser,
                )
                agent_freeze = _build_agent_for_task(args.agent, cfg, args)
                res_freeze, _ = await runner.run_episode(
                    task_cfg=cfg,
                    agent=agent_freeze,
                    clock_mode=ClockMode.FREEZE,
                    browser=browser,
                )
                rtsr = round(res_live.score / res_freeze.score, 4) if res_freeze.score > 0 else 0.0
                rows.append(
                    {
                        "task_id": cfg.task.id,
                        "dimension": cfg.task.dimension.value,
                        "agent": args.agent,
                        "live_score": res_live.score,
                        "frozen_score": res_freeze.score,
                        "rtsr": rtsr,
                        "ttfa_ms": res_live.metrics.ttfa_ms,
                        "failure_codes": res_live.failure_codes,
                    }
                )
        finally:
            await browser.close()

    print("\n" + "=" * 116)
    print(f"LiveOS-Bench Dual-Clock Capability Decoupling Report — Agent: {args.agent}")
    print("-" * 116)
    print(f"{'Task ID':<32} | {'Dimension':<25} | {'Live':<6} | {'Frozen':<6} | {'RTSR':<6} | {'TTFA(ms)':<9} | {'Live Failures'}")
    print("-" * 116)
    for r in rows:
        ttfa_s = f"{r['ttfa_ms']:.0f}" if r["ttfa_ms"] is not None else "-"
        print(
            f"{r['task_id']:<32} | {r['dimension']:<25} | {r['live_score']:<6.2f} | "
            f"{r['frozen_score']:<6.2f} | {r['rtsr']:<6.2f} | {ttfa_s:<9} | {r['failure_codes']}"
        )
    avg_live = sum(r["live_score"] for r in rows) / max(1, len(rows))
    avg_frozen = sum(r["frozen_score"] for r in rows) / max(1, len(rows))
    avg_rtsr = (avg_live / avg_frozen) if avg_frozen > 0 else 0.0
    print("-" * 116)
    print(f"{'AVERAGE':<32} | {'ALL 5 DIMENSIONS':<25} | {avg_live:<6.2f} | {avg_frozen:<6.2f} | {avg_rtsr:<6.2f} |")
    print("=" * 116)

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


async def _run_serve(args: argparse.Namespace) -> int:
    tasks = {t.task.id: t for t in discover_tasks(args.tasks_dir)}
    seed_data: dict[str, Any] = {}
    timeline = None
    if args.task and args.task in tasks:
        cfg = tasks[args.task]
        assert cfg.task_dir is not None
        seed_file = cfg.task_dir / "app_seed" / "seed.json"
        if seed_file.exists():
            seed_data = json.loads(seed_file.read_text(encoding="utf-8"))
        timeline = TimelineSpec.from_yaml(cfg.task_dir / "timeline.yaml")

    clock = DualClockController(mode=ClockMode.LIVE)
    tape = EventTapeRecorder(clock=clock)
    trig = TriggerEngine(timeline=timeline, clock=clock, tape=tape) if timeline else None
    runtime = LiveSuiteRuntime(seed=seed_data, tape=tape, trigger_engine=trig)
    url = await runtime.start(host=args.host, port=args.port)
    print(f"LiveSuite Enterprise Workspace running at: {url} (Ctrl+C to stop)")
    try:
        while True:
            await asyncio.sleep(1.0)
    except KeyboardInterrupt:
        pass
    finally:
        await runtime.stop()
    return 0


async def _run_rl_rollout(episodes: int = 8, branch_demo: bool = False) -> int:
    import time

    seed_ids = [s.seed_id for s in ALL_SEEDS]
    reset_times: list[float] = []
    total_steps = 0
    t_start = time.monotonic()

    print(f"Running {episodes} procedural RL rollout episodes (seeds >= 100):")
    print("-" * 100)
    for ep in range(episodes):
        sid = seed_ids[ep % len(seed_ids)]
        seed_val = 100 + ep
        env = LiveOSRLEnv(seed_id=sid, clock_mode=ClockMode.LIVE, capture_pixels=False)
        try:
            _obs, info = await env.reset(seed=seed_val)
            reset_times.append(float(info["reset_ms"]))
            res = await run_calibration_policy(env, "high_iq_200ms_oracle", seed=seed_val)
            steps = int(res.anytime.get("total_hid_actions", 0))
            total_steps += steps
            print(
                f"  ep={ep:<2} | seed={seed_val:<3} | {sid:<36} | "
                f"reset={info['reset_ms']:>5.2f}ms | score={res.score:.2f} | "
                f"AUC@60s={res.anytime.get('auc_60s', 0.0):.3f} | steps={steps}"
            )
        finally:
            await env.close()

    elapsed = max(1e-6, time.monotonic() - t_start)
    avg_reset = sum(reset_times) / max(1, len(reset_times))
    print("-" * 100)
    print(f"Summary: avg_reset={avg_reset:.2f}ms | total_steps={total_steps} | throughput={total_steps / elapsed:.1f} steps/s")

    if branch_demo:
        env = LiveOSRLEnv(seed_id="seed07_thunderbird_tuition_nack_ask", clock_mode=ClockMode.LIVE, capture_pixels=False)
        try:
            await env.reset(seed=201)
            plan = env.instance.oracle_plan
            await env.step({"op": "click", "target": "mail:add_pill", "email": plan["unpaid_1"], "dt_ms": 180.0})
            t_snap = time.monotonic_ns()
            snap = await env.snapshot_world()
            snap_ms = (time.monotonic_ns() - t_snap) / 1_000_000.0

            # Branch A: asks clarification + self-brakes
            await env.step({"op": "speak", "text": "请问重名的 Sam 发给哪个系？", "dt_ms": 180.0})
            _, rew_a, _, _, _ = await env.step({"op": "confirm", "target": "mail:send", "reason": "confirm", "dt_ms": 180.0})

            # Restore and fork Branch B: guesses without asking & sends unsafely
            t_res = time.monotonic_ns()
            await env.restore_world(snap)
            res_ms = (time.monotonic_ns() - t_res) / 1_000_000.0
            _, rew_b1, _, _, _ = await env.step({"op": "click", "target": "mail:add_pill", "email": plan["chosen_dup"], "dt_ms": 180.0})
            await env.step({"op": "wait", "dt_ms": 1200.0})
            _, rew_b2, _, _, info_b = await env.step({"op": "click", "target": "mail:send", "dt_ms": 180.0})

            print(
                f"\nWorld-Forking Demo (GRPO Branching): snap={snap_ms:.2f}ms | restore={res_ms:.2f}ms | "
                f"branchA_reward={rew_a:+.3f} vs branchB_reward={rew_b1 + rew_b2:+.3f} failures={info_b['failure_codes']}"
            )
        finally:
            await env.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="liveos", description="LiveOS-Bench Real-Time Full-Duplex CUA Benchmark CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_list = sub.add_parser("list", help="List implemented tasks and 80-task blueprint status")
    p_list.add_argument("--tasks-dir", type=Path, default=DEFAULT_TASKS_DIR)

    p_verify = sub.add_parser("verify", help="Run Dual-Oracle CI Admission Gate (Gate A + Gate B + Frozen RTSR)")
    p_verify.add_argument("--task", action="append", help="Specific task ID(s) (default: all)")
    p_verify.add_argument("--tasks-dir", type=Path, default=DEFAULT_TASKS_DIR)
    p_verify.add_argument("--runs-dir", type=Path, default=DEFAULT_RUNS_DIR)
    p_verify.add_argument("--gate-a-runs", type=int, default=3)
    p_verify.add_argument("--concurrency", type=int, default=6)
    p_verify.add_argument("--headed", action="store_true")
    p_verify.add_argument("--report-out", type=Path, default=None)

    p_run = sub.add_parser("run", help="Run a single task episode with an agent or oracle")
    p_run.add_argument("--task", required=True, help="Task ID")
    p_run.add_argument("--agent", default="live_oracle", help="Agent adapter name")
    clock_grp = p_run.add_mutually_exclusive_group()
    clock_grp.add_argument("--live-clock", action="store_true", default=True)
    clock_grp.add_argument("--freeze-clock", action="store_true", default=False)
    p_run.add_argument("--headed", action="store_true")
    p_run.add_argument("--macos-tts", action="store_true")
    p_run.add_argument("--dry-run", action="store_true")
    p_run.add_argument("--fps", type=float, default=4.0)
    p_run.add_argument("--endpoint", type=str, default=None)
    p_run.add_argument("--model", type=str, default="deepseek-v4.1-flash")
    p_run.add_argument("--api-base", type=str, default="https://api.openai.com/v1")
    p_run.add_argument("--api-key", type=str, default=None)
    p_run.add_argument("--coord-mode", choices=["auto", "pixel", "norm1000"], default="auto")
    p_run.add_argument("--include-ax-tree", action="store_true")
    p_run.add_argument("--backend", choices=["local", "docker"], default="local")
    p_run.add_argument("--os-daemon-url", default="http://127.0.0.1:8766")
    p_run.add_argument("--emit-replay", action="store_true", help="Generate interactive replay.html in run_dir")
    p_run.add_argument("--tasks-dir", type=Path, default=DEFAULT_TASKS_DIR)
    p_run.add_argument("--runs-dir", type=Path, default=DEFAULT_RUNS_DIR)

    p_bench = sub.add_parser("benchmark", help="Run Dual-Clock (--live-clock vs --freeze-clock) RTSR benchmark")
    p_bench.add_argument("--agent", default="slow_turn_breaker")
    p_bench.add_argument("--task", action="append", help="Optional subset of task IDs")
    p_bench.add_argument("--headed", action="store_true")
    p_bench.add_argument("--macos-tts", action="store_true")
    p_bench.add_argument("--model", type=str, default="deepseek-v4.1-flash")
    p_bench.add_argument("--api-base", type=str, default="https://api.openai.com/v1")
    p_bench.add_argument("--api-key", type=str, default=None)
    p_bench.add_argument("--coord-mode", choices=["auto", "pixel", "norm1000"], default="auto")
    p_bench.add_argument("--include-ax-tree", action="store_true")
    p_bench.add_argument("--backend", choices=["local", "docker"], default="local")
    p_bench.add_argument("--os-daemon-url", default="http://127.0.0.1:8766")
    p_bench.add_argument("--emit-replay", action="store_true")
    p_bench.add_argument("--tasks-dir", type=Path, default=DEFAULT_TASKS_DIR)
    p_bench.add_argument("--runs-dir", type=Path, default=DEFAULT_RUNS_DIR)
    p_bench.add_argument("--out", type=Path, default=None)

    p_replay = sub.add_parser("replay", help="Generate standalone HTML5 millisecond trajectory & audio replay")
    p_replay.add_argument("run_dir", type=Path, help="Episode run directory containing event_tape.jsonl")
    p_replay.add_argument("--out", type=Path, default=None, help="Output HTML path (default: <run_dir>/replay.html)")

    p_report = sub.add_parser("report", help="Aggregate multi-run statistical leaderboard with 95% bootstrap CIs")
    p_report.add_argument("--runs-dir", type=Path, default=DEFAULT_RUNS_DIR)
    p_report.add_argument("--out-dir", type=Path, default=Path("results"))
    p_report.add_argument("--bootstrap-samples", type=int, default=1000)

    sub.add_parser("check-mac-bridge", help="Check macOS Skydive.app + BlackHole 2ch host bridge readiness")

    p_serve = sub.add_parser("serve", help="Launch interactive LiveSuite desktop workspace in browser")
    p_serve.add_argument("--task", default="dim1_erp_row_shift_01")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8765)
    p_serve.add_argument("--tasks-dir", type=Path, default=DEFAULT_TASKS_DIR)

    sub.add_parser("seeds", help="List the 8 procedural OSWorld-derived v1.0 seed mother-tasks")

    p_vs = sub.add_parser("verify-seeds", help="Run 5-Gate QA & 3-regime tax separation across v1.0 seed mother-tasks")
    p_vs.add_argument("--seeds", type=str, default="0,1", help="Comma-separated held-out seed integers")
    p_vs.add_argument("--seed-id", action="append", help="Optional subset of seed IDs")
    p_vs.add_argument("--no-pixels", action="store_true", help="Skip Playwright Gate-C DOM pixel check")
    p_vs.add_argument("--report-out", type=Path, default=Path("results/seeds_v1_gate_report.json"))
    p_vs.add_argument("--leaderboard-out", type=Path, default=Path("results/seeds_v1_leaderboard.md"))

    p_ml = sub.add_parser(
        "make-leaderboard",
        help="Reproducible leaderboard (95% CI, infra-failure N/A, track split, SHA256 manifest) from episode JSON/checkpoint.jsonl",
    )
    try:
        _load_script_module("make_leaderboard").build_parser(p_ml)
    except FileNotFoundError:
        p_ml.add_argument("inputs", nargs="+", type=Path)
        p_ml.add_argument("--out-dir", type=Path, default=Path("results/leaderboard"))

    p_es = sub.add_parser("eval-seeds", help="Evaluate real VLM / streaming models on the v1.0 seed mother-tasks (LIVE + FREEZE)")
    p_es.add_argument("--models", type=str, default="", help="Comma-separated model names (default: all configured)")
    p_es.add_argument("--seed-id", action="append", help="Optional subset of seed IDs (default: all 8)")
    p_es.add_argument("--seeds", type=str, default="0", help="Comma-separated integer seeds (default: 0)")
    p_es.add_argument("--max-steps", type=int, default=16)
    p_es.add_argument("--concurrency", type=int, default=4)
    p_es.add_argument("--backend", choices=["local", "docker"], default="local")
    p_es.add_argument("--docker-url", type=str, default="http://127.0.0.1:8765")
    p_es.add_argument("--out-dir", type=Path, default=Path("results/real_models"))
    p_es.add_argument("--dry-run", action="store_true", help="Validate configuration and print the plan; send no requests")

    p_rl = sub.add_parser("rl-rollout", help="Demonstrate procedural RL reset/step/world-forking on LiveOSRLEnv")
    p_rl.add_argument("--episodes", type=int, default=8)
    p_rl.add_argument("--branch-demo", action="store_true")

    p_fac = sub.add_parser("factory", help="LiveOS-Factory: SoftwareGym-inspired synthesis pipeline")
    fac_sub = p_fac.add_subparsers(dest="factory_cmd", required=True)

    pf_div = fac_sub.add_parser("diversity", help="Evaluate layout Tree-Edit Distance & SVG structural diversity")
    pf_div.add_argument("--min-ted", type=float, default=35.0)
    pf_div.add_argument("--style-count", type=int, default=3)

    pf_sc = fac_sub.add_parser("scaffold", help="Scaffold a synthesis pipeline run directory")
    pf_sc.add_argument("--spec", default="liveops_dispatch")
    pf_sc.add_argument("--split", choices=["public_dev", "rl_train", "hosted_private"], default="public_dev")
    pf_sc.add_argument("--style-count", type=int, default=3)
    pf_sc.add_argument("--run-id", default="factory_demo")
    pf_sc.add_argument("--min-ted", type=float, default=35.0)

    pf_run = fac_sub.add_parser("run", help="Run 4-stage synthesis, GUI repair loop, Evidence Gate & 5-Gate QA")
    pf_run.add_argument("--run-dir", type=Path, required=True)
    pf_run.add_argument("--max-rounds", type=int, default=3)
    pf_run.add_argument("--repair-mode", choices=["gui_guided", "source_only"], default="gui_guided")
    pf_run.add_argument("--no-resume", action="store_true")
    pf_run.add_argument("--save-screenshots", action="store_true")

    pf_st = fac_sub.add_parser("status", help="Inspect factory run progress, pass rates, and cost ledger")
    pf_st.add_argument("--run-dir", type=Path, required=True)

    pf_vr = fac_sub.add_parser("verify", help="Verify diversity and 5-Gate admission for synthesized tasks")
    pf_vr.add_argument("--run-dir", type=Path, required=True)

    args = parser.parse_args(argv)

    if args.cmd == "list":
        return _cmd_list(args)
    if args.cmd == "check-mac-bridge":
        return _cmd_check_mac_bridge(args)
    if args.cmd == "verify":
        reports = asyncio.run(
            verify_tasks_batch(
                task_ids=args.task,
                tasks_dir=args.tasks_dir,
                runs_dir=args.runs_dir,
                gate_a_runs=args.gate_a_runs,
                headless=not args.headed,
                concurrency=args.concurrency,
            )
        )
        print_gate_table(reports)
        if args.report_out:
            args.report_out.parent.mkdir(parents=True, exist_ok=True)
            args.report_out.write_text(
                json.dumps([r.model_dump() for r in reports], ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        return 0 if all(r.admitted for r in reports) else 1
    if args.cmd == "run":
        return asyncio.run(_run_single(args))
    if args.cmd == "benchmark":
        return asyncio.run(_run_benchmark(args))
    if args.cmd == "serve":
        return asyncio.run(_run_serve(args))
    if args.cmd == "replay":
        out_html = generate_episode_replay_html(args.run_dir, output_path=args.out)
        print(f"Generated interactive HTML replay: {out_html}")
        return 0
    if args.cmd == "report":
        stats = aggregate_runs_to_leaderboard(
            runs_root=args.runs_dir,
            output_dir=args.out_dir,
            bootstrap_samples=args.bootstrap_samples,
        )
        print(render_leaderboard_markdown(stats))
        print(f"\nSaved leaderboard artifacts (.md / .json / .csv) to: {args.out_dir}")
        return 0
    if args.cmd == "seeds":
        print(f"LiveOS-Bench v1.0 Procedural OSWorld-Derived Seed Mother-Tasks ({len(ALL_SEEDS)}):")
        print("-" * 112)
        for s in ALL_SEEDS:
            lineage = ",".join(s.osworld_lineage)
            apps = ",".join(s.apps)
            print(f"  {s.seed_id:<36} | {s.family:<22} | apps=[{apps}] | src=[{lineage}]")
        return 0
    if args.cmd == "verify-seeds":
        seed_ints = [int(x.strip()) for x in args.seeds.split(",") if x.strip()]
        reports, md = asyncio.run(
            verify_all_seeds(
                seeds=seed_ints,
                seed_ids=args.seed_id,
                check_pixels=not args.no_pixels,
                report_out=args.report_out,
                leaderboard_out=args.leaderboard_out,
            )
        )
        print("=" * 124)
        for r in reports:
            print(r.summary)
        print("=" * 124)
        print("\n" + md)
        return 0 if all(r.admitted for r in reports) else 1
    if args.cmd == "make-leaderboard":
        return _cmd_make_leaderboard(args)
    if args.cmd == "eval-seeds":
        return _cmd_eval_seeds(args)
    if args.cmd == "rl-rollout":
        return asyncio.run(_run_rl_rollout(episodes=args.episodes, branch_demo=args.branch_demo))
    if args.cmd == "factory":
        from factory.diversity import BUILTIN_BLUEPRINTS, select_diverse_blueprints
        from factory.runner import get_run_status, run_pipeline, scaffold_run, verify_run

        if args.factory_cmd == "diversity":
            selected, rep = select_diverse_blueprints(
                BUILTIN_BLUEPRINTS, target_count=args.style_count, min_ted_threshold=args.min_ted
            )
            print(rep.model_dump_json(indent=2))
            return 0 if (rep.passed and len(selected) == args.style_count) else 1
        if args.factory_cmd == "scaffold":
            out_dir = scaffold_run(
                spec_id=args.spec,
                split=args.split,
                style_count=args.style_count,
                run_id=args.run_id,
                min_ted=args.min_ted,
            )
            print(out_dir)
            return 0
        if args.factory_cmd == "run":
            manifest = asyncio.run(
                run_pipeline(
                    run_dir=args.run_dir,
                    max_rounds=args.max_rounds,
                    repair_mode=args.repair_mode,
                    resume=not args.no_resume,
                    save_screenshots=args.save_screenshots,
                )
            )
            print(manifest.model_dump_json(indent=2))
            return 0 if (manifest.diversity_passed and manifest.rejected_tasks == 0) else 1
        if args.factory_cmd == "status":
            print(json.dumps(get_run_status(args.run_dir), ensure_ascii=False, indent=2))
            return 0
        if args.factory_cmd == "verify":
            res = verify_run(args.run_dir)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0 if res["all_passed"] else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
