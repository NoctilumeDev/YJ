# 错题本 V3.1

[English](README.en.md) · [出题清单](AUTHOR.zh-CN.md) · [答题规则](source/rules.zh-CN.md) · [原题](source/semantic-questions.json) · [答案](source/semantic-key.json)

有两种结果需要区分。一个报告把它们都写成“通过”。接手的人还能从报告和原件回答原来的问题吗？先用一个例子试试，再换成自己的数据。

## 看一次信息丢失

在当前目录使用 Python 3.10 或以上版本，无需联网或安装验迹。

```sh
python -I -B -X utf8 distinguish.py label-example.json
python -I -B -X utf8 check.py
```

第一条读取[同名字段的三个样本](label-example.json)。只看 `balance` 和数值 7，无法区分一次普通累计和一次账户读数。结果中的 `COLLISION` 会列出一对具体样本。加上合同背景后再比较。传入 `--require-separation` 时，本题会以 2 退出，因为简报仍无法区分两个对象。`NO_CONTRAST` 表示缺少答案相反的对照，`NO_COLLISION_OBSERVED` 只适用于已经比较的样本。

第二条在临时目录重做三版练习，核对判分、缺证和精度。三版来自同一组 82 道题。更换有效运行编号时保留题内的相等关系。判题器也要接受合法的提交顺序变化，拒绝缺项、重复、错答和跨卷答题。

## 交给另一位同事

使用新目录和新的答卷路径。把生成的 `paper.zip` 单独发给答题者，评分时保留与该卷配套的 `grader`。仓库里的答案公开，这种练习不能用来证明答题者事先没见过答案。

```sh
python -I -B -X utf8 make_paper.py practice example-A
python -I -B -X utf8 solve.py practice/paper.zip answers.json
python -I -B -X utf8 practice/grader/score_questions.py answers.json
python -I -B -X utf8 practice/grader/score_questions.py --controls
```

[示范程序](solve.py)区分缺失和显式空值。合法题面缺证时，输出中另列缺少的字段。题面无效或摘要不符返回 2，文件错误返回 3。请保留原始数字文本。程序能读出精确的十进制数，无法还原输入前已经舍掉的位数。

## 怎样加入新题

在[出题清单](AUTHOR.zh-CN.md)中先登记要求和不同答案，再记录处理路径、最早偏差和支持判断的原件。沿用 `casebook-3/view/1` 的问题、分组、可见字段和独立答案。核查身份、来源、对象关系、应查范围和同轮记录。M6 比较复跑，M7 观察恢复基线与负对照，M8 按预先登记的组合检查遗漏。两次输出一致时，仍要分别确认每次试验是否成立。

[基线清单](baseline.json)登记从原方法包逐字节保留的 17 份文件。[完整方法包及复核回执](https://github.com/NoctilumeDev/test/releases/tag/review-2026-12-14)另含大样本、原版题卷和历史程序。这里的 `check.py` 只复核仓库中的精简集合。用完整包中同名程序复查 30 份登记文件和历史展示样本。后续题例另存，不更改本版评分规则。
