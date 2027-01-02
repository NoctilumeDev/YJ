# Yanji

[简体中文](README.md) · [Browse a dossier](docs/en/review.md) · [Connect Codex](docs/en/codex.md) · [1.7 architecture design](docs/architecture/README.en.md) · [User guide](docs/en/product.md) · [Contribute](CONTRIBUTING.md)

**An agent says the fix works. You can both open the same run and check what you asked for, what the program did, what the checker reported and which files reached the destination.**

Yanji keeps the records of each attempt in a dossier. Pick a task and run on the left, then follow the evidence across the components at the top. While other agents work on the code, you and the lead agent can investigate together. Copy a rule reference to share the exact records behind a result.

[![The inventory task shows two rows in the SQLite readback and a reported count of one. The count was excluded and the verdict was PENDING.](docs/assets/orders-en.png)](docs/en/evidence.md)

## One order or two rows?

The same order was submitted twice. The checker reported one order. The contract counts rows, and the readback contains two. Yanji kept the reply, excluded the unsupported count and returned **PENDING**. The hold on delivery is a separate, simulated decision.

**Open the example** by downloading `yanji-0.5.1-offline.zip` from [Releases](https://github.com/NoctilumeDev/YJ/releases). Extract the whole archive and open `yanji-0.5.1/en/index.html`. [Follow the three layers of checks to an actual export](docs/en/handoff.md).

**Run it yourself** from the repository root with Python 3.10 or later. Choose a new output directory.

```console
python -m pip install .
python -I scripts/try_dossier.py --output runs/orders --lang en --bind-rows --portable
```

Open `runs/orders/guide/index.html` and select **stock → Run 1 → Checker**. Click the original, the reply and the value used by M to open the records behind each one. The example uses local SQLite. The page works offline.

| Your question | Where to look |
| --- | --- |
| How did the same reply earn a PASS? | [Compare two contracts using one checker](docs/en/evidence.md). |
| Where did a 2 become a 1? | Open both [handoff records](docs/en/channels.md) for `retry` and locate the discrepancy. |
| Which other tasks used this checker? | [Trace a version](docs/en/review.md) to distinguish registration, execution and use in a verdict. |
| How can a lead agent see new tasks? | [Automatic collection and read-only MCP](docs/en/codex.md). |
| Which version did I receive? | [Compare the exported files with the receipt](docs/en/reconcile.md). |

## Follow the evidence

[1.7 architecture design · Eight diagrams](docs/architecture/README.en.md) · [Scalable overview](docs/architecture/2026-12-28/01_验迹总架构图.svg) · [Casebook and 82 exercises](casebook/README.en.md)

[![Yanji overview. People can inspect originals, decisions and reports directly or through a dossier.](docs/architecture/2026-12-28/01_验迹总架构图.png)](docs/architecture/README.en.md)

The eight diagrams describe the intended 1.7 design, including the clock system, not completed implementation or acceptance. The English guide explains each diagram. For a specific release, check its contract, implementation and original records.

**The payer requested a transfer of 125. The program debited 250.** In another test, the payer lost 125 and the recipient got nothing. Yanji found both problems in a local transfer example. After the fix, the same checks passed. [See the reports and records](results/language-review/2026-12-12/README.md).

You decide what matters and which actions to allow. The agent writes and revises the program. Checkers run the program and record what happened. Yanji uses those records to judge each requirement and keeps the results of every attempt.

## How to check an agent’s work

Start at the AI in the center of the circles. The harness runs tools for the agent. In this design, the harness and sandbox send their own records directly to Yanji. You can hear the agent’s account, read both reports, or check the original records yourself.

You can run checks locally, keep each result, export files, and [compare the delivery records](docs/en/reconcile.md). Reconciliation reports discrepancies. You decide how to respond.

Two fault tests show why the distinction matters. In one, [a program failed its checks but was exported anyway](results/language-review/2026-12-12/en/e04.txt). In the other, [the program passed, but the files at the destination differed from the ones Yanji checked](results/language-review/2026-12-12/en/e13.txt).

**Two people try to book the last ticket. Should the check pass if neither gets it?** In the [ticket example](docs/en/language.md), turn your choice into a requirement and see how many tickets were actually reserved. The tool recognizes only listed phrases. Providers still need to supply and protect independent tool and sandbox records. [Review all three changes](docs/en/checklist.md)

## From a failed check to a local export

Run these commands from the repository with Python 3.10 or later. Use a new output directory.

```console
python -m pip install .
yanji --lang en --human demo --output demo-run
yanji explain --lang en --input demo-run/summary.json
yanji --store demo-run/host reconcile --task demo --delivery demo-run/delivery --human --lang en
```

The demo runs real SQLite checks. A script copies in the supplied fix, then Yanji checks it again and exports the files to `demo-run/delivery/artifact`. It uses no AI model. The last command compares the exported files with the saved records. Without `--delivery`, it checks only the task records. For individual steps, see [Get started](docs/en/getting-started.md).

To compare both runs and the exported program in one page, [build a dossier with a destination check](docs/en/review.md#do-the-exported-files-match-the-checked-version).

Use `--lang en` for English help and reports. Most commands print JSON by default. Add `--human` for a report or `--human --details` to see each check. `explain` displays a saved report by default. It does not repeat the experiment.

To inspect the export receipt, run `yanji records --input demo-run/delivery/receipt.json --lang en`. The [JSON view](docs/en/records.md) explains the fields and includes the original values.

Connecting another agent or checker? Try [a request and reply](docs/en/messages.md). People and programs can use the same JSON to see what was checked, what the tool found and what’s missing.

## What the checks cover

The transfer tests start with 1,000 in the payer's account and 0 in the recipient's account. Each transfer requests 125. The tests check a normal transfer, two processes handling the same transfer ID, a retry after a lost acknowledgment, and a database error while crediting the recipient. The fix groups the duplicate check, balance changes, and ledger entry in one transaction and requires a unique transfer ID.

| Example | What was tested | Where the result applies |
| --- | --- | --- |
| Distributed transfer | Drop the response after the credit commits, restart the payer service, then retry. Also check for a duplicate credit later hidden by compensation. | Two local services with separate databases and real network connections, at the tested failure points. |
| Compiler | Run the original and optimized programs with GCC and compare both with an independent interpreter. | Five unsigned 8-bit expressions over 1,280 input combinations. The tests did not measure speed. |
| Operating system | Check whether a child can change its parent's memory and write to a read-only page. | One child, one page, and the recorded Linux kernel. |

The [experiment guide](docs/en/examples/index.md) covers the broken and fixed programs and the limits of each result. The experiments keep earlier failures, including cases where the checks once accepted a bad result.

To investigate duplicate credits separately, run `yanji --lang en --human method-demo --output controlled-run` in a new directory. It compares one delivery with two and includes five cases where the experiment or its records go wrong. **The experiment confirms that repeated requests cause duplicate credits in this example. The bug is still there.**

## What you can rely on

Before exporting, Yanji rechecks the verdict and current files. Reconciliation reports differences. You decide what to release and your deployment system carries it out. Run trusted checkers, isolate candidate code as appropriate and protect originals and release credentials separately.

Local checks use the Python standard library. The offline viewer has no third-party runtime dependencies. Codex integration uses the optional MCP package. Some experiments need GCC or Linux.

[Read a report](docs/en/reporting.md) · [Inspect JSON](docs/en/records.md) · [Exchange messages](docs/en/messages.md) · [Lost decimal precision](casebook/cases/decimal-ingress/README.en.md) · [Large integers in JavaScript](casebook/cases/integer-handoff/README.en.md) · [Reporting proposal](docs/SEMANTICS_REVIEW_v2.0_REWRITE.en.md)

<details>
<summary>Project layout, upstream code, and developer commands</summary>

| Path | What's there |
| --- | --- |
| `src/yanji/` | Tasks, saved copies of files, check tools, the optional agent loop, feedback, and export |
| `src/veritrail/` | Frozen upstream acceptance engine (M) and its dependencies |
| `contracts/` | Requirements, scope, and assumptions for the experiments |
| `src/testlab/` | Tools that run programs, introduce faults, observe results, and call M |
| `experiments/` | Broken and fixed programs, plus examples designed to expose gaps in the checks |
| `tests/` | Upstream tests and local checks for experiments and export |

The upstream files come from [VeriTrail `227cc93`](https://github.com/NoctilumeDev/VeriTrail/tree/227cc93f06d0f02eb00f4651c9168592a1141ff6). We extracted the relevant acceptance code without the upstream CLI, browser tools, private R1 workflow, or web interface. See [the file list](UPSTREAM.json), [rules borrowed from R1](R1_REUSE.md), [LICENSE](LICENSE), and [NOTICE](NOTICE).

Use `testlab` to run a single experiment. The first run below should fail with exit code 1. The fixed version should pass with exit code 0.

```powershell
python -m venv .venv
.venv/Scripts/python -m pip install .
.venv/Scripts/python -I -m testlab --lang en --human run --candidate experiments/ledger/candidate.py --contract contracts/ledger-v1.json --output runs/buggy
.venv/Scripts/python -I -m testlab --lang en --human run --candidate experiments/ledger/candidate_fixed.py --contract contracts/ledger-v1.json --output runs/fixed
.venv/Scripts/python -I -m testlab --lang en --human check --candidate experiments/ledger/candidate_fixed.py --contract contracts/ledger-v1.json --output runs/fixed
python scripts/test_all.py
```

For `testlab`, 0 means the local export conditions were met, 1 means they were not, and 2 indicates a command or input error. Nothing is deployed. [Yanji commands](docs/en/product.md) use different exit codes.

On Linux with GCC, use `.venv/bin/python`. Run all three additional experiments with `.venv/bin/python -I scripts/run_domains.py --output runs/cross-domain` or select domains with `--domains distributed compiler`. Choose a new output directory for each run. It holds the program, plan, process records, databases, observations, M report, and receipt. For the memory checks, use Linux or WSL. Native Windows leaves those checks pending. Missing GCC also prevents a pass.

For earlier work, see the [experiment archive](docs/en/examples/history.md), the [0.3 development record](PRODUCT_PLAN.en.md) and the [0.4 plan](docs/METHOD_CONTROLS_PLAN.en.md).

</details>

[Writing guide](docs/LANGUAGE.md) · [Contributor instructions](AGENTS.md)

## Historical architecture

<details>
<summary>View the ten earlier diagrams and two extensions</summary>

These records accompany earlier versions and their acceptance evidence. [See the eight diagrams for the 1.7 design](docs/architecture/README.en.md).

[Historical walkthrough](https://noctilumedev.github.io/YJ/#en1) · [Previous overview](docs/architecture/yanji-en.png) · [Scalable image](docs/architecture/yanji-en.svg) · [Offline HTML](docs/architecture/yanji-architecture.html)

## Ten screenshots

Select a picture to see it full size, or open the corresponding step in the interactive diagram.

### [1 · AI](https://noctilumedev.github.io/YJ/#en1)  What can an AI tell you on its own?

[![AI · What can an AI tell you on its own?](docs/architecture/en/01.png)](docs/architecture/en/01.png)

### [2 · Harness](https://noctilumedev.github.io/YJ/#en2)  Who allowed the tool call?

[![Harness · Who allowed the tool call?](docs/architecture/en/02.png)](docs/architecture/en/02.png)

### [3 · Agent](https://noctilumedev.github.io/YJ/#en3)  How the AI and harness work together

[![Agent · How the AI and harness work together](docs/architecture/en/03.png)](docs/architecture/en/03.png)

### [4 · Cloud sandbox](https://noctilumedev.github.io/YJ/#en4)  What actually ran and what changed?

[![Cloud sandbox · What actually ran and what changed?](docs/architecture/en/04.png)](docs/architecture/en/04.png)

### [5 · Evidence and checks](https://noctilumedev.github.io/YJ/#en5)  Which checks passed and which never ran?

[![Evidence and checks · Which checks passed and which never ran?](docs/architecture/en/05.png)](docs/architecture/en/05.png)

### [6 · Delivery](https://noctilumedev.github.io/YJ/#en6)  Did you get the version Yanji checked?

[![Delivery · Did you get the version Yanji checked?](docs/architecture/en/06.png)](docs/architecture/en/06.png)

### [7 · Reconciliation](https://noctilumedev.github.io/YJ/#en7)  What if the two verdicts disagree?

[![Reconciliation · What if the two verdicts disagree?](docs/architecture/en/07.png)](docs/architecture/en/07.png)

### [8 · Channels & Dossiers](https://noctilumedev.github.io/YJ/#en8)  The checker sent 41. Yanji received 42. Where are the originals?

[![Channels & Dossiers · The checker sent 41. Yanji received 42. Where are the originals?](docs/architecture/en/08.png)](docs/architecture/en/08.png)

### [9 · Two-way language](https://noctilumedev.github.io/YJ/#en9)  Review the rules and understand the results

[![Two-way language · Review the rules and understand the results](docs/architecture/en/09.png)](docs/architecture/en/09.png)

### [10 · Full map](https://noctilumedev.github.io/YJ/#en10)  Inspect the evidence, read the reports and hear the agent’s account

[![Full map · Inspect the evidence, read the reports and hear the agent’s account](docs/architecture/en/10.png)](docs/architecture/en/10.png)

## Architecture extension: system-level continual learning

The two additional pages extend the design without changing the ten original diagrams. The new relationships describe a design, not an implemented continual learning capability.

### [11 · System-level continual learning](https://noctilumedev.github.io/YJ/#en11)

[![System-level continual learning · Verification and learning loops](docs/architecture/en/11.png)](docs/architecture/en/11.png)

### [12 · Extended system design](https://noctilumedev.github.io/YJ/#en12)

[![Extended system design · Lessons, skills, channels and the existing architecture](docs/architecture/en/12.png)](docs/architecture/en/12.png)

</details>
