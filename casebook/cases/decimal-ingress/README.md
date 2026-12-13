# 两个小数怎样得到错误的交付资格

[English](README.en.md) · [原始输入](../integer-handoff/fixture/readings.json) · [合同与运行脚本](run.py) · [检查器](instruments/meter.py) · [整数尺度读数器](instruments/scale_reader.py)

旧版把 `1.0000000000000001` 读成了 `1.0`，两个不同的读数变成相同的证据。验收因此通过并显示有交付资格。没有发生实际交付。修订版保留原件，指出旧协议无法精确表达第二个读数。该轮得到 `PENDING`。

在仓库根目录使用独立的 Python 3.10 或以上环境。给输出指定一个新目录，Windows 上宜用短路径。

```sh
python -m pip install .
python -I -B casebook/cases/decimal-ingress/run.py --output runs/decimal
```

1. 打开 `runs/decimal/original/attempt/zh/README.md`。沿卷宗查看检查器的实际回复、观察和 Evidence。程序在 `/data/facts/pair/b` 指出精度问题，未将这份回复当作合格读数。
2. 打开 `runs/decimal/units/attempt/zh/README.md`。第二份合同先约定最小单位为 10 的负 16 次方。相同输入得到两个相邻整数，结论为 `FAIL`。这一轮用独立的命令检查器，没有生成公共消息信道。两轮均不具备交付资格。
3. 两个结果都符合预期时，复现脚本返回 0。脚本不授权、不导出。原件中有本机路径，公开前请逐项检查。

[审阅附件](https://github.com/NoctilumeDev/test/releases/tag/review-2026-12-14)可用于对照两版安装包。验收内核 M 的数值范围没有变化。接下来可查[整数传到 JavaScript 后还能不能区分](../integer-handoff/README.md)。
