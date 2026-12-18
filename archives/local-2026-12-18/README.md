# 2026-12-18 本地材料归档

[English](README.en.md)

保存本地尚未在远端 Git 历史中匹配的源码、文档和审阅辅助材料。每个文件的原位置、基准提交和 SHA-256 记录在 [source-manifest.json](source-manifest.json)。文件按原工作区分开保留，不将诊断实现替换到产品源码中。

原始日志、审阅包和实验记录存放在 [历史材料 Release](https://github.com/NoctilumeDev/test/releases/tag/local-archive-2026-12-18)；Release 的归档清单逐文件记录原位置、归档成员和 SHA-256。既有失败和成功记录一并保留，原始字节不改写。

这是材料保存分支，不是新的产品验收或正式版本。构建缓存、可重建虚拟环境和私人配置不纳入公开证据包；被排除的材料不会据此删除。

后端候选提交 `9135d361fc90cff092aecb8ab44e8e3acdf2bd73` 已在 PR #10，前端候选提交 `3f70f3384a7d79a33a36aafe8bad24173fe34916` 已在 PR #11。两者仍为候选，不在此归档中合并。
