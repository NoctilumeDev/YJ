# 从 R1 的反例看，交接时怎样查出漏项和改动

[English](CHANNELS-R1.md) · [首页](../README.md) · [核对交接记录](zh-CN/channels.md) · [消息格式](zh-CN/messages.md) · [核对交付记录](zh-CN/reconcile.md)

**汇总里写了四项通过，还可能漏掉两项失败。** 在[验迹的一项测试](../tests/test_attempt_review.py#L82-L92)中，主程序删除了两条失败记录，把总数改成四，又重新计算了文件哈希。复核时，仍能从保存的合同中找出全部六项要求，从原始结果中查到四项通过、两项失败。如果原始结果也丢了，[六项结果就都无法确认](../tests/test_attempt_review.py#L102-L110)。

这是测试场景。实际交接时，给人看的材料应该写清楚原先要求什么、各方各自记录了什么、哪些地方对不上、还缺哪些原件。把互相矛盾的记录并排保留。如何处理由人决定，复核不能批准、拦截或撤销交付。

## 六种可复用的检查

下文编号指向 VeriTrail 原文。每个例子都列出规则、实现和尝试推翻结论的测试。验迹链接指向本地代码。这里复查的是文件和历史记录。本地测试说明了如何构造场景，当前版本是否通过要看相应的运行记录。

### 1. 这条回复回答了哪次请求？

[文档 137](https://github.com/NoctilumeDev/VeriTrail/blob/227cc93f06d0f02eb00f4651c9168592a1141ff6/docs/137-r1-derivation-attempt-and-fact-provenance-contract.md#L60-L108)把事实本身和产生它的那次运行分开记录。按[文档 155](https://github.com/NoctilumeDev/VeriTrail/blob/227cc93f06d0f02eb00f4651c9168592a1141ff6/docs/155-r1-fact-admission-and-derivation-evidence-closure-contract.md)，[实现代码](https://github.com/NoctilumeDev/VeriTrail/blob/227cc93f06d0f02eb00f4651c9168592a1141ff6/plugins/review-attention/src/veritrail_review/_fact_evidence_closure.py#L203-L273)核对运行记录列出的事实编号和实际接收的事实编号。[测试](https://github.com/NoctilumeDev/VeriTrail/blob/227cc93f06d0f02eb00f4651c9168592a1141ff6/plugins/review-attention/tests/test_fact_evidence_closure.py#L262-L276)试着删掉一个编号或多加一个。

分别核对发给智能体和检查器的请求与进程收到的输入。根据消息类型，核对任务、对象、版本、合同、运行编号、检查项和请求摘要。既要找没有回复的请求，也要找对不上原请求的回复。即使新回复说了同样的话，也可能来自另一次运行。参见[消息校验](../src/yanji/exchange.py)和[替换、重放测试](../tests/test_component_exchange.py#L105-L163)。

### 2. 程序实际收到了什么，又返回了什么？

[文档 321](https://github.com/NoctilumeDev/VeriTrail/blob/227cc93f06d0f02eb00f4651c9168592a1141ff6/docs/321-r1-fact-to-coverage-exact-input-handoff-successor-contract.md#L60-L104)指出了[文档 259](https://github.com/NoctilumeDev/VeriTrail/blob/227cc93f06d0f02eb00f4651c9168592a1141ff6/docs/259-r1-fact-to-coverage-same-attempt-handoff-contract.md)留下的缺口。只把结论交给下一个环节，接收方就无法确定当初用的是哪份输入。[后续实现](https://github.com/NoctilumeDev/VeriTrail/blob/227cc93f06d0f02eb00f4651c9168592a1141ff6/plugins/review-attention/src/veritrail_review/_fact_to_coverage_exact_input_handoff.py#L204-L253)核对原始对象和字节。[测试](https://github.com/NoctilumeDev/VeriTrail/blob/227cc93f06d0f02eb00f4651c9168592a1141ff6/plugins/review-attention/tests/test_fact_to_coverage_exact_input_handoff.py#L297-L329)替换了字节或换用了另一次运行的对象。

如果要求返回值完全相等，就保留计划参数、调用编号、执行时观察到的参数和返回值、检查器的说法，以及它实际拿去比较的值。[将三方记录放在一起核对](../src/yanji/channels.py)，才能分清参数传错、返回值被改和比较出错。[本地测试](../tests/test_channels.py)给出了例子。两份摘要一致也无法证明程序实际执行了什么。执行记录需要单独保护。仅凭哈希相同，无法确认发送者身份或请求是否只用过一次。

### 3. 复核时会不会犯和检查器一样的错？

[文档 292](https://github.com/NoctilumeDev/VeriTrail/blob/227cc93f06d0f02eb00f4651c9168592a1141ff6/docs/292-post-r1-external-counterexample-benchmark-and-oracle-qualification-plan.md#L78-L151)提出先检查用来判对错的参考方法。如果双方都按同一条有缺陷的规则列清单，就可能一起漏项而且完全一致。按[文档 332](https://github.com/NoctilumeDev/VeriTrail/blob/227cc93f06d0f02eb00f4651c9168592a1141ff6/docs/332-r1-negative-world-coverage-authority-recovery-contract.md)，[另一段代码](https://github.com/NoctilumeDev/VeriTrail/blob/227cc93f06d0f02eb00f4651c9168592a1141ff6/plugins/review-attention/src/veritrail_review/_negative_world_coverage_authority_recovery.py#L1879-L1948)从输入和历史重建应有条目。[测试](https://github.com/NoctilumeDev/VeriTrail/blob/227cc93f06d0f02eb00f4651c9168592a1141ff6/plugins/review-attention/tests/test_negative_world_coverage_authority_recovery.py#L526-L556)让生成清单的代码漏掉一次解析失败。

把原问题单独保存。根据合同重建应有条目，再与观察记录和原始判定核对。[验迹用保存的证据复算](../src/yanji/attempt_review.py#L106-L172)，可以发现[修改后的观察记录](../tests/test_attempt_review.py#L117-L124)与证据不符。复算仍用同一套判定代码，无法独立证明判定规则本身正确。

### 4. 原本该查多少项？

[文档 481](https://github.com/NoctilumeDev/VeriTrail/blob/227cc93f06d0f02eb00f4651c9168592a1141ff6/docs/481-post-r1-coverage-denominator-binding-correction-contract.md#L54-L104)修正了[文档 479](https://github.com/NoctilumeDev/VeriTrail/blob/227cc93f06d0f02eb00f4651c9168592a1141ff6/docs/479-post-r1-counterexample-qualification-contract.md)的计数办法。十项要求都适用，只查到六项，就要保留全部十项。写成“6/6”会藏掉四个缺口。要写成“6/10”，也得逐项确认这六项的证据都符合要求。检查做完了，结果仍可能是失败。[一项要求只算一次](https://github.com/NoctilumeDev/VeriTrail/blob/227cc93f06d0f02eb00f4651c9168592a1141ff6/docs/481-post-r1-coverage-denominator-binding-correction-contract.md#L162-L210)，即使有多个文件作证。[清单为空也要说明原因](https://github.com/NoctilumeDev/VeriTrail/blob/227cc93f06d0f02eb00f4651c9168592a1141ff6/docs/481-post-r1-coverage-denominator-binding-correction-contract.md#L123-L143)。

R1 的[清单核对代码](https://github.com/NoctilumeDev/VeriTrail/blob/227cc93f06d0f02eb00f4651c9168592a1141ff6/plugins/review-attention/src/veritrail_review/_review_coverage_ledger_conformance.py#L396-L460)和[删项测试](https://github.com/NoctilumeDev/VeriTrail/blob/227cc93f06d0f02eb00f4651c9168592a1141ff6/plugins/review-attention/tests/test_negative_world_coverage_authority_recovery.py#L281-L307)针对源码审查。[验迹核对条目](../src/yanji/attempt_review.py#L138-L172)时要保留缺项、多出的条目，并标出重复项。[一行失败结果出现两次](../tests/test_attempt_review.py#L93-L101)，这一项的结果就无法确认。重复或缺失都不能算通过。

### 5. 记录中断前，实际进行到了哪一步？

[文档 397](https://github.com/NoctilumeDev/VeriTrail/blob/227cc93f06d0f02eb00f4651c9168592a1141ff6/docs/397-r1-same-attempt-derivation-evidence-continuity-contract.md)使用[控制程序记录的时间](https://github.com/NoctilumeDev/VeriTrail/blob/227cc93f06d0f02eb00f4651c9168592a1141ff6/plugins/review-attention/src/veritrail_review/_same_attempt_derivation_evidence_continuity.py#L691-L724)。[测试](https://github.com/NoctilumeDev/VeriTrail/blob/227cc93f06d0f02eb00f4651c9168592a1141ff6/plugins/review-attention/tests/test_same_attempt_derivation_evidence_continuity.py#L361-L407)区分从未启动的工具和启动后失败的工具。请求、开始、结束和清理都要各有依据。记下消息的时间无法证明观察发生的时间。即使[清理也失败了](https://github.com/NoctilumeDev/VeriTrail/blob/227cc93f06d0f02eb00f4651c9168592a1141ff6/plugins/review-attention/tests/test_global_review_composition_authority.py#L654-L669)，仍要保留第一次失败。在验迹里，[导出结果缺失](../tests/test_delivery_review.py#L185-L202)时，即使[复核程序](../src/yanji/delivery_review.py#L169-L225)在目标位置找到了文件，仍无法据此确认当次是否完成了导出。

### 6. 各方分别作了什么判定，又做了什么？

[文档 380](https://github.com/NoctilumeDev/VeriTrail/blob/227cc93f06d0f02eb00f4651c9168592a1141ff6/docs/380-r1-application-level-unified-review-coverage-output-admission-contract.md)限定了[内部结果的用途](https://github.com/NoctilumeDev/VeriTrail/blob/227cc93f06d0f02eb00f4651c9168592a1141ff6/plugins/review-attention/src/veritrail_review/_unified_review_coverage_output_admission.py#L675-L689)。[测试](https://github.com/NoctilumeDev/VeriTrail/blob/227cc93f06d0f02eb00f4651c9168592a1141ff6/plugins/review-attention/tests/test_unified_review_coverage_output_admission.py#L482-L498)核对它是否越权作出了验收判定。要分别核对原始判定、交付方收到的判定、导出记录和当前文件。在[验迹的一项测试](../tests/test_delivery_exchange.py#L74-L99)里，验收给出 FAIL，交付方收到 PASS，导出的文件又与收据一致。三件事都要保留。打开[只读资料目录](../src/yanji/dossier.py)，沿同一次运行查看要求（01）、执行记录、原始观察和检查记录（02–04）。对照两份判定（05）与复核结果（06）。把人工答复和修订授权（07）与交付（08）分开查。材料可供查看，不代表当事人已读或已同意。[只读复核](../src/yanji/reconcile.py#L349)无法判断差异是否出于故意。

## 上游记录能支持哪些结论？

- [文档 478](https://github.com/NoctilumeDev/VeriTrail/blob/227cc93f06d0f02eb00f4651c9168592a1141ff6/docs/478-r1-terminal-closure-and-public-state-contract.md#L56-L94)限定了 R1 0.1 的内部验证范围。[文档 479 记录了完成情况](https://github.com/NoctilumeDev/VeriTrail/blob/227cc93f06d0f02eb00f4651c9168592a1141ff6/docs/479-post-r1-counterexample-qualification-contract.md#L19-L50)。范围包括固定的源码快照、Python 3.10 代码事实、结构关系、按指定范围分组的待审代码和覆盖记录。[组合逻辑](https://github.com/NoctilumeDev/VeriTrail/blob/227cc93f06d0f02eb00f4651c9168592a1141ff6/plugins/review-attention/src/veritrail_review/_global_review_composition_authority.py#L1304)和[八种场景的测试](https://github.com/NoctilumeDev/VeriTrail/blob/227cc93f06d0f02eb00f4651c9168592a1141ff6/plugins/review-attention/tests/test_global_review_composition_authority.py#L230-L299)分别与[文档 472](https://github.com/NoctilumeDev/VeriTrail/blob/227cc93f06d0f02eb00f4651c9168592a1141ff6/docs/472-r1-global-composition-authority-private-implementation-freeze-publication.md#L73-L76)公布的两个文件哈希一致。这无法证明交易行为正确、发送者身份真实，或公开审查产品已交付。验迹没有从 R1 引入权限令牌、资源控制，也没有继承批准或否决工作的权力。
- [文档 482](https://github.com/NoctilumeDev/VeriTrail/blob/227cc93f06d0f02eb00f4651c9168592a1141ff6/docs/482-post-r1-external-source-material-inventory-candidate.md#L19-L48)记录了计数修正生效的依据。[计划](https://github.com/NoctilumeDev/VeriTrail/blob/227cc93f06d0f02eb00f4651c9168592a1141ff6/docs/292-post-r1-external-counterexample-benchmark-and-oracle-qualification-plan.md)本身没有运行基准测试。针对一份 Git 文件树清单，[参考代码](https://github.com/NoctilumeDev/VeriTrail/blob/227cc93f06d0f02eb00f4651c9168592a1141ff6/scripts/post_r1_oracle_falsifier_qualification.py#L455-L506)有[模拟测试](https://github.com/NoctilumeDev/VeriTrail/blob/227cc93f06d0f02eb00f4651c9168592a1141ff6/tests/test_post_r1_oracle_falsifier_qualification.py#L82-L123)，另有[四种 Python 配置的运行记录](https://github.com/NoctilumeDev/VeriTrail/blob/227cc93f06d0f02eb00f4651c9168592a1141ff6/docs/post-r1-oracle-falsifier-qualification-0.1.json#L42-L119)。18 条回执与预先列出的 8 项检查和 10 项故意改动依次对应，原因符合预期，所需标记齐全。[文档 490](https://github.com/NoctilumeDev/VeriTrail/blob/227cc93f06d0f02eb00f4651c9168592a1141ff6/docs/490-post-r1-first-claim-specific-expected-knowledge-contract-candidate.md#L19-L37)记录了此前参考方法的验证结果。文档 490 自己列出的 [4,682 个预期条目](https://github.com/NoctilumeDev/VeriTrail/blob/227cc93f06d0f02eb00f4651c9168592a1141ff6/docs/490-post-r1-first-claim-specific-expected-knowledge-contract-candidate.md#L86-L94)只描述那份文件树。[项目记录](https://github.com/NoctilumeDev/VeriTrail/blob/227cc93f06d0f02eb00f4651c9168592a1141ff6/docs/project-state.md#L32-L47)仍把 490 列作候选。这些数量不能推导出应用是否通过或验迹覆盖了多少项。

## 离线重建索引

从本仓库根目录运行[索引脚本](../scripts/index_channel_history.py)，指定包含提交 [`227cc93f06d0f02eb00f4651c9168592a1141ff6`](https://github.com/NoctilumeDev/VeriTrail/tree/227cc93f06d0f02eb00f4651c9168592a1141ff6) 的本地 VeriTrail 仓库。使用 Python 3.10 或更新版本和支持 `--no-lazy-fetch` 的 Git。按实际位置调整路径。

```console
python -I -B scripts/index_channel_history.py --repo ../VeriTrail
```

英文 JSON 列出 306 份编号后带 `r1-` 的文档、9 份 `post-r1-` 文档、11 份背景材料、8 份记录、95 个源文件、15 份格式定义、35 份测试材料以及 44 个测试文件中的 810 个 `test_` 定义，其中也有正常用例。索引按文件名和代码语法统计，不单独计算一个测试里的每种变化。在 `files` 下按路径查找文件哈希、测试行号和部分用例编号。退出码 0 表示 7 个文件哈希和 3 项参考方法回执核对均一致，1 表示发现差异，2 表示输入或读取有误。脚本不会运行上游代码。这次复查没有重跑上游测试、持续集成或安装后检查。
