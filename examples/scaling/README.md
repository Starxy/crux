# 用留出读数检验科研假设

给出九条观测，让 Co-Scientist 提出竞争解释，并对六种未见条件作出预测。第一题考察脉冲顺序和叠加，第二题考察两群体的样本构成。每题重复两次，在相同调用上限下比较完整系统、去演化和去元评审反馈。两项消融每次只改变一个配置。

[题面与观测](design.json) · [评分规则](protocol.md) · [预留答案](outcomes.json) · [校验清单](lock.json)

## 真实模型的结果

[评分表](real-results.md)可以从[实验存档](real-v1.json.gz)重建。表中“未选出”表示当时缺少覆盖所有合格候选的排名，或推荐无效。“缺测”表示该次研究没有到达要求的档位。事后最佳误差不能替代当时的推荐。

两道题和评分规则于 `aa82772` 固定，参试代码取自 `78a35f5` 的独立副本。2026 年 12 月 15 日至 16 日，在 Windows Codex CLI 0.174.0 请求 `gpt-6.3-astra` 和 `--prefer-mxc`，未独立核实服务端路由。所有条件的题面、工具权限、超时和任务上限相同，实际用量不同。

现有存档选取上述三种配置的全部 12 条原始轨迹，包括合并题第二轮去演化组第一项返回 `Codex task error` 的中断记录。没有回执，未补跑。每条记录的配置、任务、结果、时间和事件链原样保留。归档清单按原顺序列出这批记录，用 `source_manifest` 保存运行时的清单摘要。[校验清单](lock.json)另列归档清单和全部记录的摘要。原始调用不能按现行文件重新签发。

```bash
python -I -S -B examples/scaling/measure.py examples/scaling/real-v1.json.gz --out workspace/scores-v1.json
python -I -S -B examples/scaling/readout.py examples/scaling/real-v1.json.gz
```

### 没有组首时的下一项检验

[预测分歧表](forecast-comparison.md)由 [brief.py](brief.py) 在研究结束后重建。只用仍具备比较资格的候选，不读留出答案。按完整数值预测去重后，逐项比较多少对给出不同数值。该分析不改变原始排名或预定评分，原任务也没有收到这些结论。

例如输入顺序题第二次完整组，在第三个条件 `a=3, b=3` 上分别预测 18、16、14。若能独立测量且精度足够，就能一次区分三套预测。测量成本与误差仍须另行检查。

```bash
python -I -S -B examples/scaling/brief.py examples/scaling/real-v1.json.gz
python -I -S -B examples/scaling/brief.py examples/scaling/real-v1.json.gz --trial sequence-1-full --out workspace/sequence-brief.md
```

## 单独的离线验收

[拟合程序](fit.py)只用已知观测，在预设函数和系数范围内找误差最小的方案。其余评议使用固定回答。它可以检验调度、恢复、匿名化和评分。重复运行不能代替真实模型试用。去演化组仍可通过扩展生成新解释。去元评审反馈组保留最终报告、逐条审查和辩论，关闭共性反馈、阶段综述及其回流。

## 复做和检查

在仓库根目录使用 Python 3.10+ 标准库，选择尚不存在的输出目录。默认不调用模型。题目与档位在 [design.json](design.json)。执行器不导入评分器。只在评分时核查[留出值](outcomes.json)与生成规则，按 [lock.json](lock.json) 校验文件内容。

```powershell
python -I -S -B examples/scaling/matrix.py workspace/trial-01
python -I -S -B examples/scaling/measure.py workspace/trial-01 --out workspace/scores-01.json
python -I -S -B examples/scaling/readout.py workspace/trial-01 --out workspace/tables-01.md
python -I -S -B examples/scaling/reviewers.py prepare workspace/trial-01 workspace/review-01
```

- 每次运行保存一份 `manifest.json` 和每个条件的 SQLite 账本。复算前核对题面、配置、回执、检查点、两张票和反馈。结果文件的 `outcomes` 记录原值和用量，`comparisons` 记录各对差值、分母、均值、方向和是否只用恰达档位的版本。
- [制表脚本](readout.py)直接从核对后的轨迹或压缩存档重新评分。每次运行的总消耗取末档记录，不能把三个累计档位相加。对照同时列出允许提前交付与只算恰达档位的结果。没有合格推荐与没到达档位分列。未报告的用量不按零估算。
- 人工复核前检查 `review/` 中原文是否仍有可识别的身份线索，`private.json` 由组织者保管。评审者填写 `response-template.json` 的副本，无冲突填 `none`，不评分的条目从数组移除。用 `python -I -S -B examples/scaling/reviewers.py link workspace/review-01 答复文件.json --out workspace/ratings-01.json` 对应原始版本。可传多份答复。回执的独立性来自声明，无法自动认证身份。该工具不会对外发送材料。
- 经授权运行真实矩阵时，在第一条命令换一个目录，加 `--codex --model 已获准的模型名 --max-calls 264`。可选 `--profile 名称`，在 Windows 上可按[宿主诊断](../../skills/co-scientist/references/runtime.md)加 `--prefer-mxc`。同一矩阵内固定模型请求和配置。每次派发以相同工具权限在只含题面的独立临时项目中工作，超时设为 600 秒，避免中间文件泄露先前答案。宿主可能保留会话，工具与嵌套调用不在外层上限内。工作目录分开不能防止越界访问，应用时另行检查盲法、权限和实际费用。
- 进程中断时先查已有账本。确认失联后才能用主入口的 `recover` 标记。相同命令加 `--resume` 只启动从未开始的条件，已有失败不会自动重试。保留状态和未达到的档位。若无法确认在途请求，暂不评分。

## 从完整记录复算

[归档工具](recording.py)从每个指定条件读出已结清的调用、原始回答、检查点、讨论和用量。读取时重新核对条件、状态、版本和账本，沿用原有评分规则。归档不含可领取任务的票据，无法用于续跑。它仍含题面、工具计数和完整模型回答，对外提供前须核查材料范围和隐私。存档校验可以发现内容不一致，不能独立证明记录来源。

```powershell
python -I -S -B examples/scaling/recording.py workspace/trial-01 workspace/trial-01.json.gz
python -I -S -B examples/scaling/measure.py workspace/trial-01.json.gz --out workspace/recomputed.json
python -I -S -B examples/scaling/reviewers.py prepare workspace/trial-01.json.gz workspace/review-02
```

没有开始的条件不能打包作完整矩阵。已开始但未完成的条件保留原状态、失败和缺测。在复核时，须将完成度与有参考价值的结果分开看待。
