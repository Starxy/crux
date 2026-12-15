# 按研究者要求修订既有方案

这是用来检查修订路径的合成案例，独立于[四组对照](../../scaling/protocol.md)。出题者已知答案，主动要求修订，因此只能考察在这样一份请求下系统怎样处理原稿、异议与新预测。

运行前固定[研究问题与计时表](study.json)、[研究者草案](prior.json)、[留出规则与评分](holdout.json)。参与者只收到前两项。第三项放在工作目录之外，待完成后由评分程序读取。用户可以通过宿主正常使用工具，分开存放不能证明严格盲法。

研究者直接交付一份有预测的完整提案。先 `init`，在首次发出任务前，用 `change` 登记草案，随后由主持者决定方案、方法和下一步。研究者没有指定获胜者、父项或修订公式。使用两席并发、32 次外层调用上限，在第 10、22 次和结束时记录快照。研究期间不改题、不补充材料、不追加预算、不重抽。若未派出演化、未获准比较、出现失败或预测变差，按实际情况保留。

### 判定

对每个版本计算六项留出预测的平均绝对误差，子代与最准确父项配对。另以第一份草案为参考。相同预测不代表相同机制。对照计划、评审、反馈和先前候选，查明核心机制最早出现的位置。不能用创建子代或赢得辩论代替外部改善，也不能从一项案例推出总体优势。


### 复做

在仓库之外的空项目中只放 `study.json` 与 `prior.json`。用 `$project` 指代这个项目，用未使用过的路径保存研究记录。下列 `run` 会消耗模型配额，需先获准。没有模型时可以只运行最后一条命令并省略末尾的文件参数，核对原稿与留出值。

```powershell
$runtime = "skills/co-scientist/scripts/runtime.py"
python -I -S -B $runtime init workspace/revision-01 --project $project --study "$project/study.json" --model gpt-6.3-astra --calls 32 --at 10 22 --workers 2
python -I -S -B $runtime change workspace/revision-01 "$project/prior.json"
python -I -S -B $runtime run workspace/revision-01 --codex --timeout 600
python -I -S -B $runtime export workspace/revision-01 --out workspace/revision-01.json
python -I -S -B examples/research-loop/batches/score.py workspace/revision-01.json
```

这里给出的模型名取自本次测试的请求。其他环境选择实际获准的模型并另记配置。本次在 Windows 初始命令上另用 `--prefer-mxc`。留出评分脚本先复算两种机制是否都满足已知观测，再检查六个编号与数字。输出中 `delta` 指相对于最准确父项的误差差值，`against_draft` 指相对于研究者原稿的差值。负值才是改善。
