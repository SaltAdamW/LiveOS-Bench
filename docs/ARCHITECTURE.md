# LiveOS-Bench Technical Architecture

## 1. Why Not Extend `Harbor` Directly?

`Harbor` (the container evaluation base behind Terminal-Bench) assumes a static CLI workflow: feed `instruction.md` once, block on `agent.run()`, and execute a post-mortem shell script to write a scalar `reward.txt`. Five structural conflicts make it unsuitable as an execution kernel for full-duplex video/audio CUAs:

1. **No A/V Stream or Continuous HID Primitives**: Only `exec(bash) -> stdout`, lacking low-latency display streaming, bidirectional `20ms` audio frames, continuous `mousemove` trajectories, and modifier `hold/release` state tracking.
2. **Static Single-Shot Prompting**: Cannot monitor live cursor proximity (`<90px` from Submit) to inject mid-utterance voice steering or `computer.input.nack` physical mouse takeovers.
3. **Inability to Evaluate Host Blackbox Clients (`Skydive.app`)**: Cannot drive a macOS native desktop client that has no Python/CLI API and relies on screen capture + CoreAudio microphone input.
4. **No Physical vs. Virtual Clock Controller**: Cannot freeze environment dynamics during model inference (`--freeze-clock` vs. `--live-clock`) to separate GUI planning intelligence from real-time responsiveness.
5. **Post-Mortem Only Grading**: Cannot attribute millisecond process failures such as `Stale-Click`, `Ghost Double-Click`, `Steering Overshoot`, or `Modifier Stuck`.

**Design Decision**: Keep Harbor's **20% task-package ergonomics** (self-contained directory per task with seed, dual oracles, and verifier) so Coding Agents can synthesize tasks at scale, and build an **80% purpose-built real-time full-duplex kernel**.

---

## 2. Four-Module Real-Time Kernel

### Module 1: Unified Linux Desktop Container + `LiveSuite` + Invisible `probe.js`
- **Container Layer (`docker/`)**: Ubuntu 24.04 with `Xvfb (1440x900x24)`, `Openbox`, `Chromium`, `LibreOffice Calc`, `Dunst` transient notifications, `PulseAudio` (`LiveOS_Mic` / `LiveOS_Speaker`), `AT-SPI2` accessibility bus, `x11vnc` (`<3ms` localhost loopback), and `docker/os_daemon.py`.
- **Enterprise Multi-Window Workspace (`livesuite/`)**: SQLite-backed (`<20ms` WAL reset) multi-window workspace (`terminal`, `liveops`, `flowapprove`, `deskchat`, `pulseboard`, `calc`, plus `dunst` transient toast overlay).
- **Invisible 1ms Probe (`livesuite/static/probe.js`)**:
  - Zero DOM/pixel visual pollution.
  - Captures `mousemove`, `mousedown`, `mouseup`, `click`, `keydown`, `keyup` with monotonic `frameSeq`.
  - **Frame-Grounded Staleness Attribution**: Tracks rolling spatial bounding-box snapshots relative to the agent's latest observed visual frame timestamp (`t_obs`). If a layout shift occurs at `t_shift` where `t_obs < t_shift < t_click` and `(x, y)` hits a displaced record, `is_stale_click: true` and `historical_record_at_point` are recorded with 1ms precision.

### Module 2: Dual-Clock Controller (`core/clock.py`)
- `--live-clock`: Physical monotonic time flows continuously during model thinking. Audio streams at `1.0x`, transient `850ms` toasts expire, and row-jumps / telemetry washes advance relentlessly.
- `--freeze-clock`: Wraps VLM inference inside `async with clock.inference_window():`, pausing virtual timers, freezing browser `requestAnimationFrame` toast countdowns (`__LIVEOS_CLOCK_FROZEN`), optionally dispatching `SIGSTOP`/`SIGCONT` to container PIDs via `os_daemon.py`, and delivering static instruction transcripts immediately.
- **Derived Metric**: $\text{RTSR} = \frac{\text{Live-Clock Score}}{\text{Frozen-Clock Score}}$.

### Module 3: Three-Channel Agent Adapters (`core/adapters/`)
- **Channel A (`macos_host_bridge.py`)**: Borderless fullscreen `127.0.0.1` loopback + `BlackHole 2ch` virtual audio routing + `Ctrl+Space` wake + double-`Esc` emergency teardown for unattended evaluation of real macOS `Skydive.app`.
- **Channel B (`webrtc_stream.py`)**: Zero-B-frame GStreamer H.264 (`tune=zerolatency bframes=0`) + `20ms` Opus audio + on-demand `inspect_ax_diff()` (`AT-SPI2` / DOM incremental `AXDiff`) + real-time `computer.input.nack` push for `Gemini Live` and `sglang-omni`.
- **Channel C (`turn_screenshot.py`)**: OpenAI-compatible vision chat completion loop for turn-based VLMs (`DeepSeek-V4.1`, `Qwen4-VL`, `Claude`).

### Module 4: Millisecond Event Tape & Dual-Oracle CI Gate (`core/event_tape.py`, `ci/verify_task.py`)
- Every episode produces `event_tape.jsonl`, `final_db_state.json`, and `grade_result.json`.
- **`ci/verify_task.py`** enforces:
  - **Gate A (`oracle/live_oracle.py`)**: 3 consecutive `--live-clock` runs must score `1.00`.
  - **Gate B (`oracle/slow_turn_breaker.py`)**: `2.4s` turn-based VLM cascade must score `<= 0.20` under `--live-clock` and `>= 0.80` under `--freeze-clock`.
