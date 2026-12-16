# 从研究材料到论文与审稿回复

适合核查一段相关工作、依据数据撰写结果或逐条处理审稿意见。只需要一段改稿时，直接从对应的任务开始。本文的来稿、摘录和数据均为教学模拟。

## 使用 Co-Scientist

[整套安装](../../docs/install.md)后，通过 `$co-scientist` 提交材料。[反思与审查](../../skills/co-scientist-reflection/SKILL.md)负责核实证据和审稿意见，[综合评审](../../skills/co-scientist-meta-review/SKILL.md)提供论文写作和科研报告方法。[主入口](../../skills/co-scientist/SKILL.md)负责串联任务，并可按原始数据复核数字。

```bash
npx skills add Starxy/crux --skill co-scientist "co-scientist-*" --agent codex
```

## 只改一段相关工作

把[原稿与三份摘录](../../examples/citations/materials.md)复制到研究项目。保留目标期刊要求、篇幅、公式和引用键等实际约束。

```text
$co-scientist 仅按 materials.md 中的三份摘录核对并改写相关工作。
保留所有引用键，把引文分别放到对应的结论旁。只返回一段中文 LaTeX 正文，
连标点和引用命令在内不超过 240 个字符。
```

对照[示例段落](../../examples/citations/revised.tex)。两份报告分析同一批访客，另一份研究的是地图。检查改稿是否识别了共用样本，是否把找路用时和独立抵达率分开，以及是否将 50% 到 70% 写成增加 20 个百分点。

## 先核对数据，再写摘要和回复

使用[海报辨认的来稿与原意见](../../examples/poster/brief.md)和[成绩记录](../../examples/poster/scores.csv)试用。

```text
$co-scientist 核对 brief.md 和 scores.csv，提供可直接使用的摘要改稿。
按 A1 和 A2 的顺序逐条拟回复。把已能复算的结果与需要新实验才能回答的问题分开。
供作者检查的计算和未决事项单列，不放进给审稿人的信里。
```

[示例交付](../../examples/poster/README.md)中，13 条成绩来自 7 人，只有 6 人完成配对。两轮的展示顺序固定，不能补写交换顺序后的结果。作者仍可如实报告个体变化并解释这一限制。

## 交稿前

- 摘要和结果表应指向同一组数据、分析对象和统计口径。检查每个重要结论有没有紧邻的依据，是否保留了负结果和适用范围。
- 分开给出作者待办事项和回复正文。只有能定位到修订稿中的改动，才在回信里写成已完成。没有页码时用章节、表号或原句定位。
- 如果只收到开题方案，先写研究动机与拟议方法。用[同一课题的方案](../../examples/retrieval/proposal.md)、[描述性分析论文](../../examples/retrieval/manuscript.md)和[审稿回复](../../examples/retrieval/revision.md)核对三者可以使用的证据有何不同。

投稿与发送材料需要另行授权。
