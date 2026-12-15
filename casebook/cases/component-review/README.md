# 两次通过，一次超卖

[English](README.en.md) · [错题本](../../README.md) · [验迹首页](../../../README.md)

只看检查器上报的成功订单数和验迹原判，会把两次超卖和一次正常订票混在一起。再看信道能发现传递时的改值。要分辨检查器一开始就报错的情况，还得对照本轮订单原件。

在仓库根目录，用安装了当前包的 Python 运行。指定一个新目录。脚本会执行本仓库的订票示例，写入模拟的暂缓决定，不导出程序。

```sh
python -I casebook/cases/component-review/run.py --output runs/ticket-review
```

| 预先安排的情况 | 数据库成功单数 | 宿主收到的单数 | M 原判 | 交接差异 |
| --- | ---: | ---: | --- | --- |
| 有缺陷，正常取证 | 2 | 2 | FAIL | 0 |
| 检查器先报错 | 2 | 1 | PASS | 0 |
| 传递时改值 | 2 | 1 | PASS | 1 |
| 检查器未保留两端记录 | 2 | 2 | FAIL | 2 |
| 已修复，正常取证 | 1 | 1 | PASS | 0 |

[计划](plan.json)先列出 18 个组件的 41 项已有测试、预期交接位置和对照结果。完整测试用 `python scripts/test_all.py` 另跑。每项只证明其检查的性质，例如进程留证无法证明云端隔离，Agent 回复无法证明模型实际输入。版本反查另由组件索引测试覆盖。

[运行程序](run.py)从本轮 SQLite 的 requests 表独立计数，同时核对留存的逐单读回。两者仍在本机，不能证明检查器无权修改数据库。查看各次的 `guide/index.json` 和对应原件。错题本的 [可区分性检查](../../v3.1/distinguish.py)用 `worlds.json` 比较答案不同的样本对，依次加入交接差异和逐单读回，剩余无法区分的对数应为 2、1、0。没有把轮次编号当成识别超卖的依据。

`result.json` 还记录独立生成的 27 类交接、54 份端点记录在卷宗中的位置。它们只测协议和归类，单独放在 `protocol-only`。旧版 3ce8507 把向上解释的发出和可查阅两端都列在 00。现在两端与裁决相关说明同列 05，仍按来源区分。检查器的 observation.json 放在 04，与 03 的原始材料分开。任何一个对照不符都应查明原因，不能据此给业务发放交付资格。

## 在浏览器里回查同一版检查器

另一个[订单示例](../../../docs/zh-CN/review.md)把检查器用在库存、订单消息两组任务上。生成中文示例后，可以选择在装有 Playwright 和 Chromium 的测试环境中运行以下命令。验迹生成和打开卷宗都不依赖它们。

```sh
python -I casebook/cases/component-review/browser.py order-review
```

只用本机可信示例。脚本在离线浏览器内检查 18 个入口、两个范围和两种语言，包括筛选合同字段、复制引用、核对原判和决定。它单独核对证据齐全检查 FAIL、消息数未判断、整轮 PENDING，并逐份比较打开页面前后的文件摘要。没有测量人的理解程度。

## 复核 Codex 接口

在安装了 [MCP 可选依赖](../../../docs/zh-CN/codex.md)的环境中，用上面的中文订单示例运行第一条命令。第二条命令另需 Playwright 和 Chromium。输出文件名须未被占用。

```sh
python -I casebook/cases/component-review/mcp_probe.py order-review panel.html
python -I casebook/cases/component-review/mcp_ui.py panel.html
```

第一步用 SDK 启动已安装的服务，从查询结果找到库存轮次，读出订单并验证11 种错参或错配。第二步把刚取到的界面放进本地模拟的客户端，在三种宽度下检查点击前后的显示、核验同一条引用、切换语言和外观。两步都不会调用模型。客户端能否在当前对话中显示工具入口，需要另查实际客户端。

再做一次[按行数核对的对照](../../../docs/zh-CN/evidence.md)。在 `try_dossier.py` 加 `--bind-rows --portable`，为 `read_orders.py`、`mcp_probe.py` 和 `browser.py` 加 `--bind-rows`。库存原件仍是两行，回复仍是 1，原判变成 PENDING。

## 27 条交接路线，两端各保存了什么？

先读[独立清单](handoffs.json)。它列出了每条路线的发送方、另一方、查证入口和预期记录。程序向人提供文件时，另一端只能写“可查阅”。要证明人确实看过或批准过，还要查单独的记录。

在仓库根目录执行。前两步需要安装本仓库的 MCP 可选依赖，最后一步另需 Playwright 和 Chromium。用两个新目录保存记录和卷宗。

```sh
python -I casebook/cases/component-review/handoffs.py probes
python -I casebook/cases/component-review/read_handoffs.py probes copies --all
python -I casebook/cases/component-review/handoff_browser.py copies
```

1. 每条路线各做 29 组对照。既要接纳键顺序变化和等值小数，也要指出哪一端缺失、哪一个编号错配、哪一个值或附件改变。另让两端同时写错，检查它们各自是否满足清单。
2. 从每份卷宗反查两端原件和附件。对相同值、相邻大整数和相邻小数，逐个从 18 个组件入口查看归属，再用 MCP 按文件摘要和字段位置读取。
3. 浏览器在中英文页面核对五种差别。每次都从屏幕上的数值点回原件，检查复制的引用和磁盘中的字段。

这里用真实订票轮次定位，收发方由实验程序模拟。这个清单没有提交该轮合同指定的实际请求，卷宗应保留 `UNCONFIRMED_PLAN`。783 组对照都通过也不能替外部厂商证明其记录来源。

## 查一项用了多少时间和信息？

一次小规模本地实验用独立的 Codex CLI 会话，各查四个关于字符串匹配的问题。先固定答案、每次使用的工具和 AB、BA、BA、AB 的次序。A 用本地对照工具一次取回三份完整 JSON。B 通过 `inspect_scope` 只取同一轮的一条要求。每次都只调用一次工具。八份答案的原值、回复、采用值、规则结果、原判、轮次、字段位置和摘要前缀都与预期一致。

A 的工具回复合计 30,643 字节，B 为 11,773 字节，均按 UTF-8 计。从启动到退出，平均各用 21.24 秒和 17.0 秒。整个会话未缓存的输入合计为 32,422 和 31,933 个 token，差距很小。[八次测量记录](lookup-pilot.json)只回答这几次查证花了多少成本。人的阅读时间和返工率还需要单独测量。
