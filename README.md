# Crux · 本地科研工作流

Crux 0.1.0 可以独立审查一份研究方案，也可以根据问题和已有证据生成、比较、修订假设。它将每次输入、判断、失败和用量保存在本地。默认使用离线替身，只有显式指定 `--backend codex` 才会调用在线模型。

这是单机 CLI 原型。可用[独立科研 Skills](docs/09-独立科研Skills.md)和[文献检索与证据核查](docs/10-文献检索与证据核查.md)提出问题，再进行[分轮探索和对照](docs/11-探索反馈与比较.md)。[固定数值样例](docs/12-受控数值实验.md)可从冻结计划一路走到实际 CPU 评价、消融、独立复算和[模拟评审](docs/13-稿件与模拟评审.md)。跨模型联调和研究质量增益仍待验证。

[Co-Scientist 与 ScientistTwo 实现进度](docs/08-Co-Scientist与ScientistTwo实现进度.md) · [持续实现规划](docs/05-持续实现规划.md) · [验证记录](VERIFICATION.md)

## 在本地运行

需要 Python 3.12+ 和 uv。首次同步会在项目的 `.venv` 中安装本地包与锁定的 Pydantic 依赖。下面使用 PowerShell。已同步的环境运行示例和测试无需网络、论文文件或模型账号。

```powershell
uv sync --locked --python 3.12
$goal = "examples/review-transfer/research-goal.md"
$evidence = "examples/review-transfer/evidence.json"
uv run --no-sync crux check $goal --evidence $evidence
uv run --no-sync crux assess $goal --evidence $evidence
uv run --no-sync crux ideate $goal --evidence $evidence
uv run --no-sync python -m unittest discover
```

命令会打印报告路径。打开 `report.md` 阅读结论和局限，或查看同目录的 `summary.json`。**Fake 生成的候选和裁决仅验证程序行为。** 没有输入证据时仍可运行，但缺少正文或主张核查依据的候选无法进入比较。

## 选择单智能体或多智能体

在工作流配置的顶层设置 `"agent_mode": "single"` 或 `"agent_mode": "multi"`。可以直接用 [single.json](templates/single.json) 和 [multi.json](templates/multi.json)。命令行的 `--mode`（也可写 `--agent-mode`）优先于配置文件，只影响本次新运行。未指定时沿用多智能体模式。

```powershell
$goal = "examples/review-transfer/research-goal.md"
$evidence = "examples/review-transfer/evidence.json"
uv run --no-sync crux check $goal --config templates/single.json --evidence $evidence
uv run --no-sync crux assess $goal --config templates/single.json --evidence $evidence
uv run --no-sync crux ideate $goal --mode single --evidence $evidence
uv run --no-sync crux ideate $goal --mode multi --evidence $evidence
```

| 工作流 | 单智能体 `single` | 多智能体 `multi` |
|---|---|---|
| `assess` | 一位审查者综合领域证据、技术方法、实验设计，给一份意见 | 三个角色各自审查相同输入，保留分歧，再由程序汇总 |
| `ideate` | 一个任务自主构思、比较和修订，按返回顺序保存候选 | 多路生成，独立审查，合格候选可进入成对比较、演化与复审 |

两种模式的初始候选数均为 `generation.workers × generation.ideas_per_worker`，默认 4 个。单智能体模式只使用这个乘积，不分派多路任务。它没有独立审查决定、Elo 或子版本，不能直接把候选交给 `design` 冻结。原 `baseline` 仍固定为单智能体，沿用同一构思逻辑。

模式、并发与后端分别设置。`limits.max_concurrent_agents: 1` 只让多个角色依次执行。两种模式都默认使用 Fake，均执行证据引用校验、调用与时间上限。一个任务如果失败，仍可能按 `max_retries` 重试，每次尝试计入预算。`check` 可在启动前查看设置。实际模式写入 `run.json`、`summary.json` 和报告，`resume` 和 `retry` 自动沿用。切换模式请新建运行。

要比较两种模式，把同一工作流的单智能体和多智能体报告目录分别赋给 `$single`、`$multi`，运行 `uv run --no-sync crux compare $single $multi`。两边的题目、证据、后端和除 `agent_mode` 外的配置应一致。输出按 `single` 和 `multi` 分组，方案审查列出每个视角的意见与汇总结果，假设探索列出候选数、比较次数和子版本数。旧的 `baseline` 对 `ideate` 命令保留原输出键。

### 选择工作流

| 命令 | 作用 |
|---|---|
| `check` | 校验 UTF-8 研究目标、证据数组、配置和权限边界，不调用模型 |
| `skills list/show/export/review` | 查看、导出科研方法或独立审查。给 `check`、`assess`、`ideate`、`baseline` 加 `--skills` 可按任务使用包内方法 |
| `literature search/merge/prepare/collect/find/audit/gaps/verify` | [多来源检索、全文定位与逐条核查](docs/10-文献检索与证据核查.md)，联网需显式指定 `--online`。可将核查目录交给 `--evidence`，用 `--gap` 选取局限与最近工作对照中的问题 |
| `assess` | 综合或分角色审查，汇总阻塞项和行动建议 |
| `ideate` | 默认多智能体，2 路各 2 个候选，两种视角独立审查，最多 4 场比较，1 轮演化和复审 |
| `baseline` | 单 Agent 在一次调用中自主分析、比较并提交同样数量的初始候选 |
| `compare` | 检查两组的研究输入、模式以外的配置和后端是否一致，按需重放排序，汇总消耗与可核查指标。`--factor` 支持[跨轮反馈与单因素对照](docs/11-探索反馈与比较.md) |
| `budget create`、`budget show` | 为多次运行设置一个共享调用上限，查看各运行已占用和剩余的次数 |
| `diagnose` | 离线核对每次尝试的耗时、失败阶段、用量和前序运行的复用情况 |
| `blind`、`label`、`score-blind` | [导出候选盲评材料](docs/07-候选盲评.md)，在终端逐对标注，复查文本相似提示的漏报与误报 |
| `verify`、`replay`、`resume`、`retry` | 校验产物、从原答复[离线重放](docs/11-探索反馈与比较.md)、在原目录恢复、从失败记录新建运行 |
| `design`、`verify-plan` | [冻结和复查实验计划](docs/06-冻结实验协议.md)，不执行代码 |
| `experiment propose/verify-proposal/request/baseline/screen/final/audit/feedback/verify/claim/check-claim` | [受控数值实验](docs/12-受控数值实验.md)，仅支持固定近邻程序和明确授权的输入 |
| `paper draft/review/respond/meta/verify` | [生成有依据的稿件、处理模拟意见与核验修订](docs/13-稿件与模拟评审.md)，不投稿 |

输入自己的研究目标时，可用 `--project` 指定项目名，`--context` 附加方案或约束，`--evidence` 提供[摘记数组](examples/review-transfer/evidence.json)，`--config` 选择[小预算配置](examples/review-transfer/pilot.json)，`--workspace` 指定本地存储目录。每个输入文本文件最多 1 MiB。项目名和证据 ID 以英文字母或数字开头，最多 64 个字符，可包含下划线和连字符。证据必须带来源、定位、主张和核查状态，程序检查 ID 和归属，内容仍需人工复核。

### 给多次运行设置一个总上限

例如想给单智能体和多智能体审查总共 4 次调用，可以在同一个工作区创建一份预算，再让两次运行都指定 `--budget`。以下示例使用 Fake，创建和查看预算均不调用模型。

```powershell
$goal = "examples/review-transfer/research-goal.md"
$evidence = "examples/review-transfer/evidence.json"
uv run --no-sync crux budget create demo-four --max-calls 4
uv run --no-sync crux assess $goal --evidence $evidence --project solo-demo --mode single --budget demo-four
uv run --no-sync crux assess $goal --evidence $evidence --project team-demo --mode multi --budget demo-four
uv run --no-sync crux budget show demo-four
```

预算保存在 `workspace/budgets/`。同名预算不能覆盖，重复演示请换新名称。用 `--workspace` 时，创建、查看和各次新运行须指定同一工作区。

- `reserved` 是已经领取的次数，`remaining` 是可再领取的次数，`by_run` 按运行 ID 列出占用。每次新尝试先在同一笔 SQLite 事务中领取任务和额度。失败、超时和取消都消耗次数，读取已有结果不消耗。领取后意外中断可能没有启动事件，程序保留占用以免重复使用。
- 每次运行仍受原有配置限制，共享预算用尽后不再启动新调用。还需继续调用的运行标记为 `incomplete`。不传 `--budget` 的新运行只受原来的单次运行限制。
- `resume` 和 `retry` 沿用已绑定的预算，不能改绑。之前没有绑定的失败运行可在 `retry` 时指定 `--budget`，只约束这次重试和后续分支的新调用。
- 要约束在线试跑，需在创建预算及每次实际执行时分别指定 `--backend codex`。该上限只约束显式绑定它的本机 Crux 任务，无法显示或限制账号的总 token 和费用。做同预算对照时，建议给每组分别创建相同大小的独立预算，避免先运行的一组消耗另一组的额度。

### 中断与恢复

```powershell
uv run --no-sync crux ideate $goal --evidence $evidence --project demo --pause-after 4
$run = (Get-ChildItem workspace/projects/demo/runs -Directory | Sort-Object LastWriteTime -Descending | Select-Object -First 1).FullName
uv run --no-sync crux verify $run
uv run --no-sync crux resume $run
```

- 每次运行位于 `workspace/projects/<项目>/runs/<运行ID>/`。输入在 `run.json`，各尝试的请求、契约、日志、响应、退出状态和用量在 `tasks/`，研究对象按类型分目录保存。SQLite 记录领取和预算，`events.jsonl` 记录时间线，`manifest.json` 记录文件哈希。完整性检查用于发现缺失或变化，不提供外部签名。
- 排查超时时，可查看尝试目录内 `result.json` 的 `timings`。本地排队时间单列，进程启动、首次标准输出、首次错误输出、中断和结束均相对启动请求计时，单位为秒。CLI 首次输出可能只是会话事件，不能推断模型已开始生成答案。
- `--pause-after N` 在本次新增 N 次调用后停止领取。Ctrl+C 取消运行。进程异常退出后，原运行租约最长约 30 秒。恢复沿用原预算和截止时间，核验并复用成功产物。结果不明的在线任务会阻塞，需先核对，不自动重发。
- `retry <运行目录>` 仅用于已失败的运行。它新建目录，复用完整成功任务并计入单次运行上限，保留旧记录。显式加 `--skip-failed-matches` 可跳过已失败的成对比较，报告标记排名不完整。跳过的比较不计胜负，审查不可跳过。未使用共享预算时需自行核对整个任务的剩余额度。
- 返回码 0 表示运行完成或按要求暂停，1 表示失败、受阻或预算不足，2 表示输入或校验错误，130 表示取消。运行完成时仍可能有研究候选被拒绝或要求修订。

### 离线排查超时和重试

把 `$run` 设为一次运行的报告目录。即使运行暂停或失败，也可以查看已保存的记录。诊断会先核对本次和前序运行的文件哈希，缺少前序目录或检测到修改就停止。它不会恢复运行或调用模型。

```powershell
$diagnosis = uv run --no-sync crux diagnose $run | ConvertFrom-Json
$diagnosis.runs | Format-Table run_id, status, calls, inherited_slots, reused_tasks
$diagnosis.attempts | Format-Table task, attempt, state, duration_seconds, failure_stage, last_cli_event
$diagnosis.attempts[-1].timings
```

- `calls` 只计实际启动的尝试。运行内的 `slots` 包括继承的预算占用，`reused_tasks` 列出恢复或重试时读过的成功结果。总耗时 `wall_seconds` 为各运行时长之和，包含暂停。并行运行的重叠时间会分别累计。
- 一起核算两个重试分支时，运行 `uv run --no-sync crux diagnose $left $right`。共同前序只算一次，`selected_only` 单列指定目录内启动的尝试，`calls_by_backend` 区分 Fake 和 Codex。判断是否超出某一轮额度时，请把该轮所有新目录都列入参数，包括失败的目录。
- `missing_results` 和 `missing_usage` 分别表示未保存最终记录和未报告用量的次数。缺失值保留为 `null`。旧记录没有分段计时，仍可查已记录的总时长和最后一条可解析的 CLI 事件。
- 例如 `error=timeout`、`failure_stage=after_cli_event`、`last_cli_event=turn.started` 表示收到回合开始事件后超时。它不能定位服务端原因。`cleanup_seconds` 是中断到本地进程结束的时间。诊断命令成功只表示记录可读，原运行状态见 `status`。

### 选择在线后端

需已授权的非敏感资料、Git 和已通过官方方式登录的 Codex CLI。Windows 使用原生 `codex.exe`。先检查 `codex login status`。以下命令将发送问题、证据和必要的中间产物，并消耗账号额度。在线运行的恢复和重试也要显式提供 `--backend codex`。

```powershell
$cfg = "examples/review-transfer/pilot.json"
uv run --no-sync crux baseline $goal --evidence $evidence --config $cfg --backend codex
uv run --no-sync crux ideate $goal --evidence $evidence --config $cfg --backend codex
```

分别把两份报告的**所在目录**记为 `$solo`、`$ideas`，用 `uv run --no-sync crux compare $solo $ideas` 核对结果。保留同一项目下的前序运行才能复算重试成本。相同预算上限不保证用量相同。Elo 是成对比较得出的相对排序分，受对手和次序影响，不能解读为假设成立概率。

Crux 通过 [Codex 非交互接口](https://learn.chatgpt.com/docs/non-interactive-mode) 提交结构化任务，使用临时 Git 目录、只读模式和受限环境变量。它关闭该次调用的 Shell 工具、应用、插件和网页搜索，记录可见事件与最终产物。此模式仅处理给定资料，不负责自动查找文献。临时工作目录无法代替系统级隔离。运行目录可能含有完整输入和日志，请按研究数据管理。

## 文件导航

| 文件 | 用途 |
|---|---|
| `AGENTS.md` | 面向本资料包后续开发 Agent 的项目约定 |
| `START_CODEX.md` | 可直接复制使用的项目启动指令 |
| `docs/01-建设方案.md` | 功能需求、总体方案、技术决策 |
| `docs/02-论文机制与复现要点.md` | 两篇论文的精读索引、参数、可复用机制与限制 |
| `docs/03-工程设计.md` | 数据模型、任务协议、调度、评分、实验隔离 |
| `docs/04-本地启动与验收.md` | 验证现成方案、开发顺序、对照评价 |
| `docs/05-持续实现规划.md` | 上游走查、实现顺序、后续进入条件 |
| `docs/06-冻结实验协议.md` | 实验计划字段和完整性检查 |
| `docs/07-候选盲评.md` | 混合两组候选、分发匿名材料、标注和复查文本近邻 |
| `docs/08-Co-Scientist与ScientistTwo实现进度.md` | 两套系统的逐项对照、验证边界与下一阶段验收条件 |
| `docs/09-独立科研Skills.md` | 导出独立方法、核对答复和在运行中启用 |
| `docs/10-文献检索与证据核查.md` | 多来源检索、补检合并、核查表、原文定位和局限对照 |
| `docs/11-探索反馈与比较.md` | 元审查、演化策略、辩论和离线重放 |
| `docs/12-受控数值实验.md` | 数值样例、实验审批、参数提议、评价与消融审计 |
| `docs/13-稿件与模拟评审.md` | 版本化草稿、审稿、回应和补实验 |
| `examples/numeric-cpu/` | 固定的合成数据及模拟评审记录 |
| `references/research-skills-review.md` | 九个第三方项目的版本、许可、实现与采用范围 |
| `VERIFICATION.md` | 离线测试、Codex 试跑、失败分支和复核命令 |
| `src/crux/`、`tests/` | CLI、调度、工作流、适配器和离线回归 |
| `examples/review-transfer/` | 公开科研方法试题和提供给两组的同一份摘记 |
| `references/README.md` | 原始论文、官方补充资料、项目、协议及阅读优先级 |
| `references/sources.json` | 机器可读来源清单及本地取得方式 |
| `references/papers/` | 原论文和补充资料的本地存放位置，PDF 不提交 |
| `scripts/fetch_sources.py` | 可选下载官方补充材料或克隆指定仓库，记录版本和哈希 |
| `templates/` | 研究对象、任务和评价模板 |
| `schemas/` | 最小结构化输出契约示例 |
| `examples/cell-perturbation/` | 计算生物学方法研究的试点 |

## 已有资料与未完成事项

- `python scripts/fetch_sources.py --list` 查看材料。P01、P03 是用户提供的本地文件，脚本只校验。P02 可按需获取。原始论文、第三方仓库和研究数据都未提交。
- 第三方源码与官方在线文档未整仓打包；保留原始链接，并提供选择性克隆。实际版本由获取时的 commit 决定，不能称为 2026-12-12 的固定源码快照。
- 参考 Co-Scientist 与 ScientistTwo，优先用现有 Agent CLI 和已审查的工具。上游仓库做过静态走查，未安装运行。Codex 试跑结果和已知限制见验证记录。
- 所有默认搜索规模、数据契约、角色划分、阶段划分均为本地实现建议，不是论文报告的统一配置。
