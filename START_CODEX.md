# 在 Crux 中工作

做研究时，从 [主 Skill](.agents/skills/co-scientist/SKILL.md) 进入，按问题选模块。只做一项分析时可以直接点名对应 Skill。让宿主沿用当前项目的工具和权限。

维护本包时，先读 [开发约定](AGENTS.md)、[使用说明](README.md)、[设计](docs/01-建设方案.md)、[论文对照](docs/02-论文机制与复现要点.md)、[工程约定](docs/03-工程设计.md)、[验收](docs/04-本地启动与验收.md)和[资料索引](references/README.md)。

改变研究策略就改对应的 `SKILL.md` 或角色内的使用说明，保持其他模块能单独使用。原文片段保留在 `references/paper/`，改编方法写进各自的 `references/prompts.md`。修正原文时先对照[补充材料和页码](references/README.md)，再同步测试清单。

只在变更近邻或计分规则时修改对应脚本、算例与测试。试跑放在被 Git 忽略的 `workspace/` 或仓库外的临时目录。执行 `python -B -m unittest discover -s tests -v`。分发前按 README 导出并在独立目录复测。
