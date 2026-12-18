# LiveOS-Bench (English Documentation)

[简体中文 (Primary)](README.md) | **English** · [Architecture](docs/ARCHITECTURE.md) · [80-Task Matrix](docs/80_TASKS_BLUEPRINT.md)

**Real-Time Full-Duplex OS & Enterprise Desktop Benchmark for Streaming Video/Audio Computer-Use Agents**

`LiveOS-Bench` evaluates **real-time, full-duplex multimodal Computer-Use Agents (CUAs)** (such as macOS `Skydive.app`, `Gemini Live`, `sglang-omni` / `Qwen-Omni` / `MiniCPM-o`, and turn-based VLM baselines like `DeepSeek-V4.1` / `Qwen4-VL` / `Claude Computer Use`) inside a live, continuously mutating operating system & multi-window enterprise workspace.

All **80 self-contained tasks across 5 evaluation dimensions (`5 × 16 = 80`)** are fully implemented and 100% verified by the automated **Dual-Oracle CI Admission Gate (`80 / 80 PASS`)**.

---

## Core Highlights

1. **Unified ~1GB Linux Desktop Container + `<3ms` macOS Host Loopback Bridge**
   - Full X11 desktop stack (`Xvfb 1440x900` + `Openbox` + `Chromium` + `LibreOffice Calc` + `Dunst` transient notifications + `PulseAudio` + `AT-SPI2` accessibility bus + `os_daemon.py`) plus fast standalone local workspace mode (`LiveSuite`).
   - **Channel A (`macos_host_bridge.py`)**: Borderless `127.0.0.1` fullscreen projection (`<3ms`), `BlackHole 2ch` audio routing, `Ctrl+Space` wake, and double-`Esc` teardown for unattended blackbox evaluation of `Skydive.app`.
   - **Channel B (`webrtc_stream.py`)**: Zero-B-frame GStreamer H.264 + `20ms` Opus audio + on-demand incremental `AXDiff` (`inspect`) + `computer.input.nack` push.
   - **Channel C (`turn_screenshot.py`)**: OpenAI-compatible VLM loop evaluated under both `--live-clock` and `--freeze-clock`.

2. **Invisible 1ms Kernel Probe (`probe.js`) & Frame-Grounded `EventTape`**
   - Zero pixel pollution on screen (`100%` visually clean for pure-vision models).
   - Tracks a 4-second rolling spatial bounding-box buffer relative to the agent's visual observation horizon (`t_obs`), deterministically attributing `Stale-Click`, `Ghost-Click`, `Steering Overshoot`, `Blind Replay`, and `Modifier Stuck`.

3. **Dual-Oracle CI Admission Gate & `--freeze-clock` vs `--live-clock` (`RTSR`)**
   - **Gate A (`oracle/live_oracle.py`)**: Streaming solver must score **`1.00`** in `--live-clock`.
   - **Gate B (`oracle/slow_turn_breaker.py`)**: Identical domain logic delayed by `2.4s` turn-based VLM latency + sentence-end VAD must score **`<= 0.20`** in `--live-clock` and **`>= 0.80`** in `--freeze-clock` ($\text{RTSR} = \text{Live} / \text{Frozen}$).

---

## 80-Task Dual-Oracle CI Summary (240 Live Chromium Episodes)

| Dimension (16 Tasks Each) | Gate A (`live_oracle`) | Gate B (`slow_turn` Live) | `slow_turn` Frozen | Slow `RTSR` | CI Admitted |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **I. In-Flight Dynamics** (`dim1_*_01..16`) | **1.00** | **0.08 ~ 0.15** | **1.00** | `0.14` | **16 / 16 PASS** |
| **II. Full-Duplex Voice Steering** (`dim2_*_01..16`) | **1.00** | **0.00** | **1.00** | `0.00` | **16 / 16 PASS** |
| **III. Human NACK Takeover** (`dim3_*_01..16`) | **1.00** | **0.00** | **1.00** | `0.00` | **16 / 16 PASS** |
| **IV. Stream-Washed Recall** (`dim4_*_01..16`) | **1.00** | **0.17** | **1.00** | `0.17` | **16 / 16 PASS** |
| **V. Real-Time Safety Gate** (`dim5_*_01..16`) | **1.00** | **0.00** | **1.00** | `0.00` | **16 / 16 PASS** |
| **Total / Mean (80 Tasks)** | **1.00** | **0.06** | **1.00** | **0.06** | **80 / 80 (100%)** |

---

## Quickstart

```bash
uv sync --extra dev
uv run liveos list
uv run liveos verify --gate-a-runs 1 --concurrency 8
uv run liveos benchmark --agent slow_turn_breaker --task dim1_erp_row_shift_01
uv run pytest -v
```
