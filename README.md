# Crux · 本地 Co-Scientist

Crux 只做一件事，围绕研究者提出的问题，生成、审查、比较和演化可检验的假设，给出带有证据边界的研究综述。研究者可以提交自己的假设，或选取已有候选、附上意见，再开始一次探索。研究者负责最终判断和实验验证。

这是依据 [Co-Scientist 的 Nature 论文](https://www.nature.com/articles/s41586-026-10644-y)和补充材料编写的本地实现。默认后端 Fake 只演示控制流程。在线后端使用本机 Codex CLI，必须显式选择。尚未验证其科研效果能否达到论文水平。

## 从一次离线探索开始

需要 Python 3.12+ 和 uv。首次在新环境运行 `uv sync --locked` 会安装项目及锁定依赖。已同步的环境直接执行以下 PowerShell 命令，无需模型账号、PDF 或网络。

```powershell
$ex = "examples/co-scientist"
$goal = "$ex/research-goal.md"
$ev = "$ex/evidence.json"
$work = "workspace/demo-$([guid]::NewGuid().ToString('N'))"
uv run --no-sync crux check $goal --evidence $ev
uv run --no-sync crux ideate $goal --evidence $ev --workspace $work
$run = (Get-ChildItem "$work/projects/pilot/runs" -Directory)[0].FullName
Get-Content "$run/report.md" -Encoding utf8
uv run --no-sync crux verify $run
uv run --no-sync crux replay $run
```

默认的离线样例演示 4 个初始候选、1 个演化子版本、4 场比较和 1 场多轮辩论。运行完成只表示程序执行完毕。没有合格候选时，报告会列出审查意见和证据缺口。

| 看什么 | 打开运行目录下的文件 |
|---|---|
| 优先方向、区分检验、反证条件 | `report.md`、`overview.json` |
| 研究目标、资源边界与评价标准 | `run.json`、`research-plan.json` |
| 候选来自哪里，为什么通过或未通过 | `hypotheses/`、`reviews/`、`decisions/`、`summary.json` |
| 比较顺序、相似性、辩论及分数 | `schedule/`、`graph/`、`debates/`、`matches/` |
| 下一轮如何分配资源和使用反馈 | `memory/`、`feedback/` |
| 请求、响应、失败、用量与完整性 | `tasks/`、`events.jsonl`、`manifest.json` |

## 研究者如何参与

- 写一份 UTF-8 [研究目标](templates/research-goal.md)，可用 `--context` 增补约束。用 `--evidence` 提供[证据摘记](examples/co-scientist/evidence.json)或经过核查的文献目录。用 `--library` 检索已筛选的正文。见[文献检索](docs/10-文献检索与证据核查.md)。
- 用 `--scientist` 提交[约束、评价偏好、意见或自拟假设](examples/co-scientist/scientist.json)。人工候选和生成候选接受相同的审查。设置 `"require_novelty": true` 时，新颖性证据不足的候选不能晋级。
- 用 `steer` 在已完成或已暂停的探索中引入[新目标与反馈](examples/co-scientist/feedback.json)。`refined_goal` 会替换研究目标正文，请在新目标中保留仍然适用的限制。单独提交的约束、评价偏好及一般反馈会保留。已有综述提供探索线索。只有被点名评议的旧候选和本次新提交的假设会作为种子重新审查，重新计分。新运行使用相同预算配置，若原先绑定共享预算则继续占用该余额。

```powershell
uv run --no-sync crux steer $run "$ex/feedback.json"
uv run --no-sync crux ideate $goal --evidence $ev --scientist "$ex/scientist.json" --config templates/workflow-config.json --workspace $work
```

## 范围与运行边界

默认最多 20 次模型尝试、2 个并发任务、900 秒。详见[调度、证据和恢复](docs/03-工程设计.md)。使用 `--backend codex` 会发送问题、约束、证据、选中的文献片段和任务所需的中间结果，消耗账号额度。只使用已获授权的材料。模型不能直接运行 Shell、查网或启动实验。文献工具只有显式指定 `--online` 才联网。

本次重构移除了实验协议冻结、数值实验执行、写稿与模拟审稿，以及旧版独立工作流。旧运行目录不迁移，不支持用新版本续跑。请直接保留原始记录。

可用 `uv run --no-sync crux baseline $run` 为一次已完成的探索运行单智能体对照。它读取同一份初始材料，按原探索的实际调用次数迭代自己的草稿，仍受单次运行上限约束。详见[验收与比较](docs/04-本地启动与验收.md)。

[架构](docs/01-建设方案.md) · [论文对照与差距](docs/02-论文机制与复现要点.md) · [运行与验收](docs/04-本地启动与验收.md) · [实测记录](VERIFICATION.md) · [原始资料](references/README.md)
