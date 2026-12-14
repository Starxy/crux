# Crux 开发入口

先阅读 AGENTS.md、README.md、docs/01 至 docs/04 和 references/README.md。只维护 Co-Scientist 的本地假设探索。论文、补充伪代码、本地工程选择和实测结果分开记录。

从 `src/crux/workflow/supervisor.py` 理解研究计划、任务调度、迭代反馈和停止规则。用 `examples/co-scientist` 的离线示例验证改变，检查 `verify`、`replay` 和单智能体基线。命令见 [验收步骤](docs/04-本地启动与验收.md)。

不要引入自动执行实验、稿件评审或旧版运行兼容层。不得改写既有运行和失败记录。未授权时不要安装第三方依赖、调用计费模型、访问敏感资料、提交或发布代码。
