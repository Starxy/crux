# Crux 验证记录

## 独立调度版本的通道预检

2026-12-14。两次相同的算术结构化输出预检均通过。OpenAI Responses 报告 gpt-6.1-terra，52 个输入和 13 个输出 Token。Codex CLI 0.174.0 报告 17,890 个输入和 15 个输出 Token，未报告实际模型。预检不代表科研闭环或科学性能。

## 旧版主持流程的历史记录

以下实测针对旧提交，供复查已保存的研究材料。现有启动方式见[当前文档](docs/04-本地启动与验收.md)。


2026-12-14，Windows。宿主版本为 `codex-cli 0.174.0` 和 `agy 1.5.20`。本页只记录当前项目级 Skill 的检查。旧实现的验证停留在历史版本 `94861c6`。

## 已验证到哪一步

| 环节 | 实际观察 | 证据边界 |
|---|---|---|
| Codex 项目发现 | 把发布目录复制到空白临时 Git 项目，用独立临时 `CODEX_HOME` 调用 App Server 的 `initialize → initialized → skills/list`。返回 `crux-co-scientist`、`scope=repo`、`enabled=true`，扫描错误 0 | 确认项目识别。未演示对任意自然语言请求的自动匹配 |
| Antigravity 项目发现 | 同一台机器、两个干净项目。通过 `agy acp --process-per-session --disable-telemetry --include-default-customizations=false --sandbox` 新建会话，读取 `available_commands_update`。空项目 41 项，放入 Skill 后 42 项且含 `crux-co-scientist`。两次均关闭会话，未发模型提示 | 证实项目发现和 ACP v1 连接。未验证运行中 `invoke_subagent` 或 `define_subagent` |
| Codex 主持真实研究 | 当前主助手按新 Skill 执行[评审器偏好案例](examples/reviewer-bias/README.md)。五个原生子任务均以 `fork_turns="none"` 请求新上下文，收到五份独立返回 | 这是本次明确依照新指令进行的调用。没有证明物理盲审、模型家族独立或每次都能自动触发 |
| Codex CLI 接收 | `CFR1` 真实调用一次。最终消息与文件一致，退出码 0，14.245 秒。宿主报告输入 18,583、输出 368 个 token。引文、版本和任务号检查通过，答复为 `partial` | [实际任务](examples/reviewer-bias/task.json)和[实际答复](examples/reviewer-bias/answer.json)已保存。没有可核实的实际模型名。由本机直接验证接收端，未由另一个宿主发起 |
| Antigravity 原研究 | 重新登录后，CLI 确认 `strict` 并出现 `error_message.DONE`。ACP 进程退出码为 0，但没有合规结论。该次任务的可见回执显示服务端返回 400，`User location is not supported for the API use.` | 两次重试均未取得有效意见，未将失败计为弃权或胜负 |
| Codex 主持，Antigravity 外审 | 后续分别经 CLI 和 ACP 完成 [CLI1](examples/reviewer-bias/antigravity/cli-answer.json) 和 [ACP1](examples/reviewer-bias/antigravity/acp-answer.json)。均退出 0，任务号、版本、定位及引文校验通过 | 两个不同的方法问题。尚未验证 Antigravity 主持并调用 Codex，也未验证持续可用性 |
| 可移植性 | 整个 Skill 复制到独立临时目录，在路径有空格、当前目录不在仓库时，运行两项记录查询、正反匿名配对、答复校验、次数初始化、三种通道预览和错误指纹拒绝 | 只依赖随包脚本和标准库。三次错误指纹没有产生外审尝试。实际模型调用另需官方客户端及授权 |
| 离线检查 | Python 3.12.16、3.15.2 分别执行 `python -m unittest discover -s tests`，各 14 项通过。检查 Markdown 本地链接、围栏、表格和 Git 空白错误 | 回归检查覆盖真实答复、代理变量传递、缺少最终结果、意外工具和错会话。命令本身不调用模型 |

## 本次研究可以追溯的决定

| 原生任务 | 工作 | 对研究的影响 |
|---|---|---|
| `source_audit` | 核对 Si 等会议版原文 | 区分固定池多轮排序与迭代改稿，保留附录正文与表格的计数冲突 |
| `design_audit` | 审查 P1 | 指出两次显著性判断不能替代效应差检验，促成 P2 |
| `revision_review` | 复核 P3 对 CFR1 的处理，同时审查 Q1 | 认可进入探索性比较，要求检查甲的绝对增益、缺陷漏标及严重程度 |
| `pair_one`、`pair_two` | 同样的准则与材料，分别比较两种顺序 | 首次选 B，换序选 A，均对应 Q1。一场只计一次，Q1 为 1212，P3 为 1188，旧版 P1 和 P2 不排名 |

外审记录单独保存。首次检查发现精简环境遗漏系统代理，补回网络设置后可以建立正常会话。最初三次 Antigravity 尝试均没有形成可采纳的结论。研究者说明登录已更新并要求重试后，在原目录继续记账。两次重试均确认地区拒绝，随后停止向该服务投递。最后一次为单独的 Codex 接收测试。共六次脚本尝试，五次失败，一次完成。五个原生子任务和外部脚本尝试分别统计，无法从中还原总推理费用。

## 后续代理排查与两次方法审查

用同一个 Crux 启动环境采样本次启动的 `agy.exe` 及其工作进程的 TCP 连接。CLI1 采样到 10 条，ACP1 采样到 8 条，均连至 Windows 当前用户配置的本地代理。父进程的 `HTTP_PROXY`、`HTTPS_PROXY` 也指向该代理，[子进程环境](crux/review/channels.py)保留这些设置。只改变一次 `agy models` 子进程的 `HTTPS_PROXY` 后，观察到连接目标随之变化。测试端口只用于确认 TCP 连接，未读取请求内容。未修改系统设置。

早先的地区错误没有同期出口记录。这次未复现，也没有证据将其归因于某个账号或上游节点。本地代理地址不能说明 Google 最终判定的地区。若再次报错，保留时间、通道和可见错误码，停止重复投递。按 [Google 官方 FAQ](https://antigravity.google/docs/faq/) 核对实际登录账号的关联地区，并检查当时相应服务的代理规则和出口。

排查时另发的一条简短提示揭示了本地解析问题。CLI 在回答后发出 `finish.DONE`，旧版脚本在收到 `result` 前中止。修复后单独安排两项方法复核，每项限时 120 秒，不改变原研究的六次尝试或 B1 结果。

| 任务 | 耗时与可见用量 | 结果 |
|---|---|---|
| [CLI1](examples/reviewer-bias/antigravity/cli-task.json) | 77.201 秒，报告 21,997 个 token，未报告实际模型 | `strict`，经 `finish.DONE` 后收到 `result.status=SUCCESS` 和结构化答复。`reject` 表示否定所给主张 |
| [ACP1](examples/reviewer-bias/antigravity/acp-task.json) | 75.473 秒，报告 22,583 个 token，会话报告 `gemini-4-neon-high` | 新建会话、接收答复并关闭。`revise` 表示建议修改核查方法 |

## 怎样复核

从[启动与验收](docs/04-本地启动与验收.md)运行离线命令即可重算[快照](examples/reviewer-bias/study.json)并核对真实返回。匿名映射、完整进程回执及失败记录保存在本机研究目录，未随示例分发。真实调用要单独确认材料和额度，不能因本机登录成功就宣布服务可用。

本轮没有运行拟议科研实验、联系外部专家、提交论文或验证等预算下的科学收益。未对 Antigravity 的实际子 Agent 调度、两个宿主互相审查、严格隔离或长期多轮研究给出成功结论。
