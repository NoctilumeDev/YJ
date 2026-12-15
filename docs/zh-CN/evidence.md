# 订单只有一笔，为什么读回了两行？

[首页](../../README.md) · [English](../en/evidence.md) · [查卷宗](review.md) · [接入 Codex](codex.md)

最后一件库存卖出后，客户端没有收到答复，于是又提交了一次。两次提交都用订单编号 `A-410`。如果要求是「只能写入一行」，按订单编号去重就会漏掉第二次写入。

## 先看哪三份记录

在安装了本仓库版本的环境里，从仓库根目录运行。用两个新目录，保留两种合同下的结果。

```console
python -I scripts/try_dossier.py --lang zh --output runs/baseline
python -I scripts/try_dossier.py --lang zh --output runs/counted --bind-rows --portable
```

分别打开两个目录里的 `guide/index.html`。选 **stock → 第 1 轮 → 检查器**。两次都使用同一份检查器代码和同一份示例程序。检查器会在这个场景故意回复 1。

| 打开哪里 | 只检查回复 | 合同另要求核对行数 |
| --- | --- | --- |
| 原始读回 `readback.json` 的 `/orders` | 两行 | 两行 |
| 回复 `response.json` 的 `/data/facts/orders` | 1 | 1 |
| M 报告中这条规则采用的值 | 1 | 没有采用 |
| 规则结果与整轮原判 | PASS，PASS | NOT_EVALUATED，PENDING |
| 单独保存的模拟决定 | 暂缓交付 | 暂缓交付 |

第一个数组是 `["A-410",1]`，第二个是 `["A-410",2]`。第二列记录提交序号。用「数据库原件」可核对 SQLite 中的两条记录。原件和回复矛盾时，宿主撤下这个数，不替检查器改写回复。M 不能凭它确认要求是否满足，所以这条规则没有执行。

想看一条真正失败的规则，打开 **confirm**。第一轮的原件、回复和采用值都支持 2，要求是 1，所以 FAIL。修复后再验收得到 PASS。两轮仍能分别打开。**receipt** 的数量对得上，但检查器已把它标为无效，仍缺可用证据。**retry** 还能看到信道发出了 2、收到了 1。

## 绕过页面再算一次

以下程序只用 Python 标准库。它从示例数据库按行读回，检查收发记录、检查器回复、宿主观察、原判、模拟决定和索引中的文件摘要。请在上述两个完整的本地示例目录上运行。

```console
python -I casebook/cases/component-review/read_orders.py runs/baseline
python -I casebook/cases/component-review/read_orders.py runs/counted --bind-rows
```

返回的 `valid` 来自检查器的原回复。宿主核对后是否仍采用该值，请看 `adopted` 和对应轮次的 `observations.json`。这里的演示没有导出商品或发送消息。

## 接自己的检查器

在[公共消息协议](messages.md)的命令检查器中，先在合同的 `checks[].adapter` 里登记以下字段，再运行。验迹按本轮回复列出的附件及摘要，核对指定的事实。示例用的是 `yanji-message/1`。

```json
{
  "raw_bindings": [
    {"fact": "orders", "file": "readback.json", "pointer": "/orders", "compare": "array_length"}
  ]
}
```

`fact` 选取回复中 `facts` 下的一个顶层键。`file` 是检查器输出目录内登记的 JSON 附件。`pointer` 是 JSON Pointer，空字符串表示整个文档。每个事实最多声明一次。

| 合同要区分什么 | `compare` | 怎样处理重复与顺序 |
| --- | --- | --- |
| 字段的值和类型 | `exact` | 保留数组顺序，忽略对象键顺序。布尔值、整数、字符串和空值各自区分。 |
| 哪些元素各出现几次 | `multiset` | 仅忽略最外层数组的顺序，保留重复次数和每个元素内部的顺序。 |
| 数组有几项 | `array_length` | 每一项都计入，包括重复行和空值。回复须为非负整数。 |

如果附件是多组结果组成的数组，可再指定 `"row_key": "/id"`。验迹先找出 `id` 与 `fact` 相同的唯一一行，再从这一行按 `pointer` 取值。少一行、多行同名、字段不存在、附件无法复核时，不能拿空列表补位。原件核对通过也不会使检查器已标为无效的值重新生效。

这一步能检查从附件到回复的转换。要确认附件本身记录了真实业务，请再选一个独立读回方法。这个例子能查 SQLite。其他工程可以查数据库日志、请求回执或另一个观察端，具体依据由领域决定。
