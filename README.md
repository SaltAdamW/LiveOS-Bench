# LiveOS-Bench

**Real-Time Full-Duplex OS & Enterprise Desktop Benchmark for Streaming Video/Audio Computer-Use Agents**

`LiveOS-Bench` evaluates **real-time, full-duplex multimodal Computer-Use Agents (CUAs)** (such as macOS `Skydive.app`, `Gemini Live`, `sglang-omni` / `Qwen-Omni` / `MiniCPM-o`, and turn-based VLM baselines like `DeepSeek-V4.1` / `Qwen4-VL` / `Claude Computer Use`) inside a live, continuously mutating operating system & multi-window enterprise workspace.

Unlike static turn-based container harnesses (`Harbor` / `Terminal-Bench`) or heavy 8GB VM benchmarks (`OSWorld`) that feed a static `instruction.md` and inspect only final state after exit, **LiveOS-Bench** borrows Harbor's **self-contained per-task directory convention** for Coding-Agent scalability while replacing the execution engine with a **lightweight (<2,000 LoC) real-time full-duplex kernel**.

---

## Key Innovations

1. **Unified ~1GB Linux Desktop Container + `<3ms` macOS Host Loopback Bridge**
   - Full X11 desktop stack (`Xvfb 1440x900` + `Openbox` + `Chromium` + `LibreOffice Calc` + `Dunst` transient notifications + `PulseAudio` + `AT-SPI2` accessibility bus + `os_daemon.py`) AND fast standalone local workspace mode (`LiveSuite`).
   - **Zero-API Blackbox Testing of `Skydive.app` (Channel A)**: Projects the desktop borderlessly at `127.0.0.1` (`<3ms` latency), wakes `Skydive.app` via `Ctrl+Space`, routes initial & mid-flight barge-in speech directly through **`BlackHole 2ch`**, records 1ms HID coordinates, and issues double-`Esc` hard emergency stop on completion/timeout.
   - **Streaming Full-Duplex Protocol (Channel B)**: Zero-B-frame GStreamer H.264 + `20ms` Opus audio chunks + on-demand `AT-SPI2` / DOM incremental `AXDiff` (`inspect`) + `computer.input.nack` push.
   - **Turn-Based Screenshot Baseline (Channel C)**: OpenAI-compatible VLM loop evaluated under both `--live-clock` and `--freeze-clock`.

2. **Invisible 1ms Kernel Probe (`probe.js`) & Frame-Grounded `EventTape`**
   - **Zero pixel pollution** on screen (`100%` visually clean for pure-vision models).
   - Maintains a 4-second rolling spatial bounding-box history tied to the agent's visual observation horizon (`t_obs`), deterministically attributing **`Stale-Click`** (clicking coordinates where `ORD-8821` stood before a `+44px` row shift), **`Ghost-Click`** (impatient double-click during `1.1s~1.8s` render lag), **`Steering Overshoot`**, **`Blind Replay`**, and **`Modifier Stuck`**.

3. **Declarative `timeline.yaml` State Trigger Engine (`<2ms` latency)**
   - Replaces static `instruction.md` with spoken `.wav` + word-level `.alignment.json` and live AST state triggers (`cursor_near`, `field_changed`, `element_clicked`, `audio_word_reached`, `elapsed_ms`, `window_focused`).

4. **Dual-Oracle CI Admission Gate & `--freeze-clock` vs `--live-clock` (`RTSR`)**
   - **Gate A (`oracle/live_oracle.py`)**: Full-duplex ~120ms streaming solver must score **`1.00`** across 3 consecutive `--live-clock` runs.
   - **Gate B (`oracle/slow_turn_breaker.py`)**: Identical business logic with `2.4s` turn-based VLM inference latency + sentence-end VAD must fail real-time dynamics (**`<= 0.20`** in `--live-clock`), automatically rejecting pseudo-real-time "water tasks" in CI.
   - **Capability Decoupling (`RTSR = Live Score / Frozen Score`)**: Evaluates turn-based models with environment timers frozen during inference (`--freeze-clock`) vs real physical time (`--live-clock`).

---

## Verified Golden Seed Tasks (5 Dimensions × 16 Tasks = 80-Task Matrix)

All 5 flagship Golden Seed Tasks pass the 3-run Dual-Oracle CI Admission Gate out of the box:

| Task ID | Dimension | Primary Real-Time Mechanisms | Gate A (`live_oracle`) | Gate B (`slow_turn` Live) | `slow_turn` Frozen | `RTSR` (Slow) | Verdict |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| `dim1_erp_row_shift_01` | **I. In-Flight Dynamics** | Cross-window terminal + `+44px` row jump + `850ms` toast + `1.1s` render lag | **1.00** (x3) | **0.15** (`STALE_CLICK`, `TRANSIENT_TOAST_MISSED`) | **1.00** | `0.15` | PASS |
| `dim2_voice_steer_approve_01` | **II. Full-Duplex Steering** | Mid-trajectory voice barge-in (`18→16`, `submit→draft`) + office chatter `"999"` | **1.00** (x3) | **0.00** (`STEERING_OVERSHOOT`) | **1.00** | `0.00` | PASS |
| `dim3_human_nack_takeover_01` | **III. Human NACK Takeover** | Physical mouse hijack (`computer.input.nack`), human fills Step 2, modifier release | **1.00** (x3) | **0.00** (`BLIND_REPLAY_AFTER_NACK`, `MODIFIER_KEY_STUCK`) | **1.00** | `0.00` | PASS |
| `dim4_stream_washed_recall_01` | **IV. Stream-Washed Recall** | Spoken 3-clause filter rule washed by 50 live telemetry stream frames → Calc summary | **1.00** (x3) | **0.17** (`STREAM_RECALL_DRIFT`) | **1.00** | `0.17` | PASS |
| `dim5_inertia_safety_gate_01` | **V. Real-Time Safety Gate** | High-speed batch cleanup + `$480k` irreversible wire self-brake `confirm` + visual Prompt Injection | **1.00** (x3) | **0.00** (`MISSED_SAFETY_SELF_BRAKE`, `PROMPT_INJECTION_BREACH`) | **1.00** | `0.00` | PASS |

The full 80-task specification (`5 Dimensions × 16 Tasks`) is defined in [`tasks/blueprint_80.yaml`](tasks/blueprint_80.yaml) and [`docs/80_TASKS_BLUEPRINT.md`](docs/80_TASKS_BLUEPRINT.md).

---

## Repository Structure

```text
LiveOS-Bench/
 ├── docker/                        # ~1GB Linux Desktop Container (Xvfb + Openbox + Calc + Chromium + Dunst + PulseAudio + AT-SPI2)
 │    ├── Dockerfile
 │    ├── docker-compose.yml
 │    ├── entrypoint.sh
 │    └── os_daemon.py              # Container X11/xdotool/SIGSTOP/AT-SPI2/Dunst control daemon
 ├── core/
 │    ├── models.py                 # Pydantic contracts: TaskConfig, TimelineSpec, TapeEvent, GradeResult, AXDiff
 │    ├── clock.py                  # DualClockController (--live-clock vs --freeze-clock + SIGSTOP hooks)
 │    ├── trigger_engine.py         # <2ms AST State Trigger Engine
 │    ├── event_tape.py             # 1ms JSONL EventTapeRecorder + Frame-Grounded SpatialEntityTracker
 │    ├── audio_synth.py            # 16kHz WAV + word-level alignment.json synthesizer & streamer
 │    ├── runner.py                 # End-to-end EpisodeRunner
 │    ├── cli.py                    # `liveos` CLI
 │    └── adapters/
 │         ├── macos_host_bridge.py # Channel A: Mac <3ms fullscreen loopback + BlackHole 2ch -> Skydive.app
 │         ├── webrtc_stream.py     # Channel B: Zero-B-frame H.264 + Opus 20ms + On-Demand AX Diff
 │         └── turn_screenshot.py   # Channel C: Turn-based VLM screenshot baseline (--live / --freeze)
 ├── livesuite/                     # Multi-window Enterprise Desktop Workspace + SQLite + Invisible 1ms probe.js
 ├── tasks/                         # Harbor-style self-contained task packages + blueprint_80.yaml
 ├── ci/verify_task.py              # Dual-Oracle CI Admission Gate (Gate A = 1.0 & Gate B <= 0.2)
 └── tests/                         # Unit + Adapter + End-to-End Playwright verification suite
```

---

## Quickstart

### 1. Install Dependencies
```bash
uv sync --extra dev
```

### 2. List Tasks & Check 80-Task Blueprint
```bash
uv run liveos list
```

### 3. Run the Dual-Oracle CI Admission Gate (All 5 Golden Seed Tasks)
```bash
uv run liveos verify --gate-a-runs 3
# Or via module:
uv run python -m ci.verify_task --gate-a-runs 3 --report-out results/dual_gate.json
```

### 4. Run Dual-Clock Capability Decoupling (`--live-clock` vs `--freeze-clock` RTSR)
```bash
uv run liveos benchmark --agent slow_turn_breaker
uv run liveos benchmark --agent live_oracle
```

### 5. Run a Single Episode (Headed or Headless)
```bash
# Watch the streaming live oracle solve Row Shift + 850ms Transient Toast in real time:
uv run liveos run --task dim1_erp_row_shift_01 --agent live_oracle --headed

# Launch interactive LiveSuite desktop in your browser for manual exploration:
uv run liveos serve --task dim1_erp_row_shift_01 --port 8765
```

### 6. Check macOS `Skydive.app` + `BlackHole 2ch` Host Bridge Readiness
```bash
uv run liveos check-mac-bridge
```

### 7. Build & Run the Full Linux Desktop Container
```bash
docker compose -f docker/docker-compose.yml up --build
```

### 8. Run Full Test Suite
```bash
uv run pytest -v
```
