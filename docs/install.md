# 安装 Crux 的科研技能

在**要使用技能的项目**中执行安装命令。安装只需要选择工具和技能，不必把 Crux 仓库放进研究项目。这里以 Codex 为例。

## 从 GitHub 安装

准备 Git 和包含 npm、npx 的 Node.js。本文按 [Skills CLI](https://github.com/vercel-labs/skills) 1.11.0 验证，该版本要求 Node.js 22.20 或更高版本。首次使用 npx 时可能提示下载 CLI。

```bash
npx skills add Starxy/crux --list
npx skills add Starxy/crux
```

第一条只列出来源仓库中的技能。第二条可交互选择。已知需要哪些技能时，从下表选一条命令运行即可。

| 想安装的内容 | 当前项目的安装命令 |
|---|---|
| Co-Scientist 整套工作流 | `npx skills add Starxy/crux --skill co-scientist "co-scientist-*" --agent codex` |
| 仅主入口，含课题设计、分析与研究笔记 | `npx skills add Starxy/crux --skill co-scientist --agent codex` |
| 仅证据核查、审稿与返修 | `npx skills add Starxy/crux --skill co-scientist-reflection --agent codex` |
| Crux 的所有公开技能 | `npx skills add Starxy/crux --skill "*" --agent codex` |

整套命令中，`co-scientist` 选择入口，`"co-scientist-*"` 选择同组模块。保留引号，防止 shell 提前展开通配符。安装一个技能时，CLI 只复制该技能的目录。需要正式计分、近邻图或详细报告模板时，安装对应模块或整套工作流。

- **选择宿主**。把 `codex` 换为 `claude-code` 或 `cursor` 等[受支持的宿主标识](https://github.com/vercel-labs/skills/blob/main/docs/agents.md)。不同宿主的调用语法与目录可能不同。
- **安装位置**。默认作用于当前项目。需要跨项目共用时才加 `-g`。无法使用符号链接的环境可加 `--copy`。在自动化环境中可用 `-y` 跳过确认，先检查安装范围与同名技能。参见[命令参数](https://github.com/vercel-labs/skills/blob/main/docs/commands.md#skills-add)。
- **安装与运行**。日常研究使用宿主已有的工具。近邻和 Elo 脚本可分别独立运行。完整的[持续研究](../skills/co-scientist/references/runtime.md)需要七项技能和带 SQLite 的 Python 3.10+，无需第三方 Python 包或数据库服务。自动执行器使用已登录的 Codex CLI，Windows 上需要原生 `codex.exe`。其他宿主可通过领取与提交接口接入，实际并发与上下文隔离需另行验证。

## 从本地安装

在 Crux 根目录用 `npx skills add . --list` 检查当前工作树。要试用尚未推送的改动，切换到一个空白项目，用本地仓库路径代替 `Starxy/crux`。例如，Crux 和研究项目位于同一父目录时可运行以下命令。

```bash
npx skills add ../crux --skill co-scientist "co-scientist-*" --agent codex
npx skills list --agent codex
```

在 Crux 仓库内开发时，可以直接让宿主读取 [skills/co-scientist/SKILL.md](../skills/co-scientist/SKILL.md)。若希望 Codex 在仓库内按名称发现这些技能，也可在仓库根目录执行以下命令。

```bash
npx skills add . --skill co-scientist "co-scientist-*" --agent codex
```

仓库的 `skills/` 是发布源。Codex 从项目的 `.agents/skills/` 读取安装副本。两者不会自动同步。编辑源码后，重新执行安装命令即可刷新副本。若安装副本有手工改动，先保留这些改动。

## 确认安装结果

在目标项目运行 `npx skills list --agent codex`。整套安装应看到 `co-scientist` 和六个以 `co-scientist-` 开头的模块。项目级主入口应在 `.agents/skills/co-scientist/SKILL.md`。打开目标项目后，在 Codex 中试一条请求。

```text
$co-scientist 我只有两期汇总数据。请判断哪些变化可以复算，
哪些差异还不能归因，给我一项优先检查。
```

只安装了某个模块时，用对应名称调用，如 `$co-scientist-reflection`。若找不到技能，先核对运行命令的目录与所选宿主，再检查安装后的文件和宿主列出的技能名称。

安装整套后，可以在研究项目中做一次不调用模型的检查。应列出七项指引的校验值、`calculators` 为 `verified`、`model_calls` 为 0。

```bash
python -I -S .agents/skills/co-scientist/scripts/runtime.py doctor
```

这项检查验证本地指引与计算脚本。实际发起研究还需要获准使用执行器和模型配额。终端的 `start` 与 `run` 只有显式加上 `--codex` 才能调用 Codex。研究材料、进度和结果放在技能目录之外。

**列表显示 `Agents: not linked` 时**，先打开目标项目，查看 Codex 是否列出了对应技能。我们在没有 Codex 配置目录的环境中看到了这行提示，Codex 仍能从项目目录加载技能。CLI 的宿主检测和 Codex 的实际加载需要分别确认。

## 手动复制或导出 ZIP

从 [skills/](../skills/) 复制所需的**技能目录本身**到目标项目的技能目录。不要多套一层 `skills/`。更新时先保留本地修改，避免把不同版本的同名文件混在一起。

在开发仓库根目录执行以下 PowerShell 命令，可从已提交的版本导出 Co-Scientist 整套 ZIP。将压缩包解压至目标技能目录即可。

```powershell
$stamp = git log -1 --format=%cI -- skills/co-scientist "skills/co-scientist-*"
git -c core.autocrlf=false archive --format=zip --mtime=$stamp --output=co-scientist-skills.zip HEAD:skills co-scientist "co-scientist-*"
```

压缩包保留各技能的指引、脚本和示例输入。仓库文档、测试与研究案例不随技能安装。
