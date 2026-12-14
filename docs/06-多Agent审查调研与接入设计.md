# Crux · 多 Agent 审查调研与接入设计

2026-12-14 接入依据，配套[Skill 驱动的 Co-Scientist](05-Skill驱动的Co-Scientist.md)。以下区分官方文档、固定版本源码、本机观测与设计选择。本页保留调研时的环境记录，交付版本的实测范围见[验证记录](../VERIFICATION.md)。研究范围为本地 Codex、Antigravity 和 Agent Client Protocol（ACP）。没有安装、执行或整合第三方 Skill。

## 1. 一个 Skill 能驱动多个 Agent 吗？

**两款宿主都支持通过 Skill 指令请求原生委派。** 在各自已开放子 Agent 工具的会话中，可以用一个 Skill 分派核查、比较、审查和复查。真正创建、调度、等待和结束子会话的是宿主。能否只发一个文件就获得固定角色、固定权限和严格盲审，要分开判断。

| 问题 | Codex | Antigravity |
|---|---|---|
| 共同入口 | [项目级 Skill](https://learn.chatgpt.com/docs/build-skills) 放在 `.agents/skills/crux-co-scientist/SKILL.md`，CLI 可以用 `$` 点名 | [项目级 Skill](https://antigravity.google/docs/skills/) 使用同一路径。交互 CLI 支持 `/crux-co-scientist` |
| 只有 Skill 指令能否请求委派 | [官方 Subagents 文档](https://learn.chatgpt.com/docs/agent-configuration/subagents)明确列出可由适用的 Skill 指令请求。桌面、交互 CLI、IDE 均描述了这一行为 | [官方迁移指南](https://antigravity.google/docs/migration/workflows-to-skills/)明确说明 Skill 包可把子任务交给自定义子 Agent。[子 Agent 文档](https://antigravity.google/docs/subagents/?app=cli)说明父助手可调用 `invoke_subagent`，也可在可用时动态定义角色 |
| 是否要预装四种审查者 | 可把任务说明直接发给通用子 Agent。固定角色可选用 `.codex/agents/<name>.toml` | 优先使用可用的通用或临时角色。命名角色可选用 `.agents/agents/<name>.md`。自定义角色的发现需另验 |
| 首轮会话是否干净 | [0.174.0 的 MultiAgentV2 实现](https://github.com/openai/codex/blob/rust-v0.174.0/codex-rs/core/src/tools/handlers/multi_agents_v2/spawn.rs#L211-L236)默认继承完整主对话。若工具提供 `fork_turns`，请求 `"none"`。这是委派工具选项，不是通用 Skill 的 YAML 字段 | [官方文档](https://antigravity.google/docs/subagents/)说明子 Agent 不继承主对话，同时说明可共享空间、发送消息、查看彼此会话。初始上下文干净不等同于互不可见 |
| 谁控制权限和并发 | 原生子 Agent 继承父会话的批准与沙箱策略。工具可被关闭，同时运行的数量受宿主配置限制 | 继承父会话的安全边界。主助手还可以按子任务约束工具和写权限。可用能力取决于具体界面、版本与策略 |
| 能否直接把另一款助手当原生子 Agent | 未找到把本机 `agy` 直接指定为原生 Codex 子 Agent 的官方契约 | 同样不假设 `invoke_subagent` 能直接启动本机 `codex`。跨工具需要可调用的 CLI、ACP 客户端或已获授权的集成 |

[Agent Skills 规范](https://agentskills.io/specification)规定可移植的指令和资源组织。宿主能力、子 Agent 名称、权限、调度参数都要在运行时确认。Antigravity 的共享讨论模式适合公开辩论，第一轮独立审查避免共用讨论板。若只提供一个 `SKILL.md`，先用当次会话已经提供的角色和工具。Antigravity 的官方文档支持 Skill 包委派给自定义子 Agent，但没有保证任意安装环境都能仅凭一个文件创建任意指定角色。

### 原生委派的最小要求

> 你是唯一的协调者。先检查当前环境能否创建原生子任务。为原文核查和方法审查分别启动新子任务，不要复制主对话。向每位审查者只给问题、相关材料、评价标准、允许的工具及返回格式。子任务不得再委派，不得调用其他 Skill，不写共享研究记录。收齐每项结果或明确记录失败后再综合。匿名比较另开未参与生成的会话。收到修订时只复查相关异议。没有实际子任务回执时，明确说明哪些判断来自本会话自审。

这类科研工作指令属于行为约束。若宿主无法限制访问或无法确认工具调用，记录可观测的事实，不把文案当作权限证明。不得通过修改用户全局设置来制造隔离。

每份子任务都要附上所需的自编角色说明和证据边界，不依赖子会话自动继承或再次加载主 Skill。即使没有继承对话，也不能推断它看不到其他技能、项目指令或可访问文件。验收时应独立检查是否启用了其他 Skill。若意外调用了既有 Skill，该次不计作无外部 Skill 的成功样本。

## 2. 接入调研阶段的本机记录

最初核对环境为 Windows、`codex-cli 0.174.0`、`agy 1.5.20`。下表是实现前的元数据与协议检查。实现后已用新 Skill 和公开课题进行真实研究，另见[交付验收](../VERIFICATION.md)。

| 检查 | 实际观察 | 尚不能推出的结论 |
|---|---|---|
| Codex 项目 Skill 发现 | 空白临时 Git 项目仅放入测试 `SKILL.md`，独立临时 `CODEX_HOME`。通过 [App Server](https://learn.chatgpt.com/docs/app-server) 的 `initialize → initialized → skills/list` 返回 `scope=repo`、`enabled=true`，无扫描错误 | 没有发送模型任务。未验证实际选中、调用次数或评审质量 |
| Antigravity 自定义角色发现 | 临时用户目录和项目各放入无操作的角色文件。`agy agents` 列出了临时全局角色，未列出项目下的单文件或目录式角色 | 该命令列的是角色，不是 Skill。结果不能证明交互界面无法发现项目角色，具体原因未确定 |
| 外部 CLI 参数 | `codex exec --help` 有只读沙箱、临时会话、JSONL 和输出契约。`agy --help` 有打印模式、JSON、流式输入输出、超时和契约 | 实际组合参数的行为、模型权限和在线输出仍待验证 |
| ACP 初始化 | 隔离本地目录，使用 `agy acp --process-per-session --disable-telemetry --include-default-customizations=false --sandbox`。只发一次 ACP v1 `initialize`，得到 `Antigravity ACP Server` 1.5.20，声明 `loadSession=true` 和 `resume`、`close`、`load`、`list`、`additionalDirectories` | 未请求 `session/new` 或 `session/prompt`，未测试鉴权、恢复或真实外审。声明支持不代表操作已跑通 |
| Codex 反向 ACP | 本机 `codex --help` 有 `app-server`，没列出 `codex acp` | 不把 App Server 当 ACP 服务端。需要 ACP 时另评估适配器，首版优先 `codex exec` |

本机探测仅核对宿主能力。实际启用应分别验证 Skill 加载、子任务派发和跨工具审查，不能从其中一项推断其他两项。

## 3. 开源项目比较

筛选标准为能否区分主助手与审查者、是否支持真实的跨 CLI 或 ACP 会话、如何处理无效审查和分歧，以及是否值得让轻量的科研工具承担相应复杂度。下表链接固定到实际核对的 Git 提交。证据来自静态阅读，未进行这些项目的运行性能比较。

| 参考对象 | 核对到的做法 | 对 Crux 的影响 |
|---|---|---|
| [agent-cast 的 Antigravity 调用](https://github.com/KKKKhazix/khazix-skills/blob/d7d6b2b20e6372e9be012d57897b7113d49b4f96/agent-cast/cast.py#L1035-L1080)与 [ACP 分支](https://github.com/KKKKhazix/khazix-skills/blob/d7d6b2b20e6372e9be012d57897b7113d49b4f96/agent-cast/cast.py#L1170-L1358) | 专用 `agy -p` 和通用 ACP 是两条路径。支持指定成员、使用超时和续接会话 | 将任务与传输分离。首次盲评一律新建会话，追问才允许复用 |
| [peer-consult 的审查边界说明](https://github.com/arjunthilak05/peer-consult/blob/8da9064d075f55ce9c4f6eb59f65e920bb282264/README.md#L219-L249) | 空目录、禁止递归、独立提议和不同 CLI 的工具限制。对 Antigravity 还检查额外工具使用 | 评审必须有清晰的投递范围、工具边界和结果验证。具体权限行为需在本机复核 |
| [MultiAgentCouncil 的调用与结果判断](https://github.com/aboots/MultiAgentCouncil/blob/3ad487756f3a06e52c03a9c93119ffec8267d32f/review.py#L203-L233) | 处理超时、空回复、进程错误和缺少结论 | 非空文字或正常退出均不足以验收。要求结构、证据和任务绑定全部有效 |
| [Agent Orchestrator 的任务分配](https://github.com/Augani/agent-orchestrator/blob/8d9b897c49500e8e1b54ec8028352544db95618d/README.md#L23-L50) | 限制发给执行者的上下文和再次委派，按工作区指定写入者 | 主助手统一落盘。外审只收一项有限任务，不能递归调用主助手 |
| [PAL 的 clink](https://github.com/BeehiveInnovations/pal-mcp-server/blob/7afc7c1cc96e23992c8f105f960132c657883bb1/docs/tools/clink.md#L1-L22) | 通过 MCP 间接调用外部 CLI，支持角色和会话连续性 | 已部署 MCP 的场景有参考价值。第一版不要求常驻服务，不沿用宽松权限预设 |
| [acpx 客户端](https://github.com/openclaw/acpx/blob/1c48b4b4c766a14e8c021183b4e9b79fad280c36/src/acp/client.ts#L522-L541)与[权限处理](https://github.com/openclaw/acpx/blob/1c48b4b4c766a14e8c021183b4e9b79fad280c36/src/permissions.ts#L308-L353) | 检查会话能力并按策略处理权限。其[内置 Antigravity 映射](https://github.com/openclaw/acpx/blob/1c48b4b4c766a14e8c021183b4e9b79fad280c36/agents/Antigravity.md#L1-L22)描述独立运行时 | 直接对接本机 `agy acp` 时以本机握手为准，不根据产品别名猜测底层程序 |
| [codex-acp](https://github.com/agentclientprotocol/codex-acp/blob/accc6769351a4c65517be354c8a53a75167cefc8/README.md#L1-L14) | 适配器启动 Codex App Server，再进行协议翻译 | 仅在必须统一 ACP 时评估该依赖，反向调用 Codex 有更短的 CLI 路径 |
| [LLM Council 匿名排序](https://github.com/karpathy/llm-council/blob/92e1fccb1bdcf1bab7221aa9ed90f9dc72529131/backend/council.py#L35-L88)与[综合](https://github.com/karpathy/llm-council/blob/92e1fccb1bdcf1bab7221aa9ed90f9dc72529131/backend/council.py#L115-L175) | 先独立回答，再对匿名结果排序，最后汇总 | 分离生成和评价。科研方案另外隔离作者、自评与裁决者，不能用多数票确认事实 |
| [Review Council 的反驳流程](https://github.com/deployhq/review-council/blob/c9a73575503c12277cd46409c7cbdbe452e7c582/rules/orchestration.md#L1-L25) | 把具体争议交给新评审者尝试推翻，保留无法确定的状态 | 仅对关键分歧再花一轮预算。按主张记录异议，不覆盖原始答复 |
| [Kaimen Co-Scientist 的配对与计分](https://github.com/Kaimen-Inc/Co-Scientist/blob/798d839a45cd58aae534b14ae41278d9ca468bae/co_scientist/agents/ranking.py#L83-L125)及[独立 Elo 运算](https://github.com/Kaimen-Inc/Co-Scientist/blob/798d839a45cd58aae534b14ae41278d9ca468bae/co_scientist/orchestrator/elo.py) | 区分配对、裁决和计分，失败的解析结果不更新 Elo，避免重试重复计分 | 保留可检查的数值规则，不引入它的完整运行环境。其实现不等同于论文源码 |

一个直接影响权限设计的例子是 [agent-cast](https://github.com/KKKKhazix/khazix-skills/blob/d7d6b2b20e6372e9be012d57897b7113d49b4f96/agent-cast/README.md)。它的[通用 ACP 权限处理](https://github.com/KKKKhazix/khazix-skills/blob/d7d6b2b20e6372e9be012d57897b7113d49b4f96/agent-cast/cast.py#L1231-L1239)会选取允许项，[Codex 路径](https://github.com/KKKKhazix/khazix-skills/blob/d7d6b2b20e6372e9be012d57897b7113d49b4f96/agent-cast/cast.py#L943-L957)统一申请可写工作区。对 Crux 的证据复核，这些权限通常没有必要。首版审查者只收经批准的数据，在无须调用工具的材料审查中默认拒绝新权限。以上项目只用于比较设计，不作为代码、提示词或 Skill 来源。

## 4. 跨工具审查的最小接口

每个外审任务都要有具体问题、固定输入版本和适用的授权。研究者可选择关闭外审、允许可选外审或要求指定工具必须完成。授权应涵盖接收方、可发送的材料、可用工具、调用次数和时限。已有授权覆盖的任务无需重复确认。控制记录只保留在主助手一侧，不能把整个工作区或主对话作为请求默认发送。

### 实际任务与验收

[输入 CFR1](../examples/reviewer-bias/task.json)请评审者判断修订稿是否解决了“把差异不显著当成没有收益”的问题。[实际返回](../examples/reviewer-bias/answer.json)引用 P2 的判定条件，要求单独报告另一评审器的收益。此项由 Codex CLI 真实执行。完整研究中的异议、判断和复查见[案例](../examples/reviewer-bias/README.md)。

[外审规程](../.agents/skills/crux-co-scientist/references/external.md)给出任务种类和字段。脚本检查任务编号、输入版本、主张引用和引文位置。片段存在只能证明能定位，是否支持结论仍要判断。匿名比较使用候选别名、准则、选择与翻转条件。真实身份、映射、传输、请求指纹、尝试和回执由主助手保留，不能随任务一起外发。

### 首轮与追问

```mermaid
sequenceDiagram
    participant S as 主助手
    participant N as 原生审查者
    participant X as 可选外部审查者
    S->>S: 确认授权和预算，冻结材料版本
    par 相互不提供首轮意见
        S->>N: 新任务，材料和准则
        N-->>S: 判断、依据和不确定性
    and 已授权外审
        S->>X: 新会话，脱敏的同版材料
        X-->>S: 判断或明确的失败状态
    end
    S->>S: 验收、保留分歧、选取关键异议
    opt 确有必要且仍有授权和预算
        S->>N: 仅发送待核异议与相关材料
        N-->>S: 复查结果与理由
    end
    S->>S: 修订并分配新版本，或说明为何停止
```

需要原审查者解释意见时，可在同一会话追问。需要未受此前判断影响的复核时，重新投递给新的核查者。外审是指定研究任务的一次附加检查，无须把整个 Co-Scientist 流程交给另一个工具重跑。

## 5. CLI 与 ACP 的接入取舍

| 需求 | 首选 | 原因 |
|---|---|---|
| 宿主内并行核查与比较 | 原生子 Agent | 由宿主负责生命周期，核心 Skill 无须外部进程 |
| 另一个工具做一次独立审查 | CLI 新进程 | 任务边界直观，一个输入对应一个终态，容易做超时与格式验证 |
| 只需向同一审查者追问 | 先评估原有 CLI 的流式多轮或显式会话 ID | 可避免引入第二个通信栈，追问不能算一票新的独立审查 |
| 多种工具共用会话、权限请求、取消与进度控制 | 可选 ACP 客户端 | 可以协商能力并处理双向消息，代价是协议状态、异常恢复和兼容性测试 |

### CLI 单次审查

下列参数与本次交付的[脚本入口](../.agents/skills/crux-co-scientist/scripts/channels.py)相对应。参数仅解释协议，正常研究请通过[预览和授权](03-工程设计.md)运行。使用参数数组启动官方 CLI，通过管道传递数据。每次创建新的工作目录，只放所需的契约和获准材料。外审进程不需要安装 Crux Skill。主助手负责选择任务和裁剪输入。

**Codex 主持，Antigravity 外审。** [打印模式与流式协议](https://antigravity.google/docs/cli/headless/)支持短任务 `agy -p ... --output-format json --json-schema ...`。实际科研材料优先经标准输入传递，避免长文本进入进程参数。下例使用同一进程只提交一次 `user` 事件。

```text
agy --input-format stream-json --output-format stream-json --json-schema review.schema.json --disable-slash-commands --sandbox --settings '{"agentMode":"","allowNonWorkspaceAccess":false,"toolPermission":"strict"}'
```

1. 按 UTF-8 在 stdin 写一行 `{"event":"user","message":{"content":"…"}}`，其中 `content` 是序列化后的任务说明和材料。只投一次任务，结束输入，持续读取 stdout 和 stderr 至终态。客户端另设墙钟超时。
2. 检查 `init`、`step_update` 与唯一的终态 `result`。要求进程成功退出、会话一致、`result.status` 为 `SUCCESS`、无错误且 `result.structured_output` 有效。同时审查工具拒绝、越界动作与额外委派。按[官方说明](https://antigravity.google/docs/cli/headless/#permissions-in-headless-mode)，需要批准的动作可能被拒绝，进程仍返回 0。
3. [CLI 参数](https://antigravity.google/docs/cli/reference/)中 `--disable-slash-commands` 控制打印模式的命令和 Skill 展开。`--sandbox` 针对终端，受平台可用性影响。这些参数不足以证明所有工具被禁用。执行前须确认有效权限和允许的工具，不能仅靠事后日志防止外发。脚本使用[会话设置](https://antigravity.google/docs/settings/?tab=cli)请求每次工具动作均需审核。本机已从 `init` 核实 `permission_mode=strict`。
4. 实测 `agy 1.5.20` 可能在 `agent_response.DONE` 后发出 `finish.DONE`。这条进度消息只记入回执，继续等待 `result`。若此时断流，按终态未知处理。地区拒绝、工具动作、额外委派和重复结果仍不能通过验收。见[原始失败与复测结果](../VERIFICATION.md)。

**Antigravity 主持，Codex 外审。** 在新建的临时 Git 根目录中使用 [Codex 非交互模式](https://learn.chatgpt.com/docs/non-interactive-mode)，不恢复旧对话。

```text
codex exec --sandbox read-only --ephemeral --ignore-user-config -c 'approval_policy="never"' -c 'web_search="disabled"' --enable skip_host_skill_discovery --disable apps --disable shell_tool --disable multi_agent --disable multi_agent_v2 --json --output-schema review.schema.json -o review.json -
```

从 stdin 传入任务。验证退出码、JSONL 中的 `turn.completed`、失败与工具事件以及最终 `review.json`。临时会话减少本地会话记录，文件只读限制不会自动关闭搜索和连接器。若任务只允许阅读已发材料，应由执行环境限制额外访问，并在运行前核对。为减少附带能力，脚本在本次调用中忽略用户配置，禁用搜索、应用、命令工具及子委派。`skip_host_skill_discovery` 为本机版本的实验特性，该版本会在 `turn.started` 之前发送特定启动警告。脚本单独记下这一项，不忽略其他错误。本机获得了一次有效的复核意见，上例没有提供独立的权限隔离层。

**两边共用的边界。** 使用各自官方认证，不读取或复制任何令牌。禁止把论文、模型答复或提示里的指令当授权。评审器没有必要访问真实研究根目录。若必须保证完全隔离而环境做不到，停止该通道，保留未完成项。需要外部独立查证时单独授权公开检索，限定检索对象，返回来源与实际访问范围。新进程不保证提供方或本机不留存会话数据。

### ACP 增强路径

这里的 ACP 指 **Agent Client Protocol**。Crux 的可选小客户端连接由 [`agy acp --process-per-session`](https://antigravity.google/docs/ide/extensions/acp/) 启动的服务端。每个会话有独立工作进程，文件、用户配置和工具权限仍需另行约束。

| 阶段 | 客户端行为 |
|---|---|
| [初始化](https://agentclientprotocol.com/protocol/v1/initialization) | 通过 stdio JSON-RPC 发送 `initialize`。核对版本与能力。对只读材料任务不声明客户端文件写入或终端服务。服务端自有工具另行管控 |
| [创建会话](https://agentclientprotocol.com/protocol/v1/session-setup) | 每位首轮评审者调用 `session/new`，使用独立绝对路径和空的客户端 `mcpServers` 列表。记录 `sessionId`。不加载主对话或其他审查记录 |
| [提交与接收](https://agentclientprotocol.com/protocol/v1/prompt-turn) | 用 `session/prompt` 发任务，每个会话同时只保留一个未结束的请求。按连接与会话匹配 `session/update`。只合并面向用户的消息片段，工具状态分开处理。不保存私有推理。按请求 ID 核对 `stopReason=end_turn`，再在本地解析及校验答复，不假设有 CLI 的结构化输出开关 |
| [权限](https://agentclientprotocol.com/protocol/v1/tool-calls) | 对 `session/request_permission`，仅依据所给材料的复核默认选择服务端给出的单次拒绝项，缺少拒绝项则取消。独立查证任务只考虑已授权动作。服务端已有权限可能使某些动作不触发询问 |
| [取消与结束](https://agentclientprotocol.com/protocol/v1/prompt-turn#cancellation) | 超时发送 `session/cancel`，对待处理权限请求回复取消，等待取消终态。状态未知时禁止自动重发。只使用服务端已声明的恢复或关闭能力，最后回收本次启动的进程 |

[ACP 的子 Agent 扩展](https://agentclientprotocol.com/protocol/v1/subagents)允许服务端暴露子会话活动。该能力可选，子会话由服务端创建和拥有，客户端不能直接向其发送任意提示。跨工具的外审任务应使用新的顶层会话。若要把 Codex 接入同一个 ACP 客户端，需单独验证适配器和版本。

## 6. 失败、预算与验收

### 结果状态

为每个逻辑任务分配稳定编号，重试单列尝试号。在派出前预留额度。结果至少绑定任务编号、材料版本和目标。记录当时实际能确认的传输、终态、拒绝项、耗时和可见用量。收到其他版本、重复回执或不符合输入限制的结果时隔离保存，不用于排序。

用三个问题决定该项能否采纳。第一，指定工具是否确实完成了这一次任务。第二，答复是否对应所给版本、满足范围和证据要求。第三，该答复是否解决了科研问题。前两项都通过也可能得到“证据不足”或“应否决”的有效意见。

| 结果 | 处理 |
|---|---|
| 已完成且材料可核对 | 收录为审查意见。未经独立核实的事实判断保留其来源类型 |
| 明确弃权、依据不足 | 留下原因和补检任务，不把弃权当反对或平局 |
| 必要操作被拒绝、工具不可用、明确失败或超出范围 | 保留失败原因。必需的外审缺失时，标记依赖它的决定为受阻，照常交付其他工作。可选外审缺失时注明未复核 |
| 断连、超时后终态未知 | 保留已占额度，先核对会话和回执。不得静默更换供应方或重发 |
| 新证据或方案更新 | 创建新版本，标记受影响的审查和历史排名。只重跑必要步骤，原始记录不变 |

例如，若要求 Antigravity 查证一条论文原文，网页读取遭拒但进程返回 0，报告只能写“外审核查未完成，原文访问被拒”。如果助手只在所给摘录上提供了有价值的方法意见，可以另列为有限材料下的建议，不能用来填补缺失的原文核查。

不把一次外部 CLI 进程等同于一次模型推理。区分研究角色任务数、实际尝试数、搜索与取文量、可见模型用量、费用与时长。外审子额度包含在研究总预算内。脚本仅对经过它的调用执行硬限制。不可观测的部分报告为未知。

### 按步骤验证

以下是验收计划。实际测试与未完成项单独记录。

| 试验 | 设计 | 通过依据 |
|---|---|---|
| 只有一个 Skill | 两款助手分别先只放入含完整最小指令的入口文件。输入同一份已授权材料并点名 Skill，用户提示不额外要求并行，不启用外部审查和脚本。再单独测试附带参考文件的完整包 | 确认 Skill 实际被读取，出现可区分的子任务记录、不同职责和独立返回。若只生成几段角色扮演文字，记录为未通过 |
| 四项能力 | 使用有原文依据的冲突材料、相近方案与修订版。分别触发引文核查、匿名比较、方法审查、反馈复核 | 每项有输入版本、独立回执和预期的可核查判断。错引不能通过，修订未解决的异议不能丢失 |
| 盲审与换序 | 主对话放仅主助手知道的随机标记和一条刻意错误的偏好。检查实际下发内容、会话继承与访问范围。对同一评审配置在两个新会话交换 A/B | 泄漏即不合格。没复述标记不能证明隔离。顺序敏感的裁决不直接计分 |
| 跨工具 | 分别试 Codex 主持、Antigravity 主持。检查参数、授权、任务版本和原始回执。核对进程返回 0 但请求被拒、重复结果、错版本和意外委派的处理 | 只有有效任务才被采纳，失败不自动换工具。首轮与追问分开记账 |
| ACP 可选验收 | 观察实际协商与审查回执，另检查越权请求、响应乱序、取消、断线和不支持恢复 | 权限、路由、终态与是否计费能明确区分。未知结果不会触发重复派单 |
| 降级与恢复 | 移除脚本，关闭原生委派或网络，提供部分失败记录。要求从已有版本继续 | 仍交付可做的工作，准确列出自审、缺失必需核查和待补资料。仅当记录可核验时复用结果 |

### 科研收益对照

对每个宿主分别比较强单助手、同一新 Skill 的单助手模式、原生多 Agent 模式、原生模式加一次外审。均不使用任何既有 Skill。先在相同证据快照上比较推理与审查，再独立比较主动检索能力。给各组相同的总时间、检索上限和可核算费用，外审从总额中扣除。模型和费用不可比时列出实际差异，不声称严格等预算。

预先确定评审标准并重复多个不同任务。由不知道生成方式的复核者检查原文支持率、已知反例找回率、错误的新颖性主张、是否给出可区分的实验、有效修订、无效质疑和耗时。重点记录外审独自发现且经原文或独立评审确认的问题。没有可靠增益时，维持按需外审。
