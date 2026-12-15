# 多问题、等上限的算力与模块对照

这组实验分别问四个问题。多角色能否增加有用且不同的预测，子代能否超过父代，反馈后同向错误是否复发，额外调用能否降低留出误差。[预定设计](protocol.md)区分了实际推荐、事后最优、覆盖与未完成。先看每组如何产生答案，再解读数字。

## 本次跑的是离线验收

[固定拟合器](fit.py)只读取题面的已知行，在格点上按训练误差选系数。它按事先给定的次序尝试三类函数，第三类包含生成机制。单助手从第三次起可以选到该函数。团队先评审和比较前两种，再通过演化或扩展得到第三种。其余回答按测试脚本产生，绝无真实的模型评审或人工打分。

两题各重复两次，输入相同，确定性结果相同。共 16 条轨迹、336 次外层派发、48 行评价记录。离线任务没有模型 token 回执。第 6 次团队尚无可比排名。末档沿用已完成报告，团队三种条件分别用 21、21、20 次，单助手用满 22 次。末档若只保留恰好到达第 22 次的组间配对，可用配对为 0。

| 已选方案的留出 MAE，越低越好 | 第 10 次的完整组、去演化组、去反馈组 | 第 10 次的单助手 | 22 次上限的四组 |
|---|---:|---:|---:|
| 输入顺序 | 2.50 | 0 | 0 |
| 样本构成 | 1.83 | 0 | 0 |

完整组 4 个子代均比父项误差低，增量类别均待判。去演化组通过另一生成任务得到同样结果。完整组后续提案收到了反馈，去反馈组没有。两组的同向超差都为 0 / 26，分母是按题、重复、情形和方向计数的早期错误。各组末档均只有一种合格方向特征。固定枚举顺序足以解释这些结果。它们检查了方案选择、归因和评分逻辑，无法验证通用模型的科学创新、演化优势或元评审收益。[旧仪表任务](../sensor/README.md)另有真实模型记录。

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
- 经授权运行真实矩阵时，在第一条命令换一个目录，加 `--codex --model 已获准的模型名 --max-calls 352`。可选 `--profile 名称`，在 Windows 上可按[宿主诊断](../../skills/co-scientist/references/runtime.md)加 `--prefer-mxc`。同一矩阵内固定模型请求和配置。每次派发以相同工具权限在只含题面的独立临时项目中工作，超时设为 600 秒，避免中间文件泄露先前答案。宿主可能保留会话，工具与嵌套调用不在外层上限内。工作目录分开不能防止越界访问，应用时另行检查盲法、权限和实际费用。
- 进程中断时先查已有账本。确认失联后才能用主入口的 `recover` 标记。相同命令加 `--resume` 只启动从未开始的条件，已有失败不会自动重试。保留状态和未达到的档位。若无法确认在途请求，暂不评分。

## 从完整记录复算

[归档工具](recording.py)从每个指定条件读出已结清的调用、原始回答、检查点、讨论和用量。读取时重新核对条件、状态、版本和账本，沿用原有评分规则。归档不含可领取任务的票据，无法用于续跑。它仍含题面、工具计数和完整模型回答，对外提供前须核查材料范围和隐私。存档校验可以发现内容不一致，不能独立证明记录来源。

```powershell
python -I -S -B examples/scaling/recording.py workspace/trial-01 workspace/trial-01.json.gz
python -I -S -B examples/scaling/measure.py workspace/trial-01.json.gz --out workspace/recomputed.json
python -I -S -B examples/scaling/reviewers.py prepare workspace/trial-01.json.gz workspace/review-02
```

没有开始的条件不能打包作完整矩阵。已开始但未完成的条件保留原状态、失败和缺测。在复核时，须将完成度与有参考价值的结果分开看待。
