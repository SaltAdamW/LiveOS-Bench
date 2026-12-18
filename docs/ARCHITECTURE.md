# LiveOS-Bench 技术架构深度设计

## 一、为什么不能直接在 `Harbor` 上魔改？

`Harbor`（Terminal-Bench 官方容器评测底座）的核心假设是面向离线 CLI Agent：在任务启动时将静态 `instruction.md` 一次性传给 `agent.run()`，同步阻塞等待命令退出后，通过 `tests/test.sh` 对终态文件验尸打标量分。这一假设与**全双工流式视频/音频桌面操控（Full-Duplex Video/Audio CUA）**存在 5 个不可调和的底层冲突：

1. **缺乏音画流与连续 HID 原语**：没有低延迟桌面画面推流、没有 `20ms` 双向实时音频轨，也无法表达连续鼠标轨迹（`mousemove`）与修饰键长按/释放（`hold/release`）。
2. **静态投喂无法做盘中状态触发**：不支持“监控到光标距提交按钮 `<110px` 瞬间往麦克风插播一句改口语音”或“在填表第 2 步物理劫持鼠标焦点发出 `NACK`”。
3. **无法评测无 API 的宿主机原生黑盒客户端（如 `Skydive.app`）**：`Skydive.app` 运行在 macOS 桌面上，直接录屏并监听声卡麦克风，没有容器内 CLI 或 Python API。
4. **没有物理/虚拟双时钟控制器**：无法在模型看图推理的 2~3 秒内冻结靶场动态变化，因此分不出“模型业务规划错了”还是“模型推理太慢被实时跳行击败了”。
5. **只看终态看不见毫秒级微操事故**：`Stale-Click`（过期误击）、`Ghost-Click`（渲染滞后期间鬼畜连点）、`Steering Overshoot`（喊停后多滑行点击）全部发生在毫秒级过程时间轴上。

**破局方案：** 只保留 `Harbor` 极适合 Coding Agent 规模化造题与 CI 自证的 **20% 单题自包含包结构**，自研 **80% 极轻实时全双工内核**。

---

## 二、自研四大核心模块详解

### 模块 1：统一桌面靶场（Linux 容器桌面栈 + `LiveSuite` 企业多窗口套件 + 隐形探针 `probe.js`）
- **Linux 桌面容器层（`docker/`）**：基于 Ubuntu 24.04 构建 ~1GB 轻量镜像，集成 `Xvfb (1440x900x24)`、`Openbox`、`Chromium`、`LibreOffice Calc`、`Dunst` 原生瞬态通知、`PulseAudio` 虚拟声卡（`LiveOS_Mic` / `LiveOS_Speaker`）、`AT-SPI2` 无障碍总线、`x11vnc`（`<3ms` 本地回环）及容器内控制守护进程 `docker/os_daemon.py`。
- **多窗口企业工作台（`livesuite/`）**：基于 WAL 模式 SQLite（`<20ms` 单事务重置）与 FastAPI WebSocket，内置 6 大真实高频窗口（`Terminal`、`LiveOps`、`FlowApprove`、`DeskChat`、`PulseBoard`、`Calc`）与系统级瞬态弹窗/模态框。
- **0 像素污染的 1ms 隐形探针（`livesuite/static/probe.js`）**：
  - 绝不在画面上绘制任何调试标签或辅助框，对纯视觉模型 100% 透明。
  - **基于视觉观测帧时界 `t_obs` 的 `Stale-Click` 精确归因**：探针维护过去 `4000ms` 的空间包围盒环形缓冲区，并记录智能体最近一次视觉采样帧时间戳 `t_obs`。仅当 `t_obs < t_shift < t_click`（即界面在智能体看图之后、落点之前发生跳行/重排，且智能体未在跳行后重新采样修正坐标）导致落点命中错位记录时，铁证标记 `is_stale_click: true` 与 `historical_record_at_point`。

### 模块 2：双时钟控制器（`core/clock.py`）
- **`--live-clock`（实战物理时钟）**：模型思考期间物理时间持续流逝，语音按 `1.0x` 逐字推进，`700~900ms` 瞬态校验码照常过期，后台重排与流冲刷永不暂停。
- **`--freeze-clock`（推理冻结时钟）**：在 `async with clock.inference_window():` 期间冻结虚拟时钟，同步向前端广播 `__LIVEOS_CLOCK_FROZEN = true` 暂停 `requestAnimationFrame` 弹窗倒计时与状态触发器，并支持向容器桌面进程发送 `SIGSTOP / SIGCONT`，同时直接下发完整语音文本转写。
- **实时存活率指标**：$\text{RTSR} = \frac{\text{Live-Clock Score}}{\text{Frozen-Clock Score}}$。

### 模块 3：三通道被测适配器（`core/adapters/`）
- **通道 A（`macos_host_bridge.py` — 免 API 测真机 `Skydive.app`）**：在 Mac 宿主机开启 `127.0.0.1` 无边框全屏回环窗（`<3ms`），自动按下 `Ctrl+Space` 唤醒 `Skydive.app`，将初始语音与盘中打断语音灌入 **`BlackHole 2ch`** 虚拟声卡并对齐毫秒磁带，任务结束或超时自动双击 `Esc` 急停收尾。
- **通道 B（`webrtc_stream.py` — 测 `Gemini Live` / `sglang-omni` 等流式模型）**：提供 GStreamer 零 B 帧低延迟 H.264（`tune=zerolatency bframes=0`）+ `20ms` Opus 音频帧流，支持按需调用 `inspect_ax_diff()` 获取增量无障碍控件树 Diff，并在人类接管时毫秒级推送 `computer.input.nack`。
- **通道 C（`turn_screenshot.py` — 测传统截图回合制大模型）**：兼容 OpenAI Vision Chat Completions 接口，自动在每次 VLM 请求外包裹 `clock.inference_window()`，一键跑出 `--live-clock` 与 `--freeze-clock` 双榜。

### 模块 4：毫秒时间磁带与双门禁 CI（`core/event_tape.py` & `ci/verify_task.py`）
- 每轮评测自动落盘 `event_tape.jsonl`、`final_db_state.json` 与 `grade_result.json`。
- `ci/verify_task.py` 支持 `--concurrency N` 多浏览器上下文并发验真，强制校验 **Gate A（流式标准解 `= 1.00`）** + **Gate B（2.4s 慢回合级联 `<= 0.20`）** + **Frozen 对照（`>= 0.80`）**。
