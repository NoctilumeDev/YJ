# One order, two rows

[Home](../../README.en.md) · [简体中文](../zh-CN/evidence.md) · [Browse a dossier](review.md) · [Connect Codex](codex.md)

The client buys the last item, loses the reply and retries. Both submissions use order ID `A-410`. If the contract allows only one inserted row, counting distinct order IDs would hide the second write.

## Open three records

Install the repository version first. Run these commands from the repository root with two fresh directories, so you keep both histories.

```console
python -I scripts/try_dossier.py --lang en --output runs/baseline
python -I scripts/try_dossier.py --lang en --output runs/counted --bind-rows --portable
```

Open `guide/index.html` in each directory. Select **stock → Run 1 → Checker**. Both runs use the same checker code and example program. In this scenario the checker deliberately reports 1.

| Record | With the reply alone | With a declared row count check |
| --- | --- | --- |
| `/orders` in the original `readback.json` | Two rows | Two rows |
| `/data/facts/orders` in `response.json` | 1 | 1 |
| Value used for this rule in the M report | 1 | Excluded |
| Rule result and overall verdict | PASS, PASS | NOT_EVALUATED, PENDING |
| Separately recorded simulated decision | Hold | Hold |

The two arrays are `["A-410",1]` and `["A-410",2]`. The second column identifies the submission attempt. Open **Database original** to inspect the SQLite rows. When the reply disagrees with the readback, the host preserves the reply and withholds the disputed value. The decision engine, M, then lacks the evidence to evaluate this rule.

For a confirmed failure, open **confirm**. The first run's original, reply and adopted value all support 2. The contract requires 1, so the rule fails. After the fix it passes. Both runs remain visible. In **receipt**, the counts agree, but the checker marked the observation invalid. It stays out of evidence. In **retry**, the two ends of the handoff show 2 sent and 1 received.

## Recheck the database outside the viewer

The following script uses only the Python standard library. It queries the example database and compares the rows, both ends of the exchange, the checker reply, host observation, original verdict, simulated decision and indexed file hashes. Run it against both complete local examples.

```console
python -I casebook/cases/component-review/read_orders.py runs/baseline
python -I casebook/cases/component-review/read_orders.py runs/counted --bind-rows
```

The output's `valid` flag comes from the checker's own reply. Check `adopted` and the run's `observations.json` to see what survived review. The example sends no real messages and ships no goods.

## Connect your checker

For a command checker using the [message protocol](messages.md), add the following field to `checks[].adapter` in the contract before running the check. The host uses the attachment and digest declared in the reply for this run. The example uses `yanji-message/1`.

```json
{
  "raw_bindings": [
    {"fact": "orders", "file": "readback.json", "pointer": "/orders", "compare": "array_length"}
  ]
}
```

`fact` selects a top-level key in the reply's `facts`. The `file` is a declared JSON attachment in the checker's output directory. The `pointer` is a JSON Pointer. An empty string selects the whole document. Declare each fact at most once.

| What matters | `compare` | How it handles order and duplicates |
| --- | --- | --- |
| Value and type | `exact` | Preserves array order. Object key order may change. Booleans, integers, strings and null remain distinct. |
| Which elements occur and how often | `multiset` | Ignores only the outer array order. Preserves duplicates and order inside each element. |
| Number of entries | `array_length` | Counts every item, including duplicates and nulls. The reply must give a nonnegative integer. |

If the file contains an array of results, add `"row_key": "/id"`. The host finds the unique row whose `id` equals `fact` and resolves `pointer` within that row. Missing or duplicate IDs, missing fields and unreadable attachments cannot stand in for an empty array. A match cannot restore a value that the checker marked invalid.

This checks how the reply relates to the attachment. To check the attachment itself, choose an independent way to read the result. This example queries SQLite. In another domain, look for a database log, a request receipt or an independent observer.
