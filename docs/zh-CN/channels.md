# 交接记录和卷宗树

[首页](../../README.md) · [English](../en/channels.md) · [公共 JSON](messages.md) · [旧 R1 留下的反例](../CHANNELS-R1.zh-CN.md)

**检查器写下 41，验迹收到 42。** 这时先看两份原件。即使验迹根据 42 判了通过，也要把这处差异告诉你。仅凭这两份记录，不能确定是谁改了值，或为什么改。

在总图上，每次跨组件交接都可以单独留证。红线沿着实际工作走。绿色卷宗树按模块、任务、轮次帮你找原件。你可以直接打开各方的记录。对账只指出问题，由你决定怎么处理。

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

## 给新检查接上信道

```console
yanji --store store verify --task sample --channels handoffs --lang zh
yanji channels --input handoffs --lang zh --human --details
```

`verify --channels` 针对使用 `yanji-message/1` 的外部命令检查器。宿主按合同列出每次请求和回复。它保存自己发出的请求和实际读到的回复。检查器在收到请求、发出回复时分别调用 [checker_record](../../src/yanji/check_channels.py)。把独立记录目录的位置写进检查器的启动参数，参见[可运行的示例](../../scripts/try_channels.py)。没有接入的检查器会留下缺口。宿主不能替它补写。未指定目录时沿用原有流程。

请把清单的 `sha256` 另存到记录方改不了的地方。复查时给 `channels`、`dossier`、`reconcile` 或 `yanji-language report` 加上 `--pin` 和保存的摘要，多份清单就重复指定。后三个命令用 `--channels` 选择交接目录。不指定时，它们只看原本的材料。示例里的摘要保存在同一台机器上，只用于核对。核对命令正常结束只说明报告已生成。

## 给其他组件接线

[信道表](../../src/yanji/exchange.py)列出了每条线的发送方和接收方。它们共用[一套消息格式](../message-v1.schema.json)。[记录和核对接口](../../src/yanji/channels.py)可单独使用。每个组件写自己的记录，原件存放在各自的目录中。

1. 先用 `transfer` 列出每一次预期交接，再用 `plan` 固定清单。计划和记录共用任务、对象、版本、合同摘要和轮次。另记交接号、检查项、调用号和交付号。多次调用或交付要分开登记。人提供的清单与宿主生成的清单分别标明来源，清单本身不授予权限。
2. 各方用各自实际观察到的内容调用 `endpoint` 和 `record`。发送方写 `sent`，接收方写 `received`。面向人的入口只记 `available`，表示可查。收到、看过、同意是三件事。接收端不能从发送方档案复制一个收件证明。
3. `required` 指定交接内容中事先确定的字段。`links` 指出哪两个交接的哪些字段应相同。`actions` 将执行或交付与对应的授权关联，按动作时间检查授权对象、期限和已记录的撤销时间。缺记录不能推出人拒绝了。每次授权和动作要单独留证。
4. 对要求精确相等的任务，用 `comparisons` 绑定原题、执行端记录与检查器记录。实际输入放在 `args`，输出放在 `value`。检查器另写拿来比较的值 `compared` 和自己的判断 `passed`。如果合同只要求检查器提供数值，由 M 判断是否达标，就事先在比较清单里把 `report_mode` 设为 `value_only`。检查器不能自己免去这项要求。即使合同没要求，只要检查器给出了判断，对账时仍会核对。可参考[示例和测试](../../tests/test_channels.py)。允许运算误差或其他业务规则的任务，需要专业检查器说明怎样比较。
   例如合同要求检查器交出余额，查到 41 就交 41，无须再交比较值或通过与否。M 根据合同判断 41 是否符合要求。没有调用号时，仍须说明无法确认这条记录属于哪次调用。这个限制不能算作程序验收失败。
5. `review_channels` 只读核对，保留缺失、重复、来源和内容差异。用 `--lang zh` 或 `--lang en` 读基础报告，不依赖语言编译器。Agent 的汇报、系统报告和原件都可分开查阅。

**本机限制**　上面列出的是接入方式。真实的 Harness、云沙箱、外部业务系统和人工收件入口仍需各自提供记录。本机的不同目录可能由同一个账户控制。摘要不能证明谁写了记录。若清单和记录一起被删改，且你没有另存原清单或摘要，可能看不出少了哪些内容。如果唯一观察者一开始就报错，交接双方也可能一致地传错。
