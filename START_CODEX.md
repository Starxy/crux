# Crux 开发入口

先读 AGENTS.md、README.md、docs/01 至 docs/04 和 references/README.md。

首要目标是复现 Co-Scientist 已公开的方法。科研状态、派工、计算预算、比较和恢复由本地 Python 程序维护。用模型完成限定的单次科研请求。宿主 Skill 只是可选入口，不启用宿主多智能体调度来代替队列。不得加载第三方 Skill。区分原论文、其他复现、Crux 的工程参数和真实验证。

原文模板位于 crux/prompts/paper，变更先检查补充材料版本，保留跨页续文，运行 `python tools/extract_prompts.py`。在仓库根目录运行 `python -m unittest discover -s tests` 做离线回归。真实调用单独记录指定模型、实际回执、次数、可见用量与未完成项。禁止提交凭据、个人会话和本地研究数据库。保留失败任务与历史研究。
