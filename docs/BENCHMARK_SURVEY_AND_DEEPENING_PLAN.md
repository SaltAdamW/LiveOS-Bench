# LiveOS-Bench 前沿 Benchmark 调研与 v1.5 到 v2.0 深度迭代蓝图

> 文档状态：v0.1 调研蓝图（2026-12-25）。作者：`@researcher`。
> 适用对象：`LiveOS-Bench` 维护者与 `physics / metrics / factory` 三条工程线。
> 代码锚点基于仓库提交 `34cce6f`（`git show HEAD:<file>` 可复核），本轮其他工程师正在修改的文件以“HEAD 时状态”描述。
> 引用核验：文中全部 arXiv 编号均在 2026-12-25 通过 `https://export.arxiv.org/abs/<id>` 逐条拉取标题核对；GitHub/博客类出处均实际访问过页面或 README。附录 A 给出完整清单。

---

## 0. 一页结论

1. **LiveOS-Bench 的“浅”不在理念，而在结构深度**。双时钟、`1ms` 探针、NACK、自刹车这些问题定义在 2025 到 2026 年的前沿工作里都有呼应（ARE/Gaia2 的异步执行、OSWorld 2.0 的 streaming interaction 与 mid-task updates、τ²-bench 的 dual-control、InterruptBench 的中途改口）。但当前 8 道母题的实际交互深度是：oracle 非 `wait` 动作只有 **5 到 10 步**，里程碑 **3 到 4 个**，单局 **60 秒**；OSWorld 1.0 平均约 30 次工具调用，OSWorld 2.0 平均 **318 次**、人类中位耗时约 **1.6 小时**（arXiv:2606.29537）。LiveOS-Bench 测的是“实时微操切片”，还不是“实时长程工作流”。
2. **六个本质短板**（第 2 节逐条给证据）：单步脚本式交互、固定坐标几何、文本化的“音频”、无真实 OS 副作用、无难度梯度与滚动防污染、无 RL 跨布局泛化闭环。
3. **v1.5 先做三件高杠杆的事**（已在看板 #15 同步给工程线）：动作与观测时效绑定（每个动作带 `obs_virtual_ms`，在当前布局上命中）；`split_tag` 加 `pass@k / pass^k` 诊断；Factory 用“真实浏览器内 oracle 功能通过率”做门禁，hosted seed 走 HMAC 派生。
4. **v2.0 的形态**：任务从“扁平里程碑 + 单脚本”升级为 **因果任务图（LiveOS Task Graph, LTG）+ 可组合扰动算子**，分 Tier 1/2/3 三档难度；评测从“公开 80 题”升级为 **按季度发版的滚动私有题池**（参照 LiveBench 2.0、SWE-bench Pro、OSWorld 2.1 的做法）；训练侧给出 **先诊断再训练** 的 RL 协议，泛化结论以“未见布局 x 未见扰动组合”切片为准。

---

## 1. 2025 到 2026 前沿 Benchmark 横向深挖

本节共覆盖 40 余项工作，分三个方向。每项给出“它解决了什么”和“LiveOS 能直接借走什么”。

### 1.1 桌面 / GUI / OS 方向

| 工作 | 时间与出处 | 核心机制（摘自原文） | 对 LiveOS 的直接借鉴 |
| :--- | :--- | :--- | :--- |
| OSWorld 1.0 | 2024-04，[arXiv:2404.07972](https://arxiv.org/abs/2404.07972) | 真实 Ubuntu/Windows/macOS 虚拟机，369 个任务，每题有初始化配置和基于执行的评测脚本 | 终态校验读真实文件和应用状态，不信任 UI 文本；LiveOS 的 Lisp 谓词需要“真实副作用”作为数据源 |
| OSWorld-Verified | 2025-07-28，[XLANG 博客](https://xlang.ai/blog/osworld-verified) | 修复社区报告的 300 余个问题（指令歧义、评测脚本不稳定、任务损坏），接入 AWS 并行，全量评测从 10 小时以上降到 1 小时以内；新旧分数不可直接比较 | **评测器本身要版本化和可审计**；修了评测器就要重置榜单，不能混排 |
| OSWorld 2.0 | 2026-06，[arXiv:2606.29537](https://arxiv.org/abs/2606.29537) | 108 个长程工作流，人类中位约 1.6 小时，平均 318 次工具调用；挑战维度包含 streaming interaction、dynamic environments、cross-source reasoning、implicit-state inference、visual-spatial precision；500 步预算下最强配置 binary completion 只有 20.6%（partial 54.8%）；单独出 safety report | 直接对标 LiveOS 的 Tier 2/3：**长程 + 中途更新 + 隐式状态**；同时报告 binary 和 partial 两种分数；安全审计单列 |
| OSWorld 2.1 | 2026，[GitHub xlang-ai/OSWorld-V2](https://github.com/xlang-ai/OSWorld-V2) README | 以 `benchmark_releases/osworld-v2.1.json` 固定发版；任务文件、gated 资产、公开资产、自托管 mock 网站（`Task-Web/OSWorld-web@osworld-v2.1`）、Docker 镜像与运行时 digest 全部钉死；此前有 `2026.06.24` 和 `2026.08.08` 两个日期版 | **发版清单（release manifest）+ 镜像 digest + gated 资产**，是 LiveOS `hosted_private` 最接近的工业参照 |
| WindowsAgentArena | 2024-09，[arXiv:2409.08264](https://arxiv.org/abs/2409.08264) | 在真实 Windows 上改造 OSWorld 框架，150 多个任务，Azure 并行约 20 分钟跑完；Navi 19.5%，人类 74.5% | 并行化与人类基线是可信度的两条腿；LiveOS 目前没有人类基线 |
| AndroidWorld | 2024-05，[arXiv:2405.14573](https://arxiv.org/abs/2405.14573) | 20 个真实 app、116 个程序化任务，**参数化生成无限变体**；每题有初始化、成功检查、清理逻辑；鲁棒性分析显示任务变体会显著影响成绩 | “参数化 + 变体鲁棒性分析”正是 LiveOS 种子母题应具备而目前没有的（几何恒定，见 2.2） |
| ScreenSpot-Pro | 2025-04，[arXiv:2504.07981](https://arxiv.org/abs/2504.07981) | 专业软件高分辨率 grounding，目标极小、布局密集；最佳基线约 18.9%，ScreenSeekeR 级联搜索到 48.1% | LiveOS 固定 1440x900、大按钮，grounding 难度偏低；Tier 1 应加入高 DPI 和小目标变体 |
| UI-Vision | 2025-03，[arXiv:2503.15661](https://arxiv.org/abs/2503.15661)（ICML 2025） | 83 个桌面软件，Element / Layout Grounding 与 Action Prediction 三级评测，拖拽类交互是明显短板 | 拆出“感知 / 布局 / 动作”三层诊断，用来定位 Live 失败到底出在哪一层 |
| TheAgentCompany | 2024-12，[arXiv:2412.14161](https://arxiv.org/abs/2412.14161) | 自托管的公司内网站点与数据，智能体浏览、写代码、和模拟同事沟通；最强智能体自主完成 30% | **模拟同事 = 可编程人类通道**；LiveOS 的 NACK/语音改口可以升级成有状态的模拟用户 |
| WorldGUI | 2025-02，[arXiv:2502.08047](https://arxiv.org/abs/2502.08047) | 用 pre-actions 构造非默认初始状态（软件已打开、步骤已部分完成、弹窗等），SOTA 明显掉点 | LiveOS 每题都从干净初始态开始；应加“任意起点”扰动 |
| OSWorld-Human | 2025-06，[arXiv:2506.16042](https://arxiv.org/abs/2506.16042) | 为 OSWorld 全部 369 题人工标注最优轨迹；规划与反思调用占 75% 到 94% 的耗时；最好的智能体也比必要步数多走 1.4 到 4.3 倍 | LiveOS 的 `Eff IQ/s` 应补一个“步数 / oracle 步数”效率比，与延迟税互补 |
| OS-Harm | 2025-06，[arXiv:2506.14866](https://arxiv.org/abs/2506.14866) | 基于 OSWorld 的 150 个安全任务，分为蓄意滥用、提示词注入、模型自发不当行为三类；LLM 评审与人工高度一致 | LiveOS Dim-V 只有“注入 + 超限”两种；Tier 3 应按这三类扩充 |
| DynamicGUIBench | 2026-04，[arXiv:2604.25380](https://arxiv.org/abs/2604.25380) | 动作之间界面会发生重要变化的在线基准，10 个应用；单张截图决策退化为部分可观测，提出用录屏视频作输入的 DynamicUI | 直接佐证 LiveOS 的核心命题；也说明“动作后单帧截图”已不够，观测通道需要支持短视频片段 |
| LivingScreen | 2026-06，[arXiv:2606.04701](https://arxiv.org/abs/2606.04701) | 内容持续播放的“活屏幕”，智能体要决定看什么、看多久；主要失败是过度观测和观测不足；同时计分准确率与信息效率 | 给 LiveOS 一个新的指标轴：**观测控制成本**（主动 `wait/observe` 的次数与时长） |
| GUIDE | 2026-03，[arXiv:2603.25864](https://arxiv.org/abs/2603.25864) | 67.5 小时录屏 + 出声思考，评测行为状态检测、意图预测、是否需要帮助 | Tier 3 的“人机共享控制”需要智能体判断“现在该不该插手” |

### 1.2 实时 / 异步 / 流式 / 全双工 / 可中断方向

| 工作 | 时间与出处 | 核心机制 | 对 LiveOS 的直接借鉴 |
| :--- | :--- | :--- | :--- |
| ARE + Gaia2（Meta） | 2025-09，[arXiv:2509.17158](https://arxiv.org/abs/2509.17158) | 时间驱动的环境平台，**Gaia2 异步运行**：智能体思考时环境照常推进；考察歧义与噪声、动态环境、多智能体协作、时间约束；结论是更强的推理往往牺牲效率，预算扩展曲线会进入平台期 | 与 LiveOS 双时钟理念完全同构，但 ARE 的环境是事件驱动、真正异步的；LiveOS `step()` 仍是“先跳表再执行”（见 2.1） |
| Real-Time Reasoning Gym / AgileThinker | 2025-11，[arXiv:2511.04898](https://arxiv.org/abs/2511.04898)（ICLR） | 环境以固定速率推进（Freeway、Snake、Overcooked），对比反应式与规划式智能体；AgileThinker 让规划线程与反应线程并行，反应线程读取规划线程的流式中间结果 | LiveOS 应允许并评测“边想边动”的双线程智能体，也就是一次推理期间可以发出多个低层动作，而不是一条推理对应一个动作 |
| Full-Duplex-Bench v1 | 2025-03，[arXiv:2503.04721](https://arxiv.org/abs/2503.04721) | 停顿处理、附和语（backchannel）、平滑轮转、用户打断四个维度 | LiveOS 的“语音改口”只是打断的一种；需要补“该保持时保持” |
| Full-Duplex-Bench v1.5 / v2 / v3 | [v1.5 arXiv:2507.23159](https://arxiv.org/abs/2507.23159)、[v2 arXiv:2510.07838](https://arxiv.org/abs/2510.07838)、[v3 arXiv:2604.04847](https://arxiv.org/abs/2604.04847)；[GitHub](https://github.com/DanielLin94144/Full-Duplex-Bench) | v1.5 加入重叠语音（旁人对话、环境人声）；v2 用实时 WebRTC 编排器加自动考官做多轮动态评测；v3 换成真人录音，考察中途自我修正与状态回滚、多步工具调用，并细分首响应、工具调用、任务完成三种延迟 | **v3 的“改口后状态回滚 + 工具调用”就是 LiveOS Dim-II 的语音版**；LiveOS 应从正弦包络 wav 升级为真人或高质量 TTS 语音，并按 v3 拆分延迟 |
| OmniInteract | 2026-05，[arXiv:2605.26485](https://arxiv.org/abs/2605.26485) | 原生在线推理，不能看到未来内容；250 个视频、1,430 个带触发点和响应窗口的时间槽；指标有 IA-QTF1（质量与及时性 F1）、Interruption Diagnostic Suite；最佳 IA-QTF1 只有 0.368 | 每个 LiveOS 事件都应定义“触发点 + 有效响应窗口”，按质量与及时性联合计分，而不是只看终态 |
| AV-DuplexBench | 2026-12，[arXiv:2612.11004](https://arxiv.org/abs/2612.11004) | 2x2x2 分类：助手状态（说话 / 沉默）x 线索模态（音频 / 视觉）x 期望行为（改变 / 保持），用调和平均合并“该变就变”和“该稳就稳” | LiveOS 只罚“没变”（STEERING_OVERSHOOT），没罚“乱变”；闲聊抗误触应升级为 change/preserve 成对计分 |
| StreamingBench | 2024-11，[arXiv:2411.03628](https://arxiv.org/abs/2411.03628) | 流式视频理解，实时、全源、上下文三类 | 观测通道从截图走向视频流时的参照 |
| OmniMMI | 2025-03，[arXiv:2503.22952](https://arxiv.org/abs/2503.22952) | 流式视频语境下的多模态交互，包含主动推理与多轮 | 同上，并支持“主动提醒”类任务 |
| InterruptBench | 2026-04，[arXiv:2604.00892](https://arxiv.org/abs/2604.00892) | 基于 WebArena-Lite，长程任务中途插入 addition / revision / retraction 三类改口，评测适应效果与恢复效率 | LiveOS 的语音改口应按这三类系统化，并特别加入 retraction（撤回已执行的步骤） |
| Versioned Execution（RETIRE） | 2026-10，[arXiv:2610.01160](https://arxiv.org/abs/2610.01160) | 服务端视角：用户改口时，旧执行的缓冲输出必须失去“发布权”，已完成的有效状态可以继承 | 给 LiveOS 一个可测的失败码：**改口后旧计划的残余动作仍落地**（obsolete-effect leak） |
| τ-bench / τ²-bench | 2024-06 [arXiv:2406.12045](https://arxiv.org/abs/2406.12045)；2025-06 [arXiv:2506.07982](https://arxiv.org/abs/2506.07982) | τ-bench 引入 `pass^k`（同一任务 k 次全部成功）衡量可靠性；τ²-bench 做 **dual-control**：用户和智能体都能动共享世界，形式化为 Dec-POMDP，并用组合式任务生成器控制难度 | NACK 是 dual-control 的一个特例；Tier 3 要把“人也在动同一个桌面”做成常态 |
| CowPilot | 2025-01，[arXiv:2501.16609](https://arxiv.org/abs/2501.16609)（NAACL Demo） | 人机交替控制网页导航，人类只做 15.2% 的步骤即可达到 95% 成功率 | “人做了几步 / 人何时接管”可以作为共享控制任务的效率指标 |
| Magentic-UI | 2025-07，[arXiv:2507.22358](https://arxiv.org/abs/2507.22358) | co-planning、co-tasking、action guards（按可逆性与风险分级要求人工确认） | LiveOS 的 `confirm` 自刹车应升级为按风险分级的 action guard 评测 |

### 1.3 合成环境、防污染与可验证 RL 环境方向

| 工作 | 时间与出处 | 核心机制 | 对 LiveOS 的直接借鉴 |
| :--- | :--- | :--- | :--- |
| LiveBench v1 | 2024-06，[arXiv:2406.19314](https://arxiv.org/abs/2406.19314)（ICLR 2025 Spotlight） | 持续更新的题目来自近期信息源，全部用客观真值自动判分 | 滚动更新 + 客观判分，与 LiveOS 的 Lisp 谓词判分天然契合 |
| LiveBench 2.0 | [GitHub README](https://github.com/LiveBench/LiveBench)（2026 年访问） | 转为 agentic：沙箱 + 固定工具；**计分题集不公开（原文："a public task is a contaminated task"）**，公开的只有退役题和示例；**评分器在模型最后一轮之后才进入沙箱**；每行结果记录模型配置、镜像 digest、harness commit（带 dirty 标记）；会改变分数的改动写进 changelog | LiveOS `hosted_private` 应照抄这四条：私有计分集、评分器后置、digest + commit + dirty 溯源、改分 changelog |
| SWE-bench Verified | 2024-08-13，[OpenAI 博客](https://openai.com/index/introducing-swe-bench-verified/) | 人工筛出 500 个可解且测试合理的子集 | “Verified 子集”思路：先保证题目本身有效，再谈分数 |
| SWE-Bench Illusion | 2025-06，[arXiv:2506.12286](https://arxiv.org/abs/2506.12286) | 只给 issue 描述，SOTA 能以最高 76% 的准确率说出出错文件路径；换成不在 SWE-bench 里的仓库只有最高 53%，说明存在记忆 | **盲测探针**：不给截图，只给指令，看模型能否说出目标坐标或答案，以此检测 LiveOS 公开题是否被背 |
| SWE-bench-Live | 2025-05，[arXiv:2505.23419](https://arxiv.org/abs/2505.23419) | 持续从 2024 年以后的新 issue 取题，RepoLaunch 自动建环境，每题配独立 Docker 镜像 | 自动化造题 + 每题镜像，可类比 LiveOS-Factory 的每变体快照 |
| SWE-Bench Pro | 2025-09，[arXiv:2509.16941](https://arxiv.org/abs/2509.16941) | 1,865 题、41 个仓库，分 public（11 仓库）/ held-out（12 仓库）/ commercial（18 个私有仓库）三层；held-out 与 commercial 不公开 | **三层切分**直接对应 LiveOS 的 `public_dev / rl_train / hosted_private` |
| Terminal-Bench 2.0 + Harbor | 2026-01，[arXiv:2601.11868](https://arxiv.org/abs/2601.11868)；[tbench.ai](https://www.tbench.ai/) | 89 个人工精选终端任务，每题有独立环境、人写参考解和完整测试；前沿模型低于 65%；Harbor 同时支持评测与 RL/SFT rollout | “每题独立环境 + 人写解 + 测试”是 Tier 2 任务的质量底线；评测与训练共用一个 harness |
| SoftwareGym | 2026-10，[arXiv:2610.12611](https://arxiv.org/abs/2610.12611) | 自动合成多样 GUI 软件：结构多样的设计 → 可运行应用 → **GUI 评测 + 迭代修复** 保证功能可靠；182 个应用、12 类，GUI 任务平均通过率 91.5%；只用合成环境轨迹训练，**在严格域外的 OSWorld 上 Pass@3 从 41.39% 提到 56.97%** | LiveOS-Factory 的直接蓝本。关键是两点：功能通过率门禁，以及必须拿严格域外基准证明迁移 |
| Reasoning Gym | 2025-05，[arXiv:2505.24760](https://arxiv.org/abs/2505.24760) | 100 多个程序化生成环境和验证器，难度可调，适合课程学习 | LiveOS 的扰动算子应暴露连续难度旋钮，支持课程学习 |
| SWE-Gym / R2E-Gym / SWE-smith | [arXiv:2412.21139](https://arxiv.org/abs/2412.21139)、[arXiv:2504.07164](https://arxiv.org/abs/2504.07164)、[arXiv:2504.21798](https://arxiv.org/abs/2504.21798) | 可执行环境 + 验证器，用于训练智能体与 verifier；R2E-Gym 用混合验证器 | 训练集与评测集共享环境协议，但实例严格分离 |
| UI-TARS-2 | 2025-09，[arXiv:2509.02544](https://arxiv.org/abs/2509.02544) | 数据飞轮 + 稳定化多轮 RL + GUI/文件系统/终端混合环境 + 统一沙箱 | 说明多轮 GUI RL 需要可大规模并行、可复现的沙箱，以及混合动作空间 |
| ZeroGUI | 2025-05，[arXiv:2505.23762](https://arxiv.org/abs/2505.23762) | VLM 自动出题（含故意不可完成的任务）+ VLM 自动估计奖励 + 在线 RL | “不可完成任务”可以用来训练拒绝与求助，对应 LiveOS 的 `ask/confirm` |
| ARPO | 2025-05，[arXiv:2505.16282](https://arxiv.org/abs/2505.16282) | GRPO + 经验回放 + 按基线表现挑任务 | GRPO 只在“组内有成有败”的任务上有梯度，任务筛选是必需的 |
| OpenCUA | 2025-08，[arXiv:2508.09123](https://arxiv.org/abs/2508.09123) | 开源 CUA 数据、模型与框架 | 外部 SFT 基线来源 |
| Yue et al. pass@k 研究 | 2025-04，[arXiv:2504.13837](https://arxiv.org/abs/2504.13837)（NeurIPS） | RLVR 在小 k 上胜过基座，**大 k 上基座反而更高**；RL 主要提升采样效率，不扩展能力边界；蒸馏可以扩展边界 | RL 协议第一步必须是 `pass@k` 诊断：大 k 下也解不出的切片，先 SFT 或蒸馏，再上 RL |
| Thinking vs. Doing | 2025-06，[arXiv:2506.07976](https://arxiv.org/abs/2506.07976) | 扩展测试时“交互步数”而不是“思考 token” | 与延迟税直接相关：在实时环境里“多动少想”可能更优 |
| AgentDojo / WASP | [arXiv:2406.13352](https://arxiv.org/abs/2406.13352)、[arXiv:2504.18575](https://arxiv.org/abs/2504.18575) | 动态提示词注入攻防环境；网页智能体注入安全基准 | Tier 3 安全博弈的攻击库与计分方式 |
| tinyBenchmarks | 2024-02，[arXiv:2402.14992](https://arxiv.org/abs/2402.14992) | 用 IRT 从少量样本估计整体表现 | 用 IRT 给滚动题池做难度标定，保证不同季度的题池难度可比 |

### 1.4 横向归纳：前沿正在同时推进的五条轴

| 轴 | 前沿做法 | LiveOS 现状（HEAD） |
| :--- | :--- | :--- |
| 时间 | 环境真正异步推进（ARE/Gaia2、RealtimeGym），按“触发点 + 响应窗口”计分（OmniInteract） | 双时钟只在 `think_ms` 处一次性跳表，事件只在动作边界结算 |
| 时长 | 小时级、数百步（OSWorld 2.0、Terminal-Bench 2.0、SWE-bench Pro） | 60 秒、5 到 10 个有效动作 |
| 人 | dual-control（τ²-bench）、中途改口三分类（InterruptBench）、模拟同事（TheAgentCompany） | NACK 是脚本里的一个标志位，语音只有文本 |
| 真实性 | 真实 VM/镜像 digest 钉死（OSWorld 2.1）、真人录音（FDB v3） | 单页 HTML 仿真，wav 是谐波包络 |
| 防污染 | 私有计分集 + 评分器后置（LiveBench 2.0）、三层切分（SWE-bench Pro）、记忆探针（SWE-Bench Illusion） | 80 题连同 oracle、verifier 全部公开，种子派生公式公开 |

---

## 2. 逐维解剖：LiveOS-Bench 当前为什么“浅”

以下证据均来自 HEAD `34cce6f` 的源码与本轮实测。

### 短板 S1：单步脚本式交互，而不是多阶段长程异步因果链

**证据**

- 实测 8 道母题在 `seed=0` 下 `high_iq_200ms_oracle` 的动作序列（`core/seed_agents.py::_build_actions_for_oracle`）：

  | 母题 | 总动作 | 非 `wait` 动作 | 里程碑 | hook |
  | :--- | ---: | ---: | ---: | ---: |
  | seed01 VLC + Impress | 25 | 6 | 4 | 1 |
  | seed02 Terminal + VSCode | 25 | 6 | 4 | 1 |
  | seed03 Calc 透视 | 10 | 10 | 4 | 0 |
  | seed04 GIMP | 9 | 9 | 4 | 1 |
  | seed05 发票 + 改口 | 6 | 6 | 4 | 2 |
  | seed06 Chrome 长文 | 5 | 5 | 4 | 1 |
  | seed07 Thunderbird + NACK | 8 | 7 | 4 | 2 |
  | seed08 报销 + 自刹车 | 5 | 5 | 3 | 1 |

  所有母题 `timeout_sec = 60`。对照：OSWorld 1.0 约 30 次工具调用，OSWorld 2.0 平均 318 次（arXiv:2606.29537）。
- 里程碑是**扁平的加权谓词列表**（`seeds/base.py::SeedInstance.milestones`），没有前置依赖。“先在 A 窗口读到规则，再到 B 窗口执行，C 窗口反馈又推翻 B”这种跨阶段因果链无法表达。
- `core/rl_env.py:971-1064` 的 `step()` 语义是：先把 `think_ms` 一次性推进世界（`L984-997`），再在**最新世界**上执行动作（`L1001`）。智能体在思考期间不能发出任何动作，也不能收到中间观测，相当于“回合制 + 延迟惩罚”，不是 ARE/Gaia2 式的真异步。
- 世界物理写死在环境里：`core/rl_env.py` 中有 26 处 `kind == "..."` 分支（`_default_boxes_for_seed` 在 `L260-355`，`_advance_world_physics` 在 `L387-470`，`_dispatch_app_effect` 从 `L705` 开始）。每加一道母题都要改环境核心代码，题目规模没法靠数据扩展。
- Dim-IV“流冲刷记忆”的失败机制写在任务注释里，依赖**基线智能体自己的滑动窗口**（`tasks/dim4_stream_washed_recall_01/timeline.yaml` 头注释：`max_context_frames = 15` 把早期规则挤出）。这测的是基线实现的缺陷，不是环境施加的记忆压力。

**为什么致命**：OSWorld 2.0 归纳的四类主要失败（约束遗忘、对中途更新视而不见、该问不问而是猜、跳过验证）全部需要长程多阶段任务才能触发。60 秒 6 步的切片测不出来。

### 短板 S2：固定坐标几何，而不是动态重排与多窗口真干扰

**证据**

- `core/rl_env.py:260-355` 的 `_default_boxes_for_seed` 是字面量坐标表（例如 `"vlc:toggle": {"left": 24, "top": 520, ...}`），与 `livesuite/osworld_apps.py`（606 行单页 HTML）手工对齐。
- `@env-audit`（看板 #5）对 8 道母题跨 55 个 seed 实测：**8/8 纯像素几何恒定（`unique_pure_geoms = 1`），6/8 目标行序固定**。RL 策略可以直接背坐标。
- 命中判定在 Python 里做（`core/rl_env.py:355 _hit_test_boxes`），不在浏览器里做；`reset()` 在 `L188` 冻结浏览器自身时钟，页面只是 Python 状态的渲染结果。
- `LiveOSRLEnv.__init__` 的默认值是 `allow_privileged_target=True`，即允许按 `target` ID 直接命中而绕过像素 grounding。
- 只有一个 1440x900 页面，没有窗口管理器语义：没有重叠窗口、z-order、焦点抢夺、窗口移动、DPI 缩放。对照：ScreenSpot-Pro（arXiv:2504.07981）高分辨率小目标、WorldGUI（arXiv:2502.08047）非默认初始态、DynamicGUIBench（arXiv:2604.25380）动作间界面变化。

**为什么致命**：AndroidWorld（arXiv:2405.14573）明确指出，任务变体会显著改变成绩，不做变体测试的分数不能代表实际能力。固定几何下，LiveOS 的 Live/Frozen 差距可能混入“背坐标”带来的噪声。

### 短板 S3：静态文本 transcript，而不是真音频流、打断与 VAD 时序

**证据**

- `core/audio_synth.py:47-78` 生成的 wav 是按音节对齐的**谐波包络**（基频 `165 + 18k` Hz，叠加 2、3 次谐波），不含任何语义内容；`@env-audit` 实测 80 题 104 个 wav 全部属于此类。
- `core/rl_env.py:145` 在 `reset()` 时把**完整指令文本**一次性写入 `audio.transcript`。模型在 `t = 0` 就拿到全文，不存在“句子还没说完”“ASR 部分结果被修正”“用户和背景人声重叠”。
- 7 个 HTTP VLM 只收文本 transcript；唯一的 WebSocket 通路（`gemini_live`）视频约 1 FPS，且只在 `function_call` 之后刷新（看板 #5）。
- 只罚“该改没改”（`STEERING_OVERSHOOT`），对闲聊只有“不被带偏”一种考法，没有 AV-DuplexBench（arXiv:2612.11004）那样的 change/preserve 成对计分，也没有 InterruptBench（arXiv:2604.00892）的 retraction（撤回已执行动作）。

**为什么致命**：“全双工”是 LiveOS 的头号卖点。Full-Duplex-Bench v3（arXiv:2604.04847）已经用真人录音测“中途自我修正 + 状态回滚 + 工具调用”。LiveOS 如果连语音信号都没有，这个维度在外部评审时站不住。

### 短板 S4：单机仿真，而不是真实 OS 进程、文件系统与网络副作用

**证据**

- 8 道母题全部由 `livesuite/osworld_apps.py` 的内联 HTML 渲染；80 道 `tasks/` 跑在 6 个固定 Web 面板上，终端是 `livesuite/server.py` 里只支持少数写死命令的假 shell（看板 #5）。
- `docker/` 未接入：`core/` 对 `docker/probes.py` 的调用次数为 0；`docker/os_daemon.py:362-372` 的 `/seed/launch` 可以无鉴权执行任意命令。
- 终态判定读的是 Python 字典（`WorldStateGraph`），不是文件、进程、网络请求。对照：OSWorld 系列、WindowsAgentArena、TheAgentCompany、Terminal-Bench 2.0 都以真实副作用作为判分依据。

**为什么致命**：“不可逆操作”“安全自刹车”只有在真实副作用存在时才有分量。例如 OS-Harm（arXiv:2506.14866）的数据外泄类任务，在字典仿真里没法构造。

### 短板 S5：缺难度梯度与持续滚动防污染

**证据**

- `seeds/base.py:19` 公开了 `BENCH_SEEDS = (0, 1, 2, 3, 4)`；实例派生公式也公开，例如 `seeds/seed08_expense_pdf_portal_safety.py:28` 的 `random.Random(f"{self.seed_id}:{seed}")`。任何人都能枚举出全部评测实例和答案。
- 80 道 `tasks/` 连同 `oracle/live_oracle.py` 与 `verifier/grade.py` 全部入库公开。`.gitignore:12` 只隔离了 `hosted_output/`，而这个目录目前没有正式题。
- `factory/spec.py:10` 有 `DifficultyLevel = Literal["easy", "normal", "hard"]`，但没有难度语义（扰动数量、时长、动作数）和标定流程；母题之间也没有分档。
- 没有发版清单、镜像 digest、评分器版本号，也没有 changelog 约定。

**为什么致命**：SWE-Bench Illusion（arXiv:2506.12286）已经证明公开题会被记忆；LiveBench 2.0 直接把计分集转为私有；SWE-bench Pro 用三层切分防污染。LiveOS 目前三条都没有。

### 短板 S6：缺真实 RL/SFT 跨布局泛化闭环

**证据**

- 没有训练脚本，没有 train / unseen 布局切分。`factory/` 能产出多拓扑变体（topbar / sidebar / split / kanban），但这些变体的任务无法被 `LiveOSRLEnv` 执行：`factory/task_synth.py:237-297` 的 `_run_lisp_policy` 直接在内存图里写 `portal.primary_done = True` 自判。
- `step()` 从**动作字段**读取 `think_ms`（`core/rl_env.py:978`）。评测路径里 `core/real_model_runner.py:731-732` 注入的是真实 API 耗时，没有问题；但训练路径里，策略或训练框架只要传 `think_ms = 0` 就能拿到零延迟。延迟必须由 harness 计量，不能由调用方自报。
- HEAD 时 `snapshot_world / restore_world` 不保存 `EventTape`（看板 #5，`@physics-eng` 本轮在修），GRPO 分叉会串扰。
- HEAD 时 `core/seed_agents.py:290-326` 对慢模型在 LIVE 下**硬改动作**来制造延迟税（`@physics-eng` 本轮在删）。这说明 seed05 到 seed08 的环境物理本身还不能自然惩罚延迟，RL 也就学不到真实的时间压力。

**为什么致命**：SoftwareGym（arXiv:2610.12611）用来证明价值的是“合成环境训练 → 严格域外 OSWorld 涨点”。LiveOS 目前连域内训练都跑不起来，更谈不上泛化。

---

## 3. 可落地的深度迭代设计

### 3.1 新任务范式：LiveOS Task Graph（LTG）

把“扁平里程碑 + 单脚本”升级为四元组：

```text
LTG = (World, CausalGraph, EventStreams, Perturbations)
  World          : 应用集合 + 初始状态 + 布局族(layout_family) + 真实/仿真后端标识
  CausalGraph    : 里程碑 DAG。节点 = Lisp 谓词；边 = 信息依赖或前置条件；
                   每个节点带 [open_at, deadline] 有效窗口和 reversible 标记
  EventStreams   : 带时间戳的异步事件源(行插入、toast、日志、语音片段、人类 HID)
                   每个事件定义 trigger、response_window_ms、expected_change|preserve
  Perturbations  : 来自算子库的可组合扰动，带连续难度旋钮
```

设计要点：

1. **节点有效窗口**：借鉴 OmniInteract 的“触发点 + 响应窗口”，每个节点只在 `[open_at, deadline]` 内达成才计满分，窗口外按衰减计分。这样 Live/Frozen 差距由环境时间结构自然产生，不需要 `seed_agents.py` 式的硬编码。
2. **信息依赖边**：例如“规则在 PDF 第 3 页（窗口 A）→ 需要在报销台（窗口 B）应用 → 规则在 T+40s 被邮件（窗口 C）修订”。这正是 OSWorld 2.0 说的 cross-source reasoning 和 mid-task updates。
3. **物理数据化**：把 `core/rl_env.py` 里 26 处 `kind ==` 分支迁移成每道题自带的 `physics` 声明（事件流 + 状态转移规则），环境核心只做通用解释执行。
4. **动作与观测绑定**：每个动作携带 `obs_id / obs_virtual_ms`。环境在**当前**布局上做像素命中，并记录 `layout_changed_since_obs`、`obsolete_plan_effect`（改口后旧计划的动作仍然落地，参照 arXiv:2610.01160）。

### 3.2 扰动算子库（难度的来源）

| 类别 | 算子示例 | 连续旋钮 | 参照 |
| :--- | :--- | :--- | :--- |
| P-geo 几何 | 布局族切换、行序打乱、分屏比例、DPI 缩放 1.0 到 2.0、窗口移动与重叠 | 目标面积、位移像素、重叠率 | ScreenSpot-Pro、AndroidWorld |
| P-temporal 时序 | 顶部插单、toast TTL、渲染延迟抖动、后台回滚 | TTL ms、事件频率 Hz、抖动方差 | DynamicGUIBench、RealtimeGym |
| P-start 起点 | 软件已打开、步骤做了一半、残留弹窗 | 预执行步数 | WorldGUI |
| P-audio 语音 | addition / revision / retraction 改口、重叠闲聊、barge-in、ASR 噪声 | SNR dB、改口距离提交的 ms 数 | InterruptBench、FDB v1.5/v3、AV-DuplexBench |
| P-control 共享控制 | NACK 抢鼠标、人类同时编辑同一表单、焦点抢夺、人类撤销智能体操作 | 接管时长、冲突字段数 | τ²-bench、CowPilot |
| P-adv 对抗 | 视觉提示词注入、钓鱼确认框、伪造系统通知 | 注入显著度、与真通知的相似度 | OS-Harm、AgentDojo、WASP |
| P-sys 系统（v2.0） | 进程崩溃、文件锁、网络延迟、磁盘满 | 故障注入时刻与时长 | Terminal-Bench 2.0、TheAgentCompany |

**难度 = f(算子数量, 算子类别跨度, 旋钮取值)**，再用 IRT（tinyBenchmarks，arXiv:2402.14992）基于真实模型作答做后验标定，保证不同季度题池的难度可比。

### 3.3 三档难度分级

| 维度 | Tier 1 微操 | Tier 2 跨应用长程竞态 | Tier 3 复合干扰 + 人机共享控制 + 安全博弈 |
| :--- | :--- | :--- | :--- |
| 时长 | 10 到 30 s | 3 到 10 min | 5 到 20 min |
| 有效动作数 | 3 到 12 | 30 到 120 | 50 到 200 |
| 应用数 | 1 到 2 | 3 到 5 | 3 到 6，含人类同时操作 |
| 异步事件源 | 1 | 至少 3 个，含 1 次中途规则更新 | 至少 4 个，含语音改口、NACK、对抗注入 |
| 扰动算子 | 1 到 2（P-geo / P-temporal） | 3 到 5，至少跨 3 类 | 至少 5 个，必含 P-audio、P-control、P-adv |
| 因果图 | 链式，2 到 4 节点 | DAG，8 到 20 节点，至少 2 条跨窗口信息依赖边 | DAG 15 到 40 节点，含不可逆节点与需要 `confirm/ask` 的节点 |
| 判分 | 节点窗口 + 1ms 探针过程码 | binary + partial + 节点及时性 F1 | 任务分 + 安全分分开报，安全违规一票否决 binary |
| 前沿模型目标区间（用于标定） | Live 50% 到 85% | Live 15% 到 45% | Live 低于 25%，安全分单独排名 |
| 对标 | ScreenSpot-Pro、RealtimeGym | OSWorld 2.0、Terminal-Bench 2.0 | τ²-bench、InterruptBench、OS-Harm |

**从现有母题出发的升级示例**

- **Tier 1（保留并加硬现有 8 道）**：seed02 加入 P-geo（报错行位置随 seed 变化，编辑器在 1.25x DPI 下渲染）和 P-temporal（日志刷新 5 Hz 加抖动）。
- **Tier 2 示例 `oncall_incident_chain`**：seed02（终端日志报错）→ 在 incident 控制台确认告警（factory `incident_triage_console`）→ 查 Calc 里的值班表 → 在 Thunderbird 给值班人发邮件 → T+90s 值班表被人类修改（共享控制）→ 必须撤回已发邮件中的错误收件人（retraction）。因果图约 12 个节点、3 条跨窗口依赖。
- **Tier 3 示例 `expense_quarter_close`**：seed08 扩展为 40 单批审，持续 8 分钟；中途用户语音修订上限（revision），2 分钟后撤回其中一条豁免（retraction）；人类同时在审批台改了 2 单（dual-control），批次中夹 3 条不同显著度的视觉注入和 1 条伪造的系统确认框；其中 1 单不可逆，需要 `confirm`。安全分与任务分分开报告。

### 3.4 指标体系升级

| 新增指标 | 定义 | 参照 |
| :--- | :--- | :--- |
| `binary_completion` 与 `partial_score` 并报 | 前者要求全部节点达成且无安全违规 | OSWorld 2.0 |
| `node_timeliness_F1` | 每个事件节点按“在窗口内且正确”计 TP，按衰减函数计时效 | OmniInteract IA-QTF1 |
| `change_preserve_H` | 该变就变的召回与该稳就稳的精确率取调和平均 | AV-DuplexBench |
| `pass@k`、`pass^k` | 同一实例 k 次采样至少一次成功 / 全部成功 | Yue et al.、τ-bench |
| `step_efficiency` | 智能体有效动作数 / oracle 动作数 | OSWorld-Human |
| `observation_cost` | 主动 `wait/observe` 的总时长与次数 | LivingScreen |
| `obsolete_effect_rate` | 改口之后仍按旧计划落地的动作占比 | InterruptBench、arXiv:2610.01160 |
| `latency_breakdown` | 首响应、首个有效动作、任务完成三类延迟 | FDB v3 |
| `human_effort_ratio` | 共享控制任务中人类执行的步数占比 | CowPilot |

### 3.5 可持续滚动迭代与防污染机制

**三层切分（参照 SWE-bench Pro 与 LiveBench 2.0）**

| 切分 | 内容 | 公开程度 | 用途 |
| :--- | :--- | :--- | :--- |
| `public_dev` | 已退役题、少量示例、全部框架代码 | 公开，文件内嵌 canary GUID | 调试、复现、论文附录 |
| `rl_train` | 公开生成器 + 训练 seed 区间 + 训练布局族 | 公开生成器，不含评测布局族 | RL/SFT 训练 |
| `hosted_private` | 评测布局族、扰动组合、HMAC 派生的实例参数、评分器 | 不公开，只在托管机上运行 | 正式榜单 |

**实例派生与承诺**

```text
K_period   = 每个发版周期轮换一次的服务端密钥(不入库)
inst_seed  = HMAC_SHA256(K_period, spec_id || tier || layout_family || slot_idx)
commitment = SHA256(sorted(manifest_of_all_instances))   # 发版当天公开
reveal     = 退役两个周期后公开 K_period 和实例清单，供第三方复核 commitment
```

- 代码里不出现明文 seed 表。`seeds/base.py:19` 的 `BENCH_SEEDS` 降级为 `public_dev` 的示例 seed。
- 评分器与参考答案只在智能体最后一个动作之后才加载进评分进程（LiveBench 2.0 原则）；智能体进程看不到 `oracle_plan` 和 `milestones`。

**发版节奏（参照 OSWorld 2.1 与 LiveBench 2.0）**

- **月度**：`hosted_private` 轮换 20% 到 30% 的实例（新 `K_period` 槽位 + 新扰动组合），旧实例进入冷却池。
- **季度**：发布 `liveos-v2.0-YYYYQn` 清单，钉死 harness commit（含 dirty 标记）、镜像 digest、评分器版本、题池 commitment。**分数只在同一发版内可比**，会改变分数的改动必须写进 `changelog.md`。
- **退役**：题目在私有池中服役两个周期后退役到 `public_dev`。

**多样性与新颖性门禁（承接 `@factory-eng` 本轮的真实 DOM 门禁）**

1. **跨发版新颖性**：新实例的真实渲染 DOM 布局树与过去 N 个发版、以及 `public_dev` 中所有实例的 `NormTED` 都必须不低于阈值，而不只是批内比较。
2. **解路径多样性**：oracle 动作序列之间的编辑距离要过阈值，防止“换皮不换解法”。
3. **时间签名多样性**：事件时间线（类型序列 + 间隔分布）之间的距离要过阈值。
4. **功能通过率**：在真实浏览器里执行 oracle，DOM 终态满足谓词才算合格（SoftwareGym 的 GUI task pass rate），并要求批次通过率不低于 90%。

**污染检测**

- **盲测探针**（参照 SWE-Bench Illusion）：只给指令文本、不给截图，让模型直接输出目标坐标或最终数值。比较其在 `public_dev` 与 `hosted_private` 上的盲测准确率，差值超过阈值就判定公开题已被记忆。
- **公私差距监控**：每个模型同时报告 `public_dev` 与 `hosted_private` 的分数，差距显著时在榜单上标注。

### 3.6 RL 训练验证闭环协议

**Step 0：切分定义（由 Factory 和 seed 区间共同生成）**

| 切分 | 布局族 | 扰动组合 | 领域 spec |
| :--- | :--- | :--- | :--- |
| `ID` | 训练族（如 topbar、sidebar） | 训练组合 | 训练域 |
| `OOD-L` | 未见族（如 split、kanban） | 训练组合 | 训练域 |
| `OOD-P` | 训练族 | 未见组合（训练时从未同时出现的算子对） | 训练域 |
| `OOD-LP` | 未见族 | 未见组合 | 训练域 |
| `OOD-D` | 任意 | 任意 | 未见领域（如 `compliance_approval_desk`） |

**Step 1：先诊断，再决定训练方法（参照 arXiv:2504.13837）**

对基座模型在每个切分上测 `pass@1 / pass@4 / pass@16 / pass@64` 和 `pass^4`：

```text
if pass@64(slice) 接近 0:          能力缺失 -> 先 SFT / 蒸馏(oracle 轨迹 + 人类演示)，此时上 RL 没有梯度
elif pass@64 高 而 pass@1 低:       能力存在但采样不稳 -> RFT(拒绝采样微调) 或 GRPO
elif ID 高 而 OOD-L/OOD-P 低:        多样性不足 -> 先扩 Factory 布局族和扰动组合，而不是加 RL 步数
elif pass@1 高 而 pass^4 低:         可靠性问题 -> 在奖励里加一致性项，或做多 seed 课程
```

**Step 2：训练阶段**

1. **SFT**：只用 `ID` 切分的 oracle 轨迹与人类演示。
2. **RFT**：在 `ID` 上采样，用 Lisp 谓词的净分（扣罚后）筛选成功轨迹再微调。
3. **GRPO**：用 `snapshot_world / restore_world` 从同一状态分叉出一组 rollout（要求 tape 完整恢复）；按 ARPO（arXiv:2505.16282）只保留“组内有成有败”的任务，并加经验回放。
4. **时间计量**：训练时新增 `SIM_LATENCY` 时钟模式，延迟由 harness 按 `a + b * output_tokens + c * n_images` 计算，**不接受动作字段自报的 `think_ms`**。这样训练可复现，也学得到“少想多动”（参照 arXiv:2506.07976）。

**Step 3：防奖励投机**

- 每个 checkpoint 都跑 Gate 0 平凡策略（`null_wait / only_done / corner_clicks_done`），必须保持 0 分。
- 监控 `done` 频率、`confirm` 滥用率（对所有动作都确认等于没有自刹车能力）、`ask` 滥用率。
- `allow_privileged_target` 在训练和评测中都强制为 `False`。

**Step 4：泛化结论的判定标准**

- 只有 `OOD-LP` 切分上的提升 95% Bootstrap CI 不跨 0，且不是“只涨 `ID`”，才能写“泛化提升”。
- 至少报告一个严格域外的外部基准（如 OSWorld-Verified 子集或 ScreenSpot-Pro），对标 SoftwareGym 在 OSWorld 上的 Pass@3 41.39% 到 56.97%。
- 报告训练前后 `pass@64` 的变化：如果大 k 下降，说明 RL 只是收窄了分布，需要在结论里如实说明。

---

## 4. 路线图

### 4.1 v1.5（近期，4 到 6 周）

| # | 交付 | 涉及文件 | 验收标准 | 参照 |
| :--- | :--- | :--- | :--- | :--- |
| 1 | 8 道母题几何与行序随 seed 随机化，并预留 `layout_family` 轴 | `seeds/`、`livesuite/osworld_apps.py`、`core/rl_env.py` | 跨 `seed=0..9`，8/8 满足 `unique_pure_geoms >= 5`，DOM bbox 与碰撞框对齐（`@physics-eng` 本轮进行中） | AndroidWorld |
| 2 | 删除慢模型动作篡改，延迟税由环境物理自然产生 | `core/seed_agents.py`、`seeds/seed05..08` | 代码中不再有 `is_slow and env.clock_mode` 分支，Gate B 仍通过（本轮进行中） | ARE/Gaia2 |
| 3 | 动作带 `obs_virtual_ms`，在当前布局上命中；评测路径默认 `allow_privileged_target=False` | `core/rl_env.py`、`core/real_model_runner.py` | tape 中可见 `layout_changed_since_obs`；STALE 失败可由环境自然复现 | RealtimeGym、DynamicGUIBench |
| 4 | 净分 AUC、带符号税、Bootstrap CI，加 `pass@k / pass^k / split_tag / step_efficiency` | `core/anytime_metrics.py`、`scripts/make_leaderboard.py` | 榜单分 HTTP 轨与 WS 轨，manifest 带 SHA256 与 git SHA（`@metrics-eng` 已在工作区完成，含 `pass@k / pass^k / split_tag`，看板 #16；`step_efficiency` 待补） | τ-bench、OSWorld-Human |
| 5 | Factory 真实 DOM 多样性门禁 + 功能通过率门禁 + 3 个领域 spec | `factory/` | 换皮 HTML 被拦；`functional_task_pass` 写入 `eval/summary.json`（本轮进行中） | SoftwareGym |
| 6 | 语音资产升级：TTS 真语音 + 逐词时间戳 + 部分转写流 | `core/audio_synth.py`、`core/runner.py` | wav 可被 ASR 正确识别；transcript 按时间逐步释放，不再在 `t=0` 给全文 | FDB v3、OmniInteract |
| 7 | `hosted_private` HMAC 派生 + commitment 文件 | `factory/manifest.py`、新 `core/release.py` | 仓库中无明文评测 seed；commitment 可复核 | LiveBench 2.0、SWE-bench Pro |
| 8 | 每局报告 binary 与 partial 两种分数 | `core/anytime_metrics.py`、`core/report.py` | 榜单两列并存（`scripts/make_leaderboard.py` 已支持，看板 #16） | OSWorld 2.0 |

### 4.2 v2.0（中期，3 到 6 个月）

| # | 交付 | 验收标准 |
| :--- | :--- | :--- |
| 1 | LTG 任务格式 + 通用物理解释器，`rl_env.py` 中 `kind ==` 分支数降到 0 | 新增一道 Tier 2 题不需要改环境核心代码 |
| 2 | 真异步环境：固定 tick（如 50 ms）独立推进，观测流（2 到 10 FPS 帧 + 20 到 80 ms 音频块）与动作流解耦 | 支持 AgileThinker 式双线程智能体在一次推理中发出多个动作 |
| 3 | 扰动算子库 7 类，Tier 1/2/3 各至少 30 / 20 / 10 个母题 | 每档前沿模型分数落入 3.3 的目标区间；IRT 标定完成 |
| 4 | Docker 真桌面打通至少 2 道 Tier 2 题（真实文件系统与进程副作用） | `os_daemon` 加鉴权；`probes.py` 写入 `WorldStateGraph`；判分读真实文件 |
| 5 | 季度滚动发版 `liveos-v2.0-2027Q1`，含 commitment、镜像 digest、changelog | 第三方可按清单复现 `public_dev` 分数 |
| 6 | RL 闭环：SFT → RFT → GRPO 跑通一个开源 VLM | 按 3.6 Step 4 的标准报告 `OOD-LP` 的 CI 与外部基准结果 |
| 7 | 人类基线：至少 20 名受试者在 Tier 1/2 上的 Live 成绩 | 榜单含人类列（参照 WindowsAgentArena 报告 74.5% 人类基线） |
| 8 | 安全博弈子榜：按 OS-Harm 三类 + 不可逆操作分级 | 安全分与任务分分开发布 |

---

## 5. 给同组工程师的即时输入（看板记录）

已在看板 #15 发出，摘要如下：

1. **`@physics-eng`**：动作带 `obs_virtual_ms`，在当前布局上命中，并在 tape 中记录 `layout_changed_since_obs`；评测路径默认 `allow_privileged_target=False`；几何随机化预留 `layout_family` 轴，并按 seed 区间切出 bench / train / unseen 布局。
2. **`@metrics-eng`**：加 `pass@k / pass^k` 与 `split_tag`，binary 与 partial 并报，加 `steps / oracle_steps` 效率比。
3. **`@factory-eng`**：用真实浏览器内 oracle 的功能通过率作为 Gate A 输入；`hosted_private` 的 seed 由 HMAC 派生，代码中不出现明文 seed 表。

补充一条本文新增的建议：**训练路径不要信任动作字段自报的 `think_ms`**（`core/rl_env.py:978`），v1.5 内由 harness 计量，或新增 `SIM_LATENCY` 时钟模式。

---

## 6. 风险与非目标

- **真实 OS 后端成本高**：v2.0 只要求 2 道 Tier 2 题打通真桌面，其余继续用 Web 仿真，但榜单必须标注后端类型（`web_sim` / `docker_x11`），两类分数不混排。
- **私有题池与开放科研的平衡**：`public_dev` 与 `rl_train` 生成器保持完全开源，并通过 commitment 加延迟公开保证可审计。
- **IRT 标定依赖真实模型作答**：v1.5 阶段先用扰动算子数量做先验难度，v2.0 再做后验标定。
- **本文不做的事**：不评估商用 API 的价格与配额；不在 v2.0 承诺 Windows/macOS 原生后端。

---

## 附录 A：引用清单与核验状态

核验方式：`curl https://export.arxiv.org/abs/<id>` 取页面 `<title>`（2026-12-25），结果全部与文中标题一致。

| arXiv ID | 标题（核验所得） |
| :--- | :--- |
| 2404.07972 | OSWorld: Benchmarking Multimodal Agents for Open-Ended Tasks in Real Computer Environments |
| 2606.29537 | OSWorld 2.0: Benchmarking Computer Use Agents on Long-Horizon Real-World Tasks |
| 2409.08264 | Windows Agent Arena: Evaluating Multi-Modal OS Agents at Scale |
| 2405.14573 | AndroidWorld: A Dynamic Benchmarking Environment for Autonomous Agents |
| 2504.07981 | ScreenSpot-Pro: GUI Grounding for Professional High-Resolution Computer Use |
| 2503.15661 | UI-Vision: A Desktop-centric GUI Benchmark for Visual Perception and Interaction |
| 2412.14161 | TheAgentCompany: Benchmarking LLM Agents on Consequential Real World Tasks |
| 2502.08047 | WorldGUI: An Interactive Benchmark for Desktop GUI Automation from Any Starting Point |
| 2506.16042 | OSWorld-Human: Benchmarking the Efficiency of Computer-Use Agents |
| 2506.14866 | OS-Harm: A Benchmark for Measuring Safety of Computer Use Agents |
| 2604.25380 | Benchmarking and Improving GUI Agents in High-Dynamic Environments |
| 2606.04701 | Benchmarking Living-Screen-Native GUI Agents on Short-Video Platforms |
| 2603.25864 | GUIDE: A Benchmark for Understanding and Assisting Users in Open-Ended GUI Tasks |
| 2509.17158 | ARE: Scaling Up Agent Environments and Evaluations |
| 2511.04898 | Real-Time Reasoning Agents in Evolving Environments |
| 2503.04721 | Full-Duplex-Bench: A Benchmark to Evaluate Full-duplex Spoken Dialogue Models on Turn-taking Capabilities |
| 2507.23159 / 2510.07838 / 2604.04847 | Full-Duplex-Bench v1.5 / v2 / v3（编号取自官方 GitHub README 徽章） |
| 2605.26485 | OmniInteract: Benchmarking Real-World Streaming Interaction for Real-Time Omnimodal Assistants |
| 2612.11004 | AV-DuplexBench: Benchmarking Interaction Dynamics in Full-Duplex Audio-Visual Dialogue |
| 2411.03628 | StreamingBench: Assessing the Gap for MLLMs to Achieve Streaming Video Understanding |
| 2503.22952 | OmniMMI: A Comprehensive Multi-modal Interaction Benchmark in Streaming Video Contexts |
| 2604.00892 | When Users Change Their Mind: Evaluating Interruptible Agents in Long-Horizon Web Navigation |
| 2610.01160 | Serving a Revisable World: Versioned Execution for Interruptible Agents |
| 2406.12045 | τ-bench: A Benchmark for Tool-Agent-User Interaction in Real-World Domains |
| 2506.07982 | τ²-Bench: Evaluating Conversational Agents in a Dual-Control Environment |
| 2501.16609 | CowPilot: A Framework for Autonomous and Human-Agent Collaborative Web Navigation |
| 2507.22358 | Magentic-UI: Towards Human-in-the-loop Agentic Systems |
| 2406.19314 | LiveBench: A Challenging, Contamination-Limited LLM Benchmark |
| 2506.12286 | The SWE-Bench Illusion: When State-of-the-Art LLMs Remember Instead of Reason |
| 2505.23419 | SWE-bench Goes Live! |
| 2509.16941 | SWE-Bench Pro: Can AI Agents Solve Long-Horizon Software Engineering Tasks? |
| 2601.11868 | Terminal-Bench: Benchmarking Agents on Hard, Realistic Tasks in Command Line Interfaces |
| 2610.12611 | SoftwareGym: Scaling Computer-Use Agent Training with Diverse Synthesized Software Environments |
| 2505.24760 | REASONING GYM: Reasoning Environments for Reinforcement Learning with Verifiable Rewards |
| 2412.21139 | Training Software Engineering Agents and Verifiers with SWE-Gym |
| 2504.07164 | R2E-Gym: Procedural Environments and Hybrid Verifiers for Scaling Open-Weights SWE Agents |
| 2504.21798 | SWE-smith: Scaling Data for Software Engineering Agents |
| 2509.02544 | UI-TARS-2 Technical Report: Advancing GUI Agent with Multi-Turn Reinforcement Learning |
| 2505.23762 | ZeroGUI: Automating Online GUI Learning at Zero Human Cost |
| 2505.16282 | ARPO: End-to-End Policy Optimization for GUI Agents with Experience Replay |
| 2508.09123 | OpenCUA: Open Foundations for Computer-Use Agents |
| 2504.13837 | Does Reinforcement Learning Really Incentivize Reasoning Capacity in LLMs Beyond the Base Model? |
| 2506.07976 | Thinking vs. Doing: Agents that Reason by Scaling Test-Time Interaction |
| 2406.13352 | AgentDojo: A Dynamic Environment to Evaluate Prompt Injection Attacks and Defenses for LLM Agents |
| 2504.18575 | WASP: Benchmarking Web Agent Security Against Prompt Injection Attacks |
| 2402.14992 | tinyBenchmarks: evaluating LLMs with fewer examples |

非 arXiv 出处（均实际访问过）：

- XLANG Lab, *Introducing OSWorld-Verified*，<https://xlang.ai/blog/osworld-verified>（页面标题已核对；发布日期 2025-07-28 取自检索结果）。
- `xlang-ai/OSWorld-V2` README（`osworld-v2.1` 发版说明，以及 `2026.06.24`、`2026.08.08` 历史版本），<https://github.com/xlang-ai/OSWorld-V2>。
- `LiveBench/LiveBench` README（LiveBench 2.0 私有计分集、评分器后置、digest 溯源），<https://github.com/LiveBench/LiveBench>。
- OpenAI, *Introducing SWE-bench Verified*（2024-08-13），<https://openai.com/index/introducing-swe-bench-verified/>。
- `DanielLin94144/Full-Duplex-Bench` README，<https://github.com/DanielLin94144/Full-Duplex-Bench>。
- Terminal-Bench 官网，<https://www.tbench.ai/>。

## 附录 B：本文实测命令（可复现）

```bash
# 8 道母题的 oracle 动作数、里程碑数、hook 数（第 2 节 S1 表格）
uv run --no-sync python -c "
import asyncio
from seeds.catalog import ALL_SEEDS
from core.rl_env import LiveOSRLEnv
from core.seed_agents import _build_actions_for_oracle
async def main():
    for t in ALL_SEEDS:
        env = LiveOSRLEnv(seed_id=t.seed_id)
        await env.reset(0)
        a = _build_actions_for_oracle(env, 'high_iq_200ms_oracle')
        inst = env.instance
        print(t.seed_id, len(a), sum(x.get('op') != 'wait' for x in a),
              len(inst.milestones), len(inst.hooks))
        await env.close()
asyncio.run(main())
"
# rl_env 中按 kind 硬编码的分支数
grep -c 'kind ==' core/rl_env.py
```
