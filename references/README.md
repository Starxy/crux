# 资料与证据

Crux 按研究目标组织方法、案例和验证记录。研究材料由当前课题决定。运行时只使用同一版本的 [Co-Scientist 套件](../skills/)，不依赖此资料索引或预置文献。

## 研究资料从哪里来

- **研究者提供的材料**。保留版本、文件与位置，注明哪些内容是观测、解释或计划。未公开的题目、稿件和数据按授权范围使用。
- **检索所得的证据**。引用实际读到的部分，标明作者、年份、版本和支持该论断的图表或章节。摘要、转述和原始数据分别标注。查不到的主张留作待核。
- **计算与模拟**。标明数据范围、输入、复算方法和限制，区分合成数据、真实观测和拟议实验。相同数据的多次分析应能追溯到共同来源。

[核查一条论断](../skills/co-scientist-reflection/references/evidence.md)给出核引方法。[长文档问答报告](../examples/long-context/report.md)展示如何在文中定位读到的原表，并将复算指标与作者报告的指标分开。

## 仓库组织的参考

| 参考仓库 | Crux 采用的组织方式 |
|---|---|
| [Anthropic Skills](https://github.com/anthropics/skills) | 可安装的技能集中在 `skills/`，同一批技能可按用途组合 |
| [OpenAI Skills](https://github.com/openai/skills) | 将技能目录与使用、贡献说明分开。这里参考它的目录组织，安装与验证按本项目实际采用的工具说明 |
| [Starxy Skills](https://github.com/Starxy/skills) | 在首页列出名称、用途和按名安装的命令，区分发布源与仓库内的安装目录 |
| [Cursor pstack](https://github.com/cursor/plugins/tree/main/pstack) | 从一个具体工作流出发介绍入口、配套技能与用法。Crux 在 [workflows/](../workflows/) 中维护这些说明 |

按 [Agent Skills 格式](https://agentskills.io/specification)编写各项技能，按 [Skills CLI 的发现规则](https://github.com/vercel-labs/skills/blob/main/docs/creating-skills.md#skill-discovery)和[命令说明](https://github.com/vercel-labs/skills/blob/main/docs/commands.md#skills-add)验证安装。上述仓库是组织方式的参考，技能说明和研究案例由 Crux 独立编写。

## 科研方法与历史

[Co-Scientist](../workflows/co-scientist/README.md) 借鉴了围绕同一科学问题生成、质疑、比较和修订假设的思路。具体的近邻计算、换序计票和计分参数是 Crux 的实现选择。方法边界和实际效果分别见[研究方法](../docs/02-研究方法与边界.md)与[试用记录](../workflows/co-scientist/validation.md)。

第三方项目、下载的资料和私有研究记录留在各自获准的位置，不放入分发包。旧版的文献摘录、署名、许可和校验记录可在历史提交 `b3fde15` 查阅。旧版试用只说明当时发生的事情，当前能力以[验收记录](../docs/04-本地启动与验收.md)为准。
