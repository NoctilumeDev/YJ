# Working on Yanji

[Home](README.en.md) · [简体中文](CONTRIBUTING.zh-CN.md) · [Writing guide](AGENTS.md)

Start with [one order and two rows](docs/en/evidence.md). Before editing code, identify the first record that no longer answers the question in the contract. Keep the first failure and add a control that should still pass.

## Where to look

| Question | Files to open |
| --- | --- |
| What did the contract require? | [Contract validation](src/yanji/contract.py), [plan and evidence](src/yanji/proof.py) |
| Which attachment supports the answer? | [Source comparisons](src/yanji/raw_bindings.py), [command adapter](src/yanji/command_adapter.py) |
| Did the same value reach the decision? | [Workflow](src/yanji/workflow.py), [inspection](src/yanji/inspection/bindings.py), [reconciliation](src/yanji/reconcile.py) |
| Which edition can a person or agent read? | [Collection](src/yanji/inspection/inbox.py), [saved records](src/yanji/inspection/snapshot.py), [MCP](src/yanji/mcp.py), [reader](frontend/) |
| Where does an exported copy differ? | [Delivery review](src/yanji/delivery_review.py), [readback guide](docs/en/reconcile.md) |

## Reproduce a change

Use a clean checkout and a new virtual environment. Python 3.13 and Node 24 are one tested combination. Run these commands at the repository root. The optional MCP tools use the installed package. TypeScript is only needed to build or test the reader.

```console
python scripts/test_all.py
python -m pip install ".[mcp]"
python -I -B -X utf8 scripts/smoke_review.py
npm --prefix frontend ci --ignore-scripts --no-audit --no-fund
npm --prefix frontend test
```

After editing TypeScript, run `npm --prefix frontend run build` and keep the generated reader files in the same change. Check the [component controls](casebook/cases/component-review/README.en.md) and the [Windows and Linux jobs](.github/workflows/check.yml). Read both languages in a wide and narrow window. Follow a copied reference and confirm that it opens the intended task, run and field.

## Hand over a fix

- Record the commit, environment, original failure, command, new result and anything skipped. For a changed index, recalculate derived digests and confirm that the intended check reports the error. Test a legal variation and missing evidence too.
- Keep frozen upstream M files, past decisions and original evidence intact. A reconciliation finding prompts review. Only an authorized action can export files.
- Separate local records from material intended for publication. Review paths, arguments, business data, credentials and code in copied originals. Share a small example others can run.
- For a release, test the wheel built from the merged commit in a clean environment outside the checkout. Verify its digest, read back an exported copy and link the exact source, checks and outstanding limits. Keep older editions addressable.
