# 论文依据

| 来源 | 查阅位置 | 用途 |
|---|---|---|
| Gottweis 等，[Accelerating scientific discovery with Co-Scientist](https://www.nature.com/articles/s41586-026-10644-y)，Nature (2026) | Fig. 1、Methods | 核对角色分工、研究者参与和假设演化 |
| [Supplementary Information](https://static-content.springer.com/esm/art%3A10.1038%2Fs41586-026-10644-y/MediaObjects/41586_2026_10644_MOESM1_ESM.pdf) | Note 3 消融、Note 8 伪代码、Note 9 示例提示 | 分辨公开的设计思路和本项目自行选择的规则 |

本机曾核对以下 PDF 的 SHA-256。使用 Skill 无须下载论文。原件和第三方项目源码不纳入技能包。

- `papers/Co-Scientist-Nature-2026.pdf`  —  `351f49d89d2f4f4ed84eed4225c09cc95470c41aa3becd0aa3e06b3bd8ba54c3`
- `papers/Co-Scientist-Supplementary.pdf`  —  `e5595509a10da6e4d24c7df399d0f60e922d628cf1647df3880f8b0ba1c93fbc`

## 随包的英文片段

2026-12-15 核对 Note 8 伪代码中的 10 条短提示（PDF 第 58–61 页）与 Note 9 的 8 段长示例（第 62–69 页）。按[角色和方法](../docs/02-论文机制与复现要点.md)索引。原文来自 Gottweis 等上述论文的补充材料，遵循 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。各角色的索引保留出处、许可与排版处理说明。资料只作方法参考，工具、检索和研究权限由宿主及用户决定。

[校验清单](../tests/paper_prompts.json)按文件记录角色、Note、PDF 页码与 SHA-256。仓库单元测试会检查片段原始字节。本机有上述补充材料和 `pdftotext` 时，再从对应页提取 UTF-8 文本，仅略过空白后匹配整段，覆盖跨页续文。2026-12-15 的本机核查中，18 段都能在所列页内匹配。
