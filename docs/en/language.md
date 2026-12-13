# Who gets the last ticket?

[简体中文](../zh-CN/language.md) · [English home](../../README.en.md)

## Choose how much to read

| Question | Where to look |
| --- | --- |
| What exactly was recorded? | Open the original or check a public message with [`yanji message`](messages.md). Yanji uses English keys, status codes and diagnostics. Requests, glossaries and evidence keep their original wording. |
| Did the checks pass? Do the delivery records agree? | Use [`yanji explain`](reporting.md) and [`yanji reconcile --human`](reconcile.md). Both work without the optional language tools. |
| What does that mean for my application? | Use `yanji-language report`. It reads requirements, check results and task history directly. It needs neither an agent summary nor parsed terminal output. |

Both reports support `--lang en` and `--lang zh`. The CLI uses UTF-8 when available and falls back to English if the terminal cannot switch to UTF-8. Language choice leaves the original files, scope, verdict and permissions untouched.

Following M, every reported reading must match its check and original evidence. Following [R1](../../R1_REUSE.md), the summary draws attention to differences. It can group consecutive completed passes only when the program, contract and tools match and both records agree. It keeps the original order, ranges and counts. Failures, missing evidence, diagnoses and discrepancies stay separate. Use `--details` to inspect each run.

**What stays in the summary?** Suppose all 20,000 checks passed, but the contract changed and its revision file lacks an approval record. You see that gap before the list of passes. The missing record alone cannot establish that nobody approved the change. If the same problem affected two deliveries, the report identifies both. A run with unfamiliar fields stays separate and shows the original values.

Use `--focus within-capacity` to highlight overselling. Repeat the option to select more checks. You still see other failures, missing evidence and conflicting records. The report flags selections missing from the contract. Your selection affects only the presentation.

### Two cases a short report could miss

We checked both languages against two [simulated histories](../../tests/test_summary_size.py) of 20,000 runs each.

| What happened | What the summary shows |
| --- | --- |
| 19,990 runs passed, nine failed and one was incomplete | Nine groups of matching passes and ten separate exceptions. At run 102, Yanji reported a failure but the task runner recorded a pass. At run 10,001, eight checks remained unresolved. |
| Every run passed. A new contract took effect at run 10,001, but its revision file lacked an approval record. | The missing approval appears before the results. The two contract versions have separate totals. |

Every run number must appear exactly once, individually or within a range. A [separate test](../../tests/test_reconcile.py) actually revises a contract in a temporary folder, removes the approval from the revision file and checks the warning. These tests measure what survives in the report. We have yet to measure how much time readers save.

## Try the last ticket example

You ask Yanji to prevent overselling. Two people try to book the last ticket. **If neither gets it, should the check pass?**

`yanji-language` turns your choice into a requirement and shows how the rules apply to three examples. After the checks, it shows the count Yanji received and which requirements passed or failed. Both languages use the same records.

**The reported count can be wrong.** A check may report one reservation even if the database contains two successful orders for one ticket each. Yanji may pass the run based on that count. The report points you to the contract, received results, verdict and any listed attachments for that run. It does not query the database again. Compare the [handoff records](channels.md) if the two ends disagree. You can inspect the originals even when both ends report one.

One successful order satisfies both “exactly one” and “at most one.” The report tells you which rule the contract used. The database also records the remaining stock. That reading gets no separate verdict unless the contract calls for one.

## Try the full example

[Install Yanji](getting-started.md), then run this command from the repository root. Choose a new output folder.

```console
python scripts/try_tickets.py --output ticket-review
```

The script selects “One person must get the ticket,” confirms the draft and checks both versions of the program. It calls no AI model. No person made the choice, confirmed it or tested the readability of the reports.

| Inside `ticket-review/` | What to look for |
| --- | --- |
| `en/question.txt`, `en/preview.txt` | The question, the scripted choice and the expected outcomes for three scenarios. |
| `en/before.txt` | The checker reported two successful orders for two tickets in total with only one available. The run failed. |
| `en/after.txt` | The checker reported one successful order for one ticket. The run passed. |
| `zh/` | Reports in Chinese for the same two runs, with the same filenames. |
| `agreement/` | The draft, confirmation and contract. |
| `host/tickets/` | The programs, SQLite databases, check results and delivery history. |
| `delivery/` | The exported files and receipt. |
| `summary.json`, `review.json` | Both run IDs, paths to their databases and the review of the whole task. |

Both processes see one ticket before either can reserve it. The fix checks availability in the same database update that reduces the stock. This local SQLite example covers two orders for one ticket each at the same show. It makes no payments and calls no live ticketing service.

## Make your own choice

These commands run a separate check from the repository root. Use fresh filenames and folders. The first command saves a draft and exits with code `2` because it needs your answer.

```console
yanji-language draft --lang en --task tickets --profile examples/tickets/profile.json --intent "Do not oversell" --output ticket-draft.json
```

Choose `winner=one` to require exactly one successful reservation. With `winner=either`, both customers can miss out. Both options rule out reserving two tickets. Try the first option.

```console
yanji-language answer --lang en --draft ticket-draft.json --answer winner=one --output ticket-choice.json
yanji-language show --lang en --draft ticket-choice.json --details
```

Review the three scenarios. They illustrate the rules before any code runs. To change your choice, answer the original `ticket-draft.json` again using a new output file. Replace `DRAFT_SHA256` below with the digest at the end of the draft you reviewed.

```console
yanji-language confirm --lang en --draft ticket-choice.json --digest DRAFT_SHA256 --output ticket-agreement
```

Confirmation records the agreement. Running the program and delivering it each need separate permission. When you’re ready to run this example, register the task and check the broken version.

```console
yanji --store ticket-host init --task tickets --contract ticket-agreement/contract.json --workspace examples/tickets/broken --human --lang en
yanji --store ticket-host verify --task tickets --human --lang en
```

Three checks pass and two fail. The checker reports two tickets reserved when only one was available and two successful orders when the rules required exactly one. `verify` exits with code `2`. Replace `ATTEMPT_ID` with the attempt ID in the report. It’s the folder name starting with `attempt-` under `ticket-host/tickets/attempts/`.

```console
yanji-language report --lang en --agreement ticket-agreement --store ticket-host --task tickets --attempt ATTEMPT_ID --details
```

Read the selected run first, then the review of the whole task. Use `--details` to locate `checks/sale/readback.json` and `tickets.sqlite3`. If you exported files, add `--delivery PATH` to check that folder. A successful `report` exits with code `0` even when the program failed. Invalid input such as a damaged draft or a mismatched confirmation digest returns `1`.

## Read both reports in your own program

After running the full example, run this Python code from the repository root. Both reports use the same set of results.

```python
import json
from pathlib import Path
from yanji.exchange import load
from yanji_language import render_both

root = Path("ticket-review")
run = json.loads((root / "summary.json").read_bytes())["before"]["run_id"]
reports = render_both(
    root / "host", "tickets", run, load(root / "agreement/draft.json"),
    load(root / "agreement/confirmation.json"), deliveries=[root / "delivery"],
    focus=["within-capacity"],
)
print(reports["en"])
```

## Add your own rules

Copy the [ticket profile](../../examples/tickets/profile.json) and adapt the [checker](../../examples/tickets/checker/check.py). For the following kinds of checks, you can leave the Yanji core unchanged.

- List supported requests in English and Chinese under `phrases`. The tool matches whole phrases, ignoring case and extra whitespace. An unfamiliar phrase prompts you to clarify before you can confirm.
- Put a version 1 contract, the common requirements and tool selection in `contract`. Use `questions` to capture choices and the rules each choice adds. Include expected successes, failures and surprising cases in `scenarios`.
- Describe the limits in `scope`. Give each reading a name and unit in both languages under `fields`. You can compare integers, check yes or no, and compare fields with matching units. The checker uses the [message format](messages.md) to report readings, their validity and supporting files.

You can also [read the check results](reporting.md), [compare delivery records](reconcile.md) and [inspect JSON](records.md) directly. Check the originals if records conflict or are missing. Automated tests can compare values and outcomes. Only a reader study can tell us whether people understood the reports.
