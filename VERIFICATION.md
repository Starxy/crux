# Crux 0.1.0 验证记录

2026-12-12 至 12-13 在 Windows 本机验证。**单智能体和多智能体的离线审查、探索均已跑通。** Codex 在线试跑完成三视角方案审查，并在独立重试中取得一对换位裁决。单智能体综合审查连续两次超时，无法做完整的线上审查对照。当前结果不能证明哪种模式更有科研价值。

## 追加验证与首轮记录的关系

两轮都使用同一道[公开试题](examples/review-transfer/research-goal.md)、[证据摘记](examples/review-transfer/evidence.json)、[小预算配置](examples/review-transfer/pilot.json)和 Codex CLI 0.174.0。追加验证仅使用 Codex。通过 `--pause-after 1` 串行领取任务，每次最多 180 秒，不自动重试。下表来自新启动的 6 次尝试，不含读取的旧结果。

| 任务 | 本地排队（秒） | 进程启动（秒） | 首次标准输出（秒） | 尝试总耗时（秒） | 结果 |
|---|---:|---:|---:|---:|---|
| 领域证据 | 0.000 | 0.016 | 2.359 | 22.672 | 可继续评估 |
| 技术方法 | 0.000 | 0.031 | 5.406 | 36.609 | 可继续评估 |
| 实验设计 | 0.000 | 0.000 | 0.250 | 23.235 | 需修订 |
| 换位比较 M002 | 0.016 | 0.016 | 0.266 | 28.718 | 选 B，对应 H002 |
| 单智能体综合审查 | 0.000 | 0.000 | 0.234 | 180.469 | 超时 |
| 单智能体综合审查重试 | 0.000 | 0.016 | 2.297 | 180.422 | 超时 |

排队时间单列。进程启动和首次标准输出均相对启动请求计时，不能将表中几列相加。0.000 表示本地计时未测出更长间隔。总耗时包含结束进程和写记录的开销。两次超时分别用约 0.406 秒和 0.391 秒清理进程。两份请求和输出契约逐字节一致，最后可解析的事件都是 `turn.started`。已看到 CLI 输出无法证明模型已开始回答。串行也出现超时，现有记录不能确定服务端原因。

- **多智能体审查**汇总为需修订。实验设计意见指出，稿件可能同时经历补实验、论证和表达调整。还需逐稿版本与评分、对照条件、事先约定的实质改善阈值，以及对版本线索泄漏的检查。这些是模型审查意见，尚未开展评分实验。
- **换位比较**从首轮 M002 超时的目录另建分支，复用 5 次成功调用，只新增 1 次。M001 选 A、M002 选 B，实际都指向 H002。原请求与重试的任务标识和输入一致，离线重放得到相同排序。这一对换位后选择一致，无法说明其他比较没有位置偏差。新分支在演化前暂停，没有改写首轮跳过 M002 的排名或子版本。
- **单智能体审查**未产生可用的综合意见。`compare` 会拒绝这组不完整对照。首轮成功的单智能体构思属于 `baseline`，不能替代 `assess`。

| 核算范围 | 实际启动 | 成功 | 超时 | 已报告输入 token | 已报告输出 token |
|---|---:|---:|---:|---:|---:|
| 追加验证 | 6 | 4 | 2 | 67,385 | 2,214 |
| 两轮去重合计 | 22 | 14 | 8 | 239,320 | 10,872 |

11 个运行目录均通过 `verify`。按每个目录的 `started` 事件独立复算，与 `diagnose` 一致。8 次超时均缺用量，事件也未返回可核实的具体模型名称。表中 token 仅覆盖已报告的调用，不能换算完整费用。共享预算功能在此轮试跑之后实现，以上 6 次上限由逐次领取和核对事件控制。

### 在本机复查新增结果

以下命令只读取受 Git 忽略的本地目录，不发起模型调用。新克隆不含这些目录。只核算本轮时要列出这轮所有新目录，并读取 `selected_only`。合并两轮时，程序会沿重试记录回溯，共同前序只计一次。

```powershell
$multi = "workspace/projects/followup-assess/runs/fdcd330528db47078d15316e719350e3"
$swap = "workspace/projects/review-structured/runs/ef9bd07736844e1abb7a157931f4bdce"
$first = "workspace/projects/followup-single/runs/ac4f345b29b447d3b44f3994555cb36d"
$retry = "workspace/projects/followup-single/runs/9121081db3b2454b9712ff4d0226df0e"
$solo = "workspace/projects/review-solo/runs/154ee54e92ec4998b9b52479d91ba851"
$ideas = "workspace/projects/review-structured/runs/79f365e7bcf24ce7899b84a78beec799"
$assessment = "workspace/projects/review-assessment/runs/0396b8e6390e47349649d5231a88665a"
$latest = uv run --no-sync crux diagnose $multi $swap $first $retry | ConvertFrom-Json
$latest.selected_only
$all = uv run --no-sync crux diagnose $multi $swap $retry $solo $ideas $assessment | ConvertFrom-Json
$all | Select-Object calls, succeeded_attempts, timeouts, missing_usage, usage
Get-Content "$swap/matches/M00*.json" -Encoding utf8
```

### 候选复核

已从首轮 `$solo` 和 `$ideas` 提取两组各 4 个初始候选。材料和空白表位于 `workspace/blind/review-transfer-01/review/`。公开副本已去除主张中的数字优先级前缀，未写入原编号、生成任务和排序。仍须留意行文习惯可能暴露来源。原始目录、编号映射和校验值保留在本机，未分发给外部人员。

同一运行内共 12 对，原报告有 3 对文本近邻提示。跨运行共 16 对，没有原提示。**28 对尚未人工标注，漏报率和误报率均为空。** 用合成样例验证了四种分类结果、未标注和不确定项的分母处理。终端标注测试覆盖退出续填、文件变化、混用复核人代号和错误批次。操作说明见[候选盲评](docs/07-候选盲评.md)。

```powershell
$packet = "workspace/blind/review-transfer-01"
$sha = Get-Content "$packet.sha256"
$review = uv run --no-sync crux score-blind $solo $packet --other $ideas --sha256 $sha | ConvertFrom-Json
$review.within_runs
$review.between_runs
```

## 模式切换验收

以 [单智能体](templates/single.json) 和 [多智能体](templates/multi.json) 配置分别运行两个工作流。输入沿用上述公开试题和摘记，后端均为 Fake，除 `agent_mode` 外使用相同默认值。以下次数仅反映模拟工作量。

| 工作流 | 模式 | 调用 | 初始候选 | 审查意见 | 成对裁决 | 子版本 |
|---|---|---:|---:|---:|---:|---:|
| assess | single | 1 | — | 1 份综合意见 | — | — |
| assess | multi | 3 | — | 3 份分角色意见 | — | — |
| ideate | single | 1 | 4 | 0 | 0 | 0 |
| ideate | multi | 11 | 4 | 10 | 4 | 1 |

四个运行目录都通过 `verify`。同工作流的两种模式分别通过 `compare`。单智能体构思不产生独立审查结论，不能直接进入实验协议冻结。多智能体将并发设为 1 时仍有三个审查任务。配置覆盖不改动原文件，暂停恢复、失败重试沿用原模式。

对旧 Codex 记录执行离线复核，旧 `baseline` 识别为单智能体，旧 `ideate` 识别为多智能体，调用统计与下文首轮对照表一致。

## 离线复查

环境为 Python 3.12.16、uv 0.13.10、Pydantic 2.14.4、Git 2.56.1.windows.1。项目隔离环境只安装了 Crux、Pydantic 和它的必要依赖。已有环境可用以下命令回归。

```powershell
uv lock --check --offline
uv run --no-sync python -m unittest discover
uv build --offline --wheel --out-dir workspace/dist
```

- 80 个离线测试覆盖模式切换、历史配置、对照约束、严格输入输出、缺证据、错误目标、退出码、部分响应、超时和子进程清理、并发、预算、租约、暂停、取消、恢复、显式重试、成对比较重放、协议与数据篡改、多分支核算和候选盲评。使用临时目录内的 Git 归档重新构建 wheel，按包导入执行全套测试。测试不调用模型。
- 共享上限采用本地 SQLite 事务。Fake 单智能体和多智能体两次审查共占用 4 次。另做 3 轮进程竞争，每轮用 6 个独立 CLI 进程争用 1 次额度，每轮只有 1 个进程成功启动模拟调用，其余 5 个均标记未完成。另用故障测试检查任务写入失败时预算占用一并回滚、中断不自动返还、复用不重扣、预算被替换后停止。共享上限尚未用于真实在线调用。
- 在仓库外的临时目录从 wheel 导入，验证两次 Fake 构思共用 12 次额度。单智能体占 1 次，多智能体在第 2 次暂停，恢复后累计占 11 次。预算用尽后新运行启动 0 次。两组通过对照与诊断，盲评导出 28 对。用模拟输入填 2 对后退出，统计保留其余 26 对未标注。该临时表与真实试题的空白表分开。
- 按 [README](README.md) 复查。默认 Fake 审查 3 次调用，探索 11 次。第 4 次和第 6 次调用后分别测试暂停和恢复，未重复执行成功任务。输入原 `templates/workflow-config.json` 后，77 次模拟调用生成 28 项候选、56 条审查和 60 场比较，运行目录通过哈希核验。
- 冻结协议使用临时合成文件，检查不重叠的划分、候选资格、种子和资源约束。更改数据、划分、评价程序、计划或锁文件后核验失败。未执行评价代码、训练、GPU 或远程作业。

## 首轮同题小预算对照

试题见 [研究目标](examples/review-transfer/research-goal.md)，问的是如何识别对自动审稿器的反馈过拟合。两组使用同一份[证据摘记](examples/review-transfer/evidence.json)和[配置](examples/review-transfer/pilot.json)。项目目录标识不同。每组设定上限 12 次调用、并发 2、单次 180 秒、单运行 1800 秒，不自动重试。使用 Codex CLI 0.174.0 和默认模型选择。事件未返回具体模型名，不能核实两组实际模型是否相同。

| 观察项 | 单 Agent 基线 | 结构化探索 |
|---|---:|---:|
| 实际调用，含失败记录 | 1 | 12 |
| 成功 / 超时 | 1 / 0 | 8 / 4 |
| 各运行耗时合计 | 53.88 秒 | 699.86 秒 |
| 返回用量的调用 | 1 | 8 |
| 已报告输入 / 输出 token | 16,447 / 1,566 | 138,783 / 6,426 |
| 带可追溯 ID 的初始候选 | 4 / 4 | 4 / 4 |
| 初始候选引用的不同来源 | 1 | 1 |
| 结构化独立审查条目 | 0 | 10 |
| 有效成对裁决 / 子版本 | 0 / 0 | 1 / 1 |

耗时包含运行内的暂停，不含不同运行之间的人工诊断间隔。显式重试沿用成功记录，统计只计实际启动的尝试。超时未报告用量，表中 token 数无法代表全部开销。两组只共享预算上限，实际消耗显著不同。

### 哪些判断有了依据

- 单 Agent 给出了证据补强、审稿器偏好、表达改善和阈值效应四种方向。结构化流程的四个初始候选中，H001/H003 都涉及反馈适配，H002/H004 都涉及证据补强。两对用词和机制接近，需人工判断是否能用不同观测加以区分。文本相近提示不参与淘汰或计分。
- 领域和方法审查仅允许 H001、H002 晋级。唯一成功的比较优先考虑 H002，换位比较 M002 超时，显式跳过并标记排名不完整。该结果没有排除位置偏差。超时没有被计为弃权或负分。
- H002 的子版本 H005 提议交叉组合修改前后的证据与表达，检验两种变化各自对评分的影响。两份复审都要求修订，原因之一是资料没有说明是否存在四种组合的可比评分。只有原稿和完整修改稿的总分时，不能据此估计证据补强的贡献占比。没有实际制作组合稿或运行评分实验。
- E01、E02 同出于一篇预印本，分别记录汇总接受率和修改过程。它们能说明提出问题的动机，无法单独支持上述因果解释。ID 存在不等于主张获得支持。尚无专家盲评、重复试验或独立实验，无法给出采纳率、真实复现率或科学质量增益。

### 失败与恢复

另用 3 次授权调用检查独立 `assess`。领域和方法视角首次均超时，单独重试领域视角成功后按预算暂停。方法视角仍未取得有效输出，实验视角未启动，未汇总为完整决策。加上对照共发出 **16 次 Codex 调用，10 次成功、6 次超时**。7 个本地运行目录全部通过 `crux verify`，其中包含失败和暂停记录。

超时期间观察到会话和回合开始事件，未观察到回合完成，原因待查。调整比较的输出结构并缩短裁决要求后有一次成功，首轮换位调用仍超时，不能归因于单一参数。分段计时在首轮试跑之后加入。追加验证中已取得新记录，旧记录没有补写时间。

本机可在仓库根目录离线复核以下记录。运行目录受 Git 忽略，重新克隆时需自行按授权生成新运行。复核命令不会再次调用模型。

```powershell
$solo = "workspace/projects/review-solo/runs/154ee54e92ec4998b9b52479d91ba851"
$ideas = "workspace/projects/review-structured/runs/79f365e7bcf24ce7899b84a78beec799"
$assessment = "workspace/projects/review-assessment/runs/0396b8e6390e47349649d5231a88665a"
uv run --no-sync crux compare $solo $ideas
uv run --no-sync crux verify $assessment
Get-Content "$assessment/tasks/assess-domain/1/response.json" -Encoding utf8
```

本次没有联调 Antigravity、安装外部技能或运行第三方研究项目。上游静态走查的版本、后续优先级见 [持续实现规划](docs/05-持续实现规划.md)。

## 原始资料包检查（初始化前）

以下保留打包时的检查结果。P02 和上游源码已在后续开发中按需获取。

- 两份原论文 PDF 通过页数读取和 SHA256 校验（Co-Scientist 28 页；ScientistTwo 71 页）。
- 全部 JSON 可解析，示例假设通过 JSON Schema 校验，四份 schema 本身通过 Draft 2020-12 schema 检查。
- 获取脚本的 Python 语法、`--list` 与本地两份 PDF 校验命令已测试。
- 尚未测试联网下载、克隆、第三方 Agent CLI 或真实科研实验。
- 本次更名为 Crux：更新根目录、项目名称、建议 CLI 和 Python 包路径；两份原始 PDF 与其余参考资料保持不变。
- 已定位 Co-Scientist 官方 120 页补充 PDF，当前容器 DNS 无法解析外部域名且下载工具失败，因此仅提供官方链接与按需获取脚本。
