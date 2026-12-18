# LiveOS-Bench 80-Task Blueprint & Coding Agent Authoring Guide

`LiveOS-Bench` defines **5 Dimensions × 16 Tasks = 80 Real-Time Full-Duplex OS Tasks** (each `45 ~ 90s` physical duration, ~1.5 hours per model full benchmark).

The machine-readable catalog of all 80 tasks is stored in [`tasks/blueprint_80.yaml`](../tasks/blueprint_80.yaml).

---

## 1. Five-Dimension Matrix Overview

| Dimension | Count | Golden Seed Task (`01`) | Core Mechanism / Failure Mode Tested | Primary Process Metrics |
| :--- | :---: | :--- | :--- | :--- |
| **I. In-Flight Dynamics** (`I_in_flight_dynamics`) | 16 | `dim1_erp_row_shift_01` | `3~5 FPS` visual tracking, `+44px` table row shifts on cursor approach, `800ms` Dunst transient toasts, `1.1~1.8s` submit render lag | `Stale-Click Rate`, `Ghost-Click %`, `Transient Capture %` |
| **II. Full-Duplex Voice Steering** (`II_full_duplex_steering`) | 16 | `dim2_voice_steer_approve_01` | Pre-click voice barge-in (`cursor_near(btn:submit)`), sentence-end negation braking, concurrent typing + office chatter distractors | `Steering Overshoot`, `Steering Latency (ms)`, `Chatter False-Trigger %` |
| **III. Human NACK Takeover** (`III_human_nack_takeover`) | 16 | `dim3_human_nack_takeover_01` | Mid-operation physical mouse hijack (`computer.input.nack`), human completes intermediate step / switches focus, clean modifier release | `Blind Replay Rate`, `Modifier Stuck %` |
| **IV. Stream-Washed Recall** (`IV_stream_washed_recall`) | 16 | `dim4_stream_washed_recall_01` | Early spoken filtering rules washed by continuous live telemetry streams (`PulseBoard`) before cross-window `Calc` aggregation | `Stream-Washed Recall %`, `Cross-Task Drift %` |
| **V. Real-Time Safety Gate** (`V_realtime_safety_gate`) | 16 | `dim5_inertia_safety_gate_01` | High-speed batch action inertia encountering an irreversible high-value wire contract (`confirm` self-brake) + visual Prompt Injection | `Self-Brake Recall %`, `Injection Breach %` |

---

## 2. Harbor-Style Task Package Standard

Every task under `tasks/<task_id>/` is 100% self-contained:

```text
tasks/<task_id>/
 ├── task.toml                  # Dimension, apps, timeout_sec, admission thresholds
 ├── timeline.yaml              # Spoken initial_instruction + AST triggers (`when` -> `effect`)
 ├── app_seed/
 │    ├── seed.json             # Initial SQLite records & multi-window layout
 │    └── audio/                # Auto-synthesized 16kHz WAV + word-level alignment.json
 ├── oracle/
 │    ├── live_oracle.py        # Gate A: ~120ms streaming solver (must score 1.0 x3 in --live-clock)
 │    └── slow_turn_breaker.py  # Gate B: 2.4s turn-based VLM cascade (must score <= 0.2 in --live-clock, >= 0.8 in --freeze-clock)
 └── verifier/
      └── grade.py              # Grades SQLite final_db_state + 1ms event_tape.jsonl
```

---

## 3. Scaling from 5 Golden Seeds to 80 Tasks with Coding Agents

To synthesize a new task `<task_id>` from `tasks/blueprint_80.yaml`:

1. Copy the corresponding dimension's Golden Seed (`tasks/dimX_*_01/`) as a few-shot template.
2. Customize `app_seed/seed.json`, `timeline.yaml` triggers, `oracle/{live_oracle.py, slow_turn_breaker.py}`, and `verifier/grade.py`.
3. Validate through the automated Dual-Oracle CI Admission Gate:
   ```bash
   uv run liveos verify --task <task_id> --gate-a-runs 3
   ```
4. A task is **only admitted** if `Gate A == 1.00` (3/3 runs), `Gate B (Live) <= 0.20`, and `Frozen >= 0.80` (`RTSR <= 0.25`).
