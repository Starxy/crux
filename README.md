<h1 align="center">
  <img src="docs/assets/crux-banner.svg" width="960" alt="Crux">
</h1>

<p align="center">
  <strong>数据支持什么结论？下一步该验证什么？</strong><br>
  Crux 让通用智能体持续探索假设、核查证据，并和你一起修订研究方案与论文。
</p>

<p align="center">
  <a href="#快速开始">快速开始</a> ·
  <a href="#科研工作流">3 套工作流</a> ·
  <a href="#技能目录">7 项技能</a> ·
  <a href="examples/README.md">案例库</a>
</p>

## 快速开始

准备好 Git 和 [Node.js 22.20+](https://nodejs.org/)，确认能读取本仓库后，在研究项目目录里运行以下命令。

```bash
npx skills add Starxy/crux
```

**单项分析可选 `co-scientist`。** 需要多轮假设研究时，安装[主入口和六个模块](workflows/co-scientist/README.md#开始使用)。按提示选择 Codex、Claude Code 或 Cursor。默认装到当前项目。[安装指南](docs/install.md)

### AI 只看抽血时间能预测病情吗？

```text
$co-scientist
我们用模型预测脓毒症患者的病情
是否会在未来 24 小时内恶化。

即使只保留抽血时间，隐藏化验结果，
模型仍然有不错的预测能力。

模型究竟学到了什么？
如何设计实验来验证你的解释？
```

### 衰老会在细胞之间传播吗？

```text
$co-scientist
我们观察血管组织切片时发现，
衰老细胞往往成片聚集，很少单独出现。

是衰老细胞加速了周围细胞的衰老，
还是同一处损伤让这些细胞一起衰老？

如何区分这两种解释？
```

[查看 Co-Scientist 的课题设计指南](skills/co-scientist/references/study-design.md)

## 科研工作流

每套工作流都说明要准备哪些材料、如何组合技能，以及怎样检查结果。

| 任务 | 可以这样问 |
| --- | --- |
| [课题设计](workflows/study-design/README.md) | 我只有两期汇总数据。请设计一次有对照的评测，写成[开题方案](examples/retrieval/proposal.md)。 |
| [假设研究](workflows/co-scientist/README.md) | 两种模型都准确预测了 30 个读数。只再测一次，[怎样区分它们](examples/instrument/report.md)？ |
| [论文返修](workflows/manuscript-revision/README.md) | 13 条记录就代表 13 个人吗？请核对原始数据，[修改摘要并回复审稿人](examples/poster/README.md)。 |

## 技能目录

这 7 项技能（Agent Skills）都能独立安装。完整的 [Co-Scientist 研究循环](workflows/co-scientist/README.md#主入口如何调用各模块)让多个任务并行提出、审查和比较假设。修订版重新参赛，评审意见传入后续任务。可加入新证据、暂停或从已有记录续研。

研究时可以指定本地资料库、外部文献和已接入的计算工具。主持者根据证据缺口、不同方向的进展和剩余资源选择下一步。补交材料后可以回查原判断，重审受影响的假设。证据还不足以选出一种解释时，可以[对照各自的预测，选择一次最有用的补测](examples/research-loop/decision/README.md)。

[运行与续研](skills/co-scientist/references/runtime.md) · [检索与查新](skills/co-scientist/references/sources.md) · [补交观测的案例](examples/research-loop/README.md) · [四组算力对照](examples/scaling/README.md) · [调度与验收](docs/05-Co-Scientist调度与验收.md)

| 技能 | 用途 |
| --- | --- |
| [co-scientist](skills/co-scientist/SKILL.md) | 设计课题、分派任务、记录判断和证据，接收研究者纠正并续研 |
| [co-scientist-generation](skills/co-scientist-generation/SKILL.md) | 提出不同解释，列出各自的预测和推翻条件 |
| [co-scientist-reflection](skills/co-scientist-reflection/SKILL.md) | 核对引文、寻找反例、审读稿件和回复审稿人 |
| [co-scientist-proximity](skills/co-scientist-proximity/SKILL.md) | 找出重复假设，辨别相似解释的预测差异 |
| [co-scientist-ranking](skills/co-scientist-ranking/SKILL.md) | 比较备选方案，判断哪项检验值得优先做 |
| [co-scientist-evolution](skills/co-scientist-evolution/SKILL.md) | 根据反例修订假设，保留旧版本和修订理由 |
| [co-scientist-meta-review](skills/co-scientist-meta-review/SKILL.md) | 梳理评审意见与分歧，撰写综述、研究报告和论文 |

<details>
<summary><strong>单项安装示例 · 核查论文引文</strong></summary>

在项目目录中运行以下命令，只安装负责证据核查与审稿的技能。

```bash
npx skills add Starxy/crux --skill co-scientist-reflection --agent codex
```

在 Codex 中附上[原稿与三份模拟摘录](examples/citations/materials.md)，用 `$技能名` 调用。

```text
$co-scientist-reflection
只用这三份摘录核对相关工作里的引用。
保留引用键，直接给我改好的 LaTeX 段落。
```

对照[改写示例](examples/citations/revised.tex)，看它是否识别出两份报告使用了同一批访客记录。

</details>

<details>
<summary><strong>查看目录或安装全部技能</strong></summary>

仅查看可安装的技能。

```bash
npx skills add Starxy/crux --list
```

为当前项目的 Codex 安装全部技能。

```bash
npx skills add Starxy/crux --skill "*" --agent codex
```

每套[科研工作流](#科研工作流)都附有对应的安装命令。手动复制与常见问题见[安装指南](docs/install.md)。

</details>

## 参与贡献

Crux 目前收录了 [Co-Scientist](workflows/co-scientist/README.md) 的独立实现。欢迎用现有技能组合新的工作流，也欢迎引入 Scientist-Two 等其他科研智能体的方法。请附上示例输入、预期结果和复核方法。

- [添加技能与工作流](docs/03-工程设计.md) · [本地检查与验收](docs/04-本地启动与验收.md)
- [工作流设计](docs/01-建设方案.md) · [研究方法与边界](docs/02-研究方法与边界.md) · [资料来源](references/README.md)
