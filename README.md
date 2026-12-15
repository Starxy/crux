# Co-Scientist Skills

输入一个现象、一条假设或一组相互矛盾的证据。主 Skill 选择合适的科研方法，提出竞争解释，寻找能推翻它们的观察，给出下一步检验。你可以中途补充证据、否定前提或只调用某一项能力。

```text
$co-scientist 新检索器上线后总体命中率升了，两个组却各自下降。
上线前甲组 90/100、乙组 450/900，上线后甲组 720/900、乙组 40/100。
帮我解释这个现象，区分可计算的事实和待验证的原因，建议明天先做哪项检查。
```

## 看一次实际研究

- [黑箱预测与强单助手对照](examples/queue/README.md)。两组都准确预测了事先隐藏的 27 条读数。新增的一条反例排除了两个模型，让原本需要 9 步的检验缩短到 3 步。可以查看原票，复算近邻图、排名和最短检验。
- [长文档问答的文献试用](examples/long-context/README.md)。从两篇论文出发，检查“中间位置答对更多”能否说明位置偏差减轻。研究者只能取得文字回答时，保留旧假设，另设计可执行的检验。
- [早期的仪器案例](examples/instrument/README.md)。五个解释都能拟合已有观测，怎样只用复位后的一个读数区分剩余两个？

## 带到其他项目

**Crux 只用于开发。** 交付物是[七个同级技能目录](.agents/skills/)，包含全部指引、原文提示、笔记示例、近邻图与赛表算例、两个可选计算脚本。无需安装 Crux、配置模型接口或启动服务。通用智能体沿用宿主提供的工具和权限。Elo 是按成对比较结果更新的相对评分。计算 Elo 或近邻图时只用 Python 3 标准库，无须安装第三方包。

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

## 随包的论文方法

[论文方法索引](docs/02-论文机制与复现要点.md)列出 8 段详细提示和 10 条短提示，保存在各模块自己的 `references/paper/` 中。选择方法后才读对应原文。四条生成路线、六种审查、[观测五分类](.agents/skills/co-scientist-reflection/references/observation-review.md)和六种演化策略均可单独调用。论文示例的轮数和取样数只用于对应方法。

近邻分析支持[分字段文字比较与可选向量](.agents/skills/co-scientist-proximity/references/graph.md)。脚本先找相似候选，研究者或智能体再检查机制、预测和检验条件。仅凭相似度不自动合并，也不把分数当作证据。

## 开发与验证

在开发仓库根目录使用 PowerShell。先运行离线验证，再用最近一次修改技能的提交时间打包。导出只包含已提交的技能文件，临时的换行选项仅影响这一条命令。

```powershell
python -m unittest discover -s tests
$stamp = git log -1 --format=%cI -- .agents/skills
git -c core.autocrlf=false archive --format=zip --mtime=$stamp --output=co-scientist-skills.zip HEAD:.agents/skills
```

[设计方案](docs/01-建设方案.md) · [论文对照](docs/02-论文机制与复现要点.md) · [维护约定](docs/03-工程设计.md) · [试用与验收](docs/04-本地启动与验收.md) · [论文依据](references/README.md)
