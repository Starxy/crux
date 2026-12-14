# Crux · Skill 驱动的 Co-Scientist

Crux 帮研究者从一个问题走到一组可检验的研究方案。它在当前 Codex 或 Antigravity 会话中运行。宿主检索、阅读和安排原生子任务，Crux 提供六类科研方法、证据要求和交付模板。无需安装其他 Skill、启动后台服务或配置模型密钥。

## 开始一次探索

在本地项目中打开本仓库，点名 [crux-co-scientist](.agents/skills/crux-co-scientist/SKILL.md)。在其他项目使用时复制整个 `.agents/skills/crux-co-scientist/` 目录到对应位置。交互入口为 Codex 的 `$crux-co-scientist` 和 Antigravity 的 `/crux-co-scientist`。

> 我想研究针对自动评审器反复优化科研方案会不会导致过拟合。只查公开资料，找出相互竞争的解释，比较验证方法后至少尝试一次修订。保留反证和未决问题，不调用其他助手做外审。

默认在能力与预算允许时创建原生子任务。看不到真实委派记录时只能报告自审。可以要求只用一个助手，或只复核已有方案。没有联网工具时仅使用已提供的材料，不能声称做过在线调研。

## 看一轮实际研究

[评审器更喜欢新版，方法真的改进了吗？](examples/reviewer-bias/README.md) 从四篇论文中相互制约的证据出发，留下两个未晋级的旧版本、两种拟议验证方法和两票换序判断。Codex 原生子任务和 `codex exec` 参与了原研究。随后由 Codex 主持，通过 Antigravity CLI 和 ACP 分别取得一份方法审查意见。原研究中的地区拒绝和后续成功记录均见[验证记录](VERIFICATION.md)。

## 想让另一款助手帮忙审查

说明接收方、允许发送的材料、次数和时限。主助手先准备匿名任务，按照[外审规程](.agents/skills/crux-co-scientist/references/external.md)使用可选脚本调用 `agy` 或 `codex exec`，也可通过 Antigravity 的 ACP 服务端审查。不会自动发送整个工作区。授权前先核对材料和环境权限，真实调用会消耗相应账户额度。

## 离线检查

核心流程无需脚本。可选工具使用 Python 3.12+ 标准库。下例复核已保存的真实案例，不调用模型。

```powershell
$tools = ".agents/skills/crux-co-scientist/scripts"
python "$tools/records.py" check examples/reviewer-bias/study.json
python "$tools/records.py" standings examples/reviewer-bias/study.json
python "$tools/reviewer.py" check examples/reviewer-bias/task.json examples/reviewer-bias/answer.json
python -m unittest discover -s tests
```

[文档索引](docs/01-建设方案.md) · [启动与验收](docs/04-本地启动与验收.md) · [完整设计](docs/05-Skill驱动的Co-Scientist.md) · [跨工具调研](docs/06-多Agent审查调研与接入设计.md) · [验证记录](VERIFICATION.md)

当前版本不提供旧版 Python 工作流和历史格式兼容层。保留以前的研究材料与失败记录，本版本不自动迁移或覆盖它们。模型意见和 Elo 表示审查与比较结果，不能证明科学结论。
