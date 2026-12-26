# Current Yanji architecture · Seven diagrams

[简体中文](README.md) · [Home](../../README.en.md) · [Original file checksums](2026-12-26/SHA256SUMS)

**Frozen on 26 December 2026.** These seven diagrams define the design for development and review in this repository. They describe the intended behavior. Check the implementation and evidence for a specific release to establish what it supports.

| Reference | Question it answers |
| --- | --- |
| Seven diagrams | How should the system work? Who owns each fact and who makes each decision? |
| Acceptance contract | What is in scope for this round and what evidence is required? |
| [Architecture audit skill](../../skills/architecture-audit/SKILL.md) | How can reviewers trace each connection and test the effects of a failure? |
| Adjudicator M | What conclusion does the eligible evidence support for each requirement? |

Start with 01 and 02, then follow the component relevant to your question. The diagrams retain their original Chinese labels. Each section gives an English reading guide.

## 01 · System overview

Components exchange JSON and keep independent handoff records. A person or an AI submits the contract. The agent works, the checking system records observations, and M evaluates each requirement. People can inspect cloud records, agent replies, harness records, check records, the artifact under review, verdicts and reconciliation reports directly. They decide whether to accept the work or request another attempt. The dossier organizes records by project, module, task and attempt.

[PNG](2026-12-26/01-Overview.png) · [SVG](2026-12-26/01-Overview.svg)

[![System overview](2026-12-26/01-Overview.png)](2026-12-26/01-Overview.png)

## 02 · Components and responsibilities

Providers or users supply the AI, harness, agent and cloud or sandbox. Each source keeps its own originals. The provider of a domain checker is responsible for its correctness. Yanji is responsible for how its components process these records. The dossier is replaceable and the Skill extension is optional.

[PNG](2026-12-26/02-Component-Index.png) · [SVG](2026-12-26/02-Component-Index.svg)

[![Components and responsibilities](2026-12-26/02-Component-Index.png)](2026-12-26/02-Component-Index.png)

## 03 · Adjudication

For every attempt, M derives the full set of requirements from the acceptance contract. It reviews the evidence and execution status, recording each decision, its grounds and any missing evidence. A proven failure remains visible if another requirement lacks evidence. M does not collect evidence, grant permission or deliver files.

[PNG](2026-12-26/03-Adjudication-System.png) · [SVG](2026-12-26/03-Adjudication-System.svg)

[![Adjudication](2026-12-26/03-Adjudication-System.png)](2026-12-26/03-Adjudication-System.png)

## 04 · Checking

M₁ and M₂ reuse M. M₁ assesses whether the checker qualifies for this task. The checker examines the subject, runs the domain checks and retains the observations and their sources. M₂ assesses whether the output meets the agreed requirements. **Both decisions are advisory. Checks and the release of original records continue.** Keep the results, evidence and both original decisions separately. The task contract still determines which evidence qualifies.

[PNG](2026-12-26/04-Checking-System.png) · [SVG](2026-12-26/04-Checking-System.svg)

[![Checking](2026-12-26/04-Checking-System.png)](2026-12-26/04-Checking-System.png)

## 05 · Global reconciliation

Derive the scope independently from the contract, grants, configuration and actions that took place. Compare original records, handoffs and independent reads from selected delivery targets. Check scope, identity, content, timing and actual outcomes. If a source is unavailable, review what remains. Report differences, gaps and unknowns to the person. Reconciliation cannot change records or verdicts, grant permission or block work.

[PNG](2026-12-26/05-Reconciliation-System.png) · [SVG](2026-12-26/05-Reconciliation-System.svg)

[![Global reconciliation](2026-12-26/05-Reconciliation-System.png)](2026-12-26/05-Reconciliation-System.png)

## 06 · Channels

Each party records what it sent, received, read or used, as applicable. Shared handoff identifiers link the separate originals. Record availability to a person separately. Making a record available does not establish that someone read it. A missing record leaves open whether the action happened.

[PNG](2026-12-26/06-Channel.png) · [SVG](2026-12-26/06-Channel.svg)

[![Channels](2026-12-26/06-Channel.png)](2026-12-26/06-Channel.png)

## 07 · Optional learning through Skills

People and AI derive a candidate lesson from original records and counterexamples. Revisit the original case and test the lesson on a new task. M evaluates the evidence against the contract. The user controls adoption, edits, removal and sharing. In later tasks, record reading, use and effect separately and reassess the outcome with fresh evidence. Adoption alone does not establish effectiveness.

[PNG](2026-12-26/07-Skill-Extension.png) · [SVG](2026-12-26/07-Skill-Extension.svg)

[![Optional learning through Skills](2026-12-26/07-Skill-Extension.png)](2026-12-26/07-Skill-Extension.png)

## Historical versions

The ten original diagrams and two extensions remain at their original paths for reviewing earlier designs and frozen acceptance records. Use the originals cited by each historical contract when replaying it.

[Archived HTML](yanji-architecture.html) · [Historical walkthrough](https://noctilumedev.github.io/YJ/#en1) · [Previous overview](yanji-en.png) · [Previous diagrams](en/)
