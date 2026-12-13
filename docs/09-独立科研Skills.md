# 独立科研 Skills

每项方法只有一个可移植的 `SKILL.md`。可以交给能读取 Markdown 的智能体，也可以显式启用 Crux 的内置方法。各项都来自[本仓库](../src/crux/skills/)，设计取舍见[上游走查](../references/research-skills-review.md)。执行下列命令不会安装技能、修改全局配置、联网或发送模型请求。

| 方法 | 输入与产物 |
|---|---|
| [crux-review](../src/crux/skills/crux-review/SKILL.md) | 目标和材料 → 综合或分角色的审查意见 |
| [crux-hypothesize](../src/crux/skills/crux-hypothesize/SKILL.md) | 问题、边界和证据 → 可区分的候选及证伪条件 |
| [crux-compare](../src/crux/skills/crux-compare/SKILL.md) | 匿名候选对 → 选择、理由和不确定性 |
| [crux-revise](../src/crux/skills/crux-revise/SKILL.md) | 父假设及反馈 → 可复审的新版本 |
| [crux-literature](../src/crux/skills/crux-literature/SKILL.md) | 研究问题 → 检索策略、来源、筛选与覆盖缺口 |
| [crux-evidence](../src/crux/skills/crux-evidence/SKILL.md) | 主张与原文 → 逐条定位、支持程度和反证 |
| [crux-gap](../src/crux/skills/crux-gap/SKILL.md) | 已查正文和筛选记录 → 局限、最近工作对照与可检验的问题 |
| [crux-meta-review](../src/crux/skills/crux-meta-review/SKILL.md) | 历次审查、分歧和失败 → 有来源的改进建议和复查方法 |
| [crux-proximity](../src/crux/skills/crux-proximity/SKILL.md) | 机制和预测 → 近邻与区分观测 |
| [crux-debate](../src/crux/skills/crux-debate/SKILL.md) | 匿名候选和证据 → 成对质疑或答辩 |
| [crux-cpu-plan](../src/crux/skills/crux-cpu-plan/SKILL.md) | 数值预测问题与资源边界 → 候选参数和对照建议 |
| [crux-manuscript](../src/crux/skills/crux-manuscript/SKILL.md) | 已核查的记录 → 有证据边界的稿件 |
| [crux-peer-review](../src/crux/skills/crux-peer-review/SKILL.md) | 稿件、依据及回应 → 模拟审稿或逐条复核 |
| [crux-respond](../src/crux/skills/crux-respond/SKILL.md) | 审稿意见和新证据 → 回应与待办 |

## 单独使用

以下示例在仓库根目录的 PowerShell 中执行。导出只接受包中已有的名称，目标必须是新目录。省略名称时导出全部。导出的文件可以逐份复制给其他 Agent，不依赖本仓库路径、模型账号或专有工具。访问数据库或未公开材料仍需相应权限。

```powershell
uv run --no-sync crux skills list
uv run --no-sync crux skills show crux-review
uv run --no-sync crux skills export workspace/portable crux-review crux-evidence
$goal = "examples/review-transfer/research-goal.md"
$ev = "examples/review-transfer/evidence.json"
uv run --no-sync crux skills review $goal --evidence $ev | Set-Content -Encoding utf8 workspace/request.json
```

可直接给出导出的 `SKILL.md`、研究问题及摘记。需要与 Crux 对照时，请独立审查者按 `request.json` 中的 `request` 和 `schema` 返回 JSON，将答复另存为 `workspace/answer.json`。下列命令从相同输入重新构造任务，核对目标、意见数量、引用和资格条件。选用 `--role domain`、`method` 或 `experiment` 时前后保持同一角色。默认是 `solo`。

```powershell
uv run --no-sync crux skills review $goal --evidence $ev --response workspace/answer.json
```

保留请求、答复、任务指纹和版本。结构验证不证明答复来自某个模型，也不能替代对原文的核查。离线校验不产生运行资格或自动进入实验。

处理文献时，`crux literature prepare` 可从检索或采集快照导出当前步骤的独立 Skill、待填 JSON、逐行契约和说明。筛选者选择命中版本，核查者根据获准的正文填写定位和判断。工作表与相应快照绑定，导出不会复制整篇论文。参见[实际命令](10-文献检索与证据核查.md#2-筛选与读取原文)。

## 由 Crux 编排

```powershell
uv run --no-sync crux check $goal --evidence $ev --skills
uv run --no-sync crux assess $goal --evidence $ev --skills --mode single
uv run --no-sync crux ideate $goal --evidence $ev --skills --mode multi
```

- `--skills` 将对应的审查、构思、比较或修订方法写入任务指令。检索和证据核查方法供单独采集时使用。模型子进程仍只读给定材料，不自动访问本机的任意技能、网络或脚本。
- 不加该选项时保留原有工作流。启用后 `run.json` 记录整套方法的版本和哈希，`skills/` 保存副本。实际使用的方法正文可在 `tasks/` 的请求里核对。恢复与重试沿用原版本，内容变化时停止，原报告仍可核验。
- 相同题目、后端、方法包与其余配置下，可用 `compare` 对照单、多智能体。研究 Skill 本身的增益时另外保存未启用的同预算对照，独立评价证据质量，不把 Fake 数据当研究结果。
