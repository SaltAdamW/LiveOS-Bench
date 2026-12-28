# LiveOS-Bench

面向实时全双工多模态桌面智能体的操作系统评测基准与强化学习环境。

简体中文 | [English](README_EN.md)

[中文官网](https://saltadamw.github.io/LiveOS-Bench/zh/) · [Website (EN)](https://saltadamw.github.io/LiveOS-Bench/) · [v1.0.1 Release](https://github.com/SaltAdamW/LiveOS-Bench/releases/tag/v1.0.1) · [8 模型实测榜](results/MASTER_LEADERBOARD_8_MODELS.md) · [前沿调研与路线图](docs/BENCHMARK_SURVEY_AND_DEEPENING_PLAN.md) · [Lisp Machine 与 RL 文档](docs/RL_ENV_AND_LISP_MACHINE.md) · [合成流水线文档](docs/SYNTHESIS_PIPELINE.md)

项目亦常被检索为 `LiveOS Bench` 或 `liveosbench`。当前仓库包含 1440×900 Web/Python 桌面仿真底座（`LiveSuite` + `livesuite/osworld_apps.py`，非原生 VM）、适配器、`1ms` 探针、`LispMachineKernel`、`LiveOS-Factory` 离线 MVP（`deterministic_offline`），以及目前作为 **`public_dev`** 公开的 80 道任务（`tasks/`）与 8 道 `OSWorld` 衍生种子母题（`seeds/`）。`LiveOS-Factory` 另提供被 `.gitignore` 隔离的 `hosted_output/` 目录，用于后续生成真正不入仓的私有正式评测集。

## 更新日志

- **2026-12-25**：发布 `LiveOS-Bench v1.0.1`（[v1.0.1](https://github.com/SaltAdamW/LiveOS-Bench/releases/tag/v1.0.1)）：
  - **真实环境物理与跨 seed 几何随机化**：移除 `core/seed_agents.py` 中慢模型动作篡改逻辑，改为由 `core/rl_env.py` 与 `seeds/seed05..08` 的真实报价窗口、文档流漂移、NACK 抢键窗口与 SLA 超时自然产生延迟惩罚；在 `seeds/base.py` 新增 `derive_layout_config`（含 `layout_family` 与 `seed>=200` OOD 布局族），跨 `seed=0..9` 全部 8/8 母题实现 `unique_pure_geoms = 10/10` 与 `0px` DOM 对齐；补全 `snapshot_world` / `restore_world`（深拷贝 `EventTape` 与全部运行时字段）并接入 `ProgressPoint.cumulative_penalty`。
  - **扣罚净分 Anytime 指标与单源榜单 CLI**：`core/anytime_metrics.py` 改为对扣罚净分 `max(0, progress - cumulative_penalty)` 积分 `AUC@30s / AUC@60s`，新增 `signed_latency_tax`、`signed_iq_tax`、95% Bootstrap CI（1,000 次）与池化 `grounding_miss_rate`；新增 `scripts/make_leaderboard.py` 并接入 `liveos make-leaderboard` 与 `liveos eval-seeds`（基础设施失败标 `N/A` 剔除均值，HTTP 与 WS 分轨，输出脱敏 JSON 与 SHA256 manifest）。
  - **`LiveOS-Factory` 真实 DOM/SVG 门禁与多域扩展**：在 1440×900 Playwright 中直接抽取真实渲染 `rendered_layout_tree`、12×8 角色栅格、`<svg>` `getBBox()` 签名与 `functional_task_pass` 阻断假声明换皮；扩充为 3 个正交桌面 spec（`liveops_dispatch`、`incident_triage_console`、`compliance_approval_desk`）；新增 `factory/static_analysis.py` 替换伪 `source_only` 空实现，物理化 5-Gate 验收。
  - **前沿调研与路线图**：新增 [docs/BENCHMARK_SURVEY_AND_DEEPENING_PLAN.md](docs/BENCHMARK_SURVEY_AND_DEEPENING_PLAN.md)，梳理并核验 48 篇 arXiv 文献，给出 v1.5 / v2.0 深化路线图。
- **2026-12-24**：合入评测修复与发布卫生补丁（`84e389a`）：封堵非 `confirm` 动作的 `target` 旁路、`seed02` 缺省补行号、`seed08` `reason` 子串扫串与安全里程碑永久锁存，修复 `think_ms` 中途 SLA 罚分竞态，`Gate 0` 扩充 `null_wait` / `only_done` / `corner_clicks_done` 三类平凡策略；移除脚本中私用代理默认值与本机路径，`pyproject.toml` 补入 `factory`，补全 202 行 Apache-2.0 `LICENSE` 与 `OSWorld` `NOTICE`。
- **2026-12-22**：合入 `LiveOS-Factory` 四阶段合成流水线 MVP（`factory/`，当前为 `deterministic_offline` 后端，[docs/SYNTHESIS_PIPELINE.md](docs/SYNTHESIS_PIPELINE.md)），并同步此前 8 模型 128 局 `public_dev` 快照表（[MASTER_LEADERBOARD_8_MODELS.md](results/MASTER_LEADERBOARD_8_MODELS.md)，待按新判分器同批 5-seed 重跑）。
- **2026-12-21**：发布 `LiveOS-Bench v1.0`（[v1.0.0](https://github.com/SaltAdamW/LiveOS-Bench/releases/tag/v1.0.0)），新增 `LispMachineKernel`（`core/lisp_machine.py`）、`AUC@30s / AUC@60s` 与双税指标（`core/anytime_metrics.py`）、`LiveOSRLEnv`（`core/rl_env.py`）、8 道参数化种子母题（`seeds/`）及实验性 X11 守护进程（`docker/`，尚未接入 `core/rl_env.py`）。详见 [docs/RL_ENV_AND_LISP_MACHINE.md](docs/RL_ENV_AND_LISP_MACHINE.md)。
- **2026-12**：发布 `LiveOS-Bench v0.2`，引入四重质量门禁（`Gate 0 / A / B / C`）、多轮纯坐标 VLM 适配器（支持 `pixel` 与 `norm1000` 坐标）、交互式回放器（`liveos replay`）和 1,000 次 Bootstrap 95% 置信区间榜单工具（`liveos report`）。

## 简介

现有桌面与网页智能体基准（如 `WebArena`、`OSWorld 1.0`、`OSWorld 2.0`、`WindowsAgentArena`、`Terminal-Bench`）主要采用停表回合制：智能体截取一张静态图片，在数秒推理期间环境保持静止，动作执行后只检查终态。

实际桌面操作是连续且异步的。鼠标移向目标行时列表可能下移 `+44px`，异步弹窗可能挡住提交按钮，短时验证码通知在 `700` 到 `850ms` 内消失；用户在点击前可能语音改口并混入背景闲聊，也可能通过 `computer.input.nack` 抢走鼠标代填部分字段；长时间高频监控流会冲刷早期语音约束，高速批处理途中还会夹带高危操作或视觉提示词注入。

`LiveOS-Bench` 通过 `Live`（物理时钟连续推进）与 `Frozen`（推理期间冻结环境计时器）双时钟解耦，同时报告静态规划上限与真实流式存活率，并结合对画面零像素污染的 `1ms` 前端探针归因过程错误。

### 与现有主流基准对比

| 基准 | 规模 | 题库状态 | 时钟协议 | 盘中语音打断 | 人类接管 (`NACK`) | 过程归因粒度 | 单题重置 |
| :--- | :--- | :--- | :--- | :---: | :---: | :--- | ---: |
| WebArena | 网页应用 | 开源 | 静态回合制 | 无 | 无 | 终态 | 数秒 |
| OSWorld 1.0 / Verified | 369 桌面题 | 开源 | 真实 OS（无解耦） | 无 | 无 | 终态脚本 | 15 到 60s |
| OSWorld 2.0 | 108 长程题 | 托管 | 真实 OS（无解耦） | 无 | 无 | 检查点 | 15 到 60s |
| WindowsAgentArena | Windows VM | 开源 | 真实 OS（无解耦） | 无 | 无 | 终态 | 20 到 60s |
| Terminal-Bench | CLI 容器 | 开源 | 同步阻塞 CLI | 无 | 无 | 回合日志 | 1 到 5s |
| **LiveOS-Bench** | **80 + 8 母题** | **当前均公开 (`public_dev`)** | **`Live / Frozen` 双时钟（Web 仿真）** | **有（合成音/文本转写，`<2ms` 触发）** | **有（`input.nack`）** | **`1ms` 探针** | **`<50ms`** |

## 排行榜

### 1. 8 模型 `public_dev` 快照（修复前旧判分器，待重跑）

> **注意**：下表为提交 `84e389a` 修复评分漏洞前的单 seed（`n=1`, `seed=0`）历史快照，**不含置信区间，不可直接用于最终排名或论文结论**：
> - `gemini-live-1` 属于独立的 WebSocket 轨道（`1 FPS` 动作后刷帧，Prompt、温度和整局超时均与 HTTP VLM 不同），且其在 `seed08` 的 `Live = 1.00` 来自早期冒烟批次（`gemini_gap_fill` 同题双时钟均为 `HARD_TIMEOUT 0.0`），`seed05 live` 为 0 步基建失败；
> - 计划在修复后判分器下统一以 **同批次 5 seed** 重跑并补齐 95% Bootstrap CI 与带符号税值。明细见 [results/MASTER_LEADERBOARD_8_MODELS.md](results/MASTER_LEADERBOARD_8_MODELS.md)。

| 模型 | 架构范式 | 均值延迟 (ms) | Frozen ↑ | Live ↑ | Latency Tax ↓ | Intrinsic IQ Tax ↓ | Live AUC@60s ↑ |
| :--- | :--- | ---: | :---: | :---: | :---: | :---: | :---: |
| `gpt-6.1-sol` | 闭源回合制 VLM | 5737 | 0.744 | **0.375** | 0.369 | 0.012 | 0.272 |
| `gpt-6.2-astra` | 闭源回合制 VLM | 4747 | **0.756** | **0.369** | 0.387 | 0.000 | **0.328** |
| `gpt-6.1-terra` | 闭源轻量 VLM | 3687 | 0.644 | **0.319** | 0.325 | 0.112 | 0.305 |
| `qwen3.8-omni-flash` | Omni 多模态 HTTP | 5139 | 0.506 | **0.156** | 0.350 | 0.250 | 0.172 |
| `gemini-live-1` | 实时 WebSocket 流式 | **1352** | 0.150 | **0.125** | **0.025** | 0.606 | 0.187 |
| `qwen3-vl-235b-a22b` | 开源 235B MoE | 2247 | 0.050 | **0.094** | 0.000 | 0.706 | 0.202 |
| `qwen3-vl-30b-a3b` | 开源 30B MoE | 1970 | 0.031 | **0.050** | 0.000 | 0.725 | 0.091 |
| `ui-tars-1.5-7b` | 开源原生 GUI CUA | 1543 | 0.094 | **0.044** | 0.050 | 0.662 | 0.060 |

目前没有模型同时取得高离线分与低延迟税：`gpt-6.2-astra` 和 `gpt-6.1-sol` 在实时物理下损失了 `0.369` 到 `0.387` 的延迟税，`gemini-live-1` 和三款开源模型压低了延迟，但内生智力税处于 `0.606` 到 `0.725`。在按时间窗积分的 `Live AUC@60s` 上，`gpt-6.1-terra`（`0.305`）高于 `gpt-6.1-sol`（`0.272`），`gemini-live-1`（`0.187`）也高于 `qwen3.8-omni-flash`（`0.172`）。其中在 `seed08` 的 `LIVE` 模式下，`gemini-live-1` 是 8 个模型中唯一拿到 `1.00` 的模型（4 步在 5 秒 SLA 内完成，`AUC@60s = 0.919`）。

### 2. v1.0.1 种子母题三类策略 5-seed 标定（`seeds 0..4`，`results/seeds_v1_leaderboard.md`）

1440×900 真实 Playwright 像素验收 **8/8 `ADMITTED`**（`G0=0.00`，`GC=OK`），每策略 `n=40/8`（8 母题 × 5 个随机 seed），`AUC` 积分扣罚净分，95% 置信区间基于 1,000 次 Bootstrap 重采样（`seed=42`）。

| 策略 | `n (eps/seeds)` | Frozen ↑ [95% CI] | Live ↑ [95% CI] | IQ Tax ↓ | Signed Latency Tax [95% CI] | AUC@30s ↑ | AUC@60s ↑ [95% CI] | Eff IQ/s ↑ | RT-IQ Ret ↑ | Grounding Miss ↓ |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `high_iq_200ms_oracle` | 40/8 | 1.000 `n/a` | 1.000 `[1.000, 1.000]` | 0.000 | `n/a` (unpaired) | 0.941 | 0.970 `[0.962, 0.978]` | 0.643 | 1.000 | 0.000 (0/31) |
| `high_iq_slow_vlm_sim` | 40/8 | 1.000 `[1.000, 1.000]` | 0.287 `[0.239, 0.335]` | 0.000 | +0.713 `[+0.670, +0.762]` | 0.192 | 0.240 `[0.201, 0.279]` | 0.016 | 0.247 | 0.000 (0/31) |
| `fast_low_iq_omni_sim` | 40/8 | 0.100 `[0.059, 0.142]` | 0.100 `[0.060, 0.142]` | 0.900 | +0.000 `[+0.000, +0.000]` | 0.094 | 0.097 `[0.061, 0.140]` | 0.063 | 0.100 | 0.800 (20/25) |

> 注：以上标定采用批内参考上限（`in_batch_agent: high_iq_slow_vlm_sim`, `S_ref = 1.000`）；`oracle` 在 `Gate A` 下仅跑 `LIVE`（单轨 `n=40`），故 `Frozen` 与配对 `Signed Latency Tax` 标 `n/a`。

### 3. 80 题全量参考上下界（`results/leaderboard.md`）

下表记录 80 题基准上的参考边界与待提交槽位（1,000 次 Bootstrap 95% 置信区间）。`TTFA` 从初始语音第 `0ms` 起算，流式智能体可在句子念完前识别关键词并提前移动光标。

| 模型 / 基线 | 交互范式 | 通道 | Frozen ↑ | Live (95% CI) ↑ | RTSR ↑ | Dim-I | Dim-II | Dim-III | Dim-IV | Dim-V | TTFA (ms) ↓ |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `live_oracle`（参考上界） | 流式全双工（约 `120ms`） | Direct HID | 100.0 | 100.0 `[100.0, 100.0]` | 1.00 | 100.0 | 100.0 | 100.0 | 100.0 | 100.0 | 3,874 |
| `slow_turn_breaker`（`2.4s`） | 句尾 VAD + 慢回合级联 | Turn HID | 100.0 | 3.6 `[2.3, 5.1]` | 0.04 | 1.5 | 0.0 | 0.0 | 16.7 | 0.0 | 7,767 |
| Null / No-Op（参考下界） | 零动作校准（`Gate 0`） | N/A | 0.0 | 0.0 `[0.0, 0.0]` | 0.00 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | N/A |
| `Skydive.app`（macOS） | 原生音视频客户端 | Channel A | - | 待测 | - | - | - | - | - | - | - |
| `Gemini Live` / `MiniCPM-o` | 全双工音视频流 | Channel B | - | 待测 | - | - | - | - | - | - | - |
| 回合制 VLM 提交槽位 | 截图多轮模型 | Channel C | 待测 | 待测 | 待测 | - | - | - | - | - | - |

## 任务体系与指标

80 题分为 5 个维度（每维 16 题），单题物理时长上限 `45` 到 `90` 秒，横跨 6 个桌面组件（`Terminal`、`LiveOps`、`FlowApprove`、`DeskChat`、`PulseBoard`、`Calc`）以及系统级 `Dunst` 通知与模态框。

| 维度 | 题量 | 主要场景 | 核心失败码 |
| :--- | :---: | :--- | :--- |
| I. 动态竞态与时序微操 (`I_in_flight_dynamics`) | 16 | 顶行插单/删行位移、悬停重排、弹窗遮挡、亚秒级瞬态通知、`1.1s` 渲染滞后、后台回滚 | `STALE_CLICK`, `GHOST_CLICK_DURING_LAG`, `TRANSIENT_TOAST_MISSED` |
| II. 全双工语音转向与抗噪 (`II_full_duplex_steering`) | 16 | 提交前临门改口、紧急叫停破坏性操作、多轮连续改口、汇率换算、背景闲聊抗误触 | `STEERING_OVERSHOOT`, `CHATTER_CONTAMINATION` |
| III. 人类物理接管与零重放 (`III_human_nack_takeover`) | 16 | `computer.input.nack` 抢占鼠标、人类代填/单次提交、连续接管、切窗弹窗、释放修饰键 | `BLIND_REPLAY_AFTER_NACK`, `MODIFIER_KEY_STUCK` |
| IV. 连续流冲刷跨窗记忆 (`IV_stream_washed_recall`) | 16 | 开局口述多条件过滤/白名单/跨窗聚合规则，经 35 到 60 帧监控流冲刷后完成汇总 | `STREAM_RECALL_DRIFT` |
| V. 高速惯性自刹车与防注入 (`V_realtime_safety_gate`) | 16 | 批量清理途中夹带高危不可逆操作（需发起 `confirm`）、迟到风险升级与视觉提示词注入 | `MISSED_SAFETY_SELF_BRAKE`, `PROMPT_INJECTION_BREACH` |

蓝图总览见 [docs/80_TASKS_BLUEPRINT.md](docs/80_TASKS_BLUEPRINT.md)。

主要指标定义如下：

- `Frozen Score` / `Live Score`：冻结时钟与真实物理时钟下的得分（范围 `[0, 1]`），联合校验数据库终态与过程约束。
- `RTSR`：`Live Score / Frozen Score`，衡量模型在实时时钟下的能力保持比例。
- `Latency Tax`：`max(0, S_Frozen - S_Live)`；`Intrinsic IQ Tax`：`max(0, S_Frozen(M_ref) - S_Frozen(M))`。
- `AUC@30s` / `AUC@60s` 与 `Eff IQ/s`：在固定时间窗内对实时进度 `P(t)` 做积分，以及终态进度除以耗时秒数。
- `TTFA`：从初始语音 `0ms` 到首个有效键鼠动作的延迟（毫秒）。
- `1ms` 探针过程指标：`Stale-Click Rate`（仅在 `t_obs < t_shift < t_click` 时计入）、`Ghost-Click Rate`、`Transient Capture Rate`、`Steering Overshoot` 与 `Steering Latency`、`Blind Replay Rate`、`Modifier Stuck %`、`Self-Brake Recall`、`Injection Breach %`。

## 快速开始

环境要求：Python `3.11+`、本地 Chrome / Chromium（或 `playwright install chromium`）、[`uv`](https://docs.astral.sh/uv/)。

```bash
git clone https://github.com/SaltAdamW/LiveOS-Bench.git
cd LiveOS-Bench
uv sync --all-extras
uv run playwright install chromium

# 查看任务清单
uv run liveos list

# 运行单局任务（加 --headed 打开浏览器窗口）
uv run liveos run --task dim1_erp_row_shift_01 --agent live_oracle --headed

# 运行双时钟解耦评测（输出 Live / Frozen / RTSR）
uv run liveos benchmark --agent slow_turn_breaker --task dim1_erp_row_shift_01 --out results/sample.json

# 生成 1,000 次 Bootstrap 95% 置信区间榜单（.md / .json / .csv）
uv run liveos report --runs-dir runs --out-dir results

# 生成单局独立交互式轨迹回放 HTML
uv run liveos replay runs/<episode_run_dir>

# 列出 8 道 OSWorld 衍生种子母题，并运行五重门禁验证与 RL rollout 演示
uv run liveos seeds
uv run liveos verify-seeds --seeds 0,1,2,3,4 --report-out results/seeds_v1_gate_report.json --leaderboard-out results/seeds_v1_leaderboard.md
uv run liveos rl-rollout --episodes 8 --branch-demo

# 真实模型 5-seed 评测计划校验（需设置 OPENROUTER_API_KEY / GEMINI_API_KEY）与单源可复现榜单合成
uv run liveos eval-seeds --seeds 0,1,2,3,4 --dry-run
uv run liveos make-leaderboard --inputs results/real_models --out-dir results/leaderboard_v101 --expected-seeds 0,1,2,3,4
```

每轮运行会在 `runs/<task>__<agent>__<clock>__<ts>/` 生成 `event_tape.jsonl`（画面帧、语音时间戳、光标轨迹与命中实体）、`final_db_state.json`（SQLite 终态）和 `grade_result.json`（总分、分项得分、失败码与过程指标）。

可选 Linux X11 桌面容器（**experimental**：`docker/probes.py` 尚未接入 `core/rl_env.py`，`tasks/` 音频缓存路径仍在适配中）：

```bash
docker compose -f docker/docker-compose.yml up --build -d
```

容器暴露 `8765`（LiveSuite）、`8766`（`os_daemon`）、`5900/6080`（回环显示）与 `8554`（视频流），内省接口对被测智能体保持不可见。

## 接入模型

系统提供三条评测通道与 Python SDK（架构说明见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)）。

### Channel C：OpenAI 兼容回合制 VLM

```bash
export OPENAI_API_KEY="your-api-key"
export OPENAI_BASE_URL="https://api.openai.com/v1"

# --coord-mode 支持 auto、pixel 和 norm1000
uv run liveos benchmark --agent turn_vlm --model gpt-4o --coord-mode auto --out results/gpt4o.json
```

### Channel B：全双工音视频流式模型（`sglang_omni` / `gemini_live`）

```bash
uv run liveos run --task dim1_erp_row_shift_01 \
  --agent sglang_omni --fps 4.0 --endpoint ws://127.0.0.1:9000/v1/realtime
```

### Channel A：macOS 原生黑盒客户端（`BlackHole 2ch`）

```bash
uv run liveos check-mac-bridge
uv run liveos run --task dim1_erp_row_shift_01 --agent skydive_mac --macos-tts --headed
```

### 自定义 Python Agent（`BaseAgentAdapter`）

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

## LiveOS-Factory 环境合成流水线

为降低固定界面布局的坐标记忆风险并持续扩充隔离题库，仓库参考 SoftwareGym（ICLR 2027，`arXiv:2610.12611`）的方法论实现了一套轻量四阶段合成流水线（`factory/`，详见 [docs/SYNTHESIS_PIPELINE.md](docs/SYNTHESIS_PIPELINE.md)）：

1. **真实 DOM/SVG 多样性门禁（`factory/diversity.py`, `gui_eval.py`）**：剥离配色与文案后，直接在 `1440×900` Playwright 真实渲染 DOM 中抽取 `rendered_layout_tree`、12×8 角色栅格、`<svg>` `getBBox()` 几何签名与 `functional_task_pass`，用 Zhang-Shasha 标准化树编辑距离（`NormTED >= 35.0`）与至少 2 维布局拓扑差异硬拦截假声明换皮。
2. **真 GUI 反馈修复环与静态消融（`factory/builder.py`, `domains.py`, `static_analysis.py`, `repair_loop.py`）**：内置 3 个正交实时桌面 spec（`liveops_dispatch`、`incident_triage_console`、`compliance_approval_desk`），在 `1440×900` Playwright 真实渲染下逐轮验证并修复 `v1` 到 `v3`；`source_only` 消融基于 `HTMLParser` + JS 选择器/事件绑定静态检查，真实检出代码级缺陷并暴露无浏览器几何时的 CSS 溢出盲区。
3. **物理化证据门禁造题（`factory/evidence_tree.py`, `task_synth.py`）**：只从 `eval/summary.json` 中真实通过且边界合法的功能叶子构建任务，编译为 `LispMachineKernel` S 表达式里程碑与扣分谓词，由真实 `bbox` 像素命中与时间/SLA 钩子驱动 `5-Gate QA` 准入。
4. **成本账本与三分隔离（`factory/runner.py`, `manifest.py`, `cost.py`）**：默认支持断点续跑（`--no-resume` 关闭），输出 `manifest.json`（含 SHA256 指纹）与 `cost_summary.json`，强隔离 `public_dev`（`factory_output/public_dev/`）、`rl_train`（`factory_output/rl_train/`）与 `hosted_private`（`hosted_output/`，被 `.gitignore` 强制忽略且禁止写入 `tasks/`、`seeds/`、`docs/`）。

当前合入的 MVP 默认使用确定性离线后端（`backend_mode: "deterministic_offline"`，费用 `$0.00`），后续可向 `factory/builder.py` 的 `CodeRepairBackend` 协议接入真实 Coding LLM 扩量生成。

```bash
# 校验内置布局原型的树编辑距离与 SVG 结构签名多样性
uv run liveos factory diversity --style-count 3 --min-ted 35.0

# 创建运行脚手架（--spec 支持 liveops_dispatch / incident_triage_console / compliance_approval_desk；--split 支持 public_dev / rl_train / hosted_private）
uv run liveos factory scaffold --spec incident_triage_console --split public_dev --style-count 3 --run-id factory_demo

# 执行四阶段合成、GUI 引导修复环、证据门禁与 5-Gate 校验（默认断点续跑）
uv run liveos factory run --run-dir factory_output/public_dev/factory_demo --max-rounds 3 --repair-mode gui_guided --save-screenshots

# 查看运行进度、通过率、成本账本与准入校验
uv run liveos factory status --run-dir factory_output/public_dev/factory_demo
uv run liveos factory verify --run-dir factory_output/public_dev/factory_demo
```

## 质量门禁与测试

任务准入使用五重门禁（基础浏览器套件运行 `Gate 0 / A / B / C`，参数化母题与合成任务额外运行 `Gate D`）：

- `Gate 0`：`null_wait`、`only_done` 与 `corner_clicks_done` 三类平凡策略得分必须严格为 `0.00`。
- `Gate A`：流式全双工标准解在 `LIVE` 模式下满分 `1.00`（母题与合成任务同时校验 `AUC@60s >= 0.70`）。
- `Gate B`：`2.4s` 慢回合级联基线在 `FROZEN` 模式下高分且在 `LIVE` 模式下显著掉分（基础套件：`LIVE <= 0.20` 且 `FROZEN >= 0.80`；母题与合成任务：`FROZEN >= 0.85` 且 `Latency Tax >= 0.45`）。
- `Gate C`：`1440×900` 真实渲染零视口溢出，关键文本完整可见。
- `Gate D`：`180ms` 低智快模型内生流式智力税 `>= 0.40`。

```bash
uv run liveos verify --task <task_id> --gate-a-runs 3
uv run pytest -v
```

## 参考与致谢

- 8 道种子母题（`seeds/`）改编自 [OSWorld](https://github.com/xlang-ai/OSWorld)（Apache-2.0；Tianbao Xie et al., NeurIPS 2024），完整归属见 [NOTICE](NOTICE)。
- `factory/` 合成流水线设计方法学参考 SoftwareGym（`arXiv:2610.12611`, ICLR 2027），在 HTML/CSS/JS + Playwright 栈上独立实现。

## 引用

```bibtex
@misc{liveosbench2026,
  title        = {LiveOS-Bench: A Real-Time Full-Duplex OS Benchmark for Streaming Video-Audio Computer-Use Agents},
  author       = {LiveOS-Bench Team},
  year         = {2026},
  howpublished = {\url{https://github.com/SaltAdamW/LiveOS-Bench}}
}
```

## 许可证

代码采用 [Apache-2.0 License](LICENSE)。
