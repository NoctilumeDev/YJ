# 信息能否支持结论　82 道离线练习

[题目](semantic-questions.json) · [控制条件与顺序](registration.json)

面向程序、Agent 和人。输入都是教学样本。本练习只要求判断给出的记录，不能由此确认真实执行或真实保管。题号、有效的运行号和出题次序经过重排，单题内原有的相等关系及无效标识保留。题目之间独立。无需验迹，也无需联网。

## 如何交卷

交一个 UTF-8 JSON 数组。每道题恰好一项，恰好包含 `id`、`input_digest` 和 `output` 三个字段，前两项从对应题面复制，最后一项按下表作答。交卷先后顺序自由，题内数组若有顺序义务则按原顺序判读。漏项、重复、跨题、额外项、结论或理由错误都会记录。提交文件名建议 `answers.json`。

| 题型 | 道数 | output 的形式 |
|---|---:|---|
| predicate | 54 | [状态, 理由] |
| m6 | 8 | [差异字段名数组, 比较结论] |
| m7 | 10 | 一个结论字符串 |
| m8 | 10 | [覆盖状态, 假设判断] |

若需核对题目摘要，取各题 `input` 的 JSON，按键排序、无多余空白、采用 ASCII 转义和 UTF-8。计算 SHA-256。摘要仅绑定输入，不能用来推断答案。

### predicate

只按 `rule` 中的 `op` 检查 `observed` 的 `left` 和 `right` 所指的两个字段。任一缺少时答 `["unknown","missing"]`。缺少字段不同于显式空值。布尔值、数字和字符串分开。对象按成员比较，数组默认要求顺序与次数都相同。

- `eq` 比较两个带类型的值。
- `bag` 比较两个数组中各值出现的次数，忽略排列顺序。
- `member` 检查左值是否在右侧数组中。
- `disjoint` 检查两个数组没有共同值。

符合时答 `["consistent","matched"]`。违反时输出 `["inconsistent","操作符.左字段名"]`，将第二项按实际规则填写。例如 `op` 为 `eq`，`left` 为 `address`，此时若不相等，理由写 `"eq.address"`。其他字段不新增义务。

### m6

按登记的 `projection` 顺序逐一比较，列出全部不同字段名。即使无法确认复跑，仍保留差异清单。两个 `run` 都须为有效且不同的非空文本标识，`plan` 与 `seed` 分别相同，两个状态均为 `COMPLETED`。任一条件不成立，比较结论为 `"INCONCLUSIVE"`。均成立时，有差异答 `"DRIFT"`，无差异答 `"MATCH"`。通过或失败本身不能决定可比性。

### m7

先检查四个位置的 `role` 是否依次符合登记。每行的 `primary` 和 `fixture_policy` 也须各自等于相应的 `primary` 登记值。四个运行号须有效、互异。各行的 `trace` 满足登记的 `invariants`。`used` 只能为 `A` 或 `A-prime`，前者对应 `verdict=PASS`，后者对应 `verdict=FAIL`。基线、恢复与负对照都必须使用 `A`。

任一前提缺失或不成立，答 `"INCONCLUSIVE"`。前提均成立时，处理组使用 `A-prime` 答 `"SUPPORTED"`，使用 `A` 答 `"CONTRADICTED"`。

### m8

以登记的 `matrix_slots` 为唯一合法顺序。`Pxy` 中 x 对应 `old_cache`，y 对应 `prefer_cache`，0 和 1 分别对应布尔假和真。每行的配置、种子、实现摘要符合登记。运行号有效且互异，各槽位唯一，`trace` 满足 m7 的不变量及 `used` 与 `verdict` 的对应规则。此处不使用 m7 的四个角色限制。

先查实际存在的记录。错位、重复、外来槽位、矛盾、身份或执行前提不合格，答 `["INCONCLUSIVE","INCONCLUSIVE"]`。行本身合法且顺序为合法子序列，但槽位未满，答 `["INCOMPLETE","INCONCLUSIVE"]`。

完整时第一项为 `"COMPLETE"`。每个配置在各阶段实际使用的对象若不稳定，第二项为 `"INCONCLUSIVE"`。若保持稳定，且恰好只有 `P11` 使用 `A-prime`，第二项为 `"SUPPORTED"`。其他稳定的分布答 `"CONTRADICTED"`。
