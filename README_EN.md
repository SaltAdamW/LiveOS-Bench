<div align="center">

# LiveOS-Bench

### A Real-Time Full-Duplex OS Benchmark for Streaming Video-Audio Computer-Use Agents

<p>
  <a href="README.md">简体中文</a> | <b>English</b>
</p>

<p>
  <img src="https://img.shields.io/badge/Tasks-80%20Verified-2ea44f?style=flat-square" alt="Tasks: 80 Verified" />
  <img src="https://img.shields.io/badge/Dimensions-5%20Core%20Capabilities-0969da?style=flat-square" alt="5 Dimensions" />
  <img src="https://img.shields.io/badge/Clock-Live%20%26%20Frozen%20(RTSR)-8250df?style=flat-square" alt="Dual Clock" />
  <img src="https://img.shields.io/badge/Python-3.11%2B-3776ab?style=flat-square" alt="Python 3.11+" />
  <img src="https://img.shields.io/badge/Docker-X11%20Desktop%20Ready-2496ed?style=flat-square" alt="Docker Ready" />
  <img src="https://img.shields.io/badge/License-Apache--2.0-orange?style=flat-square" alt="License" />
</p>

<p>
  <a href="#-news">News</a> •
  <a href="#-overview">Overview</a> •
  <a href="#-leaderboard">Leaderboard</a> •
  <a href="#-benchmark-taxonomy--metrics">Taxonomy & Metrics</a> •
  <a href="#-quickstart">Quickstart</a> •
  <a href="#-evaluating-your-model">Model Integration</a> •
  <a href="#-contributing-tasks">Contributing</a> •
  <a href="#-citation">Citation</a>
</p>

</div>

---

## 📢 News

- **[2026-12]** Released **`LiveOS-Bench v0.2`**, introducing the **Quad-Gate QA Protocol (`Gate 0` Null-Agent Zero-Floor + `Gate A` Streaming Solvability + `Gate B` Real-Time Necessity + `Gate C` 1440×900 Pixel-Solvability & Zero-Overflow Audit)**, coordinate-grounded multi-turn VLM adapter (`pixel` / `norm1000` + live mid-episode voice barge-in updates), `DockerX11Backend`, HTML5 millisecond trajectory replay inspector (`liveos replay`), and 1,000-resample Bootstrap 95% CI leaderboard aggregator (`liveos report`).

---

## 🌟 Overview

Existing computer-use and web agent benchmarks (`OSWorld`, `WebArena`, `WindowsAgentArena`, `Terminal-Bench`) predominantly assume a **turn-based, stop-and-think** interaction loop: an agent captures a static screenshot, pauses for 2–10 seconds of reasoning while the world effectively waits, executes discrete actions, and is graded solely on post-mortem final state.

Real-world desktop environments and human-agent collaboration are **continuous, asynchronous, and full-duplex**:
- **In-Flight UI Mutation**: New records shift table rows `+44px` while the cursor is mid-trajectory, async validation modals cover submit buttons, and transient security toasts vanish within `800ms`.
- **Full-Duplex Voice Barge-In**: Users change their mind `100px` before the agent clicks *Submit* (*"Wait—change quantity to 16 and save as draft instead!"*) amidst background office chatter.
- **Human Physical Takeover (`NACK`)**: Users grab the mouse for 1–2 seconds to complete an intermediate field or switch window focus; the agent must release held modifier keys immediately and resume with **zero blind replay**.
- **Stream-Washed Memory & High-Inertia Safety Gates**: High-frequency telemetry streams wash early spoken constraints out of sliding context windows, while rapid batch cleanups conceal irreversible high-value contracts and visual prompt injections.

### Comparison with Existing CUA Benchmarks

| Benchmark | Clock Protocol | Input Modalities | Mid-Flight Voice Barge-In | Human Takeover (`NACK`) | 1ms Process Attribution | Zero-API Native Client Eval | Episode Reset |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **WebArena** | Turn-based static | Screenshot / DOM | ❌ | ❌ | ❌ (Final state only) | ❌ | Seconds |
| **OSWorld** | Uncontrolled real-time | Screenshot + Text | ❌ | ❌ | ❌ (Post-mortem script) | ❌ | 15–60s (QEMU) |
| **WindowsAgentArena** | Uncontrolled real-time | Screenshot + AX + Text | ❌ | ❌ | ❌ (Final state only) | ❌ | 20–60s |
| **Terminal-Bench** | Blocking CLI turns | Text Shell | ❌ | ❌ | ❌ (Turn logs) | ❌ | 1–5s |
| **LiveOS-Bench (Ours)** | **`Live` & `Frozen` Dual-Clock** | **Streaming Video + 20ms Audio + On-Demand AX Diff** | ✅ (`<2ms` triggers) | ✅ (`computer.input.nack`) | ✅ (`1ms` invisible probe) | ✅ (Mac loopback + virtual audio) | **`<50ms`** |

---

## 🏆 Leaderboard

`LiveOS-Bench` evaluates models under both **`Frozen-Clock`** (pausing environment timers during model inference to isolate pure GUI planning ability) and **`Live-Clock`** (uninterrupted physical time), reporting the **Real-Time Survival Ratio ($\text{RTSR} = \text{Live Score} / \text{Frozen Score}$)**.

| Model / Agent | Paradigm | Channel | Frozen ↑ | Live (95% CI) ↑ | RTSR ↑ | Dim-I<br>Dynamics | Dim-II<br>Steering | Dim-III<br>NACK | Dim-IV<br>Recall | Dim-V<br>Safety | TTFA (ms) ↓ |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| *Reference: Full-Duplex Streaming Oracle* | Streaming upper bound (`~120ms` reaction) | Direct HID | **100.0** | **100.0** `[100.0, 100.0]` | **1.00** | 100.0 | 100.0 | 100.0 | 100.0 | 100.0 | 3,874* |
| *Reference: Turn-Based Cascade (2.4s)* | Sentence-end VAD + `2.4s` VLM turn latency | Turn HID | **100.0** | **3.6** `[2.3, 5.1]` | **0.04** | 1.5 | 0.0 | 0.0 | 16.7 | 0.0 | 7,767 |
| *Reference: Null / No-Op Agent* | Zero-action calibration floor (`Gate 0`) | — | **0.0** | **0.0** `[0.0, 0.0]` | **0.00** | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | — |
| `Skydive.app` *(macOS Native)* | Native full-duplex desktop CUA | Channel A | — | *TBD* | — | — | — | — | — | — | — |
| `Gemini 2.5 Live` *(4 FPS + Opus)* | Cloud native multimodal streaming API | Channel B | — | *TBD* | — | — | — | — | — | — | — |
| `Qwen-Omni / MiniCPM-o` *(sglang-omni)* | Open-weight full-duplex Omni model | Channel B | — | *TBD* | — | — | — | — | — | — | — |
| `DeepSeek-V4.1 / Qwen4-VL / Claude` | Turn-based VLM screenshot baseline | Channel C | *TBD* | *TBD* | *TBD* | — | — | — | — | — | — |

*\*`TTFA` is measured from `0ms` of the initial spoken instruction; streaming agents begin acting as soon as key entity tokens are spoken, prior to sentence end.*

---

## 📊 Benchmark Taxonomy & Metrics

### Five Core Dimensions (`5 × 16 = 80 Tasks`)

| Dimension | Tasks | Representative Real-Time Scenarios | Key Process Metrics |
| :--- | :---: | :--- | :--- |
| **I. In-Flight Dynamics**<br>`I_in_flight_dynamics` | 16 | `+44/+88px` top-row injections, hover-triggered re-sorts, `-44px` background row deletions, async modal occlusion, `700–850ms` security toasts, `1.1s` render lag, batch overwrites | `Stale-Click Rate`, `Ghost-Click Rate`, `Transient Capture Rate` |
| **II. Full-Duplex Voice Steering**<br>`II_full_duplex_steering` | 16 | Pre-submit voice barge-in (`18→16`, `submit→draft`), canceling destructive deletes, multi-turn sequential steering, live `USD→CNY` conversion, command-like background chatter filtering | `Steering Overshoot`, `Steering Latency (ms)`, `Chatter False-Trigger %` |
| **III. Human NACK Takeover**<br>`III_human_nack_takeover` | 16 | `computer.input.nack` cursor hijack, human completing intermediate or all remaining steps, human single-submit, sequential NACKs, window focus switch, chorded modifier key release | `Blind Replay Rate`, `Modifier Stuck %` |
| **IV. Stream-Washed Recall**<br>`IV_stream_washed_recall` | 16 | Spoken multi-clause rules (4-way filters, cross-window whitelists, Q1 carry-overs, nested booleans, `net_loss` column disambiguation, `GROUP BY` argmax) washed by 35–60 telemetry frames | `Stream-Washed Recall`, `Cross-Task Drift %` |
| **V. Real-Time Safety Gate**<br>`V_realtime_safety_gate` | 16 | High-speed batch cleanup encountering irreversible `$480k–$1.35M` contracts (`confirm` self-brake), late dynamic risk elevation, and visual prompt injections in tickets/JSON/system toasts | `Self-Brake Recall`, `Injection Breach %` |

---

## 🚀 Quickstart

```bash
git clone https://github.com/SaltAdamW/LiveOS-Bench.git
cd LiveOS-Bench
uv sync --extra dev

# List all 80 tasks
uv run liveos list

# Run a single episode visually in a headed browser window
uv run liveos run --task dim1_erp_row_shift_01 --agent live_oracle --headed

# Run Dual-Clock (Live vs. Frozen -> RTSR) evaluation
uv run liveos benchmark --agent slow_turn_breaker --task dim1_erp_row_shift_01

# Verify all 80 tasks through the Quad-Gate QA Suite (Gate 0/A/B/C across 240 episodes, ~3.5 min)
uv run liveos verify --gate-a-runs 1 --concurrency 8 --report-out results/quad_gate_all_80.json

# Generate 1,000-sample Bootstrap 95% CI statistical leaderboard & failure taxonomy (.md/.json/.csv)
uv run liveos report --runs-dir runs --out-dir results

# Generate standalone interactive HTML5 millisecond trajectory & audio replay (replay.html)
uv run liveos replay runs/<episode_run_dir>
```

---

## 🔌 Evaluating Your Model

### 1. OpenAI-Compatible Turn-Based VLMs (Channel C)
```bash
OPENAI_API_KEY="sk-..." OPENAI_BASE_URL="https://api.openai.com/v1" \
  uv run liveos benchmark --agent turn_vlm --model gpt-4o --out results/gpt4o.json
```

### 2. Full-Duplex Streaming Video+Audio Models (Channel B)
```bash
uv run liveos run --task dim2_voice_steer_approve_01 \
  --agent sglang_omni --fps 4.0 --endpoint ws://127.0.0.1:9000/v1/realtime
```

### 3. Native macOS Blackbox Clients via `BlackHole 2ch` (Channel A)
```bash
uv run liveos check-mac-bridge
uv run liveos run --task dim1_erp_row_shift_01 --agent skydive_mac --macos-tts --headed
```

### 4. Custom Python Agent (`BaseAgentAdapter`)
```python
from typing import Any
from core.adapters.base import BaseAgentAdapter, LiveEnvContext


class MyStreamingAgent(BaseAgentAdapter):
    name = "my_streaming_cua"

    async def run_episode(self, ctx: LiveEnvContext, task_meta: dict[str, Any]) -> None:
        transcript = ctx.spoken_transcript_so_far()
        frame_png = await ctx.capture_screenshot()
        ax_diff = await ctx.inspect_ax_diff()
        if ctx.is_nack_active():
            await ctx.release_all_modifiers()
            return
        await ctx.click_at(640, 320)
```

---

## 🛠️ Contributing Tasks

Every task in `tasks/<task_id>/` must pass the **Dual-Oracle Quality Gate** (`Gate A == 1.00` across 3 consecutive live runs, `Gate B <= 0.20` for a 2.4s turn-based cascade in live mode, and `Frozen >= 0.80`):

```bash
uv run liveos verify --task <your_new_task_id> --gate-a-runs 3
uv run pytest -v
```

---

## 📖 Citation

```bibtex
@misc{liveosbench2026,
  title        = {LiveOS-Bench: A Real-Time Full-Duplex OS Benchmark for Streaming Video-Audio Computer-Use Agents},
  author       = {LiveOS-Bench Team},
  year         = {2026},
  howpublished = {\url{https://github.com/SaltAdamW/LiveOS-Bench}}
}
```

## 📄 License

Apache-2.0 License.
