# 两个相邻的整数，到了 JavaScript 还能分开吗？

[English](README.en.md) · [实测回复](fixture/response.json) · [原始小数](fixture/readings.json) · [两个来源](origin.json) · [对照计划](plan.json)

验迹的整数尺度实验从同一份小数原文精确得到 `10000000000000000` 和 `10000000000000001`。两个整数相差 1 个单位，每单位是 10 的负 16 次方。把这份回复交给普通的 `JSON.parse`，再比较数值，结果却是相等。

在本目录执行。第一条只需 Node.js，第二条还需要 Python 3.10 或以上。已使用 Node.js 22.16.0 和 24.14.0。示例利用 JSON 解析回调的 `context.source` 读取原始数字文本。

```sh
node observe.mjs
python -I -B -X utf8 check.py
```

| 查看输出中的路径 | 发生了什么 |
|---|---|
| `number` | 两个整数读成同一个 Number，重新输出时第二个值少了 1 |
| `late` | 先读成 Number 再转 BigInt，差值已经丢失 |
| `original` | 直接从原始数字文本构造 BigInt，相差 1 |
| `transfer` | 两端明确约定十进制整数字符串与尺度，往返后仍相差 1 |
| `displayAsNumber` | 为显示又转回 Number，再次显示为相同的值 |

只要一端已经舍入且原文不可查，下一端就没有依据恢复原数。别把原始整数字段擅自改成字符串。这里的 `integer-text/1` 只用于本题，产品协议没有改变。例子限于已固定的计数对，不提供通用 JSON 解析器。

## 为什么分别检查读数和结论

11 对中仅首对来自原实验，其他 10 对是预先列出的对照。普通解析改变了 6 对的读数，其中 4 对连相等结论也变了。`same-shifted` 的两数本来就相等，却被同时改小。`shift-only` 的两数仍然不同，第一个值已经丢失。反过来，超过安全整数范围的两个值也有可能分别得到精确表示。

Python 直接从原件独立计算单位，逐项比较接收字节、数量、方向、判定与输出。再用 V3.1 核对不同答案是否被合并。输出里的 `unresolved_pairs` 按样本之间的无序对计数。另有 5 个不能交出整数对的输入和 10 个违反字符串约定的样本，均不能给出可靠的相等判断。

Windows 和 Linux 当时的 `readings.json`、`response.json` 分别逐字节相同。[Linux 尺度记录](fixture/conversion.json)与[Windows 尺度记录](fixture/conversion.windows.json)只有换行差异。两轮身份和文件摘要分别保留。这里实际运行了 Node.js，尚未验收任何浏览器、前端或厂商适配器。
