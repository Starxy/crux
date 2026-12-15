# Co-Scientist · 从研究问题到可检验的假设

研究者可以从一个现象、一份开题计划、一组数据或一篇待改的稿件开始。先明确要做的决定和需要的交付物，再选择研究方法。每项结论都应能追溯到相应材料。

## 开始使用

在研究项目中为 Codex 安装整套技能。其他宿主、单项安装与离线复制见[安装指南](../../docs/install.md)。

```bash
npx skills add Starxy/crux --skill co-scientist "co-scientist-*" --agent codex
```

```text
$co-scientist 仪表原本稳定在 4，输入切换到 6 时第一次显示 5。
从 10 切换到 8 时第一次显示 9。每次都先独立复位。
请持续探索不同解释，比较它们，按反例修订后重新审查。
如果只能再观测一次，建议怎么选输入？请保存过程，方便我补交读数。
```

这是一个简化的模拟问题。完整的[仪表案例](../../examples/sensor/README.md)有九条已知读数、六个留出输入、真实运行记录和可复算的对照。持续研究用七项技能。单独使用主入口时，仍可直接完成课题设计、分析复核和研究笔记等工作。

### 启动完整研究

用 Python 3.10+ 执行下列命令。第一条只检查安装。第二条会消耗已登录的 Codex CLI 配额，仅在确认权限和材料范围后执行。`study-01` 应为新目录。研究者也可以直接在宿主中提出上面的问题，由主入口整理输入并执行。

```bash
python -I -S .agents/skills/co-scientist/scripts/runtime.py doctor
python -I -S .agents/skills/co-scientist/scripts/runtime.py start study-01 --goal "仪表从4切到6首读5，从10切到8首读9。每次独立复位。比较多种机制，修订后再审，选下一次输入。" --codex
python -I -S .agents/skills/co-scientist/scripts/runtime.py report study-01 --out study-01.md
```

默认最多派发 24 次，允许 2 项同时进行。较长的核查可加 `--timeout 600`，单位为秒。完整模式沿用宿主的用户配置、项目规则与实际权限，可按任务使用文件、shell、Web Search、应用、MCP 和嵌套智能体。不同工具、模型与非交互环境的能力可能不同。一次派发占一个名额，子调用、工具、token、耗时和费用另计。中断后先查 `status`，保留已完成的工作。详见[运行指南](../../skills/co-scientist/references/runtime.md)。

### 有材料，想继续追问

把获准选用的材料放在研究项目内。可以指定文件，或在[研究输入](../../skills/co-scientist/references/sources.md)中写明可查询的公开索引、内网文献库和已获准的计算工具。不将需要保密的内容发给外部检索服务。

```text
$co-scientist
请只用汇总表解释为什么两组命中率都提高了，总体却下降了。
先核对分母，保留至少两种可能，再判断是否值得上线。
请保存这次判断和能让你改判的观测，我会补交同题复测。
```

续研可以直接说“接着上次做。现在补交同题配对表。哪条假设需要修改？保留当时不同意的理由。”主持者会查找原记录，将新增材料作为新版本，复审旧候选并选择后续工作。已有正式意见时保留专长、利益冲突、依据与改判条件。研究者可明确要求撤回某个版本。参见[含新旧两份合成观测的示例](../../examples/research-loop/README.md)。

需要手动操作时，在原研究目录上按需执行。单纯增加已授权额度用 `extend`，补证或纠正用 `change`。暂停期间先确认在途任务已经结清。

```bash
python -I -S .agents/skills/co-scientist/scripts/runtime.py status study-01
python -I -S .agents/skills/co-scientist/scripts/runtime.py recall study-01 --query "未决问题"
python -I -S .agents/skills/co-scientist/scripts/runtime.py report study-01 --brief --out brief-01.md
python -I -S .agents/skills/co-scientist/scripts/runtime.py audit study-01 --out audit-01.json
```

先读简报里的判断、分歧与下一项检验。发生过改题、撤回或补交新材料时，对照上一版，核实哪些解释受到了影响。省略 `--brief` 可查看每份评审、来源片段、争议和延期任务。输出文件名应当尚未使用。如果没有可比较的组首，先看合格版本的共同预测和分歧条件，再按误差界、预算与可用材料选择下一项检验。可对照[一次补测的决策过程](../../examples/research-loop/decision/README.md)。续研实例如[补交同题配对表](../../examples/research-loop/README.md)和[从研究者草案继续](../../examples/research-loop/batches/README.md)。

## 一个入口，六个专长

主 Skill [`co-scientist`](../../skills/co-scientist/SKILL.md) 承担 Supervisor 的职责。它制定计划，根据评审积压、路线表现、争议和剩余调用量决定下一步。完整模式把工作分派给独立上下文。宿主只有一个上下文时，明确标为自审。

| 当下的难点 | 可调用的 Skill | 它带回的东西 |
|---|---|---|
| 缺少相互竞争的解释 | [`co-scientist-generation`](../../skills/co-scientist-generation/SKILL.md) | 有机制、差异预测和推翻条件的假设 |
| 需要核查前提、文献或稿件 | [`co-scientist-reflection`](../../skills/co-scientist-reflection/SKILL.md) | 证据的支持范围、反例、修改建议或逐条审稿回复 |
| 一堆提案看起来差不多 | [`co-scientist-proximity`](../../skills/co-scientist-proximity/SKILL.md) | 机制家族、真正的差异、值得比较的近邻和空白 |
| 要决定先验证哪一个 | [`co-scientist-ranking`](../../skills/co-scientist-ranking/SKILL.md) | 同一问题下的成对裁决、争议与可重算的 Elo |
| 反例暴露出可修复的问题 | [`co-scientist-evolution`](../../skills/co-scientist-evolution/SKILL.md) | 保留来历的新版本及新风险 |
| 需要综合研究结果或撰写文稿 | [`co-scientist-meta-review`](../../skills/co-scientist-meta-review/SKILL.md) | 共性问题与分歧，或有证据支撑的综述、报告和论文 |

模块可以独立使用。研究材料和成果留在研究者的工作位置。主入口根据新信息决定回访、跳过或组合哪些模块。无需事先确定轮数、角色配额、探索深度或赛程。

## 按交付物选择起点

- **有领域但没有具体问题**。按[课题设计](../../skills/co-scientist/references/study-design.md)判断最接近先例、可取得的关键材料和失败后仍有价值的产物。只有需要竞争解释时才进入下方的生成路径。
- **已有研究或数据**。直接[核查论点与文献](../../skills/co-scientist-reflection/references/evidence.md)，或[制订分析计划、复算主要结果](../../skills/co-scientist/references/analysis.md)。新结果改变前提时才回到假设审查。
- **已有完整判断**。按[科研报告模板](../../skills/co-scientist-meta-review/references/report.md)交付。项目延续时用[研究笔记](../../skills/co-scientist/references/notebook.md)保存方案版本、预测、实际结果和调整原因。
- **已有结果、稿件或审稿意见**。按[论文写作](../../skills/co-scientist-meta-review/references/manuscript.md)组织证据与正文，或用[审稿与返修](../../skills/co-scientist-reflection/references/revision.md)核对每条意见与实际修改。局部编辑可直接完成，无须生成假设、辩论或排名。

## 主入口如何调用各模块

```mermaid
flowchart TD
  U[研究者的目标、材料和补充意见] --> S[Supervisor 制定计划和调整方向]
  S --> Q[本地任务队列]
  Q --> W[并发工作任务]
  W --> G[生成]
  W --> R[审查]
  W --> P[近邻]
  W --> K[比较和辩论]
  W --> E[演化]
  W --> M[元评审]
  G & R & P & K & E & M --> L[(共享记录和检查点)]
  L -->|新版本触发审查与近邻更新| Q
  L -->|可比的候选触发配对和换序裁决| Q
  L -->|评审、争议和共性反馈| S
  S -->|确定需要查证的材料| C[检索与独立复读]
  C --> L
  M -->|共性反馈| R
  M -->|综合已有边界| O[研究综述和下一项检验]
  O -->|阶段探索或续研| G
  O -->|人类评审或补交观测| U
```

调用之前，主持者会看到不同策略有多少版本通过审查、多少只是重复、哪些家族还缺关键比较、修订版表现和反复出现的错误。它可以解释为何更改建议，也可在新检验无从区分假设时停止。看 `audit` 记录的选择、实际派发与子代结果，判断这次投入做成了什么。

每次收到结果，调度器一起保存产物和依赖它的新任务。即使另一条路线还未结束，先完成的版本也能马上进入审查。运行中的修正先等已派发的工作结清，目标或证据变动后保存旧赛表，按新条件复审。研究记录位于工作目录的 `research.sqlite3`，可导出 JSON 与 Markdown。

### 研究方法与单项使用

![研究材料交给主入口后可直接形成方案、报告和论文，也可经假设生成、审查、比较与修订后再交付](architecture/co-scientist-architecture.png)

[可编辑的 Draw.io 源文件](architecture/co-scientist-architecture.drawio) · [矢量图](architecture/co-scientist-architecture.svg)

这张图说明方法的组合。上方箭头表示可直接交付的短任务，下方虚线表示评审如何改变下一步。单项委托可以在对话或[研究笔记](../../skills/co-scientist/references/notebook.md)中记录前提和反例。完整运行以任务账本保存历史。

## 两条可能的路径

- **已有解释**。研究者问一个相关性是否能证明因果。先检查从相关性推断因果需要满足的条件，包括能否排除反向因果与选择偏差。若现有材料无法识别方向，给出区分它们所需的观测即可。
- **开放发现**。从异常现象提出竞争机制，检查哪些预测其实一样，找能让机制分叉的条件。证据推翻了某个前提就修订或撤回。有可比方案且选择确有用处时才比赛。元评审发现所有解释都依赖同一测量时，可回到生成或核查测量。

## 哪些地方需要程序

完整运行时，主入口的[调度程序](../../skills/co-scientist/scripts/runtime.py)负责执行、检查前置条件、防止重复计分和记录用量。两项可独立使用的计算工具也由完整模式调用。所有本地脚本只用 Python 标准库。

- [近邻图](../../skills/co-scientist-proximity/references/graph.md)分别比较机制、预测与检验的字符 TF-IDF 余弦相似度。有现成向量时可用向量召回。在共同目标下逐对审查后才建议分组，保留能被新观测区分的不同版本。
- [锦标赛](../../skills/co-scientist-ranking/references/tournament.md)验证记录、还原换序票、按顺序计算 Elo，展示有效覆盖与无法互比的组。分数不决定真伪、研究终点或下一轮动作。

短问题直接在对话中回答。需要延续时保留 Markdown 笔记、来源定位、失败分支与未决问题，有比赛再附上记录。研究者可随时提供观测或纠正目标。评价标准改变时另开赛表，保留原有判断。

不同材料能支持哪些结论，见[研究方法与边界](../../docs/02-研究方法与边界.md)。

## 防止探索跑偏

[生成](../../skills/co-scientist-generation/SKILL.md)默认对开放问题选两条互补路线。围绕同一研究对象和评价标准，保留简单对照、差异预测与改判条件。采用辩论时，先明确各自最容易失败的预测。没有新的可核查分歧时结束讨论。已有明确反例时可以直接审查。

[反思](../../skills/co-scientist-reflection/SKILL.md)按问题选六种检查。文章里的观测是否构成新解释，用[五类关系](../../skills/co-scientist-reflection/references/observation-review.md)判断。标签只针对材料和特定假设之间的关系，不能作为科学价值总分。

## 让评审改变后续行动

[排序](../../skills/co-scientist-ranking/SKILL.md)使用已审材料。普通比较可走直接路线，领先者或关键争议优先采用辩论。正式场次才需换序计分。换序是本包的记录规则。对子代重新审查、独立参赛，不让一轮失败的改进覆盖父代。

[元评审](../../skills/co-scientist-meta-review/SKILL.md)把共性问题送回审查，选择性反馈给生成和演化，再向主持者提出改道建议。对后续审查的反馈聚焦共性问题，研究综述另行讨论具体候选。

## 实例与验证

[假设分析报告](../../examples/long-context/report.md) · [黑箱预测与复审](../../examples/queue/README.md) · [检索和补证](../../examples/research-loop/README.md) · [多档算力、强单助手和消融](../../examples/scaling/README.md) · [真实运行与历史试用](validation.md) · [当前验收](../../docs/04-本地启动与验收.md)
