<h1 align="center">
  <img src="docs/assets/crux-banner.svg" width="960" alt="Crux">
</h1>

<p align="center">
  <strong>同一个现象有几种解释，下一次实验该怎么做？</strong><br>
  Crux 把 Co-Scientist 带到你的研究项目中，帮助你提出竞争假设、核查证据，并用新观测修订判断。
</p>

<p align="center">
  <a href="#快速开始">快速开始</a> ·
  <a href="#科研工作流">科研工作流</a> ·
  <a href="#如何持续研究">如何持续研究</a> ·
  <a href="examples/README.md">案例库</a> ·
  <a href="docs/install.md">安装指南</a>
</p>

## 快速开始

在研究项目目录中运行以下命令，为 Codex 安装整套 Co-Scientist。需要 Git 和 [Node.js 22.20+](https://nodejs.org/)。

```bash
npx skills add Starxy/crux --skill co-scientist "co-scientist-*" --agent codex
```

安装后，向 **`$co-scientist`** 提出研究问题。主入口负责选择和调度六个模块。使用 Claude Code、Cursor 或本地源码时，见[其他安装方式](docs/install.md)。

### AI 只看抽血时间就能预测病情吗？

```text
$co-scientist
我们训练了一个模型，预测脓毒症患者的病情是否会在未来 24 小时内恶化。
即使隐藏全部化验结果，只保留抽血时间，模型仍然有不错的预测能力。

模型可能学到了什么？怎样设计实验来区分这些解释？
```

### 衰老会在细胞之间传播吗？

```text
$co-scientist
我们观察血管组织切片时发现，衰老细胞往往成片聚集，很少单独出现。

是衰老细胞加速了周围细胞的衰老，还是同一处损伤让这些细胞一起衰老？
如果只能再做一次观测，什么结果最能区分这两种解释？
```

## 科研工作流

| 你手上有什么 | 可以请 Co-Scientist 做什么 | 工作流 |
| --- | --- | --- |
| 研究方向、文献或初步数据 | 把问题收窄到一个可验证的主张，确定对照、关键测量和判据 | [课题设计](workflows/study-design/README.md) |
| 一个反常现象，或几种都说得通的解释 | 并列各自的预测，寻找反例，选出最能区分机制的下一项检验 | [假设研究](workflows/co-scientist/README.md) |
| 原稿、数据和审稿意见 | 核对每项结论的依据，修改正文，逐条回复审稿人 | [论文写作与返修](workflows/manuscript-revision/README.md) |

三种工作流共用同一个入口。只需要核对一条引用或改写一段摘要时，注明材料范围和交付格式即可。

## 如何持续研究

让 Co-Scientist 保留研究记录，就能在拿到新数据后接着上一次的判断往下做。

```text
$co-scientist
接着上次的研究。这次补测的数据在 follow-up.csv，测量误差为 ±0.5。
请逐项对照上次保存的预测。哪些解释需要撤回，哪些还无法区分？
保留原版，写清每处修改的证据和下一次最值得做的检验。
```

主持者把问题、证据和评价标准传给需要的模块。修订后的假设保留与原版的关系，重新接受审查。多种解释仍与数据相容时，研究记录会保留分歧和各自的改判条件。

<details>
<summary><strong>查看主入口与六个模块的分工</strong></summary>

| 角色 | 负责的判断 |
| --- | --- |
| [主持 · Supervisor](skills/co-scientist/SKILL.md) | 当前最值得查什么？何时并行探索、等待新证据或结束？ |
| [生成 · Generation](skills/co-scientist-generation/SKILL.md) | 哪些不同机制都能解释当前现象？ |
| [审查 · Reflection](skills/co-scientist-reflection/SKILL.md) | 关键前提有证据吗？哪些反例会推翻它？ |
| [近邻 · Proximity](skills/co-scientist-proximity/SKILL.md) | 两种说法只是换了措辞，还是能给出不同预测？ |
| [比较 · Ranking](skills/co-scientist-ranking/SKILL.md) | 在共同标准下能否分出优先级？证据不足时应保留哪些分歧？ |
| [演化 · Evolution](skills/co-scientist-evolution/SKILL.md) | 如何回应反例？修订后哪些预测发生了变化？ |
| [元评审 · Meta-review](skills/co-scientist-meta-review/SKILL.md) | 不同评审反复指出了什么问题？下一轮应该怎样检查？ |

[架构与模块交接](workflows/co-scientist/README.md#主入口如何调用各模块) · [研究方法与证据边界](docs/02-研究方法与边界.md)

</details>

**运行条件**　持续调度需要 Python 3.10+ 和 SQLite。自动执行使用已登录的 Codex CLI，会消耗模型额度。启动前明确可访问的材料、工具和调用预算。进度、证据与旧版本保存在研究目录中。

[启动、暂停与续研](skills/co-scientist/references/runtime.md) · [接入文献与本地资料](skills/co-scientist/references/sources.md) · [检查安装](docs/install.md#确认安装结果)

## 项目与贡献

Crux 以 Agent Skills 实现 [Co-Scientist](workflows/co-scientist/README.md) 的研究方法。欢迎贡献可复核的研究案例、工作流和方法改进。请附上可公开的输入材料、预期判断和验证方式。

[工作流设计](docs/01-建设方案.md) · [开发约定](docs/03-工程设计.md) · [本地验收](docs/04-本地启动与验收.md) · [参考资料](references/README.md)
