# 最后一张票，谁能订到？

[English](../en/language.md) · [中文主页](../../README.md)

## 你想看哪一层

| 想知道什么 | 怎么看 |
| --- | --- |
| 记录原文怎么写 | 直接打开文件，或用 [`yanji message`](messages.md) 核对公共 JSON。字段、状态码和系统说明用英文。原话、业务词表和证据保留原文。 |
| 验收通过了吗，交付记录对得上吗 | 用 [`yanji explain`](reporting.md) 和 [`yanji reconcile --human`](reconcile.md)。两条命令都能独立运行。 |
| 这个结果对我的业务意味着什么 | 用 `yanji-language report`。它直接查合同、检查结果和对账记录。无需 Agent 转述，也不用解析控制台显示过的文字。 |

两种报告都可以选 `--lang zh` 或 `--lang en`。命令行优先用 UTF-8 输出。终端无法切换编码时，用英文说明。输出语言不会改变原件、范围、裁决和权限。

借用 M 的做法，每个读数都要对得上当时的检查和原件。借用 [R1 的做法](../../R1_REUSE.zh-CN.md)，先看差异。只有程序版本、合同和工具都相同，检查已完成、全部通过且两端记录一致时，才把连续的普通检查合起来写。简报列出原顺序、合并范围和数量。失败、缺证、诊断和异常单列。加 `--details` 可以逐次核对。

**哪些事不能省？** 例如两万次检查都通过了，但合同中途改过，修订文件里又找不到授权记录。简报先告诉你这件事，再列通过的次数。缺这份记录，不能断言有人擅自改了合同。两次交付出同样的问题，报告会点明是哪两次。检查记录里多出还不认识的字段时，单列这次检查和字段原文。

用 `--focus within-capacity` 单列“是否超卖”。你可以多选。其他失败、缺证和对账问题仍会显示。选了合同里没有的检查，报告会明说。这个选项只改变读报告的顺序。

### 两个容易被简报漏掉的问题

我们用两组各 20,000 次的[模拟检查记录](../../tests/test_summary_size.py)试了中英文简报。

| 记录里发生了什么 | 简报里能看到什么 |
| --- | --- |
| 19,990 次正常，9 次失败，1 次没查完 | 正常记录按顺序合成 9 组，另外 10 次单列。第 102 次验迹判定失败，任务系统却记成通过。第 10,001 次有 8 项还无法判断。 |
| 每次都通过，但第 10,001 次开始用新合同，修订文件缺授权记录 | 先指出授权记录缺失，再分开列出两版合同各自的检查结果。 |

一个编号也不能少，重复计算也不行。另一个[测试](../../tests/test_reconcile.py)在临时目录里实际改了一次合同，然后去掉修订文件中的授权记录，检查报告是否说明了问题。模拟记录只能检验报告写了什么，无法测出读者能省多少时间。

## 试一下最后一张票

你说“不能超卖”。还剩一张票，两个人同时订。**如果两个人都没订到，算通过吗？**

`yanji-language` 会把你的选择写进合同，让你先看几种情况会怎么判。检查结束后，它会列出验迹收到的订票数和每项要求的验收结果。中英文报告共用同一份记录。

**验迹收到的数字也可能有错。** 假如检查记录写着订出 1 张，数据库里却有两笔各订 1 张的成功订单，验迹仍可能按收到的数字判定通过。报告会给出本轮合同、检查记录、裁决和已登记附件的位置。它不会替你重查数据库。收发两端记的数不同，查[交接记录](channels.md)。两端都写 1，也可以直接查本轮原件。

一笔订单成功，同时符合“恰好一笔”和“最多一笔”。报告会写明合同选了哪一条。数据库里还可以查到剩余库存，但合同没单列库存下限，就不能给这一项加个“通过”。

## 先跑完整示例

在仓库根目录[安装验迹](getting-started.md)后，指定一个新目录。

```console
python scripts/try_tickets.py --output ticket-review
```

脚本代选“必须有一个人订到”，自动确认草案，再分别运行有问题的版本和修复版。它不会调用模型，也没有人实际确认或试读报告。

| 看哪里 | 能看到什么 |
| --- | --- |
| `ticket-review/zh/question.txt`、`preview.txt` | 原问题、脚本的选择和三种情况的预期结果。 |
| `ticket-review/zh/before.txt` | 检查记录显示，只剩 1 张票，却有两笔订单成功，共订出 2 张。验收未通过。 |
| `ticket-review/zh/after.txt` | 检查记录显示，一笔订单成功，订出 1 张。验收通过。 |
| `ticket-review/en/` | 同两轮检查的英文报告，文件名相同。 |
| `ticket-review/agreement/` | 草案、确认记录和合同。 |
| `ticket-review/host/tickets/` | 每轮检查的程序、数据库、检查结果和交付记录。 |
| `ticket-review/delivery/` | 实际导出的文件和收据。 |
| `ticket-review/summary.json`、`review.json` | 两轮检查的编号、数据库位置和整个任务的对账结果。 |

本机用 SQLite 模拟订票。两个进程都先看到还剩 1 张票，再开始预订。修复版把确认还有票和扣减余票合成一步。这里只查同一场次、两人各订一张的情况，没有付款，也没连接真实售票平台。

## 自己选一次

以下命令单独演示一轮。仍在仓库根目录操作，文件和目录用新名字。第一条命令保存了草案，还有问题要回答，所以退出码是 `2`。

```console
yanji-language draft --lang zh --task tickets --profile examples/tickets/profile.json --intent "不能超卖" --output ticket-draft.json
```

选 `winner=one` 就必须有一个人订到。选 `winner=either` 则允许两个人都没订到。两种选法都不允许订出两张。下面选择前者。

```console
yanji-language answer --lang zh --draft ticket-draft.json --answer winner=one --output ticket-choice.json
yanji-language show --lang zh --draft ticket-choice.json --details
```

先看三种情况会怎么判。这些是举例，程序还没运行。想改答案，就从 `ticket-draft.json` 重新选，另存一份草案。确认前，把下面的 `DRAFT_SHA256` 换成你刚读完的草案末尾那串摘要。

```console
yanji-language confirm --lang zh --draft ticket-choice.json --digest DRAFT_SHA256 --output ticket-agreement
```

确认只保存约定。允许执行和允许交付要分别决定。准备好运行示例后，登记任务，检查有问题的版本。

```console
yanji --store ticket-host init --task tickets --contract ticket-agreement/contract.json --workspace examples/tickets/broken --human --lang zh
yanji --store ticket-host verify --task tickets --human --lang zh
```

这次有 3 项通过、2 项未通过。检查器报告订出 2 张，超过了仅剩的 1 张。两笔订单都成功，也没满足“只能有一人订到”的要求。`verify` 返回 `2`。把下面的 `ATTEMPT_ID` 换成报告里的检查轮次，也就是 `ticket-host/tickets/attempts/` 下以 `attempt-` 开头的目录名。

```console
yanji-language report --lang zh --agreement ticket-agreement --store ticket-host --task tickets --attempt ATTEMPT_ID --details
```

先看这轮的结果，再看整个任务的对账记录。加 `--details` 可以找到 `checks/sale/readback.json` 和 `tickets.sqlite3`。有实际导出目录时，加 `--delivery 目录路径` 核对文件。生成报告成功返回 `0`，即使验收失败也一样。草案文件损坏或确认摘要不对等输入错误返回 `1`。

## 在自己的程序中读报告

跑完完整示例后，在仓库根目录执行下面的 Python 代码。中英文报告会共用同一份检查结果。

```python
import json
from pathlib import Path
from yanji.exchange import load
from yanji_language import render_both

root = Path("ticket-review")
run = json.loads((root / "summary.json").read_bytes())["before"]["run_id"]
reports = render_both(
    root / "host", "tickets", run, load(root / "agreement/draft.json"),
    load(root / "agreement/confirmation.json"), deliveries=[root / "delivery"],
    focus=["within-capacity"],
)
print(reports["zh"])
```

## 换一种业务

从[票务配置](../../examples/tickets/profile.json)复制一份，再换成自己的要求和[检查工具](../../examples/tickets/checker/check.py)。在以下范围内，无须改验迹内核。

- `phrases` 写出能识别的中英文说法。只匹配整句，忽略大小写和多余空白。遇到没列出的说法，会请你澄清，不能直接确认。
- `contract` 写入第 1 版合同、固定要求和检查工具。`questions` 列出需要人决定的事和每个选择会增加的要求。`scenarios` 放入正常、失败和容易误解的例子。
- `scope` 说明检查范围。`fields` 给每个读数写中英文名称和单位。可以比较整数、判断是或否，也可以比较单位相同的字段。检查工具用[统一消息](messages.md)返回读数、哪些读数可信和原始文件。

确认后仍可直接[看验收报告](reporting.md)、[核对交付记录](reconcile.md)或[查原始 JSON](records.md)。记录不全或对不上时，先查原件。自动测试能核对数字和判断，人是否看懂还需要单独试读。
