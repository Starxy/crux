# 在 Crux 中工作

做研究时，从 [主 Skill](.agents/skills/co-scientist/SKILL.md) 进入，按问题选模块。只做一项分析时可以直接点名对应 Skill。让宿主沿用当前项目的工具和权限。

维护本包时，先读 [开发约定](AGENTS.md)、[使用说明](README.md)、[设计](docs/01-建设方案.md)、[研究方法](docs/02-研究方法与边界.md)、[工程约定](docs/03-工程设计.md)、[验收](docs/04-本地启动与验收.md)和[资料索引](references/README.md)。

每种方法在所属模块内说明何时使用、需要什么材料、如何判断、结论受哪些条件限制。只把适用条件和必需的操作放入 `SKILL.md`，长例与分支说明放在相应模块的 `references/` 下。保持六个模块能单独使用。涉及学术主张时，按[资料与证据](references/README.md)核对实际出处。

只在变更近邻或计分规则时修改对应脚本、算例与测试。试跑放在被 Git 忽略的 `workspace/` 或仓库外的临时目录。执行 `python -B -m unittest discover -s tests -v`。分发前按 README 导出并在独立目录复测。
