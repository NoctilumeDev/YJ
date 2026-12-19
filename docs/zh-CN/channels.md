# 信道与卷宗

[首页](../../README.md) · [English](../en/channels.md) · [公共 JSON](messages.md) · [旧 R1 留下的反例](../CHANNELS-R1.zh-CN.md)

**检查器写下 41，验迹收到 42。** 这时先看两份原件。即使验迹根据 42 判了通过，也要把这处差异告诉你。仅凭这两份记录，不能确定是谁改了值，或为什么改。

在[第 8 张图](../architecture/zh-CN/08.png)里，红线表示一次交接。每次交接都可以有自己的信道，由双方分别记下发出了什么、收到了什么。绿色的卷宗把同一件事的记录串起来。顺着树形索引，按模块、任务和轮次就能找到原件。你也可以跳过索引，直接打开各方的原件。对账只指出差异，怎么处理由你决定。

## 助手返工时也能逐轮查

给 `yanji run` 加上 `--channels 目录`。每次新验收都会留下自己的交接清单。检查器要按下文的接入方式自己记录收到的请求和发出的回复。返回的 `channel_captures` 逐轮列出验收编号、清单摘要和宿主缺的记录。空列表表示这次没有新验收。它不会给以前的验收补写记录。

要试试委托者和执行者分别做事，可以用[最后一张票的例子](../../scripts/try_ticket_loop.py)。先安装当前版本，在仓库根目录选一个新目录。只对你信任的本地文件操作。

```console
python scripts/try_ticket_loop.py trial prepare
python scripts/try_ticket_loop.py trial confirm --digest <看过草案后填入它的摘要>
python scripts/try_ticket_loop.py trial check
python scripts/try_ticket_loop.py trial repair
```

示例预选两人同时订最后一张票，必须正好一人成功。在 `trial/preview-zh.txt` 看草案。确认只登记合同。首次检查运行原程序。修改命令等待执行者交件，最多九分钟。

执行者打开 `trial/mailbox` 下本次的 `order.json`，只改任务工作目录里的 `reserve.py`。在工单旁保存 `submission.json`，用 `order_sha256` 填工单自带的摘要，`file_sha256` 填修改后程序的 SHA-256，`report` 写自己的说明。最后在同一目录建空文件 `ready`。助手的说明不会成为验收结果。

```console
python scripts/try_ticket_loop.py trial review --output trial/preview --explain
python scripts/try_ticket_loop.py trial decide --attempt <刚核对的轮次编号> --choice hold
python scripts/try_ticket_loop.py trial review --output trial/final
```

打开 `trial/preview/README.md` 查看原件。每次查阅使用新目录。省略 `--explain` 仍能读基础报告。每个示例目录只记录一次交付选择。暂缓用 `hold`，拒绝用 `decline`，只想把已通过的版本导出到本机时才选 `export`。查看实际交付请看收据和指定导出目录的核对结果。

示例单独保留委托者的选择和执行者的说明。检查器在本机创建数据库，也能写入它。这些文件可以帮助复查，无法证明记录者的身份或原件已隔离。要在新目录试故障，给 `prepare` 加 `--mode before`、`--mode changed` 或 `--mode silent`，分别模拟一开始就报错、留证后传错、检查器一侧没留交接记录。

## 先看一次真实交接

安装本地仓库后，在仓库目录运行下面的命令。请指定新的输出目录。

```console
python scripts/try_channels.py --output handoff-demo
yanji channels --input handoff-demo/replaced/channels --human --lang zh
yanji --store handoff-demo/replaced/store reconcile --task replaced --channels handoff-demo/replaced/channels --human --lang zh
```

同一道加法题，要求是 42，文件里是 41。示例实际启动本机检查器。三个目录各自保留了记录和中英文卷宗。

| 目录 | 验迹看到的值 | 裁决 | 交接时发生了什么 |
|---|---|---|---|
| unchanged | 41 | FAIL | 两边都记录了 41 |
| replaced | 42 | PASS | 实验故意把回复里的 41 改成了 42 |
| silent | 41 | FAIL | 检查器没有另存收到的请求和发出的回复，缺两份记录 |

打开 `replaced/zh/README.md`。点“交接记录”可以比较收发两端，点任务可以查具体轮次。也可以绕过索引，直接打开 `channels/checker/` 和 `channels/yanji/` 下各次交接的 `record.json`。验收原件还在 `store/replaced/attempts/`。示例没有导出程序，也没有模拟你的授权。

## 给已有任务建目录

```console
yanji --store handoff-demo/replaced/store dossier --task replaced=加法 --channels handoff-demo/replaced/channels --output my-index --lang zh --human
```

用多个 `--task 编号=模块名` 可以把多项任务放在同一棵树里。输出目录必须新建、与原件分开，且在同一磁盘卷上。不提供 `--channels` 仍可查原有任务。每次重新生成都用新目录，保留上一次的快照。

- `README.md` 显示各轮结论和疑点。模块、任务和轮次按顺序编号。用原始编号区分任务和实际运行，排序号只用于浏览。
- `index.json` 给出相对路径、文件的 SHA-256 摘要以及可用的 JSON 字段位置。打包给别人时同时保留原件和相对位置。交接记录单列。任务、轮次、对象、版本和合同都相符才会链接到对应的验收或交付。
- 每个任务和轮次分为清单、合同、执行、观察、检查器、裁决、对账、决定与授权、交付九栏。没有记录就显示缺口。各项通过不能推出整个工程通过。
- 核对实际导出内容时，给 [reconcile](reconcile.md) 明确指定 `--delivery`。卷宗不会按记录里的路径自行打开其他目录。

## 换系统解压 ZIP 后重建卷宗

在 Windows 上打包时，ZIP 里记录的候选文件权限可能是 `0666`，在 Linux 上解压后可能变成 `0644`。即使每个文件的 SHA-256 都相同，重建卷宗时仍可能出现 `ATTEMPT_CANDIDATE_MISMATCH`。验迹核对程序版本时会同时检查文件内容、相对路径、目录结构和文件权限。

保留原压缩包和第一次解压的文件。把 `attempts/<id>/candidate/` 下的文件与 ZIP 中的对应条目逐一核对。如果只有权限不同，在仅自己可访问的目录里另做一份副本，按记录恢复副本的文件权限，再生成一份新卷宗。压缩包里没有可靠的权限记录时，保留这项疑点。

[回归测试](../../tests/test_dossier_modes.py)在临时副本上分三步核对。只改权限时应报告版本不匹配。恢复权限后，这条提示应消失，其他差异仍要保留。保持原权限再改一个字节，应再次报告版本不匹配。

## 在卷宗里查原始需求和交付决定

如果这些原件保存在任务库外，生成卷宗时用 `--operator-record 任务编号 文件` 逐份登记。[订票示例](../../scripts/try_ticket_loop.py) 的 `review` 会自动登记示例中已有的原件。也可以自己指定文件。

```console
yanji --store case/store dossier --task tickets --operator-record tickets case/draft.json --operator-record tickets case/confirmation.json --operator-record tickets case/check-permission.json --operator-record tickets case/decision.json --output review --lang zh --human
```

- **01 任务要求**链接草案里的原话。**07 人工答复**里的确认必须指向这份草案。即使两份草案写了同一份合同，也要分别核对。
- **07 执行授权**留在任务页。返工记录可另加 `--operator-record tickets case/repair-permission.json`。它指向上一轮，无法单凭它确定下一轮做了什么。
- **07 交付决定**按任务、合同、轮次和程序版本核对。暂缓、拒绝和允许本机导出分开列出。实际有没有导出，另查 **08 交付记录**。

卷宗只读指定的原件，不核实签发人，也不执行授权。没有找到对应的决定时，原因未知。无法关联的可读原件单列在任务页 **00**，无法安全读取的文件只报问题。出现不同决定时保留每一份。

## 给新检查接上信道

```console
yanji --store store verify --task sample --channels handoffs --lang zh
yanji channels --input handoffs --lang zh --human --details
```

`verify --channels` 针对使用 `yanji-message/1` 的外部命令检查器。宿主按合同列出每次请求和回复。它保存自己发出的请求和实际读到的回复。检查器在收到请求、发出回复时分别调用 [checker_record](../../src/yanji/check_channels.py)。把独立记录目录的位置写进检查器的启动参数，参见[可运行的示例](../../scripts/try_channels.py)。没有接入的检查器会留下缺口。宿主不能替它补写。未指定目录时沿用原有流程。

请把清单的 `sha256` 另存到记录方改不了的地方。复查时给 `channels`、`dossier`、`reconcile` 或 `yanji-language report` 加上 `--pin` 和保存的摘要，多份清单就重复指定。后三个命令用 `--channels` 选择交接目录。不指定时，它们只看原本的材料。示例里的摘要保存在同一台机器上，只用于核对。核对命令正常结束只说明报告已生成。

## 合同列了十项，两边却只记录了八项

两边对得上，仍有可能少查。用 `reconcile --channels` 或 `dossier --channels`，从这轮开始时保存的合同版本查起。使用公共协议的外部检查，每项应有一份请求和一份回复。复核时从合同重新读取检查编号，不调用原先生成清单的代码。卷宗的轮次页分别链接合同、清单和两端记录。

合同写了 c01 到 c10，清单只列 c01 到 c08，双方也只存了八项。即使提供的是八项清单的摘要，复核仍会列出 c09 和 c10。这能证明清单漏项。有没有实际执行，还要查各次请求和原始输出。

单独运行 `channels` 只查清单与记录。缺少当时的合同，应查总数未知。缺少原清单，无法确认原先列了哪些交接。两者都不能按零项处理。本机合同副本也不能证明是谁确认的。

## 换一条信道，怎样复用这些检查

1. 从独立保留的原合同或分配记录列出应有的交接。约定谁发、谁收、哪些字段必需、谁作判断。每次交接一个编号，旧轮次单列。
2. 给 `compare_inventory` 传入应有编号、清单编号、发送编号和接收编号。保留重复值，未知传 `None`，确知零项才传空列表。先查漏项、多项和重复，再查同一编号下的输入、对象、内容和授权。
3. 先留正常对照，再单独改一个条件，例如调换两份相同输出的调用号。确认改动确实传到了待查的位置。组合测试时，复现情况、记录差异、验收裁决和人的决定分开记。

这些做法来自旧 R1 的[范围与反例](../CHANNELS-R1.zh-CN.md)。每条信道仍需按自身合同列出要求。

<a id="decimal-handoff"></a>
## 核对两个很接近的读数

合同要求区分小数时，先约定[数值格式](messages.md)，再从原件生成记录。这里用模拟编号和摘要展示清单与发件。

```python
# decimal-handoff
from decimal import Decimal
from yanji import channels, exchange

scope = dict(task_id="sample", object_id="reading", version="a" * 64,
             contract_sha256="b" * 64, run_id="run-1")
route = channels.transfer("point-1", "business_evidence")
plan = channels.plan(**scope, transfers=[route], protocol=exchange.DECIMAL_PROTOCOL)
sent = channels.endpoint("sent", **scope, route=route, plan_sha256=plan["sha256"],
                         protocol=plan["schema_version"],
                         payload={"value": Decimal("1.0000000000000001")})
assert exchange.validate(sent)["data"]["payload"]["value"] != Decimal("1.0")
```

收件方用同一份清单和自己的实收数据生成 `received`。两方分别保存原件。若收件读数是 `1.0`，信道的 `DIFFERENT` 会指出 `/value`，两端数值都可回查。若旧格式无法保留原值，卷宗在 `handoffs/README.md` 和 `index.json` 的 `channels.unverified` 单独列出可核对摘要的原件。该文件无法证明自己属于哪个任务。缺少合格记录时，不能推断发送或接收动作一定没发生。

## 给其他组件接线

[信道表](../../src/yanji/exchange.py)列出了每条线的发送方和接收方。默认使用[v1 消息格式](../message-v1.schema.json)。[记录和核对接口](../../src/yanji/channels.py)可单独使用。每个组件写自己的记录，原件存放在各自的目录中。

1. 先用 `transfer` 列出每一次预期交接，再用 `plan` 固定清单。计划和记录共用任务、对象、版本、合同摘要和轮次。另记交接号、检查项、调用号和交付号。多次调用或交付要分开登记。人提供的清单与宿主生成的清单分别标明来源，清单本身不授予权限。
2. 各方用各自实际观察到的内容调用 `endpoint` 和 `record`。发送方写 `sent`，接收方写 `received`。面向人的入口只记 `available`，表示可查。收到、看过、同意是三件事。接收端不能从发送方档案复制一个收件证明。
3. `required` 指定交接内容中事先确定的字段。`links` 指出哪两个交接的哪些字段应相同。`actions` 将执行或交付与对应的授权关联，按动作时间检查授权对象、期限和已记录的撤销时间。缺记录不能推出人拒绝了。每次授权和动作要单独留证。
4. 对要求精确相等的任务，用 `comparisons` 绑定原题、执行端记录与检查器记录。实际输入放在 `args`，输出放在 `value`。检查器另写拿来比较的值 `compared` 和自己的判断 `passed`。如果合同只要求检查器提供数值，由 M 判断是否达标，就事先在比较清单里把 `report_mode` 设为 `value_only`。检查器不能自己免去这项要求。即使合同没要求，只要检查器给出了判断，对账时仍会核对。可参考[示例和测试](../../tests/test_channels.py)。允许运算误差或其他业务规则的任务，需要专业检查器说明怎样比较。
   例如合同要求检查器交出余额，查到 41 就交 41，无须再交比较值或通过与否。M 根据合同判断 41 是否符合要求。没有调用号时，仍须说明无法确认这条记录属于哪次调用。这个限制不能算作程序验收失败。
5. `review_channels` 只读核对，保留缺失、重复、来源和内容差异。用 `--lang zh` 或 `--lang en` 读基础报告，不依赖语言编译器。Agent 的汇报、系统报告和原件都可分开查阅。

**怎么查缺失字段**　精确比较时，`MISSING_FIELD` 的 `observed.value` 指原始观察记录，`reported.value` 指检查器上报记录。两份记录都缺值时各列一次。用 `transfer_id` 找这次交接，再按 `file` 查发送方保存的原件。`side=sent` 表示这份记录在发送端，`source` 是记录声明的角色。字段明确写了 `null` 仍然算存在。缺整份交接记录或同一次有多份记录时，先查 `MISSING` 或 `DUPLICATE`。提示只说明记录中缺什么，不能据此判断是谁造成的，也不会改变裁决和交付授权。

**本机限制**　上面列出的是接入方式。真实的 Harness、云沙箱、外部业务系统和人工收件入口仍需各自提供记录。本机的不同目录可能由同一个账户控制。摘要不能证明谁写了记录。若清单和记录一起被删改，且你没有另存原清单或摘要，可能看不出少了哪些内容。如果唯一观察者一开始就报错，交接双方也可能一致地传错。
