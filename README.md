# Crux

Crux 是面向研究者的科研工作流与 Agent Skills 集合。你可以从一个现象、一组数据或一篇待改的稿件开始，选择适合当前任务的方法，让通用智能体协助设计课题、核查证据、检验假设和撰写论文。

**技能**可以单独安装和调用。**工作流**说明如何把技能用在一个具体的研究任务上，哪些步骤可以省略，以及怎样复核交付物。

## 按研究任务开始

| 现在要解决的问题 | 工作流 | 可核对的成果 |
|---|---|---|
| 一个方向值得研究吗，怎样把它写成可执行的课题？ | [课题设计](workflows/study-design/README.md) | [开题方案](examples/retrieval/proposal.md) |
| 哪些主张有证据支持，如何改稿或回复审稿人？ | [论文写作与返修](workflows/manuscript-revision/README.md) | [引文改写](examples/citations/revised.tex) · [摘要与审稿回复](examples/poster/README.md) |
| 同一现象有多种解释，下一项检验应如何选择？ | [Co-Scientist 假设研究](workflows/co-scientist/README.md) | [科研报告](examples/long-context/report.md) · [新证据下的复审](examples/queue/report.md) |

## 使用 npx 安装

在要使用技能的研究项目中运行。准备好 Git 和包含 npm、npx 的 Node.js。当前验证的 [Skills CLI](https://github.com/vercel-labs/skills) 版本要求 Node.js 22.20 或更高。

```bash
# 查看可安装的技能
npx skills add Starxy/crux --list

# 交互选择技能和宿主
npx skills add Starxy/crux
```

若使用 Codex，可以按需选择下面一条命令。默认只安装到当前项目。

```bash
# 安装 Crux 的所有公开技能
npx skills add Starxy/crux --skill "*" --agent codex

# 只选择 Co-Scientist 主入口和同组模块
npx skills add Starxy/crux --skill co-scientist "co-scientist-*" --agent codex

# 仅安装引文核查、审稿与返修模块
npx skills add Starxy/crux --skill co-scientist-reflection --agent codex
```

目前全部 7 项都属于 Co-Scientist，前两条命令安装的内容相同。以后增加其他技能时，第二条仍只选择这一组。单装 `co-scientist` 只会安装主入口和它自带的资料。其他宿主、本地源码、手动复制与 ZIP 导出见[安装指南](docs/install.md)。

## 试一个研究问题

装好主入口后，在目标项目里试下面这条请求。只装了某个专项技能时，用对应名称调用。

```text
$co-scientist 新检索器上线后总体命中率升了，两个组却各自下降。
上线前甲组 90/100、乙组 450/900，上线后甲组 720/900、乙组 40/100。
帮我解释这个现象，区分可计算的事实和待验证的原因，建议明天先做哪项检查。
```

这道题中，查询构成变化足以解释总体与组内趋势相反，版本优劣仍需另行检验。可在同一案例中查看[分组复算](examples/retrieval/README.md)、[开题方案](examples/retrieval/proposal.md)、[论文示例](examples/retrieval/manuscript.md)和[模拟审稿回复](examples/retrieval/revision.md)。

## 技能目录

| 技能 | 适用场景 |
|---|---|
| [co-scientist](skills/co-scientist/SKILL.md) | 从问题、数据、稿件或研究笔记开始，组织课题设计、结果复核与后续研究 |
| [co-scientist-generation](skills/co-scientist-generation/SKILL.md) | 从异常观测和文献缺口提出竞争假设 |
| [co-scientist-reflection](skills/co-scientist-reflection/SKILL.md) | 核查证据、寻找反例、审稿与返修 |
| [co-scientist-proximity](skills/co-scientist-proximity/SKILL.md) | 区分同义改写、暂时难分的机制和预测相反的近邻 |
| [co-scientist-ranking](skills/co-scientist-ranking/SKILL.md) | 比较候选方案或检验，按需复算锦标赛的相对评分 |
| [co-scientist-evolution](skills/co-scientist-evolution/SKILL.md) | 针对反例修订假设或检验，保留旧判断和修订理由 |
| [co-scientist-meta-review](skills/co-scientist-meta-review/SKILL.md) | 综合研究与评审分歧，撰写综述、科研汇报和论文 |

## 项目与贡献

Crux 按研究问题组织工作流。Co-Scientist 是第一套借鉴已有科研智能体设计的实现。未来可以加入 Scientist-Two 或其他方法。当前可安装范围以[技能目录](skills/)为准。

维护者无需运行 `npm install`。在仓库根目录运行 `npm run check` 检查目录与脚本，`npm run skills:list` 查看可发现的技能，`npm run test:install` 用已缓存的 CLI 实测安装。检查与安装测试需要 Python。

- [工作流设计](docs/01-建设方案.md) · [研究方法与边界](docs/02-研究方法与边界.md) · [案例索引](examples/README.md)
- [添加技能与工作流](docs/03-工程设计.md) · [本地检查与验收](docs/04-本地启动与验收.md) · [资料与设计来源](references/README.md)
