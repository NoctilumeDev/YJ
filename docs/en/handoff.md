# Follow a task to the files that reached the destination

[简体中文](../zh-CN/handoff.md) · [Home](../../README.en.md) · [Work on the code](../../CONTRIBUTING.md) · [Connect Codex](codex.md)

Select a run, then a component at the top. To trace an affected version across tasks, return to the project, open Checker and select that version. Keep the task, run and original location together. Two tasks can each have a Run 1.

## Three things to check first

Download the offline example from [Releases](https://github.com/NoctilumeDev/test/releases). Extract the whole archive and open `en/index.html` inside the version folder. No installation is required. The two language folders contain separate runs. To share an exact reference, switch languages within the same page before copying it.

1. **stock, Run 1**. Open `readback.json #/orders` from the contract. Two rows share an order ID. The second column gives the submission attempt. The contract counts rows. The checker replied 1, and Yanji excluded that count. Find the PENDING verdict and the separate hold decision.
2. **retry, Run 1**. Open Channels. The sending side recorded 2, the receiving side recorded 1. The checker reply file agrees with the receiving side. Reading that file alone would miss the change.
3. Select the task name **confirm** in the lower Dossier tree or on the home page. Runs lists the two checks. On the task page, “Agent requested acceptance” records the candidate submission between them. Compare the two copies of `policy.json`. The change enabled message deduplication and left order deduplication off. Notifications dropped from two to one. The second check passed. The orders table still has two rows.

The page, text report and `event_order` in `index.json` use the same task events. Folder numbers locate files. When event order cannot be confirmed, the records remain available with the order marked unknown.

The orders, messages and operator decisions come from a local demo. [Compare two contracts using the same checker](evidence.md) to see which requirement changed the evidence admitted.

## Review one layer at a time

| Layer | Check one part | Check the whole path |
| --- | --- | --- |
| 1 · Information | Compare a node's input, transformation rule and output. Check value, type, identity, origin and order. Distinguish absence from null. | Follow a question from the contract to the original, reply, adopted value, verdict, report and agent citation. Make sure the first failure survives a retry and the citation returns to the same field. |
| 2 · Connections | Compare the sender's and recipient's own records of one transfer. Distinguish sending, receiving and using. | Find both ends of the [27 routes listed in advance](../../casebook/cases/component-review/handoffs.json). Add a task to a watched store. Check the old connection stays on its edition, the new connection sees the update and stale references fail. |
| 3 · Component behavior | Run a passing control, a case that breaks just the target property and a case with missing evidence. | Install the package and run the transfer below. Follow the first refusal, repair, second check and local export. Read back the program and receipt from the destination. |

The [18 review views](../../casebook/cases/component-review/plan.json) and transfer routes have separate inventories. Hiding a tab changes only the display. The protocol tests use controlled records. For a particular project, check which records were actually supplied. A record marked `available` was made available for inspection. Reading it would require separate evidence.

## Find the first difference

| Question | Open | Compare |
| --- | --- | --- |
| Where did the request change? | Request, translation into rules, contract | The original wording, draft, confirmation and rules in force. Separate a requirement from permission to act. |
| Who received which task? | Dispatch, AI, Agent, Harness, sandbox | The assigned version, inputs, tool calls, environment records and output. Each integration supplies its own records. |
| Can a single true answer this question? | Business originals, checker, evidence adapter | Check the checker version, arguments and run data. For a row count, ask for the rows. A person and the lead agent can use domain knowledge to review the question the checker actually asked. |
| Why this verdict? | Yanji M, channels, reconciliation | Follow each rule to the evidence it used, then compare the original records on both sides. A handoff difference has its own entry alongside the original verdict. |
| Are we reading the same thing? | Report wording, dossier | Compare the verdict, explanation, snapshot and copied field reference. Identical contents can come from different runs. |
| Which files arrived? | Human decision, delivery | Check the decision, export request, outcome, program files and receipt separately. Select a destination explicitly for readback. |

## Exercise local delivery

Use a fresh output directory and a separate Python environment at the repository root. This example uses the MCP extra for two read-only connections.

```console
python -m pip install ".[mcp]"
python -I -B -X utf8 scripts/smoke_review.py --output flow
```

This command produces two views with different scopes.

- **Check the export** in `flow/checked/index.html`. This page covers only `transfer`. The first run failed. The export was refused and `flow/denied` should be absent. The repaired program passed. On Run 2, open **Recorded export**. Under **Destination check**, click **Files and receipt match** to see the original value `MATCH`. Inspect `flow/export/artifact` and `flow/export/receipt.json` independently.
- **Check automatic collection**. Find `edition` in `flow/inbox/current.json` and open `flow/inbox/editions/<edition>/index.html`. This view also includes `planned`, a registered task with no runs. The watcher had no selected destination. The resulting `DELIVERY_NOT_REQUESTED` refers to that missing readback.

To check for later changes, [select the destination again](review.md). The original verdict stays in the history.

For deeper checks, run the [casebook exercises](../../casebook/cases/component-review/README.en.md) and the browser steps in [CI](../../.github/workflows/check.yml) against the installed package. Keep the first failing dossier. Write down the two situations that must remain distinguishable, then find the first component where that distinction disappeared.
