# Crux · Co-Scientist 的本地实现

Crux 按照 Google Co-Scientist 公开的研究流程，把一个目标转化为多份可检验的科研提案，保留反例、失败、版本、对阵和未决问题。执行核心为独立 Python 调度器。使用 OpenAI Platform 或 Codex CLI 完成单次推理，不依赖宿主持续管理任务。

[本地启动与验收](docs/04-本地启动与验收.md) · [论文对照](docs/02-论文机制与复现要点.md) · [原版提示词](crux/prompts/README.md) · [文档索引](docs/01-建设方案.md) · [验证记录](VERIFICATION.md)

代码以 Python 3.12+ 标准库为基础，仓库根目录执行 `python -m unittest discover -s tests`。模型实际调用会消耗额度。模型提出的假设和 Elo 排名都需要独立科学验证。
