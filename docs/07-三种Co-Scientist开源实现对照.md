# 三个 Co-Scientist 项目怎样开展一轮研究

2026-12-14 · 对照 Google Co-Scientist 论文与三份固定版本的源码。本文区分默认行为、可选路径、作者测评和本次局部验证。没有安装第三方项目，也没有调用模型或运行科研实验。

## 结论先看

**研究多轮改进，优先看 guy915。** 它把候选是否审过、是否参加过比较、是否值得继续投入等问题放进了调度逻辑。追踪任务和处理无效裁决，优先看 Kaimen。Jataware 的流程和领域配置最容易看懂，也适合当作一个固定轮次的对照。

| 项目与本次固定版本 | 一次研究由谁推进 | 最值得看的部分 | 容易高估的部分 |
|---|---|---|---|
| [guy915/open-coscientist · 6ca0393](https://github.com/guy915/open-coscientist/tree/6ca03938c7cca31f5725db46f4c689df8c96e806) · 2026-12-07 | 模型建议下一步，程序约束预算、补审、覆盖率和停止条件 | 候选演化后独立重审、分层辩论、入围后逐项检查证据 | 裁决平票或解析失败时存在指定胜方的路径 |
| [jataware/open-coscientist · 00db65c](https://github.com/jataware/open-coscientist/tree/00db65cff4fff6a0438a2d9c0667caf41b94cb88) · 2026-02-25 | LangGraph 预设流程，模型在起点制定计划 | MCP 可选接入、按领域配置工具、快速理解研究步骤 | 修订文本可能沿用旧依据和历史评分。去重提前返回可能不推进轮次 |
| [Kaimen-Inc/Co-Scientist · 798d839](https://github.com/Kaimen-Inc/Co-Scientist/tree/798d839a45cd58aae534b14ae41278d9ca468bae) · 2026-12-01 | Python Supervisor 通过持久队列派工，完成事件触发后续任务 | 论文提示词、任务恢复、去重、计分幂等性 | 标准 CLI 默认启动 3 个生成任务，自动演化至少需 20 个成熟候选 |

表中日期为对应提交的 UTC 日期。三个仓库没有提供足以判断谁能产出更好科学发现的同预算、同任务、独立盲评结果。

### 同一个候选会遇到什么

| 论文中的职责 | guy915 | Jataware | Kaimen |
|---|---|---|---|
| 生成 | 检索、辩论、前提拆解，按条件分配 | 辩论为主，按配置加入检索和工具 | 默认入口只接通文献生成 |
| 反思 | 普遍初审，深度核查集中在入围项 | 一般评审，启用文献节点时有额外反思 | 带检索工具的完整评审，另两种模式未接通 |
| 近邻 | 聚类、去重，同簇增加对阵机会 | 一轮修订后的去重，不负责选对手 | 向量去重与定期聚类，部分配对偏向内容差异 |
| 排名 | 领先者之间逐轮换序辩论，其余单轮 | 随机抽对手，每场单次裁决 | 按场次和分差选模板，每场一次裁决请求 |
| 演化 | 新版本独立参赛，保留父版本 | 原位修订，沿用原依据和战绩 | 达到成熟门槛后才产生独立子代 |
| 元审查 | 可反馈给调度器或改稿环节 | 汇总每个候选的最新评审供下一轮使用 | 累计场次触发系统反馈，另有终稿综合 |

一个能区分三者的例子是，候选 A 已凭证据 E 赢过两场，修订后改掉了核心前提。guy915 会给修订稿单独建档，重新解析引文。Jataware 保留改稿历史，但后续读者仍可能看到原来的 E 和两场胜绩。Kaimen 在达到演化门槛后也会新建档案并重审，但默认的小规模运行甚至不会进入这一步。这个例子是按代码推演，具体依据见下文。

### 角色怎样落到程序里

三个项目都由程序传递状态，六项职责可以在同一程序中实现，多个职责可以共用模型。它们的关键差异在于谁保存状态、谁决定后续工作。

| 项目 | 执行与恢复方式 | 模型接入 |
|---|---|---|
| guy915 | 服务端把科学任务和检查点保存在 SQLite，按任务恢复。另有网页和 API 层 | 按角色选择主管或工作模型档位及推理强度，多个职责可以共用档位。[架构](https://github.com/guy915/open-coscientist/blob/6ca03938c7cca31f5725db46f4c689df8c96e806/README.md#L117-L147) · [角色路由](https://github.com/guy915/open-coscientist/blob/6ca03938c7cca31f5725db46f4c689df8c96e806/engine/src/co_scientist/platform/llm/roles.py#L52-L85) |
| Jataware | Python 库在 LangGraph 中传递状态，图入口直接调用 `compile()`，未配置检查点。单次模型结果有文件缓存 | 生成器接收模型名，节点共享配置。响应缓存本身不能从中断的任务队列续跑。[入口](https://github.com/jataware/open-coscientist/blob/00db65cff4fff6a0438a2d9c0667caf41b94cb88/src/open_coscientist/generator.py#L52-L85) · [编译](https://github.com/jataware/open-coscientist/blob/00db65cff4fff6a0438a2d9c0667caf41b94cb88/src/open_coscientist/generator.py#L192-L225) · [缓存](https://github.com/jataware/open-coscientist/blob/00db65cff4fff6a0438a2d9c0667caf41b94cb88/src/open_coscientist/cache.py#L22-L38) |
| Kaimen | SQLite 存会话、任务和比赛，任务有租约、重试及恢复流程 | 支持 API 及 Claude Code、Codex 两类 CLI 后端。Codex 适配器使用临时会话、结构化输出和按需配置的 MCP。这部分只读了源码，未登录试跑。[结构](https://github.com/Kaimen-Inc/Co-Scientist/blob/798d839a45cd58aae534b14ae41278d9ca468bae/README.md#L48-L104) · [后端选择](https://github.com/Kaimen-Inc/Co-Scientist/blob/798d839a45cd58aae534b14ae41278d9ca468bae/co_scientist/llm/provider.py#L201-L212) · [Codex 调用](https://github.com/Kaimen-Inc/Co-Scientist/blob/798d839a45cd58aae534b14ae41278d9ca468bae/co_scientist/llm/cli_backend/codex.py#L44-L86) |

## 对照标准

[Google 的 Nature 论文](https://www.nature.com/articles/s41586-026-10644-y)在 Fig. 1、Methods 和 Code availability 中说明了架构与公开范围。作者公开了流程和提示词，完整运行系统没有随论文发布。[补充材料](https://static-content.springer.com/esm/art%3A10.1038%2Fs41586-026-10644-y/MediaObjects/41586_2026_10644_MOESM1_ESM.pdf)第 56–61 页是 Note 8 的示意伪代码，第 62–69 页是 Note 9 的八个提示词示例。[本地索引](../references/README.md)记录了版本和文件哈希。

我按一次研究的执行顺序检查了以下问题。

1. 谁决定下一步，预算不足时哪些任务会停，已经完成的任务能否恢复。
2. 新假设能否从文献、辩论、前提拆解和已有反馈中产生。反思能否追到观测和关键前提。
3. 相似关系是否影响选对手。高排名候选是否经过多轮辩论，无法裁决时是否仍然计分。
4. 改稿是否产生独立候选，是否重审、重新积累分数，是否保留父版本。
5. 元审查能否影响下一轮，最终综述能否追溯证据，公开测评究竟测到了什么。

原文的排名机制优先比较相关、新加入和高排名的候选，高排名候选用多轮辩论。新假设以 1200 分起步。Note 8 用前 5 个候选演化、前 10 个综合说明流程，本文没有把这两个示意值当成强制标准。原文没有规定三个仓库各自使用的 Elo 更新系数。

还有两点影响解释。Jataware 这个提交早于 Nature 正式版，明确引用的是 [2025 年预印本](https://arxiv.org/abs/2502.18864v1)，因此按 2026 年补充材料比较只能说明差异。[Jataware 说明](https://github.com/jataware/open-coscientist/blob/00db65cff4fff6a0438a2d9c0667caf41b94cb88/README.md#L124-L132)给出了依据。guy915 也在[致谢](https://github.com/guy915/open-coscientist/blob/6ca03938c7cca31f5725db46f4c689df8c96e806/README.md#L177-L192)中列出 Jataware，不能把三份工程实现视作三次独立科学验证。

## 1. guy915 根据研究进度调整下一步

[项目流程图](https://github.com/guy915/open-coscientist#how-a-run-works)展示了整体关系。实际运行中，判断下一步的是调度策略和模型共同参与的循环。运行档位只给出初始配置，例如 Standard 预设 8 个初始候选、最多 2 次迭代和 12 个初始配对名额。程序会按候选池调整总名额，并为已经评审、可参赛但不足 3 场的候选预留补赛机会。补赛受可配对数量等条件限制。[档位](https://github.com/guy915/open-coscientist/blob/6ca03938c7cca31f5725db46f4c689df8c96e806/engine/src/co_scientist/core/run_modes/__init__.py#L207-L272) · [覆盖目标](https://github.com/guy915/open-coscientist/blob/6ca03938c7cca31f5725db46f4c689df8c96e806/engine/src/co_scientist/core/constants/__init__.py#L118-L128) · [比赛预算与覆盖](https://github.com/guy915/open-coscientist/blob/6ca03938c7cca31f5725db46f4c689df8c96e806/engine/src/co_scientist/science/scheduling/tournament.py#L25-L79)

| 阶段 | 源码体现出的行为 |
|---|---|
| 计划与持续调度 | 模型给出任务建议。程序检查硬停止条件，对不推进研究的重复任务和超出迭代预算的扩展进行纠正。策略还考虑用户干预、欠缺的审查和比赛、近邻刷新、元审查时机及收敛。[决策](https://github.com/guy915/open-coscientist/blob/6ca03938c7cca31f5725db46f4c689df8c96e806/engine/src/co_scientist/science/supervisor/supervisor_decision.py#L244-L328) · [策略次序](https://github.com/guy915/open-coscientist/blob/6ca03938c7cca31f5725db46f4c689df8c96e806/engine/src/co_scientist/science/scheduling/policy.py#L491-L559) |
| 生成 | 常规生成批次达到 4 个时，约四分之一给前提拆解。其余按文献和工具是否可用分配给检索生成、带文献辩论或无文献辩论。资料不足有降级标记。[分配](https://github.com/guy915/open-coscientist/blob/6ca03938c7cca31f5725db46f4c689df8c96e806/engine/src/co_scientist/science/generation/operations.py#L73-L103) · [生成收尾](https://github.com/guy915/open-coscientist/blob/6ca03938c7cca31f5725db46f4c689df8c96e806/engine/src/co_scientist/science/generation/operations.py#L453-L488) |
| 反思 | 文献条件控制观测反思分支。常规评审针对未审候选，综合反思和深度核查主要面向入围者。核查函数对没有指出关键失败前提的强否定结论做降级。正常结束等情形下，若预算允许，终稿前可补做深度核查。[路由](https://github.com/guy915/open-coscientist/blob/6ca03938c7cca31f5725db46f4c689df8c96e806/engine/src/co_scientist/orchestration/workflow_topology.py#L41-L55) · [节点图](https://github.com/guy915/open-coscientist/blob/6ca03938c7cca31f5725db46f4c689df8c96e806/engine/src/co_scientist/orchestration/workflow_topology.py#L102-L120) · [入围与终止条件](https://github.com/guy915/open-coscientist/blob/6ca03938c7cca31f5725db46f4c689df8c96e806/engine/src/co_scientist/science/scheduling/funnel.py#L35-L77) · [前提核查](https://github.com/guy915/open-coscientist/blob/6ca03938c7cca31f5725db46f4c689df8c96e806/engine/src/co_scientist/science/reflection/deep_verification.py#L205-L266) |
| 近邻 | 先由模型聚类和去重，图中也使用基于词项重合的 Dice 相似度。选对手时，同簇有加权，同时考虑已有场次、等级分和本轮覆盖情况。词项相近本身不能证明机制相同。[聚类](https://github.com/guy915/open-coscientist/blob/6ca03938c7cca31f5725db46f4c689df8c96e806/engine/src/co_scientist/science/proximity/proximity.py#L102-L169) · [建图](https://github.com/guy915/open-coscientist/blob/6ca03938c7cca31f5725db46f4c689df8c96e806/engine/src/co_scientist/science/proximity/proximity_graph.py#L129-L196) · [配对](https://github.com/guy915/open-coscientist/blob/6ca03938c7cca31f5725db46f4c689df8c96e806/engine/src/co_scientist/science/ranking/ranking_matchmaking.py#L78-L158) |
| 排名 | 每批从已参赛者中按 Elo 取领先组，Standard 为前 5。双方都在组内才启用多轮，其余配对单轮。多轮交替展示顺序，至少 3 轮后连续两次意见一致即可收束，上限 10 轮。后续轮能看到前文，多轮意见并非相互独立。[入围排序](https://github.com/guy915/open-coscientist/blob/6ca03938c7cca31f5725db46f4c689df8c96e806/engine/src/co_scientist/science/scheduling/tournament.py#L14-L27) · [轮次常量](https://github.com/guy915/open-coscientist/blob/6ca03938c7cca31f5725db46f4c689df8c96e806/engine/src/co_scientist/science/ranking/ranking_debate.py#L78-L84) · [深度选择](https://github.com/guy915/open-coscientist/blob/6ca03938c7cca31f5725db46f4c689df8c96e806/engine/src/co_scientist/science/ranking/operations.py#L73-L109) · [收束](https://github.com/guy915/open-coscientist/blob/6ca03938c7cca31f5725db46f4c689df8c96e806/engine/src/co_scientist/science/ranking/ranking_debate.py#L250-L290) · [逐轮执行](https://github.com/guy915/open-coscientist/blob/6ca03938c7cca31f5725db46f4c689df8c96e806/engine/src/co_scientist/science/ranking/ranking_debate.py#L589-L627) |
| 演化 | 在增强证据、可行性改写、借鉴、组合、简化、类比和另辟思路七种操作中轮换抽取。新候选记录父版本、代数和新引文映射，评分重置，清空胜负与评审。旧候选仍留在池中，子代进入重审。[操作与选择](https://github.com/guy915/open-coscientist/blob/6ca03938c7cca31f5725db46f4c689df8c96e806/engine/src/co_scientist/science/evolution/evolve_prompt.py#L45-L107) · [调用](https://github.com/guy915/open-coscientist/blob/6ca03938c7cca31f5725db46f4c689df8c96e806/engine/src/co_scientist/science/evolution/evolve.py#L330-L352) · [新版本](https://github.com/guy915/open-coscientist/blob/6ca03938c7cca31f5725db46f4c689df8c96e806/engine/src/co_scientist/science/evolution/evolve_results.py#L116-L145) · [保留父版本](https://github.com/guy915/open-coscientist/blob/6ca03938c7cca31f5725db46f4c689df8c96e806/engine/src/co_scientist/science/evolution/evolve_results.py#L271-L292) · [重审路径](https://github.com/guy915/open-coscientist/blob/6ca03938c7cca31f5725db46f4c689df8c96e806/engine/src/co_scientist/orchestration/workflow_topology.py#L103-L119) |
| 元审查与综述 | 汇总评审和比赛辩论。周期性审查可以回到调度器，演化前的审查进入修订。终端报告与中途综述走不同分支。[反馈内容](https://github.com/guy915/open-coscientist/blob/6ca03938c7cca31f5725db46f4c689df8c96e806/engine/src/co_scientist/science/meta_review/meta_review.py#L217-L294) · [反馈去向](https://github.com/guy915/open-coscientist/blob/6ca03938c7cca31f5725db46f4c689df8c96e806/engine/src/co_scientist/orchestration/workflow_topology.py#L58-L84) |

**证据检查有两个容易忽略的条件。** 持久队列在排名前检查入围者和此前因证据问题被挡下的候选。通常要先参赛才能入围，只有可参赛者不足两个时例外。它把文献依据当作事实性陈述，把提案、解释和实验设想标成推测。事实性陈述与证据冲突，或没有任何可评估的主张，都能阻止参赛。单纯缺乏支持在这条路径上可以放行。即使核查器给出“矛盾”，标为推测的提案也可以通过这一关。评审者仍需自己判断反证。见[实际调用](https://github.com/guy915/open-coscientist/blob/6ca03938c7cca31f5725db46f4c689df8c96e806/engine/src/co_scientist/orchestration/engine_tasks/node.py#L136-L147)、[筛选范围](https://github.com/guy915/open-coscientist/blob/6ca03938c7cca31f5725db46f4c689df8c96e806/engine/src/co_scientist/orchestration/engine_tasks/gate.py#L387-L426)、[陈述分类](https://github.com/guy915/open-coscientist/blob/6ca03938c7cca31f5725db46f4c689df8c96e806/engine/src/co_scientist/orchestration/engine_tasks/gate.py#L131-L152)、[判定参数](https://github.com/guy915/open-coscientist/blob/6ca03938c7cca31f5725db46f4c689df8c96e806/engine/src/co_scientist/orchestration/engine_tasks/gate.py#L306-L334)和[阻止条件](https://github.com/guy915/open-coscientist/blob/6ca03938c7cca31f5725db46f4c689df8c96e806/engine/src/co_scientist/domains/research_state/claims/gate.py#L79-L129)。

**值得借鉴的是失败后的处理。** 对于调用方失联、无法确定提供方是否已经执行的情况，它会区分暂停、失败与可重放任务。Crux 可以保留这种区分，无须移植整套服务端。[任务恢复](https://github.com/guy915/open-coscientist/blob/6ca03938c7cca31f5725db46f4c689df8c96e806/engine/src/co_scientist/orchestration/repository/tasks_lifecycle.py#L319-L459)

**平票和无法解析的裁决仍可能改变排名。** 判定函数对无法解析的输入构造一个由候选 ID 和场次决定的备用胜方，并记录输出无效。多轮票数相等时也会选择备用胜方。该结果有进入 Elo 更新的路径。这避免了总给首位判胜，却可能把没有明确依据的结果带入优先级。单项检查见下文。正常结构化输出约束会限制非法值进入该分支，本文没有测量其线上发生率。[判决解析](https://github.com/guy915/open-coscientist/blob/6ca03938c7cca31f5725db46f4c689df8c96e806/engine/src/co_scientist/science/ranking/ranking_debate.py#L112-L145) · [合票](https://github.com/guy915/open-coscientist/blob/6ca03938c7cca31f5725db46f4c689df8c96e806/engine/src/co_scientist/science/ranking/ranking_debate.py#L269-L290) · [计分](https://github.com/guy915/open-coscientist/blob/6ca03938c7cca31f5725db46f4c689df8c96e806/engine/src/co_scientist/science/ranking/ranking_debate.py#L429-L463) · [输出约束](https://github.com/guy915/open-coscientist/blob/6ca03938c7cca31f5725db46f4c689df8c96e806/engine/src/co_scientist/science/schemas/review.py#L15-L36)

## 2. Jataware 流程简单，修订后要重新核对旧证据

这个项目适合先理解从研究目标到候选列表的基本路径。Supervisor 在入口生成计划，LangGraph 定义后续顺序。默认构造参数是 5 个初始候选、1 轮修订、最多选择前 3 个演化。返回值包含候选、计划、元审查、比赛和修订记录等字段，没有单独的终稿综合节点。[默认参数](https://github.com/jataware/open-coscientist/blob/00db65cff4fff6a0438a2d9c0667caf41b94cb88/src/open_coscientist/constants.py#L48-L75) · [构造入口](https://github.com/jataware/open-coscientist/blob/00db65cff4fff6a0438a2d9c0667caf41b94cb88/src/open_coscientist/generator.py#L52-L80) · [返回结构](https://github.com/jataware/open-coscientist/blob/00db65cff4fff6a0438a2d9c0667caf41b94cb88/src/open_coscientist/generator.py#L471-L493) · [节点和条件边](https://github.com/jataware/open-coscientist/blob/00db65cff4fff6a0438a2d9c0667caf41b94cb88/src/open_coscientist/generator.py#L134-L225)

| 条件 | 按源码能走到的步骤 |
|---|---|
| 文献节点启用 | 制定计划 → 文献检索 → 生成 → 对照文献观测反思 → 评审 → 排名 |
| 文献节点停用或 MCP 不可用 | 制定计划 → 生成 → 评审 → 排名。仍有评审，缺少独立文献反思 |
| 开始迭代 | 元审查 → 演化 → 评审 → 排名 → 相似去重 → 判断是否再迭代 |

生成端有实际的多轮辩论代码。没有可用文献时走纯辩论，有文献时可以加入工具生成。工具生成开关默认关闭。这与排名阶段的单次模型裁决是两件不同的事。[MCP 与默认开关](https://github.com/jataware/open-coscientist/blob/00db65cff4fff6a0438a2d9c0667caf41b94cb88/src/open_coscientist/generator.py#L252-L317) · [分支配额](https://github.com/jataware/open-coscientist/blob/00db65cff4fff6a0438a2d9c0667caf41b94cb88/src/open_coscientist/nodes/generation/coordinator.py#L64-L108) · [多轮生成](https://github.com/jataware/open-coscientist/blob/00db65cff4fff6a0438a2d9c0667caf41b94cb88/src/open_coscientist/nodes/generation/debate.py#L62-L147) · [排名裁决](https://github.com/jataware/open-coscientist/blob/00db65cff4fff6a0438a2d9c0667caf41b94cb88/src/open_coscientist/nodes/ranking.py#L126-L178)

元审查收集每个候选的最近一份评审，总结共同问题，再把反馈传给演化和新一轮评审。这个环节没有像 guy915 那样直接汇总多轮比赛记录。见[汇总输入](https://github.com/jataware/open-coscientist/blob/00db65cff4fff6a0438a2d9c0667caf41b94cb88/src/open_coscientist/nodes/meta_review.py#L52-L104)、[演化输入](https://github.com/jataware/open-coscientist/blob/00db65cff4fff6a0438a2d9c0667caf41b94cb88/src/open_coscientist/nodes/evolve.py#L395-L417)和[评审输入](https://github.com/jataware/open-coscientist/blob/00db65cff4fff6a0438a2d9c0667caf41b94cb88/src/open_coscientist/nodes/review.py#L321-L349)。

这个设计的实用价值在于把工具、领域提示和后续信息补充放到配置里。更换研究领域时，先调整资料来源和查询规则即可。若无法检索，使用者仍需要知道哪些结论只来自模型。[领域配置](https://github.com/jataware/open-coscientist/blob/00db65cff4fff6a0438a2d9c0667caf41b94cb88/docs/domain-customization.md) · [生成后补充资料](https://github.com/jataware/open-coscientist/blob/00db65cff4fff6a0438a2d9c0667caf41b94cb88/src/open_coscientist/nodes/generation/coordinator.py#L332-L384)

有三个细节会影响研究结论。

- **抽签不保证覆盖。** 每轮按候选数安排同样数量的比赛，用研究目标和轮次构造随机种子，每场随机抽两个候选。场次之间可能重复，也可能遗漏某个候选。近邻节点位于迭代排名之后，作用集中在聚类去重。[抽签和更新](https://github.com/jataware/open-coscientist/blob/00db65cff4fff6a0438a2d9c0667caf41b94cb88/src/open_coscientist/nodes/ranking.py#L236-L326) · [按簇去重](https://github.com/jataware/open-coscientist/blob/00db65cff4fff6a0438a2d9c0667caf41b94cb88/src/open_coscientist/nodes/proximity.py#L115-L165)
- **旧依据可能留在新文本上。** 演化时在同一对象上改写并把原文保存到历史，明确保留原文献依据，未重置 Elo 和胜负记录。后续会再做一般评审，但流程没有重新经过文献反思节点。修改关键因果解释后，旧引用是否仍能支持新主张需要单独核验。演化节点只返回选中的前几项，状态合并还要看新旧文本重合度，不能假定所有旧版本都留在对阵池里。[更新字段](https://github.com/jataware/open-coscientist/blob/00db65cff4fff6a0438a2d9c0667caf41b94cb88/src/open_coscientist/nodes/evolve.py#L293-L335) · [选择与返回](https://github.com/jataware/open-coscientist/blob/00db65cff4fff6a0438a2d9c0667caf41b94cb88/src/open_coscientist/nodes/evolve.py#L383-L465) · [状态合并规则](https://github.com/jataware/open-coscientist/blob/00db65cff4fff6a0438a2d9c0667caf41b94cb88/src/open_coscientist/state.py#L18-L71)
- **有些迭代不推进计数。** 去重在候选数不超过 1 或聚类结果为空时提前返回，只有正常走到底才会更新轮次。下一条条件边仍按原计数决定是否继续。局部检查复现了单候选情形。不能由此断言任何完整运行都会卡住，非流式调用另有图递归限制。[提前返回](https://github.com/jataware/open-coscientist/blob/00db65cff4fff6a0438a2d9c0667caf41b94cb88/src/open_coscientist/nodes/proximity.py#L38-L94) · [轮次更新](https://github.com/jataware/open-coscientist/blob/00db65cff4fff6a0438a2d9c0667caf41b94cb88/src/open_coscientist/nodes/proximity.py#L198-L207) · [下一步](https://github.com/jataware/open-coscientist/blob/00db65cff4fff6a0438a2d9c0667caf41b94cb88/src/open_coscientist/generator.py#L202-L225) · [非流式调用](https://github.com/jataware/open-coscientist/blob/00db65cff4fff6a0438a2d9c0667caf41b94cb88/src/open_coscientist/generator.py#L471-L490)

还需注意，排名函数有缺失或非法胜方时默认选择 A 的防御分支，但正常响应会先经过枚举约束、校验和重试。不能把这个分支描述成每个解析失败都会给 A 加分。[输出约束](https://github.com/jataware/open-coscientist/blob/00db65cff4fff6a0438a2d9c0667caf41b94cb88/src/open_coscientist/schemas.py#L505-L552) · [校验与重试](https://github.com/jataware/open-coscientist/blob/00db65cff4fff6a0438a2d9c0667caf41b94cb88/src/open_coscientist/llm.py#L416-L445) · [裁决分支](https://github.com/jataware/open-coscientist/blob/00db65cff4fff6a0438a2d9c0667caf41b94cb88/src/open_coscientist/nodes/ranking.py#L163-L178)

## 3. Kaimen 的任务可追溯，默认设置下不会自动演化

这份实现最容易与 Note 8 中的任务名称和事件逐个对应。Supervisor 从数据库领取任务，受并发上限约束。创建候选后排入完整评审，评审结束后加入锦标赛，再给新候选安排一场比赛。队列空闲时决定补赛、演化或生成系统反馈。[领取任务](https://github.com/Kaimen-Inc/Co-Scientist/blob/798d839a45cd58aae534b14ae41278d9ca468bae/co_scientist/agents/supervisor.py#L519-L568) · [完成事件](https://github.com/Kaimen-Inc/Co-Scientist/blob/798d839a45cd58aae534b14ae41278d9ca468bae/co_scientist/agents/supervisor.py#L601-L655) · [空闲决策](https://github.com/Kaimen-Inc/Co-Scientist/blob/798d839a45cd58aae534b14ae41278d9ca468bae/co_scientist/agents/supervisor.py#L659-L727)

### 哪些能力真正接上了

| 能力 | 版本内的实际执行条件 |
|---|---|
| 文献生成 | 默认启动时只安排文献策略，每个初始任务最多新增一个候选。辩论生成模板存在，其他策略在生成入口明确抛出未实现异常。[调度](https://github.com/Kaimen-Inc/Co-Scientist/blob/798d839a45cd58aae534b14ae41278d9ca468bae/co_scientist/agents/supervisor.py#L267-L283) · [生成入口](https://github.com/Kaimen-Inc/Co-Scientist/blob/798d839a45cd58aae534b14ae41278d9ca468bae/co_scientist/agents/generation.py#L39-L51) · [单次产出限制](https://github.com/Kaimen-Inc/Co-Scientist/blob/798d839a45cd58aae534b14ae41278d9ca468bae/co_scientist/agents/generation.py#L76-L84) · [新增结果](https://github.com/Kaimen-Inc/Co-Scientist/blob/798d839a45cd58aae534b14ae41278d9ca468bae/co_scientist/agents/generation.py#L125-L144) |
| 反思 | 完整评审要求模型使用搜索工具，并过滤未在工具结果中见到的证据 URL。这能约束来源，无法单独证明引文支持结论。独立的前提验证与观测解释分支未接通。见[配置说明](https://github.com/Kaimen-Inc/Co-Scientist/blob/798d839a45cd58aae534b14ae41278d9ca468bae/co_scientist/resources/default.toml#L124-L132)。[实现](https://github.com/Kaimen-Inc/Co-Scientist/blob/798d839a45cd58aae534b14ae41278d9ca468bae/co_scientist/agents/reflection.py#L30-L143) |
| 排名 | 任一方少于 2 场或 Elo 分差小于 50 时使用辩论模板，其他场次用直接比较。每场发起一次裁决调用，按较小 ID 固定首位。和真正交替展示顺序、逐轮再审的做法有差别。[默认阈值](https://github.com/Kaimen-Inc/Co-Scientist/blob/798d839a45cd58aae534b14ae41278d9ca468bae/co_scientist/resources/default.toml#L49-L57) · [选择模式与裁决](https://github.com/Kaimen-Inc/Co-Scientist/blob/798d839a45cd58aae534b14ae41278d9ca468bae/co_scientist/agents/ranking.py#L290-L367) |
| 近邻 | 完成比赛后若累计有效场数是 20 的正倍数，默认触发重新聚类。缺少相应嵌入服务配置时会退到本地词项哈希。成熟候选分差不超过 200 时，有一个分支在 Elo 权重上乘以 `max(1 − 余弦相似度, 0.05)`。分差相同时，更偏好内容距离大的对手，方向与论文优先近邻不同。[触发](https://github.com/Kaimen-Inc/Co-Scientist/blob/798d839a45cd58aae534b14ae41278d9ca468bae/co_scientist/agents/supervisor.py#L637-L655) · [默认间隔](https://github.com/Kaimen-Inc/Co-Scientist/blob/798d839a45cd58aae534b14ae41278d9ca468bae/co_scientist/resources/default.toml#L45-L47) · [检索降级](https://github.com/Kaimen-Inc/Co-Scientist/blob/798d839a45cd58aae534b14ae41278d9ca468bae/co_scientist/vectors/embedder.py#L190-L224) · [聚类](https://github.com/Kaimen-Inc/Co-Scientist/blob/798d839a45cd58aae534b14ae41278d9ca468bae/co_scientist/agents/proximity.py#L76-L131) · [配对权重](https://github.com/Kaimen-Inc/Co-Scientist/blob/798d839a45cd58aae534b14ae41278d9ca468bae/co_scientist/agents/ranking.py#L186-L248) |
| 演化 | 实现了组合、简化、可行性改写和另辟思路。自动调度明确选择其中三项，可行性改写未列入。新版本记录父 ID、从草稿开始，按创建事件排入重审，参赛时再初始化 Elo。[演化器](https://github.com/Kaimen-Inc/Co-Scientist/blob/798d839a45cd58aae534b14ae41278d9ca468bae/co_scientist/agents/evolution.py#L41-L95) · [新版本](https://github.com/Kaimen-Inc/Co-Scientist/blob/798d839a45cd58aae534b14ae41278d9ca468bae/co_scientist/agents/evolution.py#L248-L262) · [入赛](https://github.com/Kaimen-Inc/Co-Scientist/blob/798d839a45cd58aae534b14ae41278d9ca468bae/co_scientist/agents/ranking.py#L67-L79) · [自动派发](https://github.com/Kaimen-Inc/Co-Scientist/blob/798d839a45cd58aae534b14ae41278d9ca468bae/co_scientist/agents/supervisor.py#L688-L706) |
| 元审查 | 队列空闲时，累计有效场数每达到一个新的 50 场门槛，就有机会汇总评审和近期辩论理由。后续生成和演化会读取最新反馈。终稿另有前 10 名综合路径。拿到终稿不代表运行中一定发生过周期反馈。[反馈门槛](https://github.com/Kaimen-Inc/Co-Scientist/blob/798d839a45cd58aae534b14ae41278d9ca468bae/co_scientist/agents/supervisor.py#L708-L727) · [生成端](https://github.com/Kaimen-Inc/Co-Scientist/blob/798d839a45cd58aae534b14ae41278d9ca468bae/co_scientist/agents/generation.py#L86-L94) · [演化端](https://github.com/Kaimen-Inc/Co-Scientist/blob/798d839a45cd58aae534b14ae41278d9ca468bae/co_scientist/agents/evolution.py#L155-L169) · [反馈输入](https://github.com/Kaimen-Inc/Co-Scientist/blob/798d839a45cd58aae534b14ae41278d9ca468bae/co_scientist/agents/metareview.py#L50-L73) · [最终综合](https://github.com/Kaimen-Inc/Co-Scientist/blob/798d839a45cd58aae534b14ae41278d9ca468bae/co_scientist/agents/metareview.py#L236-L285) |

### 为什么默认运行看不到演化

标准 CLI 的 [`--n` 默认为 3](https://github.com/Kaimen-Inc/Co-Scientist/blob/798d839a45cd58aae534b14ae41278d9ca468bae/co_scientist/cli.py#L474-L516)。[默认配置](https://github.com/Kaimen-Inc/Co-Scientist/blob/798d839a45cd58aae534b14ae41278d9ca468bae/co_scientist/resources/default.toml#L71-L77)要求至少 20 个成熟候选，每个至少打过 3 场，且候选池还要有空间。初始阶段最多新增 3 个候选。即使三者都打满 3 场，成熟候选最多仍是 3 个。**因此在默认新会话、没有额外补入候选或配置覆盖时，单纯增加比赛时长也不能触发自动演化。** 这是源码和参数联合推导。项目自己的[正向测试](https://github.com/Kaimen-Inc/Co-Scientist/blob/798d839a45cd58aae534b14ae41278d9ca468bae/co_scientist/tests/unit/test_supervisor.py#L565-L585)把门槛调到 3，并留出一个新候选位置。

计分是这份实现值得保留的部分。它用任务标识构造场次标识，在同一事务中写计分日志并累加分差，减少重试重复加分和并发写入覆盖的问题。无法解析的场次单列为无效，不计入有效比赛总数。终止条件要看真正的检查函数，例如配置里的 `max_matches_per_idea` 用于成本估算，不能当成生效的硬停止线。[计分路径](https://github.com/Kaimen-Inc/Co-Scientist/blob/798d839a45cd58aae534b14ae41278d9ca468bae/co_scientist/agents/ranking.py#L104-L159) · [事务与计数](https://github.com/Kaimen-Inc/Co-Scientist/blob/798d839a45cd58aae534b14ae41278d9ca468bae/co_scientist/storage/repos/tournaments.py#L49-L123) · [配置说明](https://github.com/Kaimen-Inc/Co-Scientist/blob/798d839a45cd58aae534b14ae41278d9ca468bae/co_scientist/config.py#L89-L97) · [停止条件](https://github.com/Kaimen-Inc/Co-Scientist/blob/798d839a45cd58aae534b14ae41278d9ca468bae/co_scientist/orchestrator/termination.py#L124-L156)

## 4. 文本比对与局部验证

### 论文示例与项目模板的措辞有多接近

本次修正了初稿按分页截断的问题。以下按 Note 9 第 62–69 页的[完整八段英文示例](../crux/prompts/paper/)重算，含跨页续文。Note 9 单列了五类角色的示例，Supervisor 和 Proximity 的参考逻辑还要看正文与 Note 8。对每段从正文开头取到示例末尾，去掉标题、双花括号和模板控制块，以及简单的单花括号变量，再转小写，按 `[a-z0-9]+` 提取词元。沿原文每次右移一个词，取连续 8 个词，在每个项目的 Markdown 提示模板中查找相同连续词组。三个目录各有 46、19 和 14 个 Markdown 文件。每行取命中原文位置最多的**单个模板**，不跨文件拼接。同一个词组若出现在原文多个位置，按位置计数。

| Note 9 原文示例 | 原文位置数 | guy915 | Jataware | Kaimen |
|---|---:|---:|---:|---:|
| p.62 文献调研后生成 | 92 | 78 | 0 | 85 |
| pp.63–64 科学辩论后生成 | 195 | 163 | 158 | 189 |
| pp.64–65 观测解释 | 251 | 227 | 84 | 243 |
| pp.65–66 直接比较 | 93 | 86 | 0 | 81 |
| pp.66–67 模拟辩论比较 | 247 | 240 | 0 | 239 |
| pp.67–68 改进可行性 | 108 | 107 | 1 | 107 |
| p.68 跳出既有解释 | 106 | 105 | 0 | 105 |
| p.69 元审查 | 77 | 49 | 15 | 69 |
| **总计** | **1169** | **1055** | **258** | **1118** |

把窗口改成 5 个词，三者分别为 1122、320、1156 个位置，共 1193 个位置。改成 12 个词，分别为 975、203、1070 个位置，共 1137 个位置。排序没有变化。统计范围为 [guy915 提示目录](https://github.com/guy915/open-coscientist/tree/6ca03938c7cca31f5725db46f4c689df8c96e806/engine/src/co_scientist/science/prompts)、[Jataware 提示目录](https://github.com/jataware/open-coscientist/tree/00db65cff4fff6a0438a2d9c0667caf41b94cb88/src/open_coscientist/prompts)、[Kaimen 提示目录](https://github.com/Kaimen-Inc/Co-Scientist/tree/798d839a45cd58aae534b14ae41278d9ca468bae/co_scientist/resources/prompts)。

**表格只衡量连续措辞的重合。** 改写、拆分模板、使用另一版论文都会减少命中。模板添加大量额外要求也不受罚。最直接的反例是 第 64–65 页，Kaimen 命中 251 个位置中的 243 个，但该路径尚未接通。反过来，Jataware 的直接比较是 0，代码中仍有实际比较。不能将命中率解释为功能完成率、科学质量或文本来源的证明。

### 同一场胜负怎样计分

本次在隔离的 Python 标准库进程里，仅提取已审阅的计算函数、必要常量和分支。没有导入三个项目的完整包，没有安装它们的依赖。统一输入为双方 1200 分、A 胜，直接查看计算结果。

| 项目和条件 | 本次使用的 K | A / B 更新后 |
|---|---:|---:|
| guy915，低置信度 | 24 | 1212 / 1188 |
| guy915，中置信度 | 30 | 1215 / 1185 |
| guy915，高置信度 | 36 | 1218 / 1182 |
| Jataware | 24 | 1212 / 1188 |
| Kaimen，较少一方赛前 0 场 | 32 | 1216 / 1184 |
| Kaimen，较少一方赛前 5 场 | 16 | 1208 / 1192 |

K 是一次胜负对分数影响的系数。guy915 从 24 起，按模型自报置信度放大，默认关闭按场数衰减。Kaimen 按经验较少一方的赛前场数分档。即便两套系统作出完全相同的判断，分差也可能不同。跨项目对比应固定候选和材料，换序交给独立评审，分开报告胜率、争议、有效引文和成本。[guy915 常量](https://github.com/guy915/open-coscientist/blob/6ca03938c7cca31f5725db46f4c689df8c96e806/engine/src/co_scientist/core/constants/__init__.py#L96-L115) · [更新计算](https://github.com/guy915/open-coscientist/blob/6ca03938c7cca31f5725db46f4c689df8c96e806/engine/src/co_scientist/science/ranking/ranking_debate.py#L294-L358) · [Jataware 计算](https://github.com/jataware/open-coscientist/blob/00db65cff4fff6a0438a2d9c0667caf41b94cb88/src/open_coscientist/nodes/ranking.py#L29-L51) · [Kaimen 计算](https://github.com/Kaimen-Inc/Co-Scientist/blob/798d839a45cd58aae534b14ae41278d9ca468bae/co_scientist/orchestrator/elo.py#L16-L46)

### 哪些候选可能被漏掉

以 Jataware 实际进入排名的候选恰好为 5 个为例。[抽签代码](https://github.com/jataware/open-coscientist/blob/00db65cff4fff6a0438a2d9c0667caf41b94cb88/src/open_coscientist/nodes/ranking.py#L241-L260)每场从 5 项里选 2 项，下一场允许同一对再次出现。只关心覆盖时，左右顺序等价，共有 10 种对阵。按独立均匀抽取建模，连续 5 场共有 100,000 个等权序列。

| 完全没有参赛的候选数 | 序列数 | 占比 |
|---|---:|---:|
| 0 | 63,540 | 63.54% |
| 1 | 34,050 | 34.05% |
| 2 | 2,400 | 2.40% |
| 3 | 10 | 0.01% |

**有 36.46% 的序列会漏掉至少一项。** 指定某一项被漏掉的概率为 `(6/10)^5 = 7.776%`。本次穷举了全部序列，再用容斥公式 `5×6^5 − 10×3^5 + 10×1^5 = 36,460` 交叉核对。程序实际按问题和轮次固定种子，这些数值是抽签模型的性质，无法据此报告线上漏选率。

作为对照，把五个已审、可参赛的候选交给 guy915 的[补赛计算函数](https://github.com/guy915/open-coscientist/blob/6ca03938c7cca31f5725db46f4c689df8c96e806/engine/src/co_scientist/science/scheduling/tournament.py#L37-L51)，输入已赛场次为 `[0, 0, 0, 0, 0]`、`[3, 3, 3, 3, 0]` 和 `[3, 3, 3, 3, 3]` 时，本机分别得到 8、3 和 0 场的最低名额。这里只有补赛需求的计算，实际能否全部配对还取决于剩余资源和后续调度。

### 边界输入与局部验证

| 检查内容 | 本机观察 | 证据边界 |
|---|---|---|
| guy915 无胜方字段 | 给解析函数空字典，固定候选顺序 Q1、P3。场次索引 0 和 1 分别返回 B、A，两次有效标志均为假 | 说明备用结果取决于标识与场次。直接进入解析层，未测上游响应允许这种输入的频率 |
| guy915 证据标签 | 仅有一项主张，给定“证据不足”时事实与推测均未被拦截。给定“矛盾”时拦截事实性陈述，放行推测。空评估列表被拦截 | 使用排名前的参数调用分类和阻止条件。没有测试模型能否正确识别矛盾 |
| Jataware 仅剩一项 | 给去重函数的单候选分支传入案例 Q1，设置已做元审查、当前轮次 0、上限 1。返回字段只有候选，条件边返回 `iterate`。把当前轮次设为 1 后返回 `end` | 验证节点提前返回和路由组合，未运行整个 LangGraph。空聚类分支只做了代码核对 |
| Kaimen 无法判胜 | [原解析器](https://github.com/Kaimen-Inc/Co-Scientist/blob/798d839a45cd58aae534b14ae41278d9ca468bae/co_scientist/agents/ranking.py#L381-L408)对无明确判决的文本返回空值，符合格式的第 2 项胜出则返回 2 | 无效时跳过计分由代码检查确认。未启动数据库和模型 |
| Kaimen 演化资格 | 候选池有空位、每项都打满 3 场时，3 项和 19 项均不能触发，20 项可以。20 项各 2 场或无空位均不能触发 | 从配置读取 20，使用原成熟度与资格表达式。是否有空位由测试输入给出，未运行队列 |

### 公开评测能说明什么

- **guy915** 提供引文、主张支持度和成对质量评测工具，说明结果目录默认不纳入版本控制，并列出缺失的外部数据与验证条件。可借鉴其评测协议，不能把测试工具的存在等同于已测出科研收益。[评测目录](https://github.com/guy915/open-coscientist/blob/6ca03938c7cca31f5725db46f4c689df8c96e806/evaluations/README.md#L1-L26) · [配对检查](https://github.com/guy915/open-coscientist/blob/6ca03938c7cca31f5725db46f4c689df8c96e806/evaluations/README.md#L167-L238) · [外部缺口](https://github.com/guy915/open-coscientist/blob/6ca03938c7cca31f5725db46f4c689df8c96e806/evaluations/README.md#L418-L429)
- **Jataware** 有使用示例和开发文档。在本次快照按 `test_*.py` 检索到 0 个文件。相同口径下 guy915 有 254 个，Kaimen 有 63 个，均排除 `vendor`。这些是文件计数，不能推断测试用例数、覆盖率或通过率。[示例入口](https://github.com/jataware/open-coscientist/blob/00db65cff4fff6a0438a2d9c0667caf41b94cb88/README.md#L73-L88)
- **Kaimen** 在报告里列出 20 次测评，其中 7 次提供参考答案比对。`*-vs-raw` 系列比较直接调用模型和带文献检索、工具循环、去重的生成流程，未覆盖完整的反思与演化循环。作者报告，在同一预设下，Claude Haiku 4.5 两次运行的相对 Elo 差分别为 +180 和 −28。每个参评配置各产一项假设，单次抽样和有限对局对分差影响很大。该试跑也未证明两组与强单助手使用相同预算。[原始报告](https://github.com/Kaimen-Inc/Co-Scientist/blob/798d839a45cd58aae534b14ae41278d9ca468bae/docs/BENCH_RESULTS.md#L18-L46)

本次只验证了列出的局部行为，未端到端运行三个项目，没有动用任何私有模型账号、外审额度或 GPU。

**复查方法。** 局部行为按所引源码中的函数或条件表达式，用 Python 标准库和合成状态核对。可参赛性、是否已评审、是否有空位等上游条件直接作为输入。提示词按补充材料运行 `pdftotext -layout -f 62 -l 69 references/papers/Co-Scientist-Supplementary.pdf -`，按提示段落提取全文，保留跨页续文，去除下一节标题。提取方式可用 [提取校验工具](../tools/extract_prompts.py) 复查。此处的命中数、配对枚举和函数返回值均与模型输出质量无关。

## 5. 对 Crux 的建议

本节是调研时的设计建议。当前 [Crux 设计](03-工程设计.md) 由独立调度器负责执行，实际结果见[验证记录](../VERIFICATION.md)。最应该补强的是哪些条件会触发任务，反馈能否改变下一步，以及旧证据何时失效。优先处理以下三件事。

| 优先级 | 值得借鉴的做法 | 建议验收方法 |
|---|---|---|
| 1 | 借鉴 guy915 的候选覆盖检查和 Kaimen 的无效场次记录。保留 Crux 的换序分歧、缺票和弃权不计分规则 | 让一份方案完成审查却没有比赛，另一组交换顺序后分歧。调度器应明确列出待补比赛和分歧，不给缺席者排名 |
| 2 | 将原文核查、前提拆解、观测解释和辩论的触发条件写进对应角色说明。像 guy915 一样记录子版本，像 Jataware 一样明确文献不可用时走哪条路径 | 改变一项关键前提，只允许保留仍适用的证据。核验新检索、重审和反馈响应记录。只有模板没有调用证据时标记未执行 |
| 3 | 用小候选池验证持续改进。先让调度器根据尚未解决的问题选择补查、演化或终止，程序只检查预算、资格、次数和记录 | 从相同公开证据和研究目标开始，对照同预算的强单助手、固定流程和增加一轮反馈的动态流程。请独立评审检查关键缺陷净修复、反例召回、错误引文和时间成本 |

代码复用另有边界。[guy915 的 NOTICE](https://github.com/guy915/open-coscientist/blob/6ca03938c7cca31f5725db46f4c689df8c96e806/NOTICE#L1-L12)说明自有代码和随附材料可能适用不同许可。[Jataware 的许可证](https://github.com/jataware/open-coscientist/blob/00db65cff4fff6a0438a2d9c0667caf41b94cb88/LICENSE#L1-L33)带 Commons Clause，[Kaimen 的许可证](https://github.com/Kaimen-Inc/Co-Scientist/blob/798d839a45cd58aae534b14ae41278d9ca468bae/LICENSE#L1-L12)为 Apache 2.0。本次只做设计比较，未将任何上游代码、提示词或 Skill 接入 Crux。

## 6. 上述建议在 Crux 中的落点

以下为独立编写的实现，和前文固定提交下的第三方源码观察分开记录。可在 [论文对照](02-论文机制与复现要点.md)与[验证记录](../VERIFICATION.md)查看实际范围。

| 借鉴来源 | 落点 | 检查入口 |
|---|---|---|
| guy915 的受约束调度和补赛 | 统计积压、方法表现、有效覆盖和剩余名额。给新子代预留比赛机会 | [调度器](../crux/supervisor.py) · [换序分歧与覆盖回归](../tests/test_loop.py) |
| guy915 的独立子代和分层审查 | 新编号、保留父版本、独立复核摘引、下探子前提、观测解释和重审 | [反思](../crux/reflection.py) · [提案测试](../tests/test_science.py) |
| Kaimen 的任务恢复与计分保护 | 事务队列、未知结果不重发、尝试留档、无效票零加分、逐场重算 | [账本](../crux/store.py) · [重放](../crux/reporting.py) |
| Kaimen 的 CLI 通道及预算思路 | 临时目录承载单次只读请求，执行前预留额度，退出后按回执结算 | [模型接口](../crux/providers.py) · [本地 CLI 验收](../tests/test_cli.py) |
| Jataware 的领域输入与可选文献工具 | 领域、约束、评价准则、指定材料和显式许可的 Crossref 检索 | [研究配置](../crux/config.py) · [检索队列](../crux/tasks.py) |

未复用上述项目的 Skill、服务端或调度代码。原论文示例文本直接从论文补充材料核对。
