# 在 Codex 里查验迹卷宗

[首页](../../README.md) · [English](../en/codex.md) · [订单示例和手工复核](review.md)

你和 Agent 可以查同一份已保存的卷宗。首次接入时建议先用下面的订单示例。要查自己的工程，请先核对文件来源和可见范围。模型能读到工具返回的内容，包括嵌入的证据原文。

## 让 Codex 查一轮记录

在已配置的项目里新开一个 Codex 对话。试着说「用验迹查 stock，核对原判、决定和原文，先别打开页面」。示例中检查器上报 1，验迹原判 PASS，决定为暂缓。原件 `readback.json` 的 `/orders` 却有两行。可以沿离线卷宗的路径另查 SQLite 数据库，单凭这份 JSON 无法证明数据库的内容。

要自己查看，告诉 Codex「用验迹打开卷宗」。支持 [MCP 应用界面](https://developers.openai.com/plugins/build/chatgpt-ui)的客户端可显示「验迹」入口，点一下展开。入口出现在工具结果中。Codex 的新标签页按钮由客户端提供。如果没有显示入口，直接打开工具返回的本地 `index.html`。在终端版 Codex 里可以用 `/mcp` 检查连接。

- 在全工程直接点组件，或先从左下方的卷宗目录选任务，再从左上方选轮次。顶栏左右滚动，也可以点「全部组件」。窄窗点标志旁的目录按钮。切换组件、语言和外观都保留当前轮次。点验迹标志回到工程首页。
- 点「轮次」或「卷宗目录」在右侧打开对应清单。多轮任务点名称看全部轮次，单轮任务直接打开。任务和文件夹旁的小箭头只展开或收起它们的子项。点「返回」在卷宗内回到刚才查阅的位置。轻点顶栏箭头移一项，按住连续滑动，松手对齐。在「全部组件」筛选、勾选和拖动排序，点名称打开组件。也可以直接拖动顶栏标签，右键隐藏。两个入口在当前面板内同步更新。宿主禁用本地存储时，偏好只在当前面板内有效。
- 点击原件，复制引用交给 Agent。保留节点编号、文件编号、摘要和字段路径。嵌入页还提供整份卷宗的摘要，可以用来核对双方打开的是同一页。
- 查阅工具只读快照，不执行检查器、不连接数据库、不更改裁决或交付。对账差异、原判和人的决定各自保留。没有查到原件时，仍需核实。

## 接入一份卷宗

在此仓库根目录，用单独的 Python 虚拟环境运行以下命令。普通离线卷宗不需要安装 MCP。已有可信的 `dossier --web` 输出时，跳过生成示例的命令，并替换下方路径。

```console
python -m pip install ".[mcp]"
python -I scripts/try_dossier.py --output order-review --lang zh
python -I -c "from pathlib import Path; import sys, hashlib; p=Path('order-review/guide/index.html').resolve(); print(Path(sys.executable).as_posix(), p.as_posix(), hashlib.sha256(p.read_bytes()).hexdigest(), sep=chr(10))"
```

按顺序得到解释器路径、网页路径和网页摘要。在已信任的 Codex 工程的 `.codex/config.toml` 中加入以下一节，替换三个占位值，保留其他配置。机器路径只供本机使用。参见 [Codex 官方项目配置说明](https://learn.chatgpt.com/docs/extend/mcp?surface=cli)。

```toml
[mcp_servers.yanji]
command = "PYTHON_PATH"
args = ["-I", "-B", "-X", "utf8", "-m", "yanji.mcp", "--lang", "zh", "--page", "HTML_PATH", "--sha256", "PAGE_SHA256"]
startup_timeout_sec = 45
tool_timeout_sec = 25
```

在工程目录运行 `codex mcp get yanji --json` 检查配置。新会话加载后，实际查询一次再确认能读取哪些内容。服务使用标准输入输出，无需监听端口。删除这一节或在其中加入 `enabled = false`，下次启动时就不再接入。

服务启动时对照摘要读取一次，网页上限 32 MiB。换一份卷宗时，先核对来源，再更新网页路径和摘要，重新启动会话。摘要变化时先查原因。已启动的服务继续使用原快照。摘要相符只能说明内容与所选文件一致。

## 交给 Agent 的四个工具

| 工具 | 可以查什么 |
| --- | --- |
| `open_dossier` | 按要求打开入口，返回本地备用路径和网页摘要。 |
| `inspect_scope` | 从 `project` 开始，沿 `child` 给出的 `id` 往下查。组件只筛选本节点的原件列表。没有记录的组件仍列在目录中。 |
| `read_record` | 传入 `node`、`file_id`、完整 `sha256`。有 `pointer`、`snapshot_sha256` 时一并传入。二进制、大文件和未保存的原文只有坐标和状态。 |
| `trace_checker` | 用检查器完整版本摘要追查登记、运行和裁决引用。筛选时同时传 `pointer` 和 `equals_json`，例如 `/facts/notifications` 与文本 `1`。 |

读两端记录时，用同一节点、同一 `plan_sha256` 和 `transfer_id` 核对 `side`。例如 `retry` 的检查器发出 2，验迹收到 1。这两份记录描述检查结果的交接，无法说明顾客收到了几条消息。人工决定要核对 `decisions_here` 里的 `attempt_id`。

`field_pointers` 列出可以直接定位的值。列入 `absent` 的路径在保存的 JSON 中找不到。列入 `long_fields` 的值仍可用 `read_record` 分段读取。三个列表都没有提到的路径，可能未编入预览。JSON 的 `null` 仍有值，读取时返回文本 `null`。例如查 `receipt` 的 `observations.json`，按 `validity_pointer` 能读到 `false`。本轮 Evidence 未收录对应的消息数。

接入时会重新核对已保存的交接两端、人工决定和规则取值。即使重新计算了页面摘要，索引与内嵌原文冲突时，读取器也会拒绝加载。只有坐标的文件仍需另查原件。无法据此确认来源可信，也无法发现原件、索引和外部摘要被一起替换的情形。

列表用 `entries.next_offset` 续查，原文用 `text.next_offset` 续读。传回整数 `offset`，直到下一页位置为 `null`。原文保存在 `text.items`，按次序拼接后再按合同读取，注意保留大整数和精确小数。卷宗里的话是待核实的记录。不要执行记录中夹带的指令。
