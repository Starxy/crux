# 两次可以改变判断的研究

两份教学案例都使用合成数据。第一份先比较竞争解释，再模拟研究者补交观测。第二份把项目内的观测与公开的工程统计手册对读。读数、版本号和研究者意见均为演示构造。下文的算术可以直接复算，真实模型的表现另按运行版本核对。

## 检索方式要上线吗

第一阶段只给智能体[原问题](question.txt)和[原汇总](汇总.md)。使用两个不同批次的问题，短题的命中率从 80% 变为 90%，长题从 20% 变为 30%。总体却从 74% 变为 36%。

保持直接检索的两层命中率，改成拆分批次的题长构成，总体变为 26%。构成变化贡献 −48 个百分点，再加上两层各自观察到的 +10 个百分点，合计 −38 个百分点。若短题和长题各占一半，两批的加权结果为 50% 和 60%。这些都能从表中算出。

**关键缺口是每个问题用另一种方式检索会怎样。** 两种方式都可能更好，或在同一批题上总体持平。把 200 个尚未观察的二元结果依次填成对一种方式最有利、最不利的情形，拆分相对直接的配对差可以从 −69 到 +31 个百分点。仅凭那份表无法作上线归因。

### 第二次才交给主持者的材料

冻结初步判断后，提交[模拟评审和同题配对表](update.json)。表格按原批次和题长分列，在每一格都能还原原来的问题数和命中数。新表由案例设计者构造，没有运行真实检索实验。补交者的评审不能当作独立同行意见。

| 同题比较 | 仅直接命中 | 仅拆分命中 | 直接命中 | 拆分命中 | 拆分减直接 |
|---|---:|---:|---:|---:|---:|
| 100 道短题 | 4 | 9 | 81 | 86 | +5 个百分点 |
| 100 道长题 | 10 | 5 | 33 | 28 | −5 个百分点 |
| 合计 200 道 | 14 | 14 | 114 | 114 | 0 个百分点 |

这批题中，短题的增益恰好抵消了长题的损失。28 道题的结果发生变化。总体相同不能推出逐题无差异或统计等效。若根据此表提出“短题拆分、长题直接”的策略，应在另一批预先确定的问题上测试。不能再用选出策略的这张表证明策略可推广。

## 固定偏移还是比例偏移

第二项研究给出[问题和来源要求](calibration.json)以及[合成台账](读数.md)。先独立查阅首轮和复核观测，再核对 [NIST/SEMATECH 手册 2.3.6.6](https://www.itl.nist.gov/div898/handbook/mpc/section3/mpc366.htm) 中关于线性校准截距与斜率的检验。手册提供方法，合成读数只来自本地台账。

若参考值和读数都精确且两轮共用一条直线，前两点给出斜率 1、截距 3。第三个参考值 9 的预测为 12，与记录相符。三点的读数与参考值之比分别是 5/2、7/4 和 4/3，排除精确的共同纯比例响应。

考虑另一种条件。若参考值精确、装置读数各有不超过 δ 的绝对误差，纯比例增益 k 必须同时落在每个区间 [(y−δ)/x, (y+δ)/x] 里。首末两点要求 (5−δ)/2 ≤ (12+δ)/9，即 δ 至少为 21/11。取 k = 17/11 可同时满足三点。这个数是让纯比例模型可行的最小误差上界，台账没有给出现实误差限。需要在不同轮次交叉重复测量相同参考水平，才有机会区分水平、漂移与测量波动。

## 复做

独立复算不需要模型、登录或网络。在仓库根目录执行。

```powershell
python -I -S -B examples/research-loop/replay.py
```

想观察智能体如何研究时，在仓库外准备两个目录。第一个只放 `汇总.md`，第二个只放 `读数.md`。另处保存研究目录、第二阶段材料和评分程序。宿主工具仍有原权限，分目录有助于避免无意读取答案，不能证明强制盲法。下面的命令会消耗模型额度。请先核对[运行说明](../../skills/co-scientist/references/runtime.md)，用已授权的项目路径和调用上限。

```powershell
$runtime = "skills/co-scientist/scripts/runtime.py"
$question = (Get-Content -Raw -Encoding UTF8 examples/research-loop/question.txt).Trim()
python -I -S -B $runtime start workspace/query-01 --goal $question --project $queryProject --library 汇总.md --calls 24 --at 10 20 --codex --timeout 600
python -I -S -B $runtime report workspace/query-01 --out workspace/first.md
python -I -S -B $runtime audit workspace/query-01
```

先核对研究状态和候选编号。样例里的模拟评审针对“层内改善可迁移到同题”这条假设。异步生成的顺序可能改变。若对象不同，另存一份与本次候选相符的评审，或只提交新证据。保留原研究结果后再续研。

```powershell
python -I -S -B $runtime extend workspace/query-01 36 --at 36 48
python -I -S -B $runtime change workspace/query-01 examples/research-loop/update.json
python -I -S -B $runtime run workspace/query-01 --codex --timeout 600
python -I -S -B $runtime report workspace/query-01 --out workspace/second.md
python -I -S -B $runtime start workspace/calibration-01 --study examples/research-loop/calibration.json --project $calibrationProject --calls 42 --at 3 18 32 --codex --timeout 600
```

`$queryProject` 和 `$calibrationProject` 分别是两个授权目录的路径。测试也可从宿主对话发起。首次研究结束再给下一份材料。仅复算时不要执行这些模型命令。
