# Yanji 1.7 architecture design · Eight diagrams

[简体中文](README.md) · [Home](../../README.en.md) · [26 December original checksums](2026-12-26/SHA256SUMS)

**Design dated 28 December 2026.** The eight 1.7 diagrams include the new clock system. They describe the intended behavior, not completed implementation or acceptance. The [26 December frozen seven-diagram guide](https://github.com/NoctilumeDev/YJ/blob/8ec3a4b55537913586f688624dc3225d83763fa8/docs/architecture/README.en.md) remains the reference for its historical contracts.

| Reference | Question it answers |
| --- | --- |
| Eight diagrams | How should the system work? Who owns each fact and who makes each decision? |
| Acceptance contract | What is in scope for this round and what evidence is required? |
| [Architecture audit skill](../../skills/architecture-audit/SKILL.md) | How can reviewers trace each connection and test the effects of a failure? |
| Adjudicator M | What conclusion does the eligible evidence support for each requirement? |

Start with 01 and 02, then follow the component relevant to your question. The diagrams retain their original Chinese labels. Each section gives an English reading guide.

## 01 · System overview

Components exchange JSON and keep independent handoff records. A person or an AI submits the contract; agents perform work, checkers retain observations, and M adjudicates each requirement. The clock system supplies time qualification when needed. People can inspect cloud, agent, harness, delivery, check, clock, verdict and reconciliation records directly before deciding whether to accept or request another attempt.

[PNG](2026-12-28/01_验迹总架构图.png) · [SVG](2026-12-28/01_验迹总架构图.svg)

[![System overview](2026-12-28/01_验迹总架构图.png)](2026-12-28/01_验迹总架构图.png)

## 02 · Components and responsibilities

AI, harnesses, agents, cloud or sandbox environments and operating systems are supplied externally. Each factual source owns its originals; Yanji is responsible for its own processing. Actual execution entry points recheck permission when consuming it, starting work or submitting results, as applicable, and retain consumption and termination records. Terminated permission cannot revive following clock rollback or restart.

[PNG](2026-12-28/02_组件索引与责任边界.png) · [SVG](2026-12-28/02_组件索引与责任边界.svg)

[![Components and responsibilities](2026-12-28/02_组件索引与责任边界.png)](2026-12-28/02_组件索引与责任边界.png)

## 03 · Adjudication

M derives all required checks anew from the contract, compares evidence with the exact candidate and execution status, and uses time qualification only for time-dependent requirements. An established failure remains visible even when other evidence is missing. M adjudicates only; it does not collect evidence, authorize actions or deliver artifacts. The actual delivery entry point separately checks version, verdict reference and authorization.

[PNG](2026-12-28/03_裁决系统.png) · [SVG](2026-12-28/03_裁决系统.svg)

[![Adjudication](2026-12-28/03_裁决系统.png)](2026-12-28/03_裁决系统.png)

## 04 · Checking

M₁ and M₂ reuse M to assess checker eligibility and output qualification respectively. Both decisions are advisory and do not block checks or original records. Actual action entry points retain the original permission checks. For uncertain time or a boundary-crossing interval, wait for confirmation rather than permanently terminating permission; non-time-dependent checks continue.

[PNG](2026-12-28/04_检查系统.png) · [SVG](2026-12-28/04_检查系统.svg)

[![Checking](2026-12-28/04_检查系统.png)](2026-12-28/04_检查系统.png)

## 05 · Clock system

The clock system assesses host wall-clock and monotonic samples, their source, deviation and continuity against user-accepted time specifications. It supplies purpose-specific qualification, a trusted interval where available, and validity conditions. It retains original samples, grounds and anomalies; insufficient grounds remain unknown. **It provides time facts and qualification only: it does not adjust clocks, grant authority or adjudicate.** Expiry, elapsed time and causality use their respective evidence; actual adoption is recorded separately. Non-time-dependent work continues.

[PNG](2026-12-28/05_时钟系统.png) · [SVG](2026-12-28/05_时钟系统.svg)

[![Clock system](2026-12-28/05_时钟系统.png)](2026-12-28/05_时钟系统.png)

## 06 · Global reconciliation

Derive the expected scope independently from the contract, authorization, configuration and actual actions. Compare originals, handoffs, time qualification and use, permission consumption and termination, candidate and delivery versions and dossier presentation. Unavailable sources do not prevent checking other sources. Reconciliation is read-only: report differences, missing evidence and unknowns without changing originals or verdicts, granting permission or blocking work.

[PNG](2026-12-28/06_全局对账系统.png) · [SVG](2026-12-28/06_全局对账系统.svg)

[![Global reconciliation](2026-12-28/06_全局对账系统.png)](2026-12-28/06_全局对账系统.png)

## 07 · Channels

Sending, receiving, reading and use are separately recorded and linked by task, object, version, attempt, contract, sample and handoff identifiers. Time qualification use is bound to actual consumption; actual actions have their own records. Availability does not establish that a person read a record. Missing records do not establish that an action never happened.

[PNG](2026-12-28/07_信道.png) · [SVG](2026-12-28/07_信道.svg)

[![Channels](2026-12-28/07_信道.png)](2026-12-28/07_信道.png)

## 08 · Optional learning through Skills

Derive candidate lessons from engineering originals and counterexamples; revisit the original counterexample, test on new tasks, and have M adjudicate the effect. Users decide adoption, edits, removal or sharing. Record later reading, use and effect independently and re-evaluate with fresh evidence. Skills are user-controlled, without mandatory gates.

[PNG](2026-12-28/08_Skill拓展持续学习框架.png) · [SVG](2026-12-28/08_Skill拓展持续学习框架.svg)

[![Optional learning through Skills](2026-12-28/08_Skill拓展持续学习框架.png)](2026-12-28/08_Skill拓展持续学习框架.png)

## Historical versions

The ten original diagrams and two extensions remain at their original paths for reviewing earlier designs and frozen acceptance records. Use the originals cited by each historical contract when replaying it.

[Archived HTML](yanji-architecture.html) · [Historical walkthrough](https://noctilumedev.github.io/YJ/#en1) · [Previous overview](yanji-en.png) · [Previous diagrams](en/)
