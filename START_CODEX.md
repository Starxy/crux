# Crux：提供给 Codex 的项目启动指令

我准备建设一个本地运行的多智能体科研工作流，正式命名为 Crux（仓库、CLI 和 Python 包均使用 `crux`）。它参考 Google Co-Scientist 和 ScientistTwo，但目标不是复刻它们的专有架构，而是利用已有的 Codex、Antigravity 等通用 Agent，逐步支持科研评价、研究方向探索、假设生成与演化，以及计算实验验证。

请先阅读当前目录 README.md、AGENTS.md、docs/、references/README.md 和 templates/。重点查看 Co-Scientist Methods 与 Supplementary Notes 8、9（官方来源 P02 如未下载则用获取脚本或链接），ScientistTwo 的 §3、Appendix A.2/B、Table 8、CoE Integrity Audit。重点走查 EvoSkills 与 Kaimen Co-Scientist；参考 EvoScientist、AutoResearchClaw、Orkestra 的代码组织，判断已有能力哪些可以直接复用，避免重复建设。

本次任务的目标是启动第一阶段原型，而不是开发完整平台。先检查本机 CLI 和运行环境、认证和权限是否可用；仅使用实际支持的命令，不猜测 CLI 参数。如需联网获取源码，按来源清单选择材料并记录 commit，不自动执行未知脚本或安装全部 Skills。请说明是否已有项目能够直接满足我的需求，如果满足则优先在现有项目上开展使用验证。

如果确有必要开发，请采用 Python 3.12+、uv（或现有环境）、Pydantic、asyncio、JSON/Markdown；并发状态恢复阶段再使用 SQLite。先实现：

1. 统一的 Agent Adapter，包含离线 FakeAdapter 与 CodexAdapter；Antigravity 后续作为独立审查 Adapter。不要重写 Agent 工具循环。
2. 以研究对象为中心的目录和 schema：ResearchQuestion、Evidence、Hypothesis、Review、Decision、Task。先实现实际用到的字段，不必一次实现全部模型。
3. 两个独立 CLI 工作流：`crux assess` 和 `crux ideate`（可接收项目上下文及已有证据）。实现生成候选、独立审查、去重/相似性提示、成对比较、有限迭代、记录结果。第一版可以用简单的同步/异步批处理，避免不必要的框架。
4. 每次调用记录后端、可获取的模型与 CLI 版本、输入输出、事件日志、状态和资源消耗；严格验证结构化输出；设置最大并发、调用数、超时、轮数及取消能力。不得因为 Agent 声称成功就标记任务成功。
5. 先跑通 FakeAdapter 的离线测试，验证无效输出、超时、预算耗尽、Elo、失败重试。再使用本地已登录的 Agent 小预算试运行，实际权限不足则记录阻塞，不绕过权限限制。

阶段验收：在一个非敏感真实科研问题上生成少量具有具体证据、假设成立条件、竞争性解释和证伪方案的候选；至少一次独立审查和演化；输出可追溯的报告。并用同题、同预算的单强 Agent 作为基线，判断系统是否有实际改进。

暂不做完整论文自动生成、重型前后端、多租户系统、跨主机 Agent 协议或自动训练调度。不要把示例中的假设写成已证实的科研发现。先输出简洁的当前能力走查、最小实现决策和验证计划，然后在当前工作区完成可测试的原型；任何依赖和高成本/有副作用的操作先获得必要授权。
