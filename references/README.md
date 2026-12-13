# 参考资料与原始来源索引

核查日期：2026-12-12。以下为本方案引用的原始论文、官方文档和项目原始仓库。第三方仓库的功能为其公开文档所述，不代表本地实测。原始 PDF 两份已收入；其余在线资料提供准确入口，按需获取。`sources.json` 是同一索引的机器可读版。

## 论文与官方材料（第一优先级）

| ID | 来源 | 阅读重点 / 本地状态 |
|---|---|---|
| P01 | [Gottweis et al., Accelerating scientific discovery with Co-Scientist, Nature 655, 487–496 (2026)](https://doi.org/10.1038/s41586-026-10644-y)；[Nature 全文](https://www.nature.com/articles/s41586-026-10644-y) | PDF 已收录；Fig.1、Methods、Code availability。原文 CC BY 4.0，保留原作者与版权信息 |
| P02 | [Co-Scientist 官方 Supplementary Information（120 页）](https://static-content.springer.com/esm/art%3A10.1038%2Fs41586-026-10644-y/MediaObjects/41586_2026_10644_MOESM1_ESM.pdf) | Note 8 伪代码、Note 9 原始提示词。已在开发机取得，哈希见[走查记录](../docs/05-持续实现规划.md)。PDF 不进入 Git |
| P03 | [Nam et al., ScientistTwo: Pioneering the Human Knowledge Frontier with Autonomous AI](https://arxiv.org/abs/2609.19644v1) | arXiv:2609.19644v1，原 PDF 已收录；§3、Appendix A/B/C，预印本 |
| P04 | [ScientistTwo 官方项目网站](https://scientist-two.github.io/) | 作者报告、结果和示例；未确认完整系统源码公开情况，不把网站等同于开源实现 |
| P05 | [EvoScientist 论文](https://arxiv.org/abs/2603.08127) | 相关工作，长期研究经验与演化；本次以论文参考文献和仓库为索引 |
| P06 | [AutoResearchClaw 论文](https://arxiv.org/abs/2605.20025) | 相关工作，失败反馈与科研协作；原始论文引用来自 ScientistTwo references |
| P07 | [AI Scientist-v2 论文](https://arxiv.org/abs/2504.08066) | 相关工作，实验树搜索；原始论文引用来自 ScientistTwo references |

## 科研项目源码（推荐按需克隆）

阶段 12–13 另对 R03、R11–R18 做了[九个科研智能体项目的源码走查](research-skills-review.md)，包含提交号、源文件链接、许可声明和集成取舍。

| ID | 上游仓库 | 重点与限制 |
|---|---|---|
| R01 | [EvoScientist/EvoSkills](https://github.com/EvoScientist/EvoSkills) · [技能清单](https://github.com/EvoScientist/EvoSkills/tree/main/skills) · [experiment-pipeline](https://github.com/EvoScientist/EvoSkills/blob/main/skills/experiment-pipeline/SKILL.md) | 最先测试通用 Agent Skill 路线；research-ideation、paper-planning、experiment-pipeline、experiment-craft、experiment-iterative-coder、paper-review；核对专属工具依赖 |
| R02 | [google-deepmind/science-skills](https://github.com/google-deepmind/science-skills) | Google 科研领域技能，Antigravity Science 插件说明；看 SKILL.md、scripts、references |
| R03 | [K-Dense-AI/scientific-agent-skills](https://github.com/K-Dense-AI/scientific-agent-skills) · [论文](https://arxiv.org/abs/2609.00065) | 按需选文献、统计、单细胞等领域技能；不要全量安装 |
| R04 | [Kaimen-Inc/Co-Scientist](https://github.com/Kaimen-Inc/Co-Scientist) | 首选完整独立复现走查；co_scientist/agents、orchestrator、storage、config/prompts、reference；README 声称支持 Codex/Claude CLI，需测试认证、工具调用与评价 |
| R05 | [EvoScientist/EvoScientist](https://github.com/EvoScientist/EvoScientist) | 研究 Agent、记忆与多端运行；评估是否可直接替代自建 |
| R06 | [aiming-lab/AutoResearchClaw](https://github.com/aiming-lab/AutoResearchClaw) | 端到端流程与实验失败反馈；检查具体数据契约、评价和隔离 |
| R07 | [guy915/Open-Co-Scientist](https://github.com/guy915/Open-Co-Scientist) | 预算、候选池与收敛规则的参考；非官方复现 |
| R08 | [jataware/open-coscientist](https://github.com/jataware/open-coscientist) | LangGraph 节点、领域配置、MCP 检索；非官方复现 |
| R09 | [andyyaro/orkestra](https://github.com/andyyaro/orkestra) | 小型跨厂商本地编排项目；确定性 kernel、worktree、fake adapter。Windows 未测试，厂商 CLI 沙箱能力受限 |
| R10 | [SakanaAI/AI-Scientist-v2](https://github.com/SakanaAI/AI-Scientist-v2) | 实验树、代码运行与论文流程；注意自动代码执行环境隔离 |

## Agent 与协议官方文档

| ID | 原始入口 | 重点 |
|---|---|---|
| D01 | [Codex non-interactive mode](https://learn.chatgpt.com/docs/non-interactive-mode) · [Developer commands](https://learn.chatgpt.com/docs/developer-commands) · [Codex 源码](https://github.com/openai/codex) | `codex exec`、JSONL、output-schema、resume；确认本地版本 |
| D02 | [Antigravity Headless mode](https://antigravity.google/docs/cli/headless/) · [Get started](https://antigravity.google/docs/getting-started/) | `agy -p`、权限和输出；exit 0 可能伴随工具拒绝 |
| D03 | [Antigravity Python SDK](https://antigravity.google/docs/sdk/overview/) | Alpha（文档所述），后续考虑嵌入；先 CLI |
| D04 | [Orca](https://github.com/stablyai/orca) · [Orchestration 原始文档](https://github.com/stablyai/orca/blob/main/docs/site/content/docs/cli/orchestration.mdx) | Run/task/dispatch/gates；文档明确实验性入口暂不可用，勿作为 MVP 强依赖 |
| D05 | [Cumora](https://github.com/yetone/cumora) · [BYOA](https://github.com/yetone/cumora/blob/main/docs/BYOA.md) · [CLI](https://github.com/yetone/cumora/blob/main/agent-cli/README.md) | Agent 团队、本地 CLI daemon、自托管服务端地址；非默认全本地，权限需核实 |
| D06 | [Agent Skills 规范](https://agentskills.io/specification) · [规范源码](https://github.com/agentskills/agentskills) | 可移植技能、按需加载；不同 Agent 的工具/运行环境仍需适配 |
| D07 | [MCP 官方介绍](https://modelcontextprotocol.io/docs/getting-started/intro) | 工具、数据与资源接入，不负责科研调度 |
| D08 | [Agent Client Protocol](https://agentclientprotocol.com/get-started/introduction) | 客户端与 Coding Agent 的会话协议；使用实际支持的版本 |
| D09 | [Agent2Agent 官方文档](https://a2a-protocol.org/latest/) | 独立 Agent 服务之间任务、发现与产物交换；后期按需 |

## 建议后续领域工具（入口索引）

文献： [PubMed E-utilities](https://www.ncbi.nlm.nih.gov/books/NBK25501/)、[OpenAlex](https://docs.openalex.org/)、[Semantic Scholar API](https://www.semanticscholar.org/product/api)、[Europe PMC](https://europepmc.org/RestfulWebService)。这些入口仅作为后续工具候选，未验证具体 API 限额与接入配置。实验记录可按需参考 [MLflow](https://mlflow.org/)。

## 取得与复现

在本地运行 `python scripts/fetch_sources.py --list`，选择需要的 P02/Rxx/Dxx 等可获取项。`--fetch` 只下载 PDF 或 clone，不执行项目。脚本记下实际获取时间、Git commit 或文件 SHA256，避免误把 main 的后续变化当成当前快照。非下载型文档使用上述原始链接。

两份上传原始论文按原文件内容保留，未修改。其他论文及源码版权、许可分别以作者/项目声明为准。当前包不包含第三方源码、Skill 完整复制品或在线文档镜像，也没有为第三方项目预设许可证。
