# 字段来源实验：逐文件核对

[English](README.en.md)

结论：这两份文件组成一项尚未接入产品的实验，保留原稿，不合入当前产品恢复分支。

原始快照：[b111742](https://github.com/NoctilumeDev/YJ/commit/b1117423e62e983e20bd07a179b6f9d1ffa92445)。本次隔离验证以 5b40ecd 的源码为底，只覆盖这两份原稿；没有改写产品源码或补写实验功能。

| 文件 | 原稿做了什么 | 核对结果 | 处理 |
|---|---|---|---|
| `src/yanji/raw_bindings.py` | 在既有源码上新增 32 行 `describe()`，把某个操作数字段的绑定声明及已有核对记录整理成显示数据 | 其余函数未变；产品中没有调用方。原稿附带的嵌套字段/按键选行测试通过，但该函数尚未接入报告、卷宗或 MCP | 保留实验原稿，不作为完成修补合入 |
| `tests/test_field_sources.py` | 新增 127 行、4 项测试，预期草案与报告显示字段来源，并在卷宗、反查、快照校验中增加 `source_check` | 原样执行：1 项通过、2 项报错、1 项失败；配套接口尚不存在 | 保留实验要求和失败结果，不通过修改现有产品去追这些新增断言 |

## 原样执行结果

命令：`python -B -m unittest discover -s tests -p test_field_sources.py -v`

| 测试 | 结果 | 原因 |
|---|---|---|
| `test_keyed_rows_and_nested_operands_preserve_both_pointers` | PASS | `describe()` 保留声明指针和实际解析指针 |
| `test_draft_and_report_disclose_the_selected_field_and_unrelated_bindings` | ERROR | 原稿预期的 `/facts/orders` 文本行不存在，解包时报错 |
| `test_one_attempt_one_source_and_separate_channel_endpoints` | ERROR | 当前投影视图没有原稿预期的 `source_check` 字段 |
| `test_repinned_projection_cannot_promote_an_unbound_sibling` | FAIL | 当前快照读取没有原稿预期的 `Field source` 异常规则 |

后面三项检验的是这项实验准备新增的接口，不是当前已确认产品必须满足的接口。结果说明两份原稿不足以构成完整功能，不据此重置已完成的三层验收。

目前已合并的 3f70f33 在前端按字段区分“未指定核对”“没有核对记录”“要求未知”，并有中英文回读记录。它解决了已授权的显示提示问题；不能把它与这份未完成的跨报告/卷宗接口实验混为一项。

本次未继续实现、删除或合并这项实验。原始快照由本归档分支保留，今后是否采用另行决定。
