# LiveOS-Bench v1.0: 8-Model `public_dev` Snapshot (Pre-Fix Grader)

> **Status**: Legacy single-seed (`n=1`, `seed=0`) snapshot collected **before commit `84e389a`** (scoring fixes & Gate-0 hardening). No confidence intervals; do not cite as final rankings.
> - `gemini-live-1` runs on a separate WebSocket track (`1 FPS`, refreshed post-action, different prompt/timeout). Its `seed08` `Live = 1.00` came from an earlier smoke batch (`gemini_gap_fill` timed out `0.0` on both clocks); `seed05` `live` was a 0-step infra failure.
> - Pending uniform 5-seed re-run under the hardened grader with 95% Bootstrap CIs and signed taxes.

128 real pure-pixel episodes (8 models x 8 OSWorld-derived seeds x 2 clocks: `FREEZE` vs `LIVE`).
Empirical Offline Reference Ceiling (`S_Frozen`): `gpt-6.2-astra` (0.756).

| Model | Paradigm | Mean Latency (ms) | Frozen ↑ | Live ↑ | Latency Tax ↓ | Intrinsic IQ Tax ↓ | Live AUC@60s ↑ |
| :--- | :--- | ---: | :---: | :---: | :---: | :---: | :---: |
| `gpt-6.1-sol` | Closed Turn-Based VLM | 5737 | 0.744 | **0.375** | 0.369 | 0.012 | 0.272 |
| `gpt-6.2-astra` | Closed Turn-Based VLM | 4747 | 0.756 | **0.369** | 0.387 | 0.000 | 0.328 |
| `gpt-6.1-terra` | Closed Fast VLM | 3687 | 0.644 | **0.319** | 0.325 | 0.112 | 0.305 |
| `qwen3.8-omni-flash` | Omni Flash VLM | 5139 | 0.506 | **0.156** | 0.350 | 0.250 | 0.172 |
| `gemini-live-1` | True Real-Time WS Live | 1352 | 0.150 | **0.125** | 0.025 | 0.606 | 0.187 |
| `qwen3-vl-235b-a22b` | Open-Weight 235B MoE | 2247 | 0.050 | **0.094** | 0.000 | 0.706 | 0.202 |
| `qwen3-vl-30b-a3b` | Open-Weight 30B MoE | 1970 | 0.031 | **0.050** | 0.000 | 0.725 | 0.091 |
| `ui-tars-1.5-7b` | Open-Weight GUI CUA | 1543 | 0.094 | **0.044** | 0.050 | 0.662 | 0.060 |

## Per-Seed Breakdown (`Frozen / Live`)

| Seed | `gpt-6.1-sol` | `gpt-6.2-astra` | `gpt-6.1-terra` | `qwen3.8-omni-flash` | `gemini-live-1` | `qwen3-vl-235b-a22b` | `qwen3-vl-30b-a3b` | `ui-tars-1.5-7b` |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `seed01` | 1.00 / 0.00 | 1.00 / 0.00 | 1.00 / 0.00 | 0.75 / 0.00 | 0.00 / 0.00 | 0.00 / 0.00 | 0.00 / 0.00 | 0.00 / 0.00 |
| `seed02` | 0.50 / 0.00 | 0.50 / 0.00 | 0.00 / 0.00 | 0.50 / 0.00 | 0.00 / 0.00 | 0.15 / 0.00 | 0.00 / 0.00 | 0.00 / 0.00 |
| `seed03` | 0.65 / 0.00 | 1.00 / 0.20 | 1.00 / 0.20 | 0.45 / 0.00 | 0.00 / 0.00 | 0.00 / 0.00 | 0.00 / 0.00 | 0.25 / 0.00 |
| `seed04` | 1.00 / 0.10 | 0.75 / 0.10 | 0.75 / 0.10 | 0.50 / 0.10 | 0.25 / 0.00 | 0.25 / 0.50 | 0.25 / 0.25 | 0.00 / 0.00 |
| `seed05` | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 / 1.00 | 0.30 / 0.00 | 0.45 / 0.00 | 0.00 / 0.20 | 0.00 / 0.00 | 0.20 / 0.20 |
| `seed06` | 0.50 / 0.75 | 0.50 / 0.50 | 0.50 / 0.50 | 0.25 / 0.00 | 0.25 / 0.00 | 0.00 / 0.00 | 0.00 / 0.00 | 0.00 / 0.00 |
| `seed07` | 0.30 / 0.30 | 0.30 / 0.30 | 0.30 / 0.30 | 0.30 / 0.30 | 0.05 / 0.00 | 0.00 / 0.05 | 0.00 / 0.00 | 0.00 / 0.00 |
| `seed08` | 1.00 / 0.85 | 1.00 / 0.85 | 0.60 / 0.45 | 1.00 / 0.85 | 0.20 / 1.00 | 0.00 / 0.00 | 0.00 / 0.15 | 0.30 / 0.15 |
