# 在 Crux 中工作

## 用仓库里的技能做研究

从[首页](README.md)按任务选择工作流。三种工作流都从 [`co-scientist`](skills/co-scientist/SKILL.md) 开始。在研究项目里，按[安装指南](docs/install.md)同时安装主入口和六个模块。

- [课题设计](workflows/study-design/README.md)从方向或初步结果开始，给出关键比较和可行方案。
- [论文写作与返修](workflows/manuscript-revision/README.md)从原稿、证据和审稿意见开始，按要求交付改稿或回信。
- [Co-Scientist](workflows/co-scientist/README.md)适合探索相互竞争的解释、审查假设和选择检验。持续研究需要整套安装，按[运行指南](skills/co-scientist/references/runtime.md)先查执行权限、材料与已有研究目录。按[检索说明](skills/co-scientist/references/sources.md)明确可访问的项目资料、可公开的检索词与需要独立核实的前提。

## 维护仓库

先读[开发约定](AGENTS.md)、[使用说明](README.md)、[设计](docs/01-建设方案.md)、[研究方法](docs/02-研究方法与边界.md)、[工程约定](docs/03-工程设计.md)、[验收](docs/04-本地启动与验收.md)和[资料索引](references/README.md)。

修改技能时编辑 `skills/` 中的源文件，修改组合方式时编辑 `workflows/`。不要手改宿主的安装副本来代替源码改动。试跑放在被 Git 忽略的 `workspace/` 或仓库外的临时目录。先运行 `python -B -m unittest discover -s tests -v`，发布前再按[验收说明](docs/04-本地启动与验收.md)检查真实安装。更改持续调度时，对照[交接与验收条件](docs/05-Co-Scientist调度与验收.md)和[阶段计划](plan.md)，用[仪表的存档](examples/sensor/README.md)做离线回归。真实模型评测与离线模拟按[同一份设计](examples/scaling/protocol.md)分开报告。
