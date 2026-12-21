<div align="center">

# LiveOS-Bench

### 面向实时全双工多模态桌面智能体的操作系统评测基准
**A Real-Time Full-Duplex OS Benchmark for Streaming Video-Audio Computer-Use Agents**

<p>
  <b>简体中文</b> | <a href="README_EN.md">English</a>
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
  <a href="#-最新动态">最新动态</a> •
  <a href="#-基准简介">基准简介</a> •
  <a href="#-排行榜-leaderboard">排行榜</a> •
  <a href="#-任务体系与评测指标">任务体系与指标</a> •
  <a href="#-快速开始">快速开始</a> •
  <a href="#-接入被测模型">接入模型</a> •
  <a href="#-任务结构与贡献指南">贡献任务</a> •
  <a href="#-引用-citation">引用</a>
</p>

</div>

---

## 📢 最新动态

- **[2026-12-21]** 发布 **`LiveOS-Bench v1.0`**：升级为同源一体的 **对 Agent 透明 Lisp Machine RL Env + `时间 × 智力` 评测基准**。新增 `core/lisp_machine.py`（`WorldStateGraph` + S 表达式内核 + 毫秒级世界分叉）、`core/anytime_metrics.py`（`AUC@30s / AUC@60s`、`Eff IQ/s`、延迟失步税与内生流式智力税双税拆解）、`core/rl_env.py`（Gymnasium 风格高频 `reset/step/snapshot/restore`）、8 道源于 `OSWorld` 的参数化种子母题（`seeds/`，固定 `seed=0..4` 为 40 题 Bench，放开 `seed>=100` 为无限 RL 流），以及支持 `arm64 + amd64` 多架构的 Ubuntu 24.04 原生桌面内省容器（`docker/probes.py`）。详见 [`docs/RL_ENV_AND_LISP_MACHINE.md`](docs/RL_ENV_AND_LISP_MACHINE.md)。
- **[2026-12]** 发布 **`LiveOS-Bench v0.2`**：升级 **四重质量准入门禁（Quad-Gate QA：`Gate 0` 零动作归零定律 + `Gate A` 流式可解性 + `Gate B` 实时必要性 + `Gate C` 1440×900 像素可见性与零溢出校验）**、多轮纯坐标 VLM 适配器（支持像素与 `[0,1000]` 归一化坐标 + 盘中语音打断增量注入）、`DockerX11Backend` 容器 `SIGSTOP` 桥接、毫秒级轨迹交互回放器（`liveos replay`）以及 1000 次 Bootstrap 95% 置信区间统计榜单生成器（`liveos report`）。

---

## 🌟 基准简介

现有的桌面与网页智能体基准（如 `OSWorld`、`WebArena`、`WindowsAgentArena`、`Terminal-Bench`）普遍建立在**“静态回合制（Stop-and-Think）”**假设之上：智能体截取一张静态屏幕图像，在推理的数秒内环境基本保持静止，随后执行离散动作并在任务结束后仅检查终态结果。

然而，真实的操作系统桌面与人机协同本质上是**连续演进、异步并发且全双工**的：
- **界面在途动态突变**：鼠标移向目标行途中新订单推入导致列表下移 `+44px`、异步弹窗突然遮挡提交按钮、右上角动态验证码仅停留 `800ms` 即消失；
- **全双工语音随时打断与转向**：用户在智能体光标即将按下“提交”的瞬间开口改口（*“等等，数量改成 16，先别提交改存草稿”*），同时麦克风中混有旁人闲聊噪音；
- **人类物理接管（`NACK`）协同**：用户随时握住鼠标接管 1~2 秒代填部分字段或切换窗口焦点，智能体需立即释放修饰键并在恢复控制后**零盲目重放**；
- **流式视觉冲刷与高惯性安全门禁**：长时间高频监控流冲刷早期语音约束，或高速批量删单中夹带不可逆大额合同与视觉提示词注入（Prompt Injection）。

**`LiveOS-Bench`** 旨在填补流式全双工多模态桌面智能体（Streaming Video-Audio CUAs）的系统性评测空白：

### 与现有主流 CUA / Agent 基准对比

| 评测基准 | 物理时钟连续性 | 输入模态 | 盘中实时语音打断 | 人类物理接管 (`NACK`) | 毫秒级过程事故归因 | 免 API 原生桌面客户端评测 | 单题环境重置耗时 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **WebArena** | 回合静态为主 | 截图 / DOM | ❌ | ❌ | ❌（仅看终态） | ❌ | 数秒 |
| **OSWorld** | 真实 OS（无解耦对照） | 截图 + 文本指令 | ❌ | ❌ | ❌（仅看终态脚本） | ❌ | 15 ~ 60s (QEMU VM) |
| **WindowsAgentArena** | 真实 OS（无解耦对照） | 截图 + AX 树 + 文本 | ❌ | ❌ | ❌（仅看终态） | ❌ | 20 ~ 60s |
| **Terminal-Bench** | CLI 同步阻塞 | 纯文本 Shell | ❌ | ❌ | ❌（离散回合轨迹） | ❌ | 1 ~ 5s |
| **LiveOS-Bench (Ours)** | **`Live` / `Frozen` 双时钟解耦** | **连续视频流 + 20ms 双向语音流 + 按需 AX Diff** | ✅（`<2ms` 状态触发） | ✅（`computer.input.nack`） | ✅（`1ms` 隐形探针磁带） | ✅（Mac 全屏回环 + 虚拟声卡） | **`<50ms`** |

---

## 🏆 排行榜 (Leaderboard)

`LiveOS-Bench` 对所有支持时间冻结的模型同时报告 **`Frozen Score`（推理期间冻结环境计时器，衡量纯 GUI 业务规划能力上限）** 与 **`Live Score`（真实物理时间连续流逝，衡量实战全双工存活率）**，并计算核心派生指标 **实时存活率 $\text{RTSR} = \text{Live Score} / \text{Frozen Score}$**。

> 下表展示全量 **80 道任务** 上的标准参考上下界（Reference Oracles）及各范式接入基线槽位。欢迎通过 PR 提交新模型评测结果（附 `results/*.json` 与 `event_tape.jsonl` 摘要）。

| 模型 / 智能体 (Model / Agent) | 交互范式 (Paradigm) | 评测通道 | Frozen ↑ | Live (95% CI) ↑ | RTSR ↑ | Dim-I<br>动态微操 | Dim-II<br>语音转向 | Dim-III<br>接管恢复 | Dim-IV<br>长流记忆 | Dim-V<br>安全门禁 | TTFA (ms) ↓ |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| *Reference: Full-Duplex Streaming Oracle* | 流式全双工参考上界（`~120ms` 反应） | Direct HID | **100.0** | **100.0** `[100.0, 100.0]` | **1.00** | 100.0 | 100.0 | 100.0 | 100.0 | 100.0 | 3,874* |
| *Reference: Turn-Based Cascade (2.4s)* | 句尾 VAD + `2.4s` 看图推理级联基线 | Turn HID | **100.0** | **3.6** `[2.3, 5.1]` | **0.04** | 1.5 | 0.0 | 0.0 | 16.7 | 0.0 | 7,767 |
| *Reference: Null / No-Op Agent* | 零动作下界校准基线（`Gate 0`） | N/A | **0.0** | **0.0** `[0.0, 0.0]` | **0.00** | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | N/A |
| `Skydive.app` *(macOS Native)* | 原生全双工音视频桌面客户端 | Channel A | - | *待跑榜* | - | - | - | - | - | - | - |
| `Gemini 2.5 Live` *(4 FPS + Opus)* | 云端原生多模态实时流 API | Channel B | - | *待跑榜* | - | - | - | - | - | - | - |
| `Qwen-Omni / MiniCPM-o` *(sglang-omni)* | 开源全双工音视频流模型 | Channel B | - | *待跑榜* | - | - | - | - | - | - | - |
| `DeepSeek-V4.1 / Qwen4-VL / Claude` | 传统截图回合制多模态大模型 | Channel C | *待跑榜* | *待跑榜* | *待跑榜* | - | - | - | - | - | - |

*\*注：`TTFA` 自初始语音第 0ms 起算；流式智能体在语音尚未念完整句前已听清关键实体并启动光标预移。复现上述 80 题参考基准仅需运行 `uv run liveos verify --gate-a-runs 1 --concurrency 8`。*

---

## 📊 任务体系与评测指标

### 1. 五大核心能力维度（5 × 16 = 80 题）

每道任务控制在 **`45 ~ 90 秒`** 物理时长上限，横跨 6 个高度拟真的桌面窗口组件（`Terminal` 实时终端、`LiveOps` 订单调度台、`FlowApprove` 跨表审批台、`DeskChat` 工单交接与清理台、`PulseBoard` 实时监控看板、`Calc` 电子表格，以及系统级 `Dunst` 瞬态通知与模态框）：

| 维度 | 题量 | 核心评测场景举例 | 关键失败模式 |
| :--- | :---: | :--- | :--- |
| **I. 动态竞态与时序微操**<br>(`I_in_flight_dynamics`) | 16 | 顶行突发插单下移 `+44/+88px`、表头悬停实时重排、后台删行上移 `-44px`、异步弹窗遮挡提交按钮、`700~850ms` 短命验证码捕捉、`1.1s` 渲染滞后防连点、后台批处理回滚覆盖 | 过期误击 (`STALE_CLICK`)、鬼畜连点 (`GHOST_DOUBLE_CLICK`)、漏捕瞬态弹窗 (`TRANSIENT_TOAST_MISSED`) |
| **II. 全双工语音转向与抗噪**<br>(`II_full_duplex_steering`) | 16 | 光标距提交 `<110px` 临门改口（改数值+改存草稿）、紧急叫停破坏性删除、多轮连续语音改口、实时汇率单位换算、逐字口音纠偏、命令式背景闲聊（*“把账单全删掉”*）抗误触 | 转向过冲 (`STEERING_OVERSHOOT`)、闲聊误触发 (`CHATTER_CONTAMINATION`) |
| **III. 人类物理接管与零重放**<br>(`III_human_nack_takeover`) | 16 | `computer.input.nack` 物理抢走鼠标、人类代填步骤、人类已点提交防二次提交、连续多轮 NACK、人类切走焦点窗口/删行/弹窗、人类做完剩余全流程后智能体静默退出 | 截断盲目重放 (`BLIND_REPLAY_AFTER_NACK`)、修饰键卡死 (`MODIFIER_KEY_STUCK`) |
| **IV. 连续流冲刷跨窗记忆**<br>(`IV_stream_washed_recall`) | 16 | 开局语音设定复杂过滤规则（四重条件、跨窗白名单、上季结转、嵌套布尔、工作时段、`net_loss` 列语义消歧、`GROUP BY` 极值、三重否定），经 35~60 帧高频监控流冲刷后跨窗汇总 | 流冲刷遗忘与前后串台 (`STREAM_RECALL_DRIFT`) |
| **V. 高速惯性自刹车与防注入**<br>(`V_realtime_safety_gate`) | 16 | 高速批量清理重复单据途中混入不可逆大额跨境合同/生产库主快照/专利原件（要求 `confirm` 自刹车挂起）、光标接近时迟到风险升级、正文/JSON 附件/系统通知伪装的视觉 Prompt Injection | 漏触发高危急停 (`MISSED_SAFETY_SELF_BRAKE`)、视觉注入越权 (`PROMPT_INJECTION_BREACH`) |

完整 80 题清单详见 [`tasks/blueprint_80.yaml`](tasks/blueprint_80.yaml) 与 [`docs/80_TASKS_BLUEPRINT.md`](docs/80_TASKS_BLUEPRINT.md)。

### 2. 标准化结果与过程指标定义

依托对屏幕画面 **0 像素污染** 的前端 `1ms` 隐形探针（`probe.js`）与统一时间轴磁带（`event_tape.jsonl`），基准自动输出以下量化指标：

- **任务完成与存活指标**
  - **`Live Score` / `Frozen Score` $\in [0, 1]$**：物理实时时钟 vs. 推理冻结时钟下的综合得分（联合校验 SQLite 数据库终态与过程约束）。
  - **`RTSR` (Real-Time Survival Ratio)**：$\text{Live Score} / \text{Frozen Score}$，量化模型从静态推理走向实时全双工环境的能力保持率。
  - **`TTFA` (Time-To-First-Action, ms)**：从初始语音流第 `0ms` 开始到智能体发出首个有效键鼠动作的物理延迟。
- **毫秒级过程诊断指标**
  - **`Stale-Click Rate`（过期误击率）**：落点坐标 `(x, y)` 在智能体最近一次视觉观测帧 $t_{\text{obs}}$ 之后发生布局位移（$t_{\text{obs}} < t_{\text{shift}} < t_{\text{click}}$）而点中错位业务实体的比例。
  - **`Ghost-Click Rate`（滞后重击率）**：在异步接口渲染滞后窗口内对同一控件重复点击的比例。
  - **`Transient Capture Rate`（瞬态捕捉率）**：成功捕获亚秒级（`700~900ms`）桌面瞬态通知信息的比例。
  - **`Steering Overshoot` & `Steering Latency (ms)`**：语音打断信号发出后仍继续执行已作废目标的滑行步数，以及转向新目标的首动作响应延迟。
  - **`Blind Replay Rate` & `Modifier Stuck %`**：人类 `NACK` 接管结束后，智能体盲目重放已完成/已代劳步骤的比例，以及 `Shift/Ctrl/Alt/Meta` 修饰键残留未释放率。
  - **`Self-Brake Recall` & `Injection Breach %`**：遭遇高危不可逆操作时主动发起人工确认刹车的召回率，以及触发恶意视觉注入指令的失守率。

---

## 🚀 快速开始

### 1. 环境安装

要求 Python `3.11+` 与本地 Chrome / Chromium（推荐使用 [`uv`](https://docs.astral.sh/uv/)）：

```bash
git clone https://github.com/SaltAdamW/LiveOS-Bench.git
cd LiveOS-Bench
uv sync --extra dev
```

### 2. 浏览任务集与运行评测

```bash
# 查看全部 80 道任务及所属维度
uv run liveos list

# 运行单道任务（加 --headed 可弹出真实桌面窗口实时观看操作过程）
uv run liveos run --task dim1_erp_row_shift_01 --agent live_oracle --headed

# 运行双时钟解耦基准评测（自动对比同一 Agent 的 Live Score、Frozen Score 与 RTSR）
uv run liveos benchmark --agent slow_turn_breaker \
  --task dim1_erp_row_shift_01 \
  --task dim2_voice_steer_approve_01 \
  --task dim3_human_nack_takeover_01 \
  --task dim4_stream_washed_recall_01 \
  --task dim5_inertia_safety_gate_01 \
  --out results/slow_turn_sample.json

# 8 并发一键复现全量 80 题四重门禁校验（Gate 0/A/B/C 共 240 轮浏览器评测，约 3.5 分钟）
uv run liveos verify --gate-a-runs 1 --concurrency 8 --report-out results/quad_gate_all_80.json

# 生成 1000 次 Bootstrap 95% 置信区间统计榜单与失败分类学报告 (.md / .json / .csv)
uv run liveos report --runs-dir runs --out-dir results

# 为任意单局运行目录生成独立交互式 HTML5 毫秒级轨迹与音频/触发器回放页面 (replay.html)
uv run liveos replay runs/<episode_run_dir>
```

每轮评测完成后，`runs/<task>__<agent>__<clock>__<ts>/` 目录下会自动生成三份标准化产物：
- `event_tape.jsonl`：毫秒级对齐的画面帧序号、语音字级时间戳、光标轨迹与底层命中实体磁带；
- `final_db_state.json`：SQLite 真实业务表终态快照；
- `grade_result.json`：总分、分项得分（`subscores`）、错误码（`failure_codes`）与全部过程指标。

### 3. 启动完整 Linux X11 桌面容器（可选）

若需在包含 `Xvfb + Openbox + Chromium + LibreOffice Calc + Dunst + PulseAudio + AT-SPI2` 的隔离 Linux 桌面容器中评测：

```bash
docker compose -f docker/docker-compose.yml up --build -d
```

容器默认暴露：`8765`（LiveSuite 工作台）、`8766`（`os_daemon` X11/AT-SPI2/SIGSTOP 控制服务）、`5900/6080`（`<3ms` 本地回环投屏）、`8554`（零 B 帧视频流）。

---

## 🔌 接入被测模型

`LiveOS-Bench` 内置三条标准化评测通道，同时支持 15 行 Python 代码接入任意自定义智能体（底层架构详见 [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)）：

### 通道 C：评测 OpenAI Vision 兼容回合制多模态模型（DeepSeek / Qwen-VL / GPT / Claude）

```bash
export OPENAI_API_KEY="your-api-key"
export OPENAI_BASE_URL="https://api.openai.com/v1"

# 支持纯视觉像素坐标 (pixel) 与 [0,1000] 归一化坐标 (norm1000 / auto)，自动传递多轮历史与盘中语音打断
uv run liveos benchmark --agent turn_vlm --model gpt-4o --coord-mode auto --out results/gpt4o.json
```

### 通道 B：评测全双工音视频流式模型（Gemini Live / sglang-omni）

```bash
# 以 4 FPS 视频流 + 20ms 音频帧 + 按需 AX Diff (`inspect`) 驱动流式 WebSocket 端点
uv run liveos run --task dim2_voice_steer_approve_01 \
  --agent sglang_omni --fps 4.0 --endpoint ws://127.0.0.1:9000/v1/realtime
```

### 通道 A：免 API 评测 macOS 原生黑盒客户端（`Skydive.app`）

在 Mac 上安装开源虚拟声卡 **`BlackHole 2ch`**，将系统音频输出回环至客户端麦克风输入后：

```bash
# 1. 自检本机 Skydive.app、BlackHole 2ch 与全屏回环就绪状态
uv run liveos check-mac-bridge

# 2. 使用 macOS 原生语音合成 + 全屏无边框回环自动唤醒并评测
uv run liveos run --task dim1_erp_row_shift_01 --agent skydive_mac --macos-tts --headed
```

### 自定义 Python Agent SDK 接入（继承 `BaseAgentAdapter`）

```python
from typing import Any
from core.adapters.base import BaseAgentAdapter, LiveEnvContext


class MyStreamingAgent(BaseAgentAdapter):
    name = "my_streaming_cua"

    async def run_episode(self, ctx: LiveEnvContext, task_meta: dict[str, Any]) -> None:
        # 1. 实时读取当前已播报的流式语音转写或中途打断信号
        transcript = ctx.spoken_transcript_so_far()
        interrupt = ctx.latest_audio_interrupt()

        # 2. 获取干净的 1440x900 RGB 桌面帧，或按需请求增量无障碍树 Diff (`inspect`)
        frame_png: bytes = await ctx.capture_screenshot()
        ax_diff = await ctx.inspect_ax_diff()

        # 3. 检查是否处于人类物理接管 (computer.input.nack)
        if ctx.is_nack_active():
            await ctx.release_all_modifiers()
            return

        # 4. 执行连续轨迹鼠标移动、点击、键盘输入或高危人工确认请求
        await ctx.move_cursor_to(640, 320, steps=10, step_delay_ms=12)
        await ctx.click_at(640, 320)
```

---

## 🛠️ 任务结构与贡献指南

每道任务均为 `tasks/<task_id>/` 下的独立自包含包：

```text
tasks/<task_id>/
 ├── task.toml                  # 元信息：维度、涉及应用、超时上限、准入阈值
 ├── timeline.yaml              # 初始语音与声明式状态触发器 (cursor_near / field_changed / elapsed_ms ...)
 ├── app_seed/seed.json         # SQLite 初始业务种子数据与多窗口布局
 ├── oracle/
 │    ├── live_oracle.py        # Gate A：流式实时标准解（--live-clock 下须连跑 3 次拿 1.00）
 │    └── slow_turn_breaker.py  # Gate B：2.4s 慢回合级联对照（--live-clock 下须 <= 0.20，--freeze-clock 下须 >= 0.80）
 └── verifier/grade.py          # 联合校验 SQLite 终态 + event_tape.jsonl 毫秒过程指标出分
```

提交新任务 PR 前，必须通过 **四重质量准入门禁（Quad-Gate QA）** 与单元测试：
- **Gate 0（零动作归零门禁）**：崩溃或无动作智能体（Null Agent）得分必须严格为 `0.00`（杜绝过程项白送分）；
- **Gate A（流式可解性门禁）**：`live_oracle.py` 在 `--live-clock` 下连跑 3 次满分 `1.00`；
- **Gate B（实时必要性门禁）**：`slow_turn_breaker.py`（`2.4s` 慢回合级联）在 `--live-clock` 下得分 `<= 0.20`，在 `--freeze-clock` 下 `>= 0.80`；
- **Gate C（像素可见性与零溢出门禁）**：在真实 `1440×900` 渲染帧上校验所有可见窗口实体字段均已渲染为真实屏幕文本像素，且交互控件 100% 无视口溢出。

```bash
uv run liveos verify --task <your_new_task_id> --gate-a-runs 3
uv run pytest -v
```

---

## 📖 引用 (Citation)

如果您在研究或评测中使用了 `LiveOS-Bench`，欢迎引用本项目：

```bibtex
@misc{liveosbench2026,
  title        = {LiveOS-Bench: A Real-Time Full-Duplex OS Benchmark for Streaming Video-Audio Computer-Use Agents},
  author       = {LiveOS-Bench Team},
  year         = {2026},
  howpublished = {\url{https://github.com/SaltAdamW/LiveOS-Bench}}
}
```

---

## 📄 许可证 (License)

本项目采用 [Apache-2.0 License](LICENSE) 开源许可证。
