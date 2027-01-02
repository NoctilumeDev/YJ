# 验迹

[English](README.en.md) · [打开卷宗](docs/zh-CN/review.md) · [接入 Codex](docs/zh-CN/codex.md) · [1.7 架构设计](docs/architecture/README.md) · [使用手册](docs/zh-CN/product.md) · [贡献与接手](CONTRIBUTING.zh-CN.md)

**Agent 说修好了。你和它可以打开同一轮记录，看当时的要求、程序实际做了什么、检查器怎么回答，最后交付了哪些文件。**

验迹把每次验收保存为一份可追查的卷宗。左边按任务和轮次找原件，顶部切换组件。子 Agent 继续写代码时，主 Agent 可以跟你一起查证。复制某一项的引用，双方就能指向同一份记录。

[![库存任务的 SQLite 读回记录有两行，检查器回复 1。验迹未采用这个数，原判为 PENDING。](docs/assets/orders-zh.png)](docs/zh-CN/evidence.md)

## 一单，还是两行？

同一订单提交了两次。检查器只回复 1。合同要求按行计数，原件里却有两行。验迹保留了这条回复，撤下了无法核实的数字，判为 **PENDING**。图中的「暂缓交付」是另行记录的模拟决定。

**直接查看**。从[发布页](https://github.com/NoctilumeDev/YJ/releases)下载 `yanji-0.5.1-offline.zip`，完整解压后打开 `yanji-0.5.1/zh-CN/index.html`。[沿三层检查走到实际导出](docs/zh-CN/handoff.md)。

**自己运行**。在仓库根目录用 Python 3.10 或更高版本运行。输出目录须为新目录。

```console
python -m pip install .
python -I scripts/try_dossier.py --output runs/orders --lang zh --bind-rows --portable
```

打开 `runs/orders/guide/index.html`，选 **stock → 第 1 轮 → 检查器**。点原件、回复、采用值，分别查看三个位置。网页可离线阅读，示例在本机运行 SQLite。

| 你想查什么 | 从这里开始 |
| --- | --- |
| 为什么同样的回复曾经得到 PASS？ | [用同一个检查器比较两份合同](docs/zh-CN/evidence.md) |
| 发出 2、收到 1，差异出现在哪一步？ | 在 `retry` 打开[信道两端](docs/zh-CN/channels.md)，先确定差异发生在哪次交接。 |
| 这个检查器还参与了哪些任务？ | [按版本反查](docs/zh-CN/review.md)，分开看登记、实际运行和裁决引用。 |
| 怎么让主 Agent 看到新任务？ | [自动收录与只读 MCP](docs/zh-CN/codex.md) |
| 最终拿到的是哪一版？ | [核对交付目录与验收回执](docs/zh-CN/reconcile.md) |

## 看懂整条信息链

[1.7 架构设计 · 八张图](docs/architecture/README.md) · [放大总图](docs/architecture/2026-12-28/01_验迹总架构图.svg) · [错题本与 82 道练习](casebook/README.md)

[![验迹总架构。人可以直接看原件、裁决和对账报告，也可以通过卷宗查阅。](docs/architecture/2026-12-28/01_验迹总架构图.png)](docs/architecture/README.md)

八张图展示 1.7 设计目标（含时钟系统），不代表实现或验收已完成。查看具体版本时，请对照该版本的验收合同、实现和原件。

**本来只转 125，付款方却少了 250。** 另一次测试里，付款方少了 125，收款方一分没收到。验迹在本机转账示例里发现了这两个问题。换上修复版，再按原来的要求检查，结果通过了。[查看实际报告和记录](results/language-review/2026-12-12/README.zh-CN.md)。

你和 Agent 可以一起写清验收要求。你决定要做成什么、允许做什么。Agent 负责编写和修改程序。检查工具运行程序，记录发生了什么。验迹按事先约定的要求逐项判断，保留每次检查的结果。

## 怎么核实 Agent 做了什么

从左边最小的 AI 圆圈开始看。Harness 帮 Agent 调用工具。按图中的设计，Harness 和云端沙箱各自把记录直接交给验迹。你可以听 Agent 解释，分别看验收报告和对账报告，也可以自己查原件。

你可以在本机运行检查、保留每次结果、导出文件和[核对交付记录](docs/zh-CN/reconcile.md)。对账只报告差异，由你决定怎么处理。

看两次故障实验，区别就很清楚。一次是[验收没通过，程序却导出了](results/language-review/2026-12-12/zh/e04.txt)。另一次是[验收通过了，导出目录里的文件却跟验过的不同](results/language-review/2026-12-12/zh/e13.txt)。

**两个人同时订最后一张票，两个人都没订到，算通过吗？** 在[票务示例](docs/zh-CN/language.md)里，你可以把自己的选择写进要求，再看实际订了几张。工具只识别事先列出的说法。厂商仍需提供并保护工具调用和沙箱运行的独立记录。[查看三项验收清单](docs/zh-CN/checklist.md)

## 从失败到交付

需要 Python 3.10 或更高版本。在仓库目录里执行下面的命令。请给演示指定一个新目录。

```console
python -m pip install .
yanji --lang zh --human demo --output demo-run
yanji explain --lang zh --input demo-run/summary.json
yanji --store demo-run/host reconcile --task demo --delivery demo-run/delivery --human --lang zh
```

演示先用 SQLite 检查有问题的程序，再由脚本换上示例自带的修复版。验迹重新检查，通过后把文件导出到 `demo-run/delivery/artifact`。全程没有调用 AI 模型。最后一条命令把实际导出的文件与保存的记录进行核对。省略 `--delivery` 时，只核对任务内部的记录。想分步操作，可以看[开始使用](docs/zh-CN/getting-started.md)。

想在同一页对照失败轮、修复轮和实际导出物，可以[生成带目标目录核对结果的卷宗](docs/zh-CN/review.md#导出的文件和验收时一样吗)。

帮助和报告默认用中文，也可以指定 `--lang zh`。多数命令默认输出 JSON，加 `--human` 看报告，加 `--human --details` 看逐项结果。`explain` 默认显示已有报告，不重跑实验。

想看带字段说明的 JSON，运行 `yanji records --input demo-run/delivery/receipt.json --lang zh`。[查看 JSON](docs/zh-CN/records.md) 时可以对照字段说明和原始内容。

要让另一个 Agent 或检查工具接手，先看[一份请求和它的回复](docs/zh-CN/messages.md)。人和程序都能用同一份 JSON 核对查了什么、结果怎样、还缺什么。

## 做过哪些实验

转账实验每次都从付款方余额 1000、收款方余额 0 开始，每笔转 125。验迹检查了正常转账、两个进程处理同一业务号、转账成功后丢失确认再重试，以及收款时数据库出错四种情况。修复版把查重、双方余额变动和流水写入放进同一次事务，并要求业务号唯一。

| 实验 | 实际检查了什么 | 结果适用于哪里 |
| --- | --- | --- |
| 分布式转账 | 收款入账后断开响应，重启付款服务再重试。还检查了中途重复收款、后来补偿成正确余额的情况。 | 本机两个服务，各自使用独立数据库，通过真实网络连接通信。只检查指定的故障时点。 |
| 编译器 | 用 GCC 运行优化前后的程序，分别与独立解释器的结果比较。 | 五个无符号 8 位表达式，共 1280 种输入组合。没有测量性能提升。 |
| 操作系统 | 检查子进程能否改动父进程的内存，能否写入只读页。 | 一个子进程、一页内存和记录中的 Linux 内核。 |

[实验说明](docs/zh-CN/examples/index.md)介绍了各组实验中有问题的程序、修复版和适用范围。以往的失败都有记录，包括验收工具曾经错误放行的情况。

想单独看看怎样排查重复入账，可以在新目录运行 `yanji --lang zh --human method-demo --output controlled-run`。示例比较同一请求送达一次和两次的结果，再用五种反例检查实验或记录出错时会怎样。**原因排查通过，说明这次实验的证据支持给出的解释。示例程序仍有这个问题。**

## 看结果时要注意什么

导出前，验迹重新计算裁决并核对当前文件。对账负责指出差异。人决定是否发布，发布系统执行部署。请只运行可信检查器，在合适的环境里隔离待测程序，并单独保护原件和发布凭据。

本地验收使用 Python 标准库，网页没有第三方运行时依赖。Codex 接口另装 MCP，个别实验需要 GCC 或 Linux。

[读报告](docs/zh-CN/reporting.md) · [读 JSON](docs/zh-CN/records.md) · [交换消息](docs/zh-CN/messages.md) · [两个小数为何被判相等](casebook/cases/decimal-ingress/README.md) · [大整数传入 JavaScript](casebook/cases/integer-handoff/README.md) · [报告规范](docs/SEMANTICS_REVIEW_v2.0_REWRITE.md)

<details>
<summary>开发者参考 · 目录、上游来源和单项实验命令</summary>

| 目录 | 内容 |
| --- | --- |
| `src/yanji/` | 任务、文件副本、检查工具、可选的 Agent 修复流程、反馈和导出 |
| `src/veritrail/` | 从上游固定版本提取的验收代码 M 及其依赖，原始文件保持不变 |
| `contracts/` | 各实验的要求、范围和前提 |
| `src/testlab/` | 运行程序、模拟故障、读取实际状态和调用 M 的工具 |
| `experiments/` | 有问题的程序、修复版和专门检查验收漏洞的例子 |
| `tests/` | 上游测试，以及本仓库的实验和导出检查 |

上游来源为 [VeriTrail `227cc93`](https://github.com/NoctilumeDev/VeriTrail/tree/227cc93f06d0f02eb00f4651c9168592a1141ff6)。这里只提取了验收相关代码，没有搬入上游命令行、浏览器工具、R1 内部运行流程或前端。详见[文件清单](UPSTREAM.json)、[沿用的 R1 规则](R1_REUSE.zh-CN.md)、[许可证](LICENSE)和[版权声明](NOTICE)。

用 `testlab` 单独运行实验。下面第一次检查按预期会失败，退出码为 1。修复版应通过，退出码为 0。

```powershell
python -m venv .venv
.venv/Scripts/python -m pip install .
.venv/Scripts/python -I -m testlab --lang zh --human run --candidate experiments/ledger/candidate.py --contract contracts/ledger-v1.json --output runs/buggy
.venv/Scripts/python -I -m testlab --lang zh --human run --candidate experiments/ledger/candidate_fixed.py --contract contracts/ledger-v1.json --output runs/fixed
.venv/Scripts/python -I -m testlab --lang zh --human check --candidate experiments/ledger/candidate_fixed.py --contract contracts/ledger-v1.json --output runs/fixed
python scripts/test_all.py
```

`testlab` 返回 0 表示满足本地导出条件，1 表示条件未满足，2 表示命令或输入有误。工具不会自动部署。[验迹命令](docs/zh-CN/product.md)的退出码与它不同。

Linux 上安装 GCC 后，使用 `.venv/bin/python`。运行 `.venv/bin/python -I scripts/run_domains.py --output runs/cross-domain` 可执行另外三组实验。也可用 `--domains distributed compiler` 指定要跑的实验。每次运行都要使用新目录。目录里保留程序副本、计划、进程记录、数据库、观察结果、M 报告和执行收据。内存实验需使用 Linux 或 WSL，在原生 Windows 上只能得到 PENDING。缺少 GCC 也不能通过。

另可查阅[历史实验记录](docs/zh-CN/examples/history.md)、[0.3 工作记录](PRODUCT_PLAN.md)、[0.4 计划](docs/METHOD_CONTROLS_PLAN.md)。

</details>

[写作指南](docs/LANGUAGE.zh-CN.md) · [维护者须知](AGENTS.zh-CN.md)

## 历史架构

<details>
<summary>查看旧版十张分步图和两张拓展图</summary>

以下材料保留给历史版本和原验收记录使用。[1.7 设计见八张架构图](docs/architecture/README.md)。

[历史交互版](https://noctilumedev.github.io/YJ/#zh1) · [旧版总图](docs/architecture/yanji-zh-CN.png) · [矢量图](docs/architecture/yanji-zh-CN.svg) · [离线网页](docs/architecture/yanji-architecture.html)

## 十张分步图

点图片看高清原图，点每页标题进入对应的交互页面。

### [1 · AI](https://noctilumedev.github.io/YJ/#zh1)  AI 说做完了，怎么核实？

[![AI · AI 说做完了，怎么核实？](docs/architecture/zh-CN/01.png)](docs/architecture/zh-CN/01.png)

### [2 · Harness](https://noctilumedev.github.io/YJ/#zh2)  谁允许 AI 调工具？

[![Harness · 谁允许 AI 调工具？](docs/architecture/zh-CN/02.png)](docs/architecture/zh-CN/02.png)

### [3 · Agent](https://noctilumedev.github.io/YJ/#zh3)  AI 和 Harness 怎么配合？

[![Agent · AI 和 Harness 怎么配合？](docs/architecture/zh-CN/03.png)](docs/architecture/zh-CN/03.png)

### [4 · 云端沙箱](https://noctilumedev.github.io/YJ/#zh4)  实际运行了什么，改了什么？

[![云端沙箱 · 实际运行了什么，改了什么？](docs/architecture/zh-CN/04.png)](docs/architecture/zh-CN/04.png)

### [5 · 证据与验收](https://noctilumedev.github.io/YJ/#zh5)  哪些检查通过了，哪些还没做？

[![证据与验收 · 哪些检查通过了，哪些还没做？](docs/architecture/zh-CN/05.png)](docs/architecture/zh-CN/05.png)

### [6 · 实际交付](https://noctilumedev.github.io/YJ/#zh6)  交付的是验过的版本吗？

[![实际交付 · 交付的是验过的版本吗？](docs/architecture/zh-CN/06.png)](docs/architecture/zh-CN/06.png)

### [7 · 全局对账](https://noctilumedev.github.io/YJ/#zh7)  两边的验收结果对不上怎么办？

[![全局对账 · 两边的验收结果对不上怎么办？](docs/architecture/zh-CN/07.png)](docs/architecture/zh-CN/07.png)

### [8 · 信道与卷宗](https://noctilumedev.github.io/YJ/#zh8)  发出 41，收到 42，去哪儿查原件？

[![信道与卷宗 · 发出 41，收到 42，去哪儿查原件？](docs/architecture/zh-CN/08.png)](docs/architecture/zh-CN/08.png)

### [9 · 双向语言](https://noctilumedev.github.io/YJ/#zh9)  怎样说清要求、看懂结果？

[![双向语言 · 怎样说清要求、看懂结果？](docs/architecture/zh-CN/09.png)](docs/architecture/zh-CN/09.png)

### [10 · 总图](https://noctilumedev.github.io/YJ/#zh10)  看报告、听解释、查原件

[![总图 · 看报告、听解释、查原件](docs/architecture/zh-CN/10.png)](docs/architecture/zh-CN/10.png)

## 架构拓展：系统级持续学习

以下两页为设计拓展，前十张基础架构保持原样。新增关系尚不代表产品已经实现持续学习。

### [11 · 系统级持续学习](https://noctilumedev.github.io/YJ/#zh11)

[![系统级持续学习 · 验收与学习闭环](docs/architecture/zh-CN/11.png)](docs/architecture/zh-CN/11.png)

### [12 · 拓展总图](https://noctilumedev.github.io/YJ/#zh12)

[![拓展总图 · 经验、Skill、信道与原有架构](docs/architecture/zh-CN/12.png)](docs/architecture/zh-CN/12.png)

</details>
