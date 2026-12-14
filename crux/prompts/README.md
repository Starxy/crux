# 论文提示词

[paper](paper/) 收录 Gottweis et al., *Accelerating scientific discovery with Co-Scientist*, Nature (2026)，[doi:10.1038/s41586-026-10644-y](https://www.nature.com/articles/s41586-026-10644-y) 的 [Supplementary Information](https://static-content.springer.com/esm/art%3A10.1038%2Fs41586-026-10644-y/MediaObjects/41586_2026_10644_MOESM1_ESM.pdf) Note 9 八段英文提示，以及 Note 8 伪代码中十处简短调用示例。`short_` 前缀表示后者。来源采用 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。排版差异包括移除页分隔符、合并过多空行、裁剪行末空白和去除示例外层标题。英文、标点、字段拼写和不一致的结束标志保留。来源页码和每段的 SHA-256 见 [manifest](paper/manifest.json)。

在仓库根目录运行 `python tools/extract_prompts.py` 即可核对本地 PDF、提取边界和每个文件。只在复核后使用 `--write` 重新提取。运行研究时无需 PDF 或 Poppler。

Note 9 的 9.1 是两种生成，9.2 是观测评审，9.3 是直接比较和高排名辩论，9.4 是可行性与跳出原思路，9.5 是系统反馈。其余角色、输入输出协议和执行约束由 Crux 按正文与伪代码补齐。短示例和详细示例重叠时优先详细版。
