# Crux

Crux 在本机复现 [Google Co-Scientist 公开的科研流程](https://www.nature.com/articles/s41586-026-10644-y)。给它研究目标、可用材料、评价标准和资源上限，它会生成可检验的竞争解释，审查证据，组织比较，让新版本重新参赛，最后给出研究综述和下一步检验建议。

**从哪里开始**　[本地运行与恢复](docs/04-本地启动与验收.md) · [九项机制对照](docs/02-论文机制与复现要点.md) · [原文提示词](crux/prompts/README.md) · [验证记录](VERIFICATION.md)

## 先在本地检查

需要 Python 3.12 或更新版本。源代码运行仅使用标准库。从仓库根目录执行，以下命令不会请求模型。

```powershell
python -m unittest discover -s tests
python -m crux start examples/evaluator.json --provider openai --out workspace/demo --prepare-only
python -m crux status workspace/demo
```

示例问题是如何分辨固定评审器推动的研究改进和偏好适配。换题时复制 [研究配置](examples/evaluator.json)，修改 `goal`、`criteria`、`constraints`、`sources` 和 `limits`。启动目录必须是新路径。默认只检索提供的材料。只有选择 Crossref 并显式启用公开查询时才会向其发送检索词。

## 启动研究

下面第一条命令会将目标和相关资料发送到 OpenAI Platform 并消耗额度。示例上限为 104 次模型请求、440,000 个 Token 和 1,200 秒。使用固定模型 `gpt-6.1-terra`。密钥在终端隐藏输入，也可预先设置 `OPENAI_API_KEY` 后省去 `--ask-key`。请勿把密钥写入研究配置。

```powershell
python -m crux resume workspace/demo --ask-key
python -m crux audit workspace/demo
```

运行中可从另一终端执行 `python -m crux pause workspace/demo`。正常暂停会等在途任务返回。恢复和故障处理见[操作手册](docs/04-本地启动与验收.md)。本地 Codex CLI 也可作为单次推理通道，使用自己的官方登录，额外上下文要单独估算。

## 读结果

| 文件 | 用途 |
|---|---|
| `report.md` | 从综述、候选、反例、分歧和推翻条件决定下一步 |
| `citations.json` | 按任务核对来源、位置、摘引和所称关系 |
| `graph.json` | 查看全部语义关系、分组和父子版本 |
| `study.json`、`audit.json` | 复核状态、模型用量、回执检查和逐场重算结果 |
| `crux.sqlite3` | 保留队列、尝试和上下文，继续未完成的研究 |

独立 Python 调度器根据待审提案、配对覆盖、方法表现和剩余额度分配任务。外部模型只处理当前请求。程序管理预算、恢复、证据定位和计分。项目 Skill 是可选入口，运行不依赖宿主持有长会话或调度子智能体。

## 已验证到哪一步

2026-12-14 的本机验证覆盖 Note 9 全部八段英文提示。修正后的短流程实际使用 45 次 Terra 请求完成三份提案、三场比赛、两轮反馈和终稿。三份提案都存在证据缺口。另有[强单助手与两档计算量对照](VERIFICATION.md#计算量对照)，已冻结输出，尚无独立评审。运行成功和 Elo 排名都不能证明发现成立或增加计算量必然带来收益。

[调度和存储设计](docs/03-工程设计.md) · [文献与证据边界](docs/10-文献检索与证据核查.md) · [三份第三方实现对照](docs/07-三种Co-Scientist开源实现对照.md) · [资料索引](references/README.md) · [开发入口](START_CODEX.md)
