# Co-Scientist Skills

用 `$co-scientist` 从一个研究问题、一组数据或一份已有方案开始。可以只核对一句引文，也可以从文献梳理、课题设计一路做到结果复核和组会汇报。

```text
$co-scientist 新检索器上线后总体命中率升了，两个组却各自下降。
上线前甲组 90/100、乙组 450/900，上线后甲组 720/900、乙组 40/100。
帮我解释这个现象，区分可计算的事实和待验证的原因，建议明天先做哪项检查。
```

[查看复算](examples/retrieval/README.md)和[配对评测开题方案](examples/retrieval/proposal.md)。这个教学案例说明，解释两期汇总指标的变化和判断版本优劣需要不同的证据。

## 从正在做的工作开始

| 需要的产物 | 可以直接提出的请求 | 随包方法 |
|---|---|---|
| 选题或开题报告 | 只有两期汇总表和两周时间。哪些问题能回答？要比较版本还缺什么？给出首选方案和备选路径。 | [课题设计](.agents/skills/co-scientist/references/study-design.md) |
| 文献综述或引文核查 | 只用提供的文章，对照研究对象和指标，指出哪些结论共用同一批数据。 | [证据核查](.agents/skills/co-scientist-reflection/references/evidence.md) |
| 分析计划或结果核查 | 按固定权重重算两期差异。分开列出已算出的结果和必须有逐条记录才能估计的量。 | [分析与复核](.agents/skills/co-scientist/references/analysis.md) |
| 科研汇报 | 写一份中文组会报告，先说发现和局限，再给相互竞争的解释和优先验证建议。 | [报告模板](.agents/skills/co-scientist-meta-review/references/report.md) |

## 看一次实际研究

先读面向研究者的成稿。[科研假设分析](examples/long-context/report.md) · [新证据下的复审](examples/queue/report.md) · [单项检验建议](examples/instrument/report.md)。下面是对应的试用过程和复算材料。

- [黑箱预测与强单助手对照](examples/queue/README.md)。两组都准确预测了事先隐藏的 27 条读数。新增的一条反例排除了两个模型，让原本需要 9 步的检验缩短到 3 步。可以查看原票，复算近邻图、排名和最短检验。
- [长文档问答的文献试用](examples/long-context/README.md)。从两篇论文出发，检查“中间位置答对更多”能否说明位置偏差减轻。研究者只能取得文字回答时，保留旧假设，另设计可执行的检验。
- [早期的仪器案例](examples/instrument/README.md)。五个解释都能拟合已有观测，怎样只用复位后的一个读数区分剩余两个？

## 带到其他项目

**Crux 只用于开发。** 交付物是[七个同级技能目录](.agents/skills/)，包含方法说明、报告模板、笔记示例、近邻图与赛表算例和两个可选计算脚本。无需安装 Crux、配置模型接口或启动服务。通用智能体沿用宿主提供的工具和权限。Elo 是按成对比较结果更新的相对评分。计算 Elo 或近邻图时只用 Python 3 标准库，无须安装第三方包。

1. 将 `co-scientist-skills.zip` 直接解压到宿主的技能目录，或从源码复制这七个目录。保留相对位置。以 [Codex 的项目级目录](https://developers.openai.com/codex/skills/)为例，主文件应位于 `目标项目/.agents/skills/co-scientist/SKILL.md`，其余六个目录与 `co-scientist` 并列。
2. 在目标项目中使用 `$co-scientist`。宿主没有自动发现功能时，直接指定[主文件](.agents/skills/co-scientist/SKILL.md)并允许读取相邻模块。研究产物留在用户的工作目录。
3. 已经知道想要什么时，可点名单个模块。各模块自带所需资料，可单独复制使用。

| 想完成的任务 | 调用 |
|---|---|
| 从现象出发寻找竞争假设 | [`$co-scientist-generation`](.agents/skills/co-scientist-generation/SKILL.md) |
| 找反例、核对论文和关键前提 | [`$co-scientist-reflection`](.agents/skills/co-scientist-reflection/SKILL.md) |
| 去重，找出预测真正分叉的地方 | [`$co-scientist-proximity`](.agents/skills/co-scientist-proximity/SKILL.md) |
| 在统一标准下比较方案、复算 Elo | [`$co-scientist-ranking`](.agents/skills/co-scientist-ranking/SKILL.md) |
| 针对反例修订假设，保留父版本 | [`$co-scientist-evolution`](.agents/skills/co-scientist-evolution/SKILL.md) |
| 复盘争议、寻找共同盲点、形成综述 | [`$co-scientist-meta-review`](.agents/skills/co-scientist-meta-review/SKILL.md) |

[主入口与六个模块的关系图](docs/01-建设方案.md)展示了候选如何进入审查、比较、演化和复审。开放式发现默认先试两条互补路线，已有前提或反例可以直接核查。是否检索、深入、安排锦标赛或结束由当前问题决定。无需填写预算、轮数、角色配额或候选数量。正式比赛按[换序与计分规则](.agents/skills/co-scientist-ranking/references/tournament.md)复核。分数反映比较偏好，科学结论要看独立证据。

## 研究方法

设计思路受 Co-Scientist 启发。各项方法在包内独立说明，研究材料由当前课题决定。按[问题选择方法](docs/02-研究方法与边界.md)，可以从不同方向提出假设、核查决定性的前提，或针对新证据修订方案。判断一项观测能否区分两种解释时，参见[观测评审](.agents/skills/co-scientist-reflection/references/observation-review.md)。

近邻分析支持[分字段文字比较与可选向量](.agents/skills/co-scientist-proximity/references/graph.md)。脚本先找相似候选，研究者或智能体再检查机制、预测和检验条件。仅凭相似度不自动合并，也不把分数当作证据。

## 开发与验证

在开发仓库根目录使用 PowerShell。先运行离线验证，再用最近一次修改技能的提交时间打包。导出只包含已提交的技能文件，临时的换行选项仅影响这一条命令。

```powershell
python -m unittest discover -s tests
$stamp = git log -1 --format=%cI -- .agents/skills
git -c core.autocrlf=false archive --format=zip --mtime=$stamp --output=co-scientist-skills.zip HEAD:.agents/skills
```

[设计方案](docs/01-建设方案.md) · [方法与边界](docs/02-研究方法与边界.md) · [维护约定](docs/03-工程设计.md) · [试用与验收](docs/04-本地启动与验收.md) · [资料与证据](references/README.md)
