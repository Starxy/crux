# Crux 验证记录

2026-12-14，Windows。宿主版本为 `codex-cli 0.174.0` 和 `agy 1.5.20`。本页只记录当前项目级 Skill 的检查。旧实现的验证停留在历史版本 `94861c6`。

## 已验证到哪一步

| 环节 | 实际观察 | 证据边界 |
|---|---|---|
| Codex 项目发现 | 把发布目录复制到空白临时 Git 项目，用独立临时 `CODEX_HOME` 调用 App Server 的 `initialize → initialized → skills/list`。返回 `crux-co-scientist`、`scope=repo`、`enabled=true`，扫描错误 0 | 确认项目识别。未演示对任意自然语言请求的自动匹配 |
| Antigravity 项目发现 | 同一台机器、两个干净项目。通过 `agy acp --process-per-session --disable-telemetry --include-default-customizations=false --sandbox` 新建会话，读取 `available_commands_update`。空项目 41 项，放入 Skill 后 42 项且含 `crux-co-scientist`。两次均关闭会话，未发模型提示 | 证实项目发现和 ACP v1 连接。未验证运行中 `invoke_subagent` 或 `define_subagent` |
| Codex 主持真实研究 | 当前主助手按新 Skill 执行[评审器偏好案例](examples/reviewer-bias/README.md)。五个原生子任务均以 `fork_turns="none"` 请求新上下文，收到五份独立返回 | 这是本次明确依照新指令进行的调用。没有证明物理盲审、模型家族独立或每次都能自动触发 |
| Codex CLI 接收 | `CFR1` 真实调用一次。最终消息与文件一致，退出码 0，14.245 秒。宿主报告输入 18,583、输出 368 个 token。引文、版本和任务号检查通过，答复为 `partial` | [实际任务](examples/reviewer-bias/task.json)和[实际答复](examples/reviewer-bias/answer.json)已保存。没有可核实的实际模型名。由本机直接验证接收端，未由另一个宿主发起 |
| Antigravity CLI 与 ACP | 已调用两种传输。重新登录后，CLI 确认 `strict` 并出现 `error_message.DONE`。ACP 会话收到消息且进程退出码为 0，但没有合规结论。只读取该次任务的可见回执，确认服务端返回错误码 400，`User location is not supported for the API use.` | 两次重试均因当前地区服务限制未取得有效意见，未将失败计为弃权或胜负。跨工具双向端到端审查仍待验证 |
| 可移植性 | 整个 Skill 复制到独立临时目录，在路径有空格、当前目录不在仓库时，运行两项记录查询、正反匿名配对、答复校验、次数初始化、三种通道预览和错误指纹拒绝 | 只依赖随包脚本和标准库。三次错误指纹没有产生外审尝试。实际模型调用另需官方客户端及授权 |
| 离线检查 | Python 3.12.16、3.15.2 分别执行 `python -m unittest discover -s tests`，各 11 项通过。检查 Markdown 本地链接、围栏、表格和 Git 空白错误 | 回归检查从真实研究记录出发，故意修改部分字段以检查失败处理。命令本身不调用模型 |

## 本次研究可以追溯的决定

| 原生任务 | 工作 | 对研究的影响 |
|---|---|---|
| `source_audit` | 核对 Si 等会议版原文 | 区分固定池多轮排序与迭代改稿，保留附录正文与表格的计数冲突 |
| `design_audit` | 审查 P1 | 指出两次显著性判断不能替代效应差检验，促成 P2 |
| `revision_review` | 复核 P3 对 CFR1 的处理，同时审查 Q1 | 认可进入探索性比较，要求检查甲的绝对增益、缺陷漏标及严重程度 |
| `pair_one`、`pair_two` | 同样的准则与材料，分别比较两种顺序 | 首次选 B，换序选 A，均对应 Q1。一场只计一次，Q1 为 1212，P3 为 1188，旧版 P1 和 P2 不排名 |

外审记录单独保存。首次检查发现精简环境遗漏系统代理，补回网络设置后可以建立正常会话。最初三次 Antigravity 尝试均没有形成可采纳的结论。研究者说明登录已更新并要求重试后，在原目录继续记账。两次重试均确认地区拒绝，随后停止向该服务投递。最后一次为单独的 Codex 接收测试。共六次脚本尝试，五次失败，一次完成。五个原生子任务和外部脚本尝试分别统计，无法从中还原总推理费用。

## 怎样复核

从[启动与验收](docs/04-本地启动与验收.md)运行离线命令即可重算[快照](examples/reviewer-bias/study.json)并核对真实返回。匿名映射、完整进程回执及失败记录保存在本机研究目录，未随示例分发。真实调用要单独确认材料和额度，不能因本机登录成功就宣布服务可用。

本轮没有运行拟议科研实验、联系外部专家、提交论文或验证等预算下的科学收益。未对 Antigravity 的实际子 Agent 调度、两个宿主互相审查、严格隔离或长期多轮研究给出成功结论。
