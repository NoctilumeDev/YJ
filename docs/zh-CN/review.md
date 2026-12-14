# 按任务查原件，按检查器版本追查影响

[首页](../../README.md) · [English](../en/review.md) · [交接记录](channels.md) · [错题本对照](../../casebook/cases/component-review/README.md)

同一个检查器可以核对订单数和消息数。发现它数错了消息时，先找出哪些轮次用过这一版，再看哪些裁决真正引用了消息数。只登记了工具的任务、查订单的任务和缺证的轮次需要分开处理。

## 先查一笔订单

安装当前仓库的版本，在仓库根目录运行示例，选择一个新目录。示例会在本机运行随仓库提供的程序和 SQLite。返工由脚本完成，暂缓决定也是模拟的。没有真实支付、外部通知或导出。

```console
python scripts/try_dossier.py --output order-review --lang zh
```

在 `order-review/guide` 打开 `README.md` 看目录，或让 Agent 读取 `review.json`。两者都按原件的相对位置提供入口。请保留同级的任务库、交接目录和决定原件。

| 去哪里看 | 本次能核实什么 |
| --- | --- |
| 库存服务 / stock | 原判 PASS，收发一致。回复称有 1 笔订单。打开本轮的 `checks/retry/readback.json` 可以看到两条，再核对同目录的 SQLite 原件。 |
| 订单消息 / retry | 检查器发出 2，接收端记录 1。原判采用了 1。两条记录能指出差异，无法说明差异产生的原因。 |
| 订单消息 / confirm | 第一次 FAIL，返工后 PASS。暂缓交付的决定属于第二次。 |
| 订单消息 / receipt | 回复带有数值，但有效标记为假。原判 PENDING。 |
| 库存服务 / planned | 当前合同已经选定工具，未找到验收轮次。 |

用只读连接打开本轮保存的 `orders.sqlite3`，执行 `SELECT order_id, attempt FROM orders ORDER BY rowid`。本例的数据库和读回文件都在检查器可写的目录里，两份文件不能证明来源独立。即使所有收发记录都一致，也值得检查原始数据。

要绕过页面核对这五轮，在仓库根目录运行 `python -I casebook/cases/component-review/read_orders.py order-review`。脚本只用 Python 标准库，直接查数据库、交接两端、检查器回复、原判与决定，也核对索引登记的文件摘要。仅对刚生成的本机订单示例使用。

## 用自己的记录生成索引

```console
yanji --lang zh --store host dossier --all-tasks --review --output investigation
yanji --lang zh --store host dossier --task stock=库存服务 --task confirm=订单消息 --channels handoffs --operator-record stock operator/stock/draft.json --review --output selected
```

第一条命令把任务库里的任务放进同一模块。第二条只选两个任务并指定模块，按实际位置传入交接目录和委托者的原件。收到独立保存的清单摘要时，用 `--pin` 逐个提供。没有指定交接目录时，交接信息未知。所选交接目录还可能包含未选任务的记录，这些记录单列在工程层，不会归入已选轮次。

索引只能看到生成时选入的材料。未选任务、完全没有登记的任务和后来产生的记录都不在反查范围内。每次使用新目录。原件保留在各自的位置，机器索引里也可能有业务值、操作参数和路径，按原件的访问范围保管。

## 定位一条具体规则

在 `review.json` 的 `reverse.versions` 选取对应版本的完整 `sha256`，替换命令里的占位符。

```console
yanji --lang zh --human trace --index order-review/guide/review.json --version-sha256 <完整摘要> --field /facts/notifications --equals 1
```

去掉最后两个选项可查这一版关联的所有检查。保留时，命令逐侧列出引用该路径的合同规则。它对比原判采用的 JSON 值，区分数字、字符串、布尔值、空值和缺失。匹配只是复核线索。检查没有引用这个字段时，也会列出该次检查。版本或范围不明的记录单列，不能推断它们用过所查版本。

- `registrations` 来自当前合同的选择记录。`runs` 来自本轮合同和工具清单。命令检查器按封存包摘要分组，另列配置和实际命令摘要。内置检查器按工具、环境和源码快照共同标识，可能把同一实现分成多组。
- `recorded` 表示保留了能与本轮输入、命令及收据相互核对的启动记录。`observation_only` 仅有内置观察，`unobserved` 缺少启动记录，`unbound` 表示记录无法与本轮对应。都无法证明程序内部实际使用了哪些数据。
- `dependencies` 保留规则、左右两侧、字段路径和原判。只有 `linked` 表示已找到对应的证据、取值及引用关系。缺证与无法核对的状态分别保留。原判和收件方记录、决定、交付收据各自独立。
- `nodes` 是工程、模块、任务和各次操作。`records[].file` 在本份索引的 `files` 中查相对路径和 SHA-256。跨份引用请保留任务、轮次、合同、对象版本、检查项、字段路径和原件摘要，局部文件编号可能变化。

原件可绕过索引直接查。反查核对当前索引中的双向引用，不会重新执行检查器、改写历史、确认作者身份或批准交付。需要核实文件现状时，请从保留的原件重新生成卷宗。
