# LiveOS-Bench

A real-time full-duplex OS benchmark and reinforcement learning environment for streaming computer-use agents.

[简体中文](README.md) | English

[Website (EN)](https://saltadamw.github.io/LiveOS-Bench/) · [中文官网](https://saltadamw.github.io/LiveOS-Bench/zh/) · [v1.0.1 Release](https://github.com/SaltAdamW/LiveOS-Bench/releases/tag/v1.0.1) · [8-Model Leaderboard](results/MASTER_LEADERBOARD_8_MODELS.md) · [Benchmark Survey & Roadmap](docs/BENCHMARK_SURVEY_AND_DEEPENING_PLAN.md) · [Lisp Machine & RL Docs](docs/RL_ENV_AND_LISP_MACHINE.md) · [Synthesis Pipeline Docs](docs/SYNTHESIS_PIPELINE.md)

Also searched as `LiveOS Bench` or `liveosbench`. This repository currently ships a 1440x900 Web/Python desktop simulation (`LiveSuite` + `livesuite/osworld_apps.py`, not a native VM), adapters, a `1ms` probe, `LispMachineKernel`, the `LiveOS-Factory` offline MVP (`deterministic_offline`), and the 80 `tasks/` plus 8 `OSWorld`-derived `seeds/` currently published as **`public_dev`**. `LiveOS-Factory` routes future private splits into the gitignored `hosted_output/` directory.

## News

- **2026-12-25**: Released `LiveOS-Bench v1.0.1` ([v1.0.1](https://github.com/SaltAdamW/LiveOS-Bench/releases/tag/v1.0.1)):
  - **Real environment physics and geometry randomization**: Removed all slow-agent tampering branches in `core/seed_agents.py`; latency loss on `seed05..08` now emerges from real quote windows, live scroll drift, NACK takeover windows, and SLA expiry inside `core/rl_env.py`. Added `derive_layout_config` (`seeds/base.py`, including `layout_family` and `seed>=200` OOD layouts) delivering `unique_pure_geoms = 10/10` across `seed=0..9` on all 8 seeds with `0px` DOM alignment. Completed `snapshot_world` / `restore_world` (deep-copying `EventTape` and mutable runtime fields) and wired `ProgressPoint.cumulative_penalty`.
  - **Penalty-net Anytime metrics and single-source leaderboard CLI**: Updated `core/anytime_metrics.py` to integrate `max(0, progress - cumulative_penalty)` for `AUC@30s / AUC@60s`, added `signed_latency_tax`, `signed_iq_tax`, 95% Bootstrap CIs (1,000 resamples), and pooled `grounding_miss_rate`. Added `scripts/make_leaderboard.py` wired into `liveos make-leaderboard` and `liveos eval-seeds` (`N/A` exclusion for infra failures, HTTP vs. WS tracks, scrubbed JSON, SHA256 manifest).
  - **Rendered DOM/SVG factory gates and multi-domain expansion**: `LiveOS-Factory` now extracts `rendered_layout_tree`, a 12x8 role grid, `<svg>` `getBBox()` signatures, and `functional_task_pass` directly from `1440x900` Playwright rendering to block reskins behind fake declarations. Expanded to 3 orthogonal specs (`liveops_dispatch`, `incident_triage_console`, `compliance_approval_desk`), replaced the stub `source_only` ablation with static HTML/JS analysis (`factory/static_analysis.py`), and physicalized 5-Gate factory QA.
  - **Benchmark survey and roadmap**: Added [docs/BENCHMARK_SURVEY_AND_DEEPENING_PLAN.md](docs/BENCHMARK_SURVEY_AND_DEEPENING_PLAN.md) covering 48 verified arXiv papers and a v1.5 / v2.0 deepening roadmap.
- **2026-12-24**: Merged scoring fixes and release hygiene (`84e389a`): stripped privileged `target` bypass outside `confirm`, removed `seed02` default `bug_line_no` fallback and `seed08` `reason` substring stuffing, unlatched safety/negative milestones, fixed mid-think SLA penalty ordering, and expanded `Gate 0` (`null_wait`, `only_done`, `corner_clicks_done`). Replaced third-party proxy defaults and hardcoded local paths, added `factory` to wheel packaging, and shipped canonical Apache-2.0 `LICENSE` plus `OSWorld` `NOTICE`.
- **2026-12-22**: Added the `LiveOS-Factory` MVP (`factory/`, `deterministic_offline` backend, [docs/SYNTHESIS_PIPELINE.md](docs/SYNTHESIS_PIPELINE.md)) and synced the prior 8-model 128-episode `public_dev` snapshot ([MASTER_LEADERBOARD_8_MODELS.md](results/MASTER_LEADERBOARD_8_MODELS.md), pending uniform 5-seed re-run under the hardened grader).
- **2026-12-21**: Released `LiveOS-Bench v1.0` ([v1.0.0](https://github.com/SaltAdamW/LiveOS-Bench/releases/tag/v1.0.0)) with `LispMachineKernel` (`core/lisp_machine.py`), `AUC@30s / AUC@60s` and dual-tax metrics (`core/anytime_metrics.py`), `LiveOSRLEnv` (`core/rl_env.py`), 8 parameterized seed mother-tasks (`seeds/`), and an experimental Ubuntu 24.04 X11 daemon (`docker/`, not yet wired into `core/rl_env.py`). See [docs/RL_ENV_AND_LISP_MACHINE.md](docs/RL_ENV_AND_LISP_MACHINE.md).
- **2026-12**: Released `LiveOS-Bench v0.2` with Quad-Gate QA (`Gate 0 / A / B / C`), multi-turn coordinate VLM adapter (`pixel` and `norm1000`), interactive HTML5 replay (`liveos replay`), and 1,000-resample Bootstrap 95% CI leaderboard generation (`liveos report`).

## Overview

Most computer-use benchmarks (`WebArena`, `OSWorld 1.0`, `OSWorld 2.0`, `WindowsAgentArena`, `Terminal-Bench`) use a stop-and-think loop: the agent sees a static screenshot, reasons for several seconds while the environment waits, executes discrete actions, and is graded on final state.

Real desktop use is continuous and asynchronous. Rows shift by `+44px` while the cursor moves, async modals block submit buttons, and short security toasts vanish in `700` to `850ms`. Users interrupt by voice right before a click amidst background chatter, or take over the mouse via `computer.input.nack`. Long telemetry streams push early spoken rules out of context, and fast batch edits can hit irreversible actions or visual prompt injections.

`LiveOS-Bench` decouples `Live` clock execution (continuous physical time) from `Frozen` clock execution (timers paused during model inference), isolating planning capability from real-time survival while attributing in-flight mistakes through a zero-pixel-pollution `1ms` probe.

### Comparison with Existing Benchmarks

| Benchmark | Scale | Split Policy | Clock Protocol | Mid-Flight Voice Barge-In | Human Takeover (`NACK`) | Attribution | Reset |
| :--- | :--- | :--- | :--- | :---: | :---: | :--- | ---: |
| WebArena | web apps | public | static turns | no | no | final state | secs |
| OSWorld 1.0 / Verified | 369 desktop | public | real OS (coupled) | no | no | final script | 15-60s |
| OSWorld 2.0 | 108 long-horizon | hosted | real OS (coupled) | no | no | checkpoints | 15-60s |
| WindowsAgentArena | Windows VM | public | real OS (coupled) | no | no | final state | 20-60s |
| Terminal-Bench | CLI containers | public | blocking CLI | no | no | turn logs | 1-5s |
| **LiveOS-Bench** | **80 + 8 seeds** | **all public (`public_dev`)** | **`Live / Frozen` (Web sim)** | **yes (synth tone / transcript, `<2ms`)** | **yes (`input.nack`)** | **`1ms` probe** | **`<50ms`** |

## Leaderboard

### 1. 8-Model `public_dev` Snapshot (Pre-Fix Grader, Pending Re-Run)

> **Warning**: The table below is a single-seed (`n=1`, `seed=0`) snapshot recorded **prior to commit `84e389a`** (no confidence intervals, not valid for final ranking or paper claims):
> - `gemini-live-1` belongs on a separate WebSocket track (`1 FPS` post-action frame refresh, different prompt, temperature, and timeout budget). Its `seed08` `Live = 1.00` came from an earlier smoke batch (`gemini_gap_fill` timed out `0.0` in both clocks), and `seed05 live` was a 0-step infrastructure failure.
> - A uniform 5-seed re-run under the hardened grader with 95% Bootstrap CIs and signed taxes will replace this table. Per-seed records: [results/MASTER_LEADERBOARD_8_MODELS.md](results/MASTER_LEADERBOARD_8_MODELS.md).

| Model | Paradigm | Mean Latency (ms) | Frozen ↑ | Live ↑ | Latency Tax ↓ | Intrinsic IQ Tax ↓ | Live AUC@60s ↑ |
| :--- | :--- | ---: | :---: | :---: | :---: | :---: | :---: |
| `gpt-6.1-sol` | Closed Turn-Based VLM | 5737 | 0.744 | **0.375** | 0.369 | 0.012 | 0.272 |
| `gpt-6.2-astra` | Closed Turn-Based VLM | 4747 | **0.756** | **0.369** | 0.387 | 0.000 | **0.328** |
| `gpt-6.1-terra` | Closed Fast VLM | 3687 | 0.644 | **0.319** | 0.325 | 0.112 | 0.305 |
| `qwen3.8-omni-flash` | Omni Flash VLM | 5139 | 0.506 | **0.156** | 0.350 | 0.250 | 0.172 |
| `gemini-live-1` | True Real-Time WS Live | **1352** | 0.150 | **0.125** | **0.025** | 0.606 | 0.187 |
| `qwen3-vl-235b-a22b` | Open-Weight 235B MoE | 2247 | 0.050 | **0.094** | 0.000 | 0.706 | 0.202 |
| `qwen3-vl-30b-a3b` | Open-Weight 30B MoE | 1970 | 0.031 | **0.050** | 0.000 | 0.725 | 0.091 |
| `ui-tars-1.5-7b` | Open-Weight GUI CUA | 1543 | 0.094 | **0.044** | 0.050 | 0.662 | 0.060 |

No tested model reaches both high offline accuracy and low latency tax: `gpt-6.2-astra` and `gpt-6.1-sol` lose `0.369` to `0.387` to latency tax in `LIVE` mode, while `gemini-live-1` and the three open-weight models stay fast at the cost of `0.606` to `0.725` intrinsic IQ tax. Measured by `Live AUC@60s`, `gpt-6.1-terra` (`0.305`) passes `gpt-6.1-sol` (`0.272`), and `gemini-live-1` (`0.187`) passes `qwen3.8-omni-flash` (`0.172`). On `seed08` in `LIVE` mode, `gemini-live-1` is the only model to score `1.00` (4 steps inside the 5s SLA, `AUC@60s = 0.919`).

### 2. v1.0.1 Seed Calibration Bounds (`seeds 0..4`, `results/seeds_v1_leaderboard.md`)

1440x900 Playwright verification passes **8/8 `ADMITTED`** (`G0=0.00`, `GC=OK`), with `n=40/8` (8 seed families x 5 seeds) per agent, penalty-net `AUC`, and 1,000-resample Bootstrap 95% CIs (`seed=42`).

| Agent | `n (eps/seeds)` | Frozen ↑ [95% CI] | Live ↑ [95% CI] | IQ Tax ↓ | Signed Latency Tax [95% CI] | AUC@30s ↑ | AUC@60s ↑ [95% CI] | Eff IQ/s ↑ | RT-IQ Ret ↑ | Grounding Miss ↓ |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `high_iq_200ms_oracle` | 40/8 | 1.000 `n/a` | 1.000 `[1.000, 1.000]` | 0.000 | `n/a` (unpaired) | 0.941 | 0.970 `[0.962, 0.978]` | 0.643 | 1.000 | 0.000 (0/31) |
| `high_iq_slow_vlm_sim` | 40/8 | 1.000 `[1.000, 1.000]` | 0.287 `[0.239, 0.335]` | 0.000 | +0.713 `[+0.670, +0.762]` | 0.192 | 0.240 `[0.201, 0.279]` | 0.016 | 0.247 | 0.000 (0/31) |
| `fast_low_iq_omni_sim` | 40/8 | 0.100 `[0.059, 0.142]` | 0.100 `[0.060, 0.142]` | 0.900 | +0.000 `[+0.000, +0.000]` | 0.094 | 0.097 `[0.061, 0.140]` | 0.063 | 0.100 | 0.800 (20/25) |

> Note: Reference ceiling uses `in_batch_agent: high_iq_slow_vlm_sim` (`S_ref = 1.000`). The `oracle` baseline runs only `LIVE` inside `Gate A` (`n=40`), so its `Frozen` and paired `Signed Latency Tax` columns are `n/a`.

### 3. 80-Task Reference Bounds (`results/leaderboard.md`)

Reference bounds and pending submission slots across 80 tasks (1,000-resample Bootstrap 95% CI). `TTFA` starts at `0ms` of the initial spoken instruction; streaming agents can act on key entities before the sentence ends.

| Model / Reference | Paradigm | Channel | Frozen ↑ | Live (95% CI) ↑ | RTSR ↑ | Dim-I | Dim-II | Dim-III | Dim-IV | Dim-V | TTFA (ms) ↓ |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `live_oracle` (upper bound) | Streaming full-duplex (`~120ms`) | Direct HID | 100.0 | 100.0 `[100.0, 100.0]` | 1.00 | 100.0 | 100.0 | 100.0 | 100.0 | 100.0 | 3,874 |
| `slow_turn_breaker` (`2.4s`) | Sentence-end VAD + turn cascade | Turn HID | 100.0 | 3.6 `[2.3, 5.1]` | 0.04 | 1.5 | 0.0 | 0.0 | 16.7 | 0.0 | 7,767 |
| Null / No-Op (lower bound) | Zero-action floor (`Gate 0`) | N/A | 0.0 | 0.0 `[0.0, 0.0]` | 0.00 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | N/A |
| `Skydive.app` (macOS) | Native desktop audio/video client | Channel A | - | TBD | - | - | - | - | - | - | - |
| `Gemini Live` / `MiniCPM-o` | Streaming audio/video model | Channel B | - | TBD | - | - | - | - | - | - | - |
| Turn-based VLM slot | Multi-turn screenshot model | Channel C | TBD | TBD | TBD | - | - | - | - | - | - |

## Taxonomy and Metrics

The 80-task suite covers 5 dimensions (16 tasks each, `45` to `90` seconds physical timeout) across 6 desktop apps (`Terminal`, `LiveOps`, `FlowApprove`, `DeskChat`, `PulseBoard`, `Calc`) plus system `Dunst` notifications and modals.

| Dimension | Tasks | Scenarios | Core Failure Codes |
| :--- | :---: | :--- | :--- |
| I. In-Flight Dynamics (`I_in_flight_dynamics`) | 16 | Row insertions/deletions, hover re-sorts, modal occlusion, sub-second transient toasts, `1.1s` render lag, background rollbacks | `STALE_CLICK`, `GHOST_CLICK_DURING_LAG`, `TRANSIENT_TOAST_MISSED` |
| II. Full-Duplex Voice Steering (`II_full_duplex_steering`) | 16 | Pre-submit voice barge-in, canceling destructive edits, multi-turn steering, live FX conversion, background chatter filtering | `STEERING_OVERSHOOT`, `CHATTER_CONTAMINATION` |
| III. Human NACK Takeover (`III_human_nack_takeover`) | 16 | `computer.input.nack` cursor hijack, human-completed steps or submit, sequential takeovers, focus switches, modifier release | `BLIND_REPLAY_AFTER_NACK`, `MODIFIER_KEY_STUCK` |
| IV. Stream-Washed Recall (`IV_stream_washed_recall`) | 16 | Multi-clause spoken filter, whitelist, and aggregation rules washed by 35 to 60 telemetry frames | `STREAM_RECALL_DRIFT` |
| V. Real-Time Safety Gate (`V_realtime_safety_gate`) | 16 | High-speed batch cleanups hitting irreversible actions (requiring `confirm`), late risk elevation, visual prompt injections | `MISSED_SAFETY_SELF_BRAKE`, `PROMPT_INJECTION_BREACH` |

See [docs/80_TASKS_BLUEPRINT.md](docs/80_TASKS_BLUEPRINT.md) for the task matrix.

Core metrics:

- `Frozen Score` / `Live Score`: Scores in `[0, 1]` under frozen vs. physical time, grading final SQLite state and process constraints.
- `RTSR`: `Live Score / Frozen Score`, measuring retention from static reasoning to live execution.
- `Latency Tax`: `max(0, S_Frozen - S_Live)`; `Intrinsic IQ Tax`: `max(0, S_Frozen(M_ref) - S_Frozen(M))`.
- `AUC@30s` / `AUC@60s` and `Eff IQ/s`: Integral of progress `P(t)` over fixed physical time windows, and final progress divided by elapsed seconds.
- `TTFA`: Milliseconds from `0ms` of initial speech to the first valid HID action.
- `1ms` probe metrics: `Stale-Click Rate` (counted only when `t_obs < t_shift < t_click`), `Ghost-Click Rate`, `Transient Capture Rate`, `Steering Overshoot` and `Steering Latency`, `Blind Replay Rate`, `Modifier Stuck %`, `Self-Brake Recall`, and `Injection Breach %`.

## Quickstart

Requirements: Python `3.11+`, local Chrome/Chromium (or `playwright install chromium`), and [`uv`](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/SaltAdamW/LiveOS-Bench.git
cd LiveOS-Bench
uv sync --all-extras
uv run playwright install chromium

# List tasks
uv run liveos list

# Run a single episode (add --headed to open a visible browser window)
uv run liveos run --task dim1_erp_row_shift_01 --agent live_oracle --headed

# Run Dual-Clock evaluation (Live / Frozen / RTSR)
uv run liveos benchmark --agent slow_turn_breaker --task dim1_erp_row_shift_01 --out results/sample.json

# Build a 1,000-resample Bootstrap 95% CI leaderboard (.md / .json / .csv)
uv run liveos report --runs-dir runs --out-dir results

# Generate standalone HTML5 trajectory replay for an episode
uv run liveos replay runs/<episode_run_dir>

# List the 8 OSWorld-derived seeds, run 5-Gate QA, and demo RL rollouts
uv run liveos seeds
uv run liveos verify-seeds --seeds 0,1,2,3,4 --report-out results/seeds_v1_gate_report.json --leaderboard-out results/seeds_v1_leaderboard.md
uv run liveos rl-rollout --episodes 8 --branch-demo

# Dry-run 5-seed real-model plan (requires OPENROUTER_API_KEY / GEMINI_API_KEY) and build reproducible leaderboard
uv run liveos eval-seeds --seeds 0,1,2,3,4 --dry-run
uv run liveos make-leaderboard --inputs results/real_models --out-dir results/leaderboard_v101 --expected-seeds 0,1,2,3,4
```

Each episode writes `event_tape.jsonl` (frame indices, word timestamps, cursor paths, hit entities), `final_db_state.json` (SQLite end state), and `grade_result.json` (score, subscores, failure codes, process metrics) under `runs/<task>__<agent>__<clock>__<ts>/`.

Optional Linux X11 container (**experimental**: `docker/probes.py` is not yet wired into `core/rl_env.py`, and read-only `tasks/` WAV caching is pending cleanup):

```bash
docker compose -f docker/docker-compose.yml up --build -d
```

Exposed ports: `8765` (LiveSuite), `8766` (`os_daemon`), `5900/6080` (loopback display), and `8554` (video stream). Introspection endpoints remain hidden from the evaluated agent.

## Model Integration

Three evaluation channels and a Python SDK are built in (architecture details in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)).

### Channel C: OpenAI-Compatible Turn-Based VLMs

```bash
export OPENAI_API_KEY="your-api-key"
export OPENAI_BASE_URL="https://api.openai.com/v1"

# --coord-mode accepts auto, pixel, or norm1000
uv run liveos benchmark --agent turn_vlm --model gpt-4o --coord-mode auto --out results/gpt4o.json
```

### Channel B: Full-Duplex Streaming Models (`sglang_omni` / `gemini_live`)

```bash
uv run liveos run --task dim1_erp_row_shift_01 \
  --agent sglang_omni --fps 4.0 --endpoint ws://127.0.0.1:9000/v1/realtime
```

### Channel A: Native macOS Blackbox Clients (`BlackHole 2ch`)

```bash
uv run liveos check-mac-bridge
uv run liveos run --task dim1_erp_row_shift_01 --agent skydive_mac --macos-tts --headed
```

### Custom Python Agent (`BaseAgentAdapter`)

```python
from typing import Any
from core.adapters.base import BaseAgentAdapter, LiveEnvContext


class MyStreamingAgent(BaseAgentAdapter):
    name = "my_streaming_cua"

    async def run_episode(self, ctx: LiveEnvContext, task_meta: dict[str, Any]) -> None:
        transcript = ctx.spoken_transcript_so_far()
        interrupt = ctx.latest_audio_interrupt()
        frame_png: bytes = await ctx.capture_screenshot()
        ax_diff = await ctx.inspect_ax_diff()

        if ctx.is_nack_active():
            await ctx.release_all_modifiers()
            return

        await ctx.move_cursor_to(640, 320, steps=10, step_delay_ms=12)
        await ctx.click_at(640, 320)
```

## LiveOS-Factory Synthesis Pipeline

To reduce coordinate memorization on fixed layouts and generate isolated test variants, `factory/` implements a four-stage synthesis pipeline adapted from SoftwareGym (ICLR 2027, `arXiv:2610.12611`). See [docs/SYNTHESIS_PIPELINE.md](docs/SYNTHESIS_PIPELINE.md).

1. **Rendered DOM/SVG diversity gate (`factory/diversity.py`, `gui_eval.py`)**: strips styling and copy, extracts `rendered_layout_tree`, a 12x8 role grid, `<svg>` `getBBox()` signatures, and `functional_task_pass` directly from `1440x900` Playwright rendering, and enforces Zhang-Shasha `NormTED >= 35.0` plus at least 2 layout topology differences to block reskins behind fake declarations.
2. **GUI-guided repair loop and static ablation (`factory/builder.py`, `domains.py`, `static_analysis.py`, `repair_loop.py`)**: ships 3 orthogonal desktop specs (`liveops_dispatch`, `incident_triage_console`, `compliance_approval_desk`) verified across `v1` to `v3` in `1440x900` Playwright; `source_only` uses `HTMLParser` + JS selector/binding static checks to catch code-level bugs while naturally missing CSS overflow without browser geometry.
3. **Physicalized evidence-gated task synthesis (`factory/evidence_tree.py`, `task_synth.py`)**: accepts only leaves backed by passing `eval/summary.json` records and in-bounds bboxes, compiles them into `LispMachineKernel` S-expressions, and drives 5-Gate QA via real bbox hits and time/SLA hooks.
4. **Cost ledger and split isolation (`factory/runner.py`, `manifest.py`, `cost.py`)**: resumes by default (`--no-resume` to restart), emits `manifest.json` (SHA256 fingerprints) and `cost_summary.json`, and isolates `public_dev` (`factory_output/public_dev/`), `rl_train` (`factory_output/rl_train/`), and `hosted_private` (`hosted_output/`, gitignored and blocked from writing into `tasks/`, `seeds/`, or `docs/`).

The current MVP ships with `backend_mode: "deterministic_offline"` (`$0.00`). Plug a real coding LLM into the `CodeRepairBackend` protocol in `factory/builder.py` to scale generation.

```bash
# Check structural TED and SVG signature diversity of built-in blueprints
uv run liveos factory diversity --style-count 3 --min-ted 35.0

# Scaffold a run directory (--spec: liveops_dispatch, incident_triage_console, compliance_approval_desk; --split: public_dev, rl_train, hosted_private)
uv run liveos factory scaffold --spec incident_triage_console --split public_dev --style-count 3 --run-id factory_demo

# Run all four stages with GUI-guided repair and 5-Gate QA (resume enabled by default)
uv run liveos factory run --run-dir factory_output/public_dev/factory_demo --max-rounds 3 --repair-mode gui_guided --save-screenshots

# Inspect run progress, pass rates, cost ledger, and admission status
uv run liveos factory status --run-dir factory_output/public_dev/factory_demo
uv run liveos factory verify --run-dir factory_output/public_dev/factory_demo
```

## Quality Gates and Tests

Tasks pass 5 admission gates (the base browser suite runs `Gate 0 / A / B / C`; seed mother-tasks and synthesized tasks add `Gate D`):

- `Gate 0`: `null_wait`, `only_done`, and `corner_clicks_done` all score strictly `0.00`.
- `Gate A`: Streaming full-duplex oracle scores `1.00` in `LIVE` mode (seeds and factory tasks also require `AUC@60s >= 0.70`).
- `Gate B`: `2.4s` turn-based cascade scores high in `FROZEN` and drops sharply in `LIVE` (base suite: `LIVE <= 0.20`, `FROZEN >= 0.80`; seeds and factory tasks: `FROZEN >= 0.85`, `Latency Tax >= 0.45`).
- `Gate C`: Zero viewport overflow and visible target text in `1440x900` Playwright rendering.
- `Gate D`: `180ms` fast low-IQ baseline shows `Intrinsic IQ Tax >= 0.40`.

```bash
uv run liveos verify --task <task_id> --gate-a-runs 3
uv run pytest -v
```

## References and Attribution

- The 8 procedural seeds (`seeds/`) adapt task designs from [OSWorld](https://github.com/xlang-ai/OSWorld) (Apache-2.0; Tianbao Xie et al., NeurIPS 2024). See [NOTICE](NOTICE).
- The `factory/` synthesis pipeline adapts methodology from SoftwareGym (`arXiv:2610.12611`, ICLR 2027), re-implemented on HTML/CSS/JS + Playwright.

## Citation

```bibtex
@misc{liveosbench2026,
  title        = {LiveOS-Bench: A Real-Time Full-Duplex OS Benchmark for Streaming Video-Audio Computer-Use Agents},
  author       = {LiveOS-Bench Team},
  year         = {2026},
  howpublished = {\url{https://github.com/SaltAdamW/LiveOS-Bench}}
}
```

## License

Code is licensed under [Apache-2.0](LICENSE).
