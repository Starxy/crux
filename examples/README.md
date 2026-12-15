# 科研案例

要单独试用某个工作流，先把表中的输入放到空白项目中。保留示例答案，等形成自己的判断后再核对。表中说明了哪些材料是教学模拟，哪些来自已发表的研究。

| 任务 | 先给智能体的材料 | 可以核对什么 |
|---|---|---|
| 课题设计与数据分析 | 检索系统的[四行汇总数](retrieval/summary.csv)，教学数据 | [总体和组内趋势](retrieval/README.md)为何相反，哪些结论需要[新的配对评测](retrieval/proposal.md) |
| 论文撰写与返修 | 同一份[汇总数据](retrieval/summary.csv) | [论文](retrieval/manuscript.md)和[审稿回复](retrieval/revision.md)是否把已经算出的结果与拟议评测分开 |
| 核查引文 | 展馆导览研究的[模拟原稿与三份摘录](citations/materials.md) | [改写后的 LaTeX 段落](citations/revised.tex)如何处理共用样本、指标和同期变化 |
| 核查配对及缺测 | 海报辨认的[模拟来稿](poster/brief.md)和[成绩](poster/scores.csv) | [摘要、回信与作者核对记录](poster/README.md)如何区分记录数、参与人数和配对人数 |
| 检查一个机制解释 | 长文档问答的[文献与研究问题](long-context/README.md)，含已有判断 | 对照[学术报告](long-context/report.md)与[简短讨论](long-context/short-prompts.md)，分开文献结果、复算值与尚未实施的检验 |
| 比较预测并在新证据下复审 | 合成黑箱的[已知读数](queue/observed.csv)和[留出输入](queue/heldout.csv) | 先保存预测，再查[留出答案](queue/revealed.csv)、[研究记录](queue/README.md)和[复审报告](queue/report.md) |
| 用不同调用上限进行持续研究 | [仪表问题与六个留出输入](sensor/question.json)，仅合成数据 | [同预算的真实模型对照](sensor/README.md)，可复核两次裁决、子代复审、反馈与续研，再对照留出误差 |
| 挑选下一项观测 | 合成仪器的[已知读数](instrument/observed.csv)和[预留输入](instrument/heldout.csv) | [单项建议](instrument/report.md)为什么只需检查复位后的一个读数，详见[原始记录](instrument/README.md) |

各案例的命令从 Crux 根目录执行。按[研究方法与边界](../docs/02-研究方法与边界.md)判断一份材料可以支持什么结论，再用[验收说明](../docs/04-本地启动与验收.md)复算。
