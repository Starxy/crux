# 打包检查

- 两份原论文 PDF 通过页数读取和 SHA256 校验（Co-Scientist 28 页；ScientistTwo 71 页）。
- 全部 JSON 可解析，示例假设通过 JSON Schema 校验，四份 schema 本身通过 Draft 2020-12 schema 检查。
- 获取脚本的 Python 语法、`--list` 与本地两份 PDF 校验命令已测试。
- 尚未测试联网下载、克隆、第三方 Agent CLI 或真实科研实验。
- 本次更名为 Crux：更新根目录、项目名称、建议 CLI 和 Python 包路径；两份原始 PDF 与其余参考资料保持不变。
- 已定位 Co-Scientist 官方 120 页补充 PDF，当前容器 DNS 无法解析外部域名且下载工具失败，因此仅提供官方链接与按需获取脚本。
