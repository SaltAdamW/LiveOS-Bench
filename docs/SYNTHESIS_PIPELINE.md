# LiveOS-Bench × SoftwareGym：实时全双工环境合成流水线（LiveOS-Factory）

本文档定义了将 **SoftwareGym**（ICLR 2027，`arXiv:2610.12611`）的环境合成方法论改造嫁接到 **`LiveOS-Bench v1.0`** 的完整架构设计与工程契约。

---

## 一、为什么要做这次改造？

基于 `results/MASTER_LEADERBOARD_8_MODELS.md`（`128` 局真实纯像素评测：8 模型 × 8 道 OSWorld 衍生母题 × `FREEZE/LIVE` 双时钟），当前已清晰暴露出两类结构性瓶颈：

| 范式代表 | Mean Latency (ms) | Frozen ↑ | Live ↑ | Latency Tax ↓ | Intrinsic IQ Tax ↓ |
| :--- | ---: | :---: | :---: | :---: | :---: |
| `gpt-6.2-astra`（强闭源慢 VLM） | 4747 | 0.756 | 0.369 | **0.387** | 0.000 |
| `qwen3.8-omni-flash`（Flash 多模态） | 5139 | 0.506 | 0.156 | 0.350 | 0.250 |
| `gemini-live-1`（真实 WS 流式） | 1352 | 0.150 | 0.125 | 0.025 | **0.606** |
| `ui-tars-1.5-7b`（开源 GUI CUA） | 1543 | 0.094 | 0.044 | 0.050 | **0.662** |

同时，现有 6 个固定 `LiveSuite` 窗口组件与 8 类母题布局在结构上相对固定，继续扩量会面临两个风险：
1. **布局过拟合与像素记忆**：Agent 在固定窗口上做 RL/SFT 后，可能只记住绝对坐标而非真正的实时空间重定位与全双工协作；
2. **题库污染与人工维护成本**：闭源托管正式评测集需要源源不断产出**结构迥异、可自动验证、成本可控**的新实时桌面变体。

SoftwareGym 证明了四件可复用的硬工程机制——**契约先行 + 标准化树编辑距离防换皮多样性（`4.9 → 83.6`）+ 真 GUI 反馈迭代修复（同起点纯源码修 `48.8%` vs 真 GUI 反馈修 `83.1%`）+ 证据门禁功能树造题**。我们**不照搬**其 `.NET 8 + Avalonia 11 + 35GB QEMU` 重型技术栈，而是将其改造落地到 `LiveOS-Bench` 既有的轻量 Web/LiveSuite + Playwright `1440×900` + `1ms` 隐形探针 + `LispMachineKernel` 双时钟底座上。

---

## 二、四阶段流水线（`factory/`）

```text
Stage 1: Design & Diversity Gate        (factory/spec.py, factory/diversity.py)
  SoftwareSpec (共享功能契约)
    + StyleBlueprint × N (不同布局拓扑原型的有序 DOM 布局树 + 语义 SVG 图标)
    ──► 硬门禁: 成对 Normalized Tree-Edit Distance >= 阈值 & >=2 布局维度差异 & SVG 结构签名差异
    ──► 不达标则拒收/重生成（禁止仅改配色/字体的“换皮”）

Stage 2: Build, GUI Eval & v1→v3 Repair (factory/builder.py, gui_eval.py, repair_loop.py)
  生成独立可运行的 1440×900 Web/LiveSuite 变体包（零调试框，严格对 Agent 透明）
    ──► Playwright 真实 1440×900 渲染 + 键鼠实点 + Gate C 零溢出校验
    ──► 输出 eval/summary.json（逐用例通过状态、实测 bbox、失败轨迹）
    ──► 迭代修复环 v1 → v2 → v3（支持 gui_guided vs source_only 消融口径，--stop-on-pass）

Stage 3: Evidence-Gated Task Synthesis  (factory/evidence_tree.py, task_synth.py)
  仅从 eval/summary.json 中带实证通过记录（passed_case_id + checkpoint + 合法 bbox）的叶子建树
    ──► 未测 / 失败 / 越界功能叶子一律剔除（Evidence Gate）
    ──► 按依赖拓扑分层 easy / normal / hard，并挂载全双工扰动槽位：
        +44px 动态插单、700~850ms 瞬态 Toast、语音改口/闲聊、NACK 接管、流冲刷、安全急停/注入
    ──► 自动编译为 core.lisp_machine.LispMachineKernel 可执行的 S 表达式里程碑与扣分谓词
    ──► 通过 5-Gate QA（Gate 0 / A / B / C / D）方可标记 admitted=true

Stage 4: Orchestration, Cost & Split    (factory/runner.py, manifest.py, cost.py)
  统一输出：runner-events.jsonl · cost_summary.json · manifest.json (含 SHA256 指纹)
    ──► 支持 --resume 断点续跑（跳过已完成阶段）
    ──► 强制 public_dev / rl_train / hosted_private 三分隔离
```

---

## 三、核心算法与门禁公式

### 1. 标准化布局树编辑距离（Normalized Tree-Edit Distance）

对任意两套 `StyleBlueprint` 的有序布局树 `T_1, T_2`（节点标签为 `(tag, role, region)`，剥离配色与文案），使用 **Zhang-Shasha** 有序树编辑距离 `TED(T_1, T_2)`，归一化到 `[0, 100]`：

$$\text{NormTED}(T_1, T_2) = 100 \times \frac{\text{TED}(T_1, T_2)}{\max(|T_1|, |T_2|, 1)}$$

同时要求任意两套入选变体满足：
- **布局维度差异** ≥ `2`（维度集合：`nav_position`、`workspace_topology`、`action_placement`、`modal_anchor`）；
- **结构距离** `NormTED(T_i, T_j) >= min_ted_score`（默认 `35.0`）。

### 2. SVG 图标结构签名门禁

对同语义角色（如 `submit`、`alert`、`search`、`approve`、`verify`、`filter`）的 SVG 资产，先剔除 `fill`、`stroke`、`style`、`id`、`class` 等视觉属性，再提取 XML 图元序列（`path`/`rect`/`circle`/`line`/`polygon`/`polyline`）及几何拓扑命令签名（如 `path` 指令序列 `M/L/C/A/Z`）。若同语义角色在不同变体间的归一化结构签名完全一致，硬门禁直接判失败——杜绝“换色不换形”。

### 3. Evidence Gate（证据门禁功能树）

每片功能叶子 `EvidenceLeaf` 必须同时满足：
1. `passed_case_id` 非空且在 `eval/summary.json` 中 `passed == True`；
2. `checkpoint` 为可观测且已核验的 DOM/状态变化；
3. `bbox` 满足 `x >= 0, y >= 0, width > 0, height > 0, x + width <= 1440, y + height <= 900`；
4. 变体画面不含任何调试覆盖层（`data-debug`、`som-box` 等零泄漏审计通过）。

### 4. 5-Gate QA 准入（复用 `core.lisp_machine.LispMachineKernel`）

| 门禁 | 规则 | 阈值 |
| :--- | :--- | :--- |
| `Gate 0` | Null / No-Op 零动作基线 | `score == 0.00` |
| `Gate A` | `200ms` 流式全双工标准解（`LIVE`） | `score == 1.00` |
| `Gate B` | `2.4s` 慢回合基线（`FROZEN` vs `LIVE`） | `Frozen >= 0.85` 且 `Latency Tax >= 0.45` |
| `Gate C` | Playwright `1440×900` 像素渲染检查 | `0 overflow` 且主文本可见 |
| `Gate D` | `180ms` 低智快模型（错漏校验/改口/安全闸） | `Intrinsic IQ Tax >= 0.40` |

---

## 四、公开框架 vs. 闭源托管 Split 隔离

| Split | 默认输出路径 | Git 策略 | 用途 |
| :--- | :--- | :--- | :--- |
| `public_dev` | `factory_output/public_dev/<run_id>/` | `.gitignore`（可按需精选脱敏样例） | 接口联调、公开样例、冒烟复现 |
| `rl_train` | `factory_output/rl_train/<run_id>/` | `.gitignore` | 多变体 SFT/RL 训练流（与终测隔离） |
| `hosted_private` | `hosted_output/<run_id>/` | `.gitignore` 强制忽略 + 禁写 `tasks/`/`seeds/` | 闭源托管正式评测变体与私有参数 |

---

## 五、成本核算口径与后续接入真实 LLM

`factory/cost.py` 输出标准 `cost_summary.json`，按阶段记录：
- `calls`、`prompt_tokens`、`completion_tokens`、`duration_sec`、`estimated_usd`；
- `backend_mode` 明确标记 `"deterministic_offline"` 或 `"openai_compatible"`，**严禁将离线确定性冒烟结果伪装为真实 LLM 费用或通过率**。

相比 SoftwareGym 论文披露的 `.NET + Avalonia + QEMU` 单应用均价 **`$70.76`（`237.3 min / 14.8M tokens`）**，本流水线基于轻量 HTML/CSS/JS + Playwright 单容器栈，离线 MVP 验证可在数秒内完成；后续只需向 `factory/builder.py` 的 `CodeRepairBackend` 协议注入真实 Coding LLM（如 Codex / Claude / GPT / DeepSeek），即可按阶段预算上限自动扩量合成。

---

## 六、常用 CLI 命令

```bash
# 1. 创建流水线运行目录与契约脚手架
uv run liveos factory scaffold --split hosted_private --style-count 3 --run-id demo_run

# 2. 执行完整四阶段合成流水线（默认断点续跑，加 --no-resume 重跑）
uv run liveos factory run --run-dir hosted_output/demo_run --max-rounds 3 --repair-mode gui_guided

# 3. 单独检验变体集合的布局树编辑距离与 SVG 图标结构多样性
uv run liveos factory diversity --style-count 3 --min-ted 35.0

# 4. 查看运行进度、各轮 GUI 通过率与成本摘要
uv run liveos factory status --run-dir hosted_output/demo_run

# 5. 校验产出任务的 5-Gate 准入结果
uv run liveos factory verify --run-dir hosted_output/demo_run
```
