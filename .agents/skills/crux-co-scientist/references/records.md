# 可复核的研究快照

优先用[工作簿](../templates/workbook.md)组织研究。只有在需要检查结构、匿名配对或计算分数时才整理一份 UTF-8 JSON 快照。没有 Python 时继续做定性比较。快照是工作簿的一个投影，不能代替原始审查、历史版本和访问记录。

## 从已有材料整理

每个问题版本一份快照。先固定目标和统一准则。下面是空白起点，补齐真实记录后再作判断。

```json
{
  "goal": {
    "question": "研究者需要哪项判断？",
    "criteria": ["依据", "区分能力", "可证伪性", "可行性"],
    "require_novelty": false
  },
  "materials": [],
  "evidence": [],
  "proposals": [],
  "reviews": [],
  "neighbors": [],
  "matches": [],
  "feedback": []
}
```

下表的行名与字段是固定的。对象不得多填其他键。`id` 在快照内全局唯一，由英文字母、数字、点、下划线或短横线组成，以字母或数字开头，最长 96 个字符。未列为数组、布尔值或空值的字段使用非空字符串。审查者、会话和作者使用工作簿中的稳定代号。不得用占位符假装有回执。

| 列表 | 每项字段和填写原则 |
|---|---|
| `materials` | `id, source, version, access, locator, text`。每项是一处可核对的短材料，`source` 写来源标识和日期，`locator` 写页码、节号或原始记录位置。`access` 为 `full_text / provided / abstract / metadata` |
| `evidence` | `id, material, excerpt, claim, relation, context`。`material` 引用材料编号。`excerpt` 必须能在该处逐字连续找到。`context` 写条件、限制和判断依据。`relation` 为 `supports / contradicts / background / unknown`，后两类可用于题录和摘要 |
| `proposals` | `id, parents, author, evidence, changes` 以及下方的十项正文。`parents` 与 `evidence` 是对应编号的数组。先列父版本。初始版的 `parents` 和 `changes` 用空数组 |
| `reviews` | `id, proposal, reviewer, kind, decision, novelty, reason, addresses`。每项单独绑定方案版本。`kind` 为 `screen / evidence / method / recheck`，`decision` 为 `pass / revise / reject / blocked`。证据审查写 `novelty` 为 `difference / covered / unknown`，其他审查填 JSON `null`。仅复查在 `addresses` 中列原异议的审查号，其余填 `[]` |
| `neighbors` | `pair, relation, reason, test`。`pair` 是两个不同版本号的数组，每对只列一次，说明关系与最小区分条件 |
| `matches` | `id, pair, swap_required, votes`。`pair` 对应近邻记录，`swap_required` 是预先确定的布尔值，`votes` 的写法见下 |
| `feedback` | `id, sources, action, check`。`sources` 是至少一项审查或比赛号组成的数组，写清下一步改动与核验条件 |

方案正文包括 `mechanism`（机制）、`rival`（竞争解释）、`prediction`（差异预测）、`method`（检验步骤和样本）、`baseline`（基线）、`controls`（控制）、`metric`（指标和不确定性）、`falsifier`（否证）、`risk`（风险）、`nearest`（最近工作及局限）。这些字段可能用于匿名比较，不写作者、原编号、历史成绩或其他评语。

变更数组的每一项形如 `{"review":"R13","response":"……"}`。每个父版本都要有具体回应，所有未通过的审查都要逐项回应。新版至少重做初筛、证据与方法审查，另以 `recheck` 复查全部回应项。计算参赛资格时，所有所列审查均须通过。研究要求新颖性时还须给出有据差异和至少一项正文或所给材料的直接证据。脚本只能检查字段和引用。研究者要求独立复核或某工具外审但未完成时，明确写一条 `blocked` 决定。保留原始意见，不能删掉负面判断腾出资格。

## 运行

用 Python 3.12+ 标准库。下列示意以 Skill 所在目录为工作目录，参数指向实际研究目录中的文件。运行时不要把研究产物写进 Skill 包。

```text
python scripts/records.py check STUDY
python scripts/records.py pair STUDY P3 Q1 --out FIRST
python scripts/records.py pair STUDY P3 Q1 --out REVERSED --swap
python scripts/records.py standings STUDY
```

配对输出目录必须全新。只把核对过的 `task.json` 给评审者。`mapping.private.json` 包含真实编号、证据索引及指纹，留在主助手侧。脚本只提取两版正文、共享准则和相关证据的逐字片段。请人工排查正文中的身份与隐私泄漏，涉及保密的材料先取得许可。若片段是一行数字，另给两个会话同一份去标识的列名和实验条件。不清楚列义时应弃权。需要跨工具审查时见[外审规程](external.md)。

## 处理比较

1. 核对任务号、材料版本、匿名映射和真实回执，保存原答复。`pair` 固定为原始左右顺序。填入每项 `votes`，例如 `{"session":"J1","order":"AB","choice":"A","reason":"具体依据与翻转条件"}`。`order` 为 `AB` 时第一版显示为 A，`BA` 时第一版显示为 B。`choice` 始终按评审者看见的别名记录。
2. 每个方向只允许一份正式结果。`choice` 为 `A / B / tie / abstain / failed`。未完成时缺票，失败与重试历史另存工作簿。换序需要新会话。原作者不能裁决，不能把相同会话或同一对版本重复记作新场次。自审只做定性比较。
3. 两票还原后方向不一为 `disputed`。缺票、分歧、失败和弃权不计分。有效场次按数组顺序从 1200 开始，K 为 24，平局实际值 0.5，胜者 1，负者 0。只在显示时保留两位小数。未有有效比赛的版本列入 `unranked`。`has_revision` 只说明已有后续版本。
4. 发现错误、研究准则改变或材料更新时另存快照并说明失效范围。`study_hash` 用来核对给定内容，不是文件防篡改证明。科学判断和来源真伪仍须回到原文。
