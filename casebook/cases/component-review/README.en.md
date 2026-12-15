# Two passes, one oversale

[简体中文](README.md) · [Casebook](../../README.en.md) · [Yanji home](../../../README.en.md)

The count received by the host and the verdict conflate two oversales with a good booking. The handoff records reveal a change in transit. Compare against that run's order records to find the error made before sending.

From the repo root, use Python with this package installed. Choose a fresh directory. The script runs the bundled booking example and records simulated holds. It never exports a program.

```sh
python -I casebook/cases/component-review/run.py --output runs/ticket-review
```

| Planned case | Successful orders in database | Count received | Original M verdict | Handoff findings |
| --- | ---: | ---: | --- | --- |
| Broken, ordinary observation | 2 | 2 | FAIL | 0 |
| Misreported before sending | 2 | 1 | PASS | 0 |
| Changed in transit | 2 | 1 | PASS | 1 |
| Both checker-side records absent | 2 | 2 | FAIL | 2 |
| Fixed, ordinary observation | 1 | 1 | PASS | 0 |

The [plan](plan.json) lists 41 existing tests across 18 review points, expected handoff locations and control outcomes. Run the suite separately with `python scripts/test_all.py`. Each test supports its specific claim only. Process logs cannot prove cloud isolation. Agent replies cannot prove model inputs. The component index tests cover version lookups separately.

The [exercise](run.py) counts held requests directly in each SQLite database and compares individual orders with the saved readback. Both are local. This cannot prove that the checker lacked write access. Follow each `guide/index.json` back to its originals. The casebook [comparison](../../v3.1/distinguish.py) reads the cases saved in `worlds.json`. For pairs with different correct answers the indistinguishable counts should be 2, 1 and 0 as we add channel findings and individual requests. Run IDs never serve as evidence of overselling.

`result.json` also records the locations of 54 endpoints across 27 synthetic handoffs in a separate `protocol-only` tree. They test routing and classification alone. Version 3ce8507 placed both the sent and available copies of the upward explanation under 00. Both now appear under 05 with verdict-related explanations and retain their source. A checker's observation.json belongs in 04, separate from raw files in 03. Investigate any deviation. These controls grant no delivery rights.

## Follow one checker through two tasks

The [order example](../../../docs/en/review.md) uses one checker for inventory and notifications. Generate the Chinese demo with `python scripts/try_dossier.py --output order-review --lang zh`. Optionally use the following test in a separate environment with Playwright and Chromium. Yanji needs neither to write or open the page.

```sh
python -I casebook/cases/component-review/browser.py order-review
```

Use the trusted local example only. The offline browser checks 18 entries at two levels in both languages. It filters contract fields, copies a reference and checks original verdicts and delivery decisions. The test checks a coverage failure, an unevaluated count and a PENDING run separately. It also compares file hashes before and after viewing. It cannot measure reader comprehension.

## Check the Codex interface

Use the Chinese order demo above with the [MCP extra](../../../docs/en/codex.md) installed. The second command also needs Playwright and Chromium. Choose a new output file.

```sh
python -I casebook/cases/component-review/mcp_probe.py order-review panel.html
python -I casebook/cases/component-review/mcp_ui.py panel.html
```

The SDK starts the installed server, locates the stock run through the tools, reads the orders and checks 11 invalid requests. A local test host then renders that resource at three widths, checks the opt-in button and copied reference and switches languages and themes. Neither step calls a model. Whether a specific Codex client shows the button in a given conversation requires a separate check.

Run the [row count control](../../../docs/en/evidence.md) as well. Add `--bind-rows --portable` to `try_dossier.py` and `--bind-rows` to `read_orders.py`, `mcp_probe.py` and `browser.py`. The stock original still contains two rows and the reply still says 1. The verdict changes to PENDING.

## How much did one lookup cost?

In a small local trial we asked fresh Codex CLI sessions the same four questions about string matches. Before running them, we fixed the expected answers, the order AB, BA, BA, AB and the tool to use. A local comparison tool returned three complete JSON documents in A. In B, `inspect_scope` returned one requirement from the same run. Each session called one tool once. All eight answers matched the original, reported and adopted values, rule status, verdict, run, pointer and digest prefix.

The tool replies totalled 30,643 UTF-8 bytes in A and 11,773 in B. Mean time from launch through exit was 21.24 and 17.0 seconds respectively. Uncached input across the sessions differed much less, 32,422 versus 31,933 tokens. The [eight measurements](lookup-pilot.json) describe these lookups only. They do not measure human reading time or how often a repair has to be redone.
