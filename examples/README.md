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
| 研究者补证与独立查证 | [检索问题](research-loop/question.txt)与[合成汇总表](research-loop/汇总.md)，另有[合成标定记录](research-loop/读数.md) | [逐轮核对](research-loop/README.md)分层推断、反例归属、原件复读和条件改变后的处理 |
| 直接向已安装的技能提问 | [复位后四轮首读](research-loop/pulse/观测.md)和[项目模拟器](research-loop/pulse/meter.py) | [一次试验怎样区分两种解释](research-loop/pulse/README.md)，遇到嵌套命令失败时怎样接手，如何核实自审范围 |
| 只有一次读数的预算 | [已校准两点与四种成本](research-loop/decision/README.md) | [复演一次交接](research-loop/decision/replay.py)，检查主持者为何放弃补查，选择能在测量误差下区分两式的条件 |
| 定向修订原稿 | 并行处理摘要的[计时表](research-loop/batches/study.json)与[研究者原稿](research-loop/batches/prior.json) | [保留的实际修订](research-loop/batches/README.md)怎样改变一项预测，元评审与演化各做了什么，为什么投票和留出成绩会分歧 |
| 扩大算力、对照和消融 | [两道合成问题与观测](scaling/design.json)，参试者只能看到其中一道题的公开输入 | [组件消融](scaling/README.md)检验不同预测、子代相对父代的误差、错误复发及独立留出表现 |
| 设计下一轮科研评估 | [六题评测方规程](research-evaluation/README.md)，尚未运行。只在隔离的评价环境使用 | [离线计分示例](research-evaluation/demo.json)区分取样与决策、初始知识与修订、反馈机会与同材料算力变化 |
| 用不同调用上限进行持续研究 | [仪表问题与六个留出输入](sensor/question.json)，仅合成数据 | [真实模型分阶段记录](sensor/README.md)，可复核两次裁决、子代复审、反馈与续研，再对照留出误差 |
| 挑选下一项观测 | 合成仪器的[已知读数](instrument/observed.csv)和[预留输入](instrument/heldout.csv) | [单项建议](instrument/report.md)为什么只需检查复位后的一个读数，详见[原始记录](instrument/README.md) |

各案例的命令从 Crux 根目录执行。按[研究方法与边界](../docs/02-研究方法与边界.md)判断一份材料可以支持什么结论，再用[验收说明](../docs/04-本地启动与验收.md)复算。
