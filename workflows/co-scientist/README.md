# Co-Scientist · 从研究问题到可检验的假设

研究者可以从一个现象、一份开题计划、一组数据或一篇待改的稿件开始。先明确要做的决定和需要的交付物，再选择研究方法。每项结论都应能追溯到相应材料。

## 开始使用

在研究项目中为 Codex 安装整套技能。其他宿主、单项安装与离线复制见[安装指南](../../docs/install.md)。

```bash
npx skills add Starxy/crux --skill co-scientist "co-scientist-*" --agent codex
```

```text
$co-scientist 新检索器上线后总体命中率升了，两个组却各自下降。
上线前甲组 90/100、乙组 450/900，上线后甲组 720/900、乙组 40/100。
帮我解释这个现象，区分可计算的事实和待验证的原因，建议明天先做哪项检查。
```

这道题中，查询构成变化足以解释总体与组内趋势相反，版本优劣仍需另行检验。可在同一案例中查看[分组复算](../../examples/retrieval/README.md)、[开题方案](../../examples/retrieval/proposal.md)、[论文示例](../../examples/retrieval/manuscript.md)和[模拟审稿回复](../../examples/retrieval/revision.md)。

只装 `co-scientist` 也可以开始。它自带课题设计、分析复核与研究笔记指引。要深入某个环节，可加装下表相应模块。近邻计算和正式计分需要各自模块附带的脚本。

## 一个入口，六个专长

主 Skill [`co-scientist`](../../skills/co-scientist/SKILL.md) 承担 Supervisor 的职责。它保留研究目标、材料边界和研究者意见，读需要的模块，决定下一步。一个宿主即可完成工作。宿主支持且允许分派时，可把容易被已有答案影响的判断交给独立上下文。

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

![研究材料交给主入口后可直接形成方案、报告和论文，也可经假设生成、审查、比较与修订后再交付](architecture/co-scientist-architecture.png)

[可编辑的 Draw.io 源文件](architecture/co-scientist-architecture.drawio) · [矢量图](architecture/co-scientist-architecture.svg)

最上方的箭头表示可以直接交付。下方展开假设研究中常见的路径，虚线表示新证据或评审意见如何改变下一步。

主入口在对话或[研究笔记](../../skills/co-scientist/references/notebook.md)中维护当前目标、版本和关键反馈。进入比较前先审查，出现关键反例时回查同一前提关联的其他项。已有充分证据可直接交付，无须启动锦标赛。

## 两条可能的路径

- **已有解释**。研究者问一个相关性是否能证明因果。先检查从相关性推断因果需要满足的条件，包括能否排除反向因果与选择偏差。若现有材料无法识别方向，给出区分它们所需的观测即可。
- **开放发现**。从异常现象提出竞争机制，检查哪些预测其实一样，找能让机制分叉的条件。证据推翻了某个前提就修订或撤回。有可比方案且选择确有用处时才比赛。元评审发现所有解释都依赖同一测量时，可回到生成或核查测量。

## 哪些地方需要程序

两个可选的 Python 脚本只读输入，只用标准库。智能体决定检索范围、如何复核近邻、与谁比较及如何回应分歧。无需计算时直接给出定性分析。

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

[假设分析报告](../../examples/long-context/report.md) · [黑箱预测与复审](../../examples/queue/README.md) · [早期试用记录](validation.md) · [当前验收](../../docs/04-本地启动与验收.md)
