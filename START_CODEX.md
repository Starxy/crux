# Crux 开发入口

先读 AGENTS.md、README.md、docs/01 至 docs/04 和 references/README.md。架构与跨工具调研见 docs/05、docs/06。论文、第三方项目、设计选择和实测结果分开记录。

核心交付是 `.agents/skills/crux-co-scientist/`，包含唯一的 SKILL.md、六个自编角色说明、模板、可选的标准库工具。保持无脚本研究路径可用。不要引入其他 Skill、私有 Agent 运行时、旧版兼容层、实验执行或投稿工作流。宿主负责原生委派，不要在 Python 中另写科研调度器。

以 examples/reviewer-bias 的真实记录验证离线工具。优先用小规模真实研究审查方法与宿主接入，避免维护大型模拟数据。执行 `python -m unittest discover -s tests`。不得改写已有研究记录或读取 Agent 凭据。未经授权不得安装第三方包、调用计费模型、访问敏感资料、提交或发布代码。
