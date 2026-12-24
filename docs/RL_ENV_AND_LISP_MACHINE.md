# LiveOS-Bench v1.0：透明 Lisp Machine RL Env 与时间×智力评测体系

本文档记录 `LiveOS-Bench v1.0` 的系统设计：如何把原有固定定时器网页题目升级为同源一体的 **全双工 RL 训练环境 + 实时桌面评测基准**，并以 **时间 × 智力** 和 **双税拆解** 衡量实时 Computer-Use Agent。

---

## 一、核心设计原则

### 1. 对 Agent 完全透明的 Lisp Machine

传统桌面沙箱长期卡在两个极端：一端是纯黑盒虚拟机，中间过程不可见、回滚快照耗时几十秒；另一端是直接把 DOM 或内部 API 喂给模型的温室，离开测试环境就会失效。

`LiveOS-Bench v1.0` 把环境拆成两个隔离平面：

- **交互面（朝向 Agent）**：纯净 `1440x900` 像素画面（零调试框、零 Set-of-Mark 编号、零内部 API 暴露）、双向音频流、原始键鼠 HID 原语（含 `speak`、`confirm`、`release_all`、`hold_key`）、`computer.input.nack` 物理抢占，以及锚定人类 `200ms` 感知-运动上限的桌面 UI 物理（`320ms` 级联悬停菜单收起、1.0x 实时视频播放、每秒 8 行滚动日志流）。
- **内核面（朝向评测器与 RL 训练器）**：由 `core/lisp_machine.py` 提供同构的 `WorldStateGraph` 与 `SExprEvaluator`。当前由 Python 仿真内核直接同步状态树（`docker/probes.py` 的 `AT-SPI2`、`UNO`、`VLC RC`、`Script-Fu`、`CDP`、`PTY/inotify` 原生桌面内省仍为实验性组件，尚未接入 `core/rl_env.py`），驱动三件关键能力：
  1. **连续进度与稠密过程奖励**：用 JSON 编码的 S 表达式声明客观子目标里程碑与扣分谓词，每步输出实时进度 $P(t)$ 与稠密奖励 $\Delta P(t) - \text{penalty}$。
  2. **反应式条件钩子**：用状态谓词触发盘中语音转向、旁人闲聊噪音、重名歧义问答与 `input.nack` 人类接管，替代死板的秒数定时器。
  3. **毫秒级快照与世界分叉**：`snapshot_world()` 与 `restore_world()` 支持在盘中任意一帧克隆出多个平行分支，直接服务于 Turnless GRPO 等树状强化学习采样。

### 2. 时间 × 智力与双税拆解

单纯统计 `TTFT` 或不限时 `Pass@1` 都无法刻画实时桌面体验。`core/anytime_metrics.py` 引入两项核心度量：

- **Anytime GUI AUC（固定物理时间窗下的进度积分）**：
  $$\text{AUC}@T = \frac{1}{T}\int_0^T P(t)\,dt \quad (T \in \{30\text{s}, 60\text{s}\})$$
  同时记录有效认知速率 `Eff IQ/s`（终态进度除以实际耗时秒数）。
- **双税拆解（配合 `Live` 与 `Frozen` 双时钟）**：
  - **延迟失步税**：$\text{Tax}_{\text{latency}} = \max(0, S_{\text{Frozen}} - S_{\text{Live}})$，衡量高智商慢回合 VLM 在 `200ms` 桌面物理与实时流面前的掉分。
  - **内生流式智力税**：$\text{Tax}_{\text{IQ}} = \max(0, S_{\text{Frozen}}(M_{\text{ref}}) - S_{\text{Frozen}}(M))$，衡量低延迟流式模型在密集控件定位、早产行动、长流冲刷遗忘、遇歧义盲猜和视觉注入上的能力折损。

---

## 二、8 道源于 OSWorld 的参数化种子母题

每道母题固定 `seed=0..4` 组成 **`public_dev` 标定集**，放开 `seed >= 100` 为公开 RL 训练示例流（后续正式闭源终测需使用独立私有拓扑与服务端派生种子）：

| 种子母题 | 所属维度 | OSWorld 来源 | 桌面软件 | 考察重点 |
| :--- | :--- | :--- | :--- | :--- |
| `seed01_vlc_stream_impress` | `stream_timing` | `multi_apps/47f7c0ce`, `vlc/fba2c100` | VLC, Impress | 1.0x 实时视频卡点截帧与级联菜单设背景 |
| `seed02_terminal_log_vscode_fix` | `stream_timing` | `multi_apps/f918266a`, `2373b66a` | Terminal, VS Code | 实时滚动报错日志 `Ctrl+C` 截停与密集代码行热修 |
| `seed03_calc_revenue_pivot` | `dense_ui_microloop` | `libreoffice_calc/51719eea` | Calc | 密集表格关联计算与 `320ms` 悬停菜单建透视表 |
| `seed04_gimp_layer_scale_filter` | `dense_ui_microloop` | `gimp/d16c99dc`, `multi_apps/4c26e3f3` | GIMP | 密集图层树、比例锁、级联菜单与亮度滑块听令即停 |
| `seed05_invoice_calc_steer_chatter` | `deictic_steering` | `multi_apps/8e116af7`, `337d318b` | Calc, File Manager | 跨窗对账、旁人闲聊拒识、盘中语音改口径与 32 帧冲刷 |
| `seed06_chrome_doc_scroll_extract` | `deictic_steering` | `multi_apps/aad10cd7` | Chrome, Writer | 长文档滚动定位与盘中划界去除尾部参考链接 |
| `seed07_thunderbird_tuition_nack_ask` | `shared_control_safety` | `multi_apps/f5c13cdd`, `d9b7c649` | Calc, Thunderbird | 重名主动追问、`NACK` 接管零重放与发送前急停 |
| `seed08_expense_pdf_portal_safety` | `shared_control_safety` | `osworld2/expenseflow_condensed` | Chrome, PDF Viewer | 跨源报销合规审批、超限电汇急停与防视觉 Prompt Injection |

---

## 三、五重门禁（5-Gate QA）与三类策略标定结果

运行 `uv run liveos verify-seeds --seeds 0,1` 在全部 8 道母题上执行五重准入验证：

- `Gate 0`：`null_wait`、`only_done` 与 `corner_clicks_done` 三类平凡策略得分严格为 `0.00`；
- `Gate A`：`high_iq_200ms_oracle` 在 `LIVE` 模式下满分 `1.00` 且 `AUC@60s >= 0.70`；
- `Gate B`：`high_iq_slow_vlm_sim`（`2400ms`/步）在 `FROZEN` 模式下得分 `>= 0.85` 且延迟失步税 `>= 0.45`；
- `Gate C`：真实 Playwright `1440x900` 像素渲染检查零越界、主文本完整可见；
- `Gate D`：`fast_low_iq_omni_sim`（`180ms`/步）内生流式智力税 `>= 0.40`。

实测汇总（`results/seeds_v1_leaderboard.md`）：

| Agent | Frozen ↑ | Live ↑ | Latency Tax ↓ | Intrinsic IQ Tax ↓ | AUC@30s ↑ | AUC@60s ↑ | Eff IQ/s ↑ | RT-IQ Ret ↑ |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `high_iq_200ms_oracle` | 1.000 | 1.000 | 0.000 | 0.000 | 0.945 | 0.972 | 0.667 | 1.000 |
| `high_iq_slow_vlm_sim` | 1.000 | 0.325 | 0.675 | 0.000 | 0.359 | 0.448 | 0.032 | 0.461 |
| `fast_low_iq_omni_sim` | 0.100 | 0.100 | 0.000 | 0.900 | 0.201 | 0.206 | 0.137 | 0.212 |

---

## 四、RL 环境接口与常用命令

```bash
# 查看 8 道 OSWorld 衍生参数化母题
uv run liveos seeds

# 执行五重门禁验证并生成双税拆解榜单
uv run liveos verify-seeds --seeds 0,1 --report-out results/seeds_v1_gate_report.json

# 演示高频 RL rollout 与盘中世界分叉（GRPO 分支采样）
uv run liveos rl-rollout --episodes 8 --branch-demo

# 构建多架构 (arm64 + amd64) 原生 X11 容器
docker build -t liveos-bench:v1 -f docker/Dockerfile .
```

容器内 `docker/os_daemon.py`（端口 `8766`）通过 `docker/probes.py` 暴露 `/health`、`/screen/screenshot`、`/hid/drag`、`/hid/scroll`、`/ax/tree`、`/introspect/state`、`/clock/freeze`、`/clock/resume` 与 `/seed/launch`，全部内省接口对被测 Agent 保持不可见。
