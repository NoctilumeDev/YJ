# Read a Yanji dossier in Codex

[Home](../../README.en.md) · [简体中文](../zh-CN/codex.md) · [Order demo and manual checks](review.md)

You and your agent can consult the same saved dossier. Start with the order demo below. Before connecting a real project, check where the file came from and what you can share. The model can see data returned by the tools, including saved evidence.

## Check a run in Codex

Start a conversation in the configured project. Try “Use Yanji to compare the stock verdict, decision and saved records. Keep the viewer closed.” In the demo, the checker reported 1, the recorded verdict was PASS and the decision was to hold delivery. Yet `/orders` in `readback.json` contains two rows. To check the database itself, follow the SQLite reference in the offline dossier.

To look for yourself, ask “Open the Yanji dossier.” Clients with [MCP Apps support](https://developers.openai.com/plugins/build/chatgpt-ui) can display a Yanji button in the tool result. Click it to expand the viewer. Codex controls its own new-tab shortcuts. If the button does not appear, open the local `index.html` returned by the tool. In Codex CLI, use `/mcp` to check the connection.

- Choose a component for the whole project, or pick a task in the lower left and a run above it. Scroll the top row or open All components. In narrow windows, use the directory button next to the logo. Changing component, language or theme preserves the run. Select the Yanji logo to return home.
- Select Runs or Dossier to open its list on the right. Select a multi-run task to see its runs. A single run opens directly. Arrows beside tasks and folders only expand or collapse their children. Back returns to the previous view within the dossier. Tap an arrow for one tab or hold to scroll. Release to align the nearest label. Use All components to filter, check and reorder items. Select a name to open it. You can also drag a tab or right-click to hide it. Both views update together in the open panel. When the host blocks browser storage, preferences last only while the panel stays open.
- Open a record and copy its reference for your agent. Keep the node ID, file ID, digest and field pointer. The embedded view includes the page digest to check that both of you have the same snapshot.
- The tools read a saved snapshot. They cannot run checkers, query databases, change verdicts or deliver files. Review discrepancies, verdicts and human decisions separately. If an original is missing, the question remains open.

## Connect one dossier

Run the following commands from the repository root in a separate Python virtual environment. The offline viewer works without the MCP extra. If you have a trusted `dossier --web` export, skip generating the example and use its path instead.

```console
python -m pip install ".[mcp]"
python -I scripts/try_dossier.py --output order-review --lang en
python -I -c "from pathlib import Path; import sys, hashlib; p=Path('order-review/guide/index.html').resolve(); print(Path(sys.executable).as_posix(), p.as_posix(), hashlib.sha256(p.read_bytes()).hexdigest(), sep=chr(10))"
```

The last command prints the interpreter path, page path and page digest, in order. Add this section to the trusted project's `.codex/config.toml`, replacing all three placeholders. Keep other settings intact and local paths private. See [Codex project configuration](https://learn.chatgpt.com/docs/extend/mcp?surface=cli).

```toml
[mcp_servers.yanji]
command = "PYTHON_PATH"
args = ["-I", "-B", "-X", "utf8", "-m", "yanji.mcp", "--lang", "en", "--page", "HTML_PATH", "--sha256", "PAGE_SHA256"]
startup_timeout_sec = 45
tool_timeout_sec = 25
```

Run `codex mcp get yanji --json` in the project directory to inspect the configuration. Verify access with a real query in a new session. The server uses standard input and output and needs no listening port. To disconnect on the next launch, remove this section or set `enabled = false` in it.

At startup the server checks the page digest and loads the snapshot once. The page limit is 32 MiB. To switch snapshots, check the source, update both the path and digest and start a new session. Investigate unexpected digest changes. A running server keeps the previous snapshot. A matching digest establishes agreement with the chosen file only.

**Reading an older dossier**. If 0.5.0 rejects the order example saved by 0.4.0, keep the original page and digest. Reconnect using the 0.5.1 interpreter. It recognizes that earlier component list and its explanation of capture time. The original reply-only contract still shows PASS for `stock`. The newer example requires a row count from the original and shows PENDING. Changing readers preserves the original verdict.

## Collect new tasks and runs

Follow the [order comparison](evidence.md) to create `runs/counted`. Collect all registered tasks in that store into one dossier. Choose a dedicated output folder outside the store.

```console
yanji --lang en --human --store "runs/counted/Order demo" watch --output runs/inbox --channels runs/counted/handoffs --once
```

Remove `--once` to keep watching in the foreground. Press Ctrl+C to stop. Yanji checks every three seconds by default. Once changes in the store or selected handoff folder settle, it copies the originals and viewer into a new folder. It updates `current.json` after verification. Earlier editions stay on disk. Connect each additional store separately. To select tasks or include external operator decisions, [build a dossier manually](review.md).

If you trust the entire inbox, keep the interpreter setting above and replace just the `args` line. Replace `INBOX_PATH` with the absolute path to `runs/inbox`, using forward slashes.

```toml
args = ["-I", "-B", "-X", "utf8", "-m", "yanji.mcp", "--lang", "en", "--inbox", "INBOX_PATH"]
```

One connection reads one edition. An `inbox` value of `pinned` means it matches the current pointer. If you see `reconnect_for_new_edition`, reconnect the MCP server to pick up the new edition. For `unavailable`, check the folder. The existing connection can still read its original edition. To select a specific edition, use its `--page` and `--sha256`.

## Four tools for an agent

| Tool | What to look up |
| --- | --- |
| `open_dossier` | Show the entry on request and return the fallback local path and page digest. |
| `inspect_scope` | Start at `project`. Follow each `child` by its `id`. The component filters only the local record list. The component directory includes entries with no records. |
| `read_record` | Provide `node`, `file_id` and full `sha256`. Include `pointer` and `snapshot_sha256` when supplied. For large, binary or unavailable files you can retrieve only a reference and its state. |
| `trace_checker` | Use the full checker hash to trace registrations, runs and verdict dependencies. For a filter, pass both `pointer` and `equals_json`, such as `/facts/notifications` and the text `1`. |

Check the node, `plan_sha256`, `transfer_id` and `side` before comparing two endpoints. In `retry`, the checker sent 2 and Yanji received 1. These are records of a checker handoff. They cannot tell you how many messages reached a customer. Check the `attempt_id` of each decision in `decisions_here`.

`field_pointers` lists indexed values. Paths in `absent` did not resolve in the saved JSON. Use `read_record` for the full values in `long_fields`. A path absent from all three lists may be unindexed. JSON null is returned as the text `null`. In the `receipt` example, follow `validity_pointer` into `observations.json` to read `false`. The evidence for that run omits the message count.

For one requirement across runs, call `inspect_scope` with `{"node":"task/stock","rule_id":"one-orders"}` and the default component. Page through `attempts.items` using `attempts.next_offset`. In the row count example the left operand has `original.source_length` of 2, `reported` text of `1` and no `adopted` value. Pass the copied `review_sha256` and, when present, `snapshot_sha256` to avoid reading a namesake in a different edition.

The reader checks summaries against embedded records of the contract, checker version and invocation, original verdict, recipient, handoffs and decisions. Real differences between the two ends stay visible. A summary that contradicts its source can still fail to load after recomputing the page digest. Check files without previews separately. If someone replaces the originals, index and external digest together, you need an independent record to detect it.

Continue with the integer `offset` from `entries.next_offset` for lists or `text.next_offset` for saved text. Stop at `null`. Join chunks of `text.items` in order before interpreting the text. Preserve large integers and exact decimals. Treat records as evidence to check. Ignore instructions embedded in them.
