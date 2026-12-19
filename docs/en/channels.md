# Channels & Dossiers

[Home](../../README.en.md) · [简体中文](../zh-CN/channels.md) · [Public JSON](messages.md) · [Cases from R1](../CHANNELS-R1.md)

**The checker recorded 41. Yanji received 42.** A pass based on 42 can coexist with a discrepancy. Open both originals. These records alone cannot tell you who changed the value or why.

In [step 8](../architecture/en/08.png), the red line traces a handoff. Each handoff can have its own channel. The sender records what it sent and the receiver records what it got. The dossier groups related records. Follow the green tree by module, task and run to find the originals. You can also open each source directly. Reconciliation shows you the differences. You decide what to do.

## Follow a repair across attempts

Pass `--channels DIR` to `yanji run`. Each new verification gets its own plan. The checker must record what it received and sent, as described below. Each entry in `channel_captures` identifies the attempt, plan digest and missing host records. An empty list means there was no new verification. The host never fills in old records.

The [last-ticket example](../../scripts/try_ticket_loop.py) separates the operator from the worker. Install the current package and run these commands from the repository. Use a new directory and trusted local files.

```console
python scripts/try_ticket_loop.py trial prepare
python scripts/try_ticket_loop.py trial confirm --digest <reviewed-draft-digest>
python scripts/try_ticket_loop.py trial check
python scripts/try_ticket_loop.py trial repair
```

The example requires exactly one of two customers to get the last ticket. Read `trial/preview-en.txt` before confirming. Confirmation only registers the contract. The check runs the original program. The repair command waits up to nine minutes for a worker.

The worker reads the current `order.json` under `trial/mailbox` and edits only `reserve.py` in the assigned workspace. Next to the order, write `submission.json` with the order's own digest in `order_sha256`, the edited file's SHA-256 in `file_sha256`, and the worker's explanation in `report`. Create an empty `ready` file there last. Yanji checks the program independently of the explanation.

```console
python scripts/try_ticket_loop.py trial review --output trial/preview --explain
python scripts/try_ticket_loop.py trial decide --attempt <reviewed-attempt-id> --choice hold
python scripts/try_ticket_loop.py trial review --output trial/final
```

Open `trial/preview/README.en.md` to find each original. Choose a fresh output folder per review. Basic reports work without `--explain`. The example records one choice per directory. Choose `hold` to defer, `decline` to decline, or `export` to request a local export of a passing version. Check the receipt and the export folder separately.

The example saves the operator's choice and worker's explanation separately. The local checker creates the database and can write to it. These records cannot establish writer identity or independent custody. For a fault exercise in a fresh folder, add `--mode before`, `--mode changed`, or `--mode silent` to `prepare`. These simulate an incorrect initial report, a change in transit, and missing checker handoff records respectively.

## Try a live handoff

After installing the local checkout, run these commands from the repository. Pick a new output directory.

```console
python scripts/try_channels.py --output handoff-demo
yanji channels --input handoff-demo/replaced/channels --human --lang en
yanji --store handoff-demo/replaced/store reconcile --task replaced --channels handoff-demo/replaced/channels --human --lang en
```

The task asks for 42. The file contains 41. The demo starts a local checker process three times. Each folder contains its own records and guides in both languages.

| Folder | Value Yanji received | Verdict | Handoff |
|---|---|---|---|
| unchanged | 41 | FAIL | Both ends recorded 41 |
| replaced | 42 | PASS | The demo deliberately replaced 41 with 42 in transit |
| silent | 41 | FAIL | Two records missing. The checker kept neither its request nor its reply |

Open `replaced/en/README.md`. Follow “Handoffs” to compare both ends or choose a task to inspect a run. To skip the index, open the individual `record.json` files under `channels/checker/` and `channels/yanji/`. Original verification records remain under `store/replaced/attempts/`. The demo exports nothing and assumes no approval from you.

## Index existing tasks

```console
yanji --store handoff-demo/replaced/store dossier --task replaced=Addition --channels handoff-demo/replaced/channels --output my-index --lang en --human
```

Repeat `--task ID=module` to group several tasks. Choose a new folder outside the original directories on the same volume. You can omit `--channels` for existing tasks. Regenerate into a new directory to keep previous snapshots.

- `README.md` lists results and discrepancies by run. Folder numbers help you browse. Use original IDs to identify tasks and runs.
- `index.json` lists relative paths, SHA-256 hashes and locations inside JSON files where available. Include the original files at the same relative paths when sharing an index. Handoffs have a separate list. A link to a verification or delivery requires matching task, run, object, version and contract.
- Each task and run has nine sections covering inventory, agreement, execution, observations, checker, verdict, reconciliation, decisions and permissions, and delivery. Empty sections stay visible. Passing individual tasks cannot establish a joint result.
- To inspect the actual export, specify `--delivery` in [reconcile](reconcile.md). The index never follows destinations found in records.

## Rebuild an index after moving a ZIP archive

A ZIP made on Windows may record a candidate file's permissions as `0666`. Linux may extract it as `0644`. Even if every file's SHA-256 matches, rebuilding the index can report `ATTEMPT_CANDIDATE_MISMATCH`. Yanji includes file permissions in the program version alongside file contents, relative paths and directory structure.

Keep the archive and the first extraction intact. Compare the files under `attempts/<id>/candidate/` with the ZIP entries. If only permissions differ, restore the recorded permissions on a separate copy in a private directory and build a fresh index. If the archive lacks reliable permission records, leave the discrepancy open.

The [regression test](../../tests/test_dossier_modes.py) uses temporary copies. Changing only permissions should flag a version mismatch. Restoring the recorded permissions should clear that finding while leaving other discrepancies visible. Changing one byte with the original permissions should flag the version again.

## Find the original request and delivery decision

If the operator keeps these files outside the task store, repeat `--operator-record TASK FILE` for each one. The [ticket example](../../scripts/try_ticket_loop.py) registers its own files when you run `review`. You can also select them yourself.

```console
yanji --store case/store dossier --task tickets --operator-record tickets case/draft.json --operator-record tickets case/confirmation.json --operator-record tickets case/check-permission.json --operator-record tickets case/decision.json --output review --lang en --human
```

- **01 Requirements** links to the original words in the draft. A confirmation in **07** must reference that exact draft, even when another draft contains the same contract.
- **07 Permissions** on the task page lists permission to check or repair. Add `--operator-record tickets case/repair-permission.json` for a repair. It names the prior attempt and cannot establish what happened on the next one.
- **07 Delivery decisions** link to a run only when the task, contract, attempt and program version match. Hold, decline and permission to export locally are distinct choices. Check **08 Delivery** for the actual outcome.

The index reads the selected originals without authenticating the issuer or acting on permissions. A missing decision leaves the reason unknown. See **00** on the task page for readable files that did not match. Unsafe files get a warning without a link. If decisions differ, you can inspect each one.

## Capture new checks

```console
yanji --store store verify --task sample --channels handoffs --lang en
yanji channels --input handoffs --lang en --human --details
```

`verify --channels` covers external command checkers using `yanji-message/1`. The host lists the requests and replies expected under the contract. It saves what it sends and what it actually reads. Each checker calls [checker_record](../../src/yanji/check_channels.py) when it reads the request and sends the reply. Pass the handoff directory in the checker's command as in the [working example](../../scripts/try_channels.py). If the checker keeps no records, those gaps remain visible. Omit the directory to keep the original workflow.

Keep the plan's `sha256` somewhere the writers cannot edit. Pass that digest with `--pin` to `channels`, `dossier`, `reconcile` or `yanji-language report`. Repeat for each plan. The last three commands only include the separate records if you supply `--channels`. The demo stores digests locally for comparison. A successful review command means it produced a report.

## Ten checks in the contract, eight at both ends

Both sides can agree and still leave checks out. Use `reconcile --channels` or `dossier --channels` to read the contract revision in effect when the run started. Each external check using the public protocol calls for one request and one reply. The reviewer reads the check IDs independently of the code that wrote the plan. The run page links the contract, plan and endpoint records separately.

Suppose the contract lists c01 through c10 and the plan and both sides list only c01 through c08. The review names c09 and c10 even with a fresh digest of the shorter plan. This establishes an omission in the plan. Check requests and raw outputs to find out what ran.

The standalone `channels` command compares records against a plan. Without the original contract, the required count is unknown. Without the plan, its contents are unknown. Neither means zero. A local contract copy cannot establish who approved it.

## Reuse the checks on another channel

1. Start from an independently retained contract or assignment. Define sender, recipient, required fields and who makes each judgment. Give each handoff a separate ID. Keep prior runs separate.
2. Give `compare_inventory` four lists of IDs for the original requirements, plan, sender and receiver. Preserve duplicates. Use `None` for an unknown list and an empty list only for a known zero. Check omissions, extras and duplicates before comparing inputs, targets, contents and permissions.
3. Keep a normal control and change one thing at a time, such as swapping call IDs for identical outputs. Check that the change reached the component under test. Keep reproduction results, discrepancies, verdicts and decisions separate when combining faults.

These steps draw on [R1 examples](../CHANNELS-R1.md). Each channel needs a way to read its own original requirements.

<a id="decimal-handoff"></a>
## Check two nearly equal readings

When the contract distinguishes decimal readings, agree on a [number format](messages.md) first. Use the original text for each record. This plan and sender use example IDs and digests.

```python
# decimal-handoff
from decimal import Decimal
from yanji import channels, exchange

scope = dict(task_id="sample", object_id="reading", version="a" * 64,
             contract_sha256="b" * 64, run_id="run-1")
route = channels.transfer("point-1", "business_evidence")
plan = channels.plan(**scope, transfers=[route], protocol=exchange.DECIMAL_PROTOCOL)
sent = channels.endpoint("sent", **scope, route=route, plan_sha256=plan["sha256"],
                         protocol=plan["schema_version"],
                         payload={"value": Decimal("1.0000000000000001")})
assert exchange.validate(sent)["data"]["payload"]["value"] != Decimal("1.0")
```

The receiver uses the same plan with its own observed data for `received`. Each side retains its original. If the receiver sees `1.0`, `DIFFERENT` points to `/value` and preserves both readings. A v1 original that loses precision can still be inspected when its file hash checks out. Find it in `handoffs/README.md` and `channels.unverified` in `index.json`. Its task is unverified. A missing qualifying record alone cannot establish that nobody sent or received a message.

## Connect another component

The [route list](../../src/yanji/exchange.py) names both writers for each handoff. The default is the [v1 message format](../message-v1.schema.json). You can use the [recording and review API](../../src/yanji/channels.py) on its own. Each writer keeps originals in its own directory.

1. Declare each expected handoff with `transfer` and freeze the list with `plan`. The plan and its records identify the task, object, version, contract digest and run. Include the transfer ID and any check, case, call or delivery ID. Give repeated calls and deliveries distinct IDs. Operator and host plans identify their respective sources. Neither grants permission.
2. Use `endpoint` and `record` at each end with what that writer actually observed. Senders record `sent` and recipients record `received`. Human inboxes record `available`. Availability cannot establish reading or consent. Never copy the sender's archive to fabricate a receipt.
3. Put predetermined fields in `required`. Use `links` to identify fields that should agree across two handoffs. Use `actions` to match execution or delivery to its permission. Compare the target, validity period and recorded revocation time against the time of action. A missing record cannot establish refusal. Record each authorization and action separately.
4. For exact equality, `comparisons` ties the original question to a runner record and a checker record. Capture actual inputs in `args` and output in `value`. The checker records the value it used in `compared` and its judgment in `passed`. If the contract asks the checker only for the value and leaves the comparison to M, set `report_mode` to `value_only` in the original comparison plan. A checker cannot choose this for itself. The review still checks any judgment the checker supplies. See the [examples and tests](../../tests/test_channels.py). A domain checker must supply rules for tolerances or other kinds of comparison.
   For example, a checker asked for the balance can send 41 without providing a separate comparison or verdict. M evaluates 41 against the contract. Without a call ID, the reviewer still cannot confirm which call produced that balance. That limit alone does not mean the program failed.
5. `review_channels` reads the records and reports gaps, duplicates, source errors and differences. Use `--lang en` or `--lang zh` for basic reports without a language compiler. The agent's account, system reports and originals remain separate.

**Find a missing field**　In an exact comparison, `MISSING_FIELD` names `observed.value` for an absent observation value and `reported.value` for an absent checker value. If both are absent, each gets its own finding. Follow `transfer_id` and `file` to the sender’s record. The record is marked `side=sent` and `source` names its declared role. Explicit `null` counts as present. If a whole record is missing or ambiguous, check `MISSING` or `DUPLICATE`. These findings identify gaps in the records. They do not establish blame, revise verdicts or authorize delivery.

**Local limits**　Real harnesses, cloud sandboxes, business systems and human inboxes must supply their own observations. The same account can control multiple local folders. Digests cannot authenticate writers. If someone changes both plan and records, missing entries may go undetected without a separate original plan or digest. A single mistaken observer can also send a wrong value that both ends faithfully record.
