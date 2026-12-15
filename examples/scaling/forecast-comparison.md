# 没有组首时还能检验什么

真实模型的团队记录，只用每次研究最后保存的合格版本。下表为事后重算，未打开留出答案，不参与预定评分。单助手每次只交一份当前方案，未列入表中。

| 题目、重复和条件 | 状态 | 合格版本 | 不同预测序列 | 共同预测 | 区分最多预测对的条件 | 可区分对数 / 总对数 |
|---|---|---:|---:|---|---|---:|
| sequence-1-full | complete | 2 | 2 | Q2 = 14，Q5 = 16 | Q1、Q3、Q4、Q6 | 1 / 1 |
| sequence-1-no-evolution | complete | 3 | 3 | Q2 = 14，Q4 = 9 | Q6 | 3 / 3 |
| sequence-1-no-meta | complete | 3 | 3 | Q2 = 14 | Q5、Q6 | 3 / 3 |
| sequence-2-no-evolution | complete | 3 | 2 | Q4 = 9，Q5 = 16，Q6 = 19 | Q1、Q2、Q3 | 1 / 1 |
| sequence-2-no-meta | complete | 3 | 2 | Q2 = 14，Q5 = 16 | Q1、Q3、Q4、Q6 | 1 / 1 |
| sequence-2-full | complete | 3 | 3 | Q2 = 14，Q5 = 16 | Q3 | 3 / 3 |
| mixture-1-no-evolution | complete | 3 | 3 | Q3 = 6，Q4 = 10 | Q5 | 3 / 3 |
| mixture-1-no-meta | complete | 4 | 3 | 无 | Q5 | 3 / 3 |
| mixture-1-full | complete | 3 | 2 | Q1 = 6，Q2 = 10，Q3 = 6，Q4 = 10 | Q5、Q6 | 1 / 1 |
| mixture-2-no-meta | complete | 4 | 3 | Q1 = 6.0，Q2 = 10.0，Q3 = 6.0，Q4 = 10.0 | Q5 | 3 / 3 |
| mixture-2-full | complete | 3 | 2 | Q1 = 6.0，Q2 = 10.0，Q5 = 10.0，Q6 = 7.0 | Q3、Q4 | 1 / 1 |
| mixture-2-no-evolution | needs_resolution | — | — | — | — | — |

数值相同的整套预测只计一次，保留各个机制。每个条件下逐对比较这些序列的预测值，列出不同值对应的对数最多的全部条件。横线表示未形成可比的预测对。各题的条件编号分别对应各自题面。

差值实际能否检出还取决于单位、测量分辨率、误差和成本。这张表不判断机制优劣，也不能代替独立观测。封存条件只能按原方案揭晓。
