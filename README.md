# Crux · 本地多智能体科研工作流建设资料包

版本：v0.1 方案与启动资料 | 整理日期：2026-12-12

项目名称：Crux；建议仓库名：`crux`；建议 CLI：`crux`；Python 包名：`crux`。

An agent-native research harness for scientific exploration, hypothesis evolution, and empirical validation.

目标：利用现有 Codex、Antigravity、Agent Skills 等成熟运行框架，搭建可独立调用的科研评价、选题探索、假设演化与计算实验验证工作流。参考 Co-Scientist 与 ScientistTwo，但不复刻其专有基础设施，也不以自动生成论文作为首要目标。

这是一套可直接交给 Coding Agent 的需求、设计、参考资料及原型模板，不是已经完成部署或经过集成测试的软件。研究状态和代码以本地为主，允许按授权调用在线模型与文献服务。

## 开始顺序

1. 先读 `docs/01-建设方案.md`（目标、技术选型、工作流、分阶段边界）。
2. 读 `docs/02-论文机制与复现要点.md` 与 `docs/03-工程设计.md`，确定最小可行范围。
3. 根据 `docs/04-本地启动与验收.md` 先验证现成工具，不急于开发完整平台。
4. 参照 `references/README.md` 走查原始材料；若需下载外部资料，使用 `python scripts/fetch_sources.py --list` 查看，按需执行 `--fetch`。默认不下载、不安装、不执行第三方代码。
5. 在此目录初始化本地 Git 仓库，将 `START_CODEX.md` 中的启动指令交给 Codex；也可手动使用 Antigravity。
6. 用 `examples/cell-perturbation/research-goal.md` 或自己的实际课题开展第一轮试验。示例是待检验的方法学研究目标，不是已成立的研究结论。

## 文件导航

| 文件 | 用途 |
|---|---|
| `AGENTS.md` | 面向本资料包后续开发 Agent 的项目约定 |
| `START_CODEX.md` | 可直接复制使用的项目启动指令 |
| `docs/01-建设方案.md` | 功能需求、总体方案、技术决策 |
| `docs/02-论文机制与复现要点.md` | 两篇论文的精读索引、参数、可复用机制与限制 |
| `docs/03-工程设计.md` | 数据模型、任务协议、调度、评分、实验隔离 |
| `docs/04-本地启动与验收.md` | 验证现成方案、开发顺序、对照评价 |
| `references/README.md` | 原始论文、官方补充资料、项目、协议及阅读优先级 |
| `references/sources.json` | 机器可读来源清单及本地取得方式 |
| `references/papers/` | 两份用户上传的原始 PDF（内容原样保留） |
| `scripts/fetch_sources.py` | 可选下载官方补充材料或克隆指定仓库，记录版本和哈希 |
| `templates/` | 研究对象、任务和评价模板 |
| `schemas/` | 最小结构化输出契约示例 |
| `examples/cell-perturbation/` | 计算生物学方法研究的试点 |

## 已有资料与未完成事项

- 两份原论文已在本包中；Co-Scientist 120 页官方补充信息已在线定位，但打包环境无法解析外部域名且下载工具失败，未收入二进制 PDF。提供官方直链与可在联网本地运行的下载脚本。
- 第三方源码与官方在线文档未整仓打包；保留原始链接，并提供选择性克隆。实际版本由获取时的 commit 决定，不能称为 2026-12-12 的固定源码快照。
- 外部项目能力根据公开说明整理，未进行实机联调；具体 CLI、订阅权限、沙箱、模型访问与许可证需在本机确认。
- 所有默认搜索规模、数据契约、角色划分、阶段划分均为本地实现建议，不是论文报告的统一配置。
