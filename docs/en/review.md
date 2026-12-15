# Find the originals and trace a checker version

[Home](../../README.en.md) · [简体中文](../zh-CN/review.md) · [Handoffs](channels.md) · [Connect Codex](codex.md) · [Casebook controls](../../casebook/cases/component-review/README.en.md)

One checker can count orders and messages. If you discover that it counts messages incorrectly, find the runs linked to that version. Then check which decisions actually used the message count. Distinguish registrations, decisions about orders and runs with missing evidence.

## Take the originals with you

Use `dossier --web --portable` to copy the referenced originals alongside the viewer. Move the entire output folder. The original records stay in place. The page displays digest-checked previews. Open the copies separately for files without previews.

Copies can include checker source, arguments and business data. Adding `--include-checker-source` also puts eligible checker source in the page previews available to readers and MCP. Review the whole folder before sharing. See [automatic collection](codex.md) for new runs in the same store.

The copy preserves file contents. For copied originals, expand **Path and SHA-256** or read `source_mode` to see the original permission bits that the host reported, in octal. The copy is for reading. Yanji does not apply the source execution bits to it. On Windows these bits do not describe the full access control list.

Two runs can each hold a copy of the same contract. Each `store_path` in `index.json` retains the original location within the task store. The `store_paths` table in `review.json` indexes those locations by file ID. The two copies remain distinct even if their hashes match. When it reads a snapshot, MCP also compares the available receipt inventories and delivery IDs with the referenced originals. Differences recorded at collection remain visible. See [Follow a task to the files that reached the destination](handoff.md).

## Start with one order

Install this checkout, then run the example from the repository root. Choose a new folder. This runs the included programs and SQLite locally. A script handles the repair. Both hold decisions are simulated. No real payments, outgoing notifications or exports occur.

```console
python scripts/try_dossier.py --output order-review --lang en
```

Open `order-review/guide/index.html` to enter Yanji. The default theme is dark. Use the moon button to select Light or System. The page works offline. You can also open `README.md`, `index.json` or `review.json` in the same folder. Keep the originals alongside `guide` so relative links still work.

- **Start with a task.** Select a task in the lower left, a run above it and a component at the top. Select Dossier to open the project directory or Runs to list the runs in the scope shown on the left. For a multi-run task, select its name to see all its runs on the right. Only the arrows beside tasks and folders expand or collapse their children. A single run opens directly. The Project breadcrumb keeps the component selected. The Yanji logo returns to the dossier home. Drag the sidebar edge to change its width or the line below Runs to adjust its height. Double-click a divider to reset it. Narrow windows put both lists behind the directory button next to the logo.
- **Go back one step.** Back restores the last component, scope, field filter, expanded sections and scroll position. It is disabled on entry and after a reload.
- **Arrange your toolbar.** Tap an arrow to move one tab or hold to scroll continuously. Release to align the nearest label. Scrolling keeps the current view open. Open All components and filter by name, Shown or Hidden. Check a box to show the tab or select the name to open the component. Select all and Clear all apply only to matches. Drag across columns by the name, icon or description. On touchscreens, drag the dotted handle. Press Esc to cancel a drag, or use Alt + ↑ / ↓ on a checkbox to reorder with the keyboard. Nonmatching components stay in their slots.
- **Edit the strip directly.** Drag a tab or right-click it and choose Hide from toolbar. The toolbar always shows the checked items in catalogue order in this reader. Hiding the current tab keeps the page open. Even with no tabs shown, All components can open any component and the logo returns home.
- **Keep preferences local.** When available, browser storage keeps the theme and toolbar for this origin. Without storage, changes still work in the open reader. Separate windows, ports and devices may differ. The logo resets the panels but keeps the toolbar. Choose Reset in All components to restore the full default order.
- **Check the readback.** Open Checker for the first `stock` run. Compare the reply file and the values used by M with the lists in `readback.json`. The headings `[0]` and `[1]` are array positions. Select the list name to see the original JSON and digest. Two rows are a reason to check the database separately. Use Database original to locate it. The viewer never runs the checker. Browsers without exact cell text still offer the original JSON through the list name.
- **Start with a concern.** Open the checker view on the home page to see all selected tasks. Choose a version and filter on `/facts/orders` or `/facts/notifications`. Registrations and runs appear separately. Clear the filter to restore other fields. Expand Evidence to check the configuration, command and originals for this check.
- **Review with an agent.** Press `/` to search this scope. Search `ERROR` to see runs with execution errors first. Search `/message/data/facts/notifications` to open the field at either end. Search `A-410` to find it in the embedded text. Download-only files are excluded from text searches. Copy reference includes the relative path, file hash and any known run and field coordinates. An agent can check the same original. Share references only with people who can access the dossier.
- **Check for omissions.** All components always lists the same set, including both language tools, AI, Harness and the sandbox. Read the question at the top of each view. Look for tasks with missing records. An empty record list leaves the component’s activity unknown.

| Where to look | What the records show |
| --- | --- |
| Inventory / stock | Original verdict PASS. Both ends agree. The checker reported 1 order. Open this run’s `checks/retry/readback.json` to see two entries, then check the SQLite file in the same directory. |
| Notifications / retry | The checker sent 2. The recipient recorded 1. The decision used 1. These records show where they differ, without explaining why. |
| Notifications / confirm | The first run failed. The repair passed. The hold applies to the second run. |
| Notifications / receipt | The reply includes a number marked invalid. Coverage was FAIL. The message count was NOT_EVALUATED. The overall verdict was PENDING. |
| Inventory / planned | The current contract selected the tool. No acceptance run was found. |

Open the retained `orders.sqlite3` in read-only mode and run `SELECT order_id, attempt FROM orders ORDER BY rowid`. The checker can write both the database and its readback file in this example. Two copies cannot establish independent custody. Matching handoffs can still carry a source error.

To check the five runs without the page, use `python -I casebook/cases/component-review/read_orders.py order-review` from the repository root. This reader uses only the Python standard library to compare the database, both ends of each handoff, replies, original verdicts, decisions and indexed file hashes. Use it with the trusted local order example only.

## Index your records

```console
yanji --lang en --store host dossier --all-tasks --web --output investigation
yanji --lang en --store host dossier --task stock=Inventory --task confirm=Notifications --channels handoffs --operator-record stock operator/stock/draft.json --review --output selected
```

The first command groups tasks in the store under one module and writes a read-only web page and machine index. The second selects two tasks, assigns modules and includes a separate journal and a requester’s original. Substitute your own paths. Repeat `--pin` for each separately retained plan digest. Without a journal, handoffs are unknown. A selected journal can also include other tasks. Their entries stay separate at project level.

The index covers only what you selected at generation time. It cannot account for unselected tasks, tasks with no records at all or later activity. Use a fresh output directory each time. Originals stay with their owners. The index may include business values, arguments and paths. Limit access as you would for the originals.

`--review` adds `review.json`. `--web` also writes `index.html` with the same data and selected source text. Each text preview is at most 128 KiB. The total limit on embedded originals is 8 MiB. Follow the links for larger files and databases. Array counts give the number of elements only. The snapshot cannot run attachments, repeat acceptance, deliver files or reflect later changes. It may contain sensitive information even after the originals are moved.

### Do the exported files match the checked version?

Run `yanji demo --output demo-run` from the home page first. Then select the task and the actual destination.

```console
yanji --lang en --store demo-run/host dossier --task demo --delivery demo demo-run/delivery --web --output checked-demo
```

Open `checked-demo/index.html` and follow the delivery record from the second run. Click **Destination check** to see the underlying report. Expand **Versions and IDs** to compare separate digests for the program and receipt. An altered receipt matters even if every program file matches. A change after export leaves the historical verdict intact.

Repeat `--delivery TASK DIR` for each destination. Yanji compares only directories you select that match a recorded delivery. An unselected directory, an unrelated directory, a missing file and a changed file have distinct results. The watcher never follows saved destination paths. To check later changes, generate another dossier in a new directory.

### Who wrote this checker?

If you have declarations, repeat `--checker-note operator/checker-note.json` for each file when generating the dossier. See `order-review/operator/checker-note.json` in the example. All six fields are required.

- `schema_version` must be `yanji-checker-note/1`.
- `version_kind` is `pack` or `builtin_bundle`. `version_sha256` identifies that build using 64 lowercase hex digits.
- `declared_by` names the writer of the statement, `author` names the claimed author and `statement` gives the original text.

A declaration relates to a version. It cannot establish who wrote or ran the program in any given run or whether the checker was independent. The reader lists each declaration separately and keeps unmatched notes at project level. If the file cannot be read or its format or version cannot be matched, see `notes` in `review.json`. The command counts reconciliation and directory findings in `findings` and additional component index notes in `review_notes`.

## Locate one rule

Pick the complete `sha256` of the version under `reverse.versions` in `review.json`. Substitute it for the placeholder.

```console
yanji --lang en --human trace --index order-review/guide/review.json --version-sha256 <full-digest> --field /facts/notifications --equals 1
```

Omit the last two options for every linked check. With both options, the command lists each rule operand referencing the path. It compares the adopted JSON value, distinguishing numbers, strings, booleans, null and absence. A match is a lead for review. Checks without that reference remain visible. Entries with unknown scope or version stay separate. They cannot establish use of the selected version.

- `registrations` come from the current contract’s selection. `runs` come from each run’s contract and tool inventory. Command checkers use the frozen pack digest. Configuration and command digests are separate. Built-ins use the tools, environment and source snapshot together. This can split one implementation across several groups.
- `recorded` links a launch record to the input, command and receipt. `observation_only` means a built-in observation. `unobserved` means a missing launch record. The index labels an unmatched record `unbound`. None can establish which data the program used internally.
- `dependencies` retain the rule, operand side, field path and decision. Only `linked` identifies a corresponding evidence file, value and reference. Missing and unverified references stay distinct. Keep the original decision, recipient’s record, authorization and delivery receipt separate.
- `nodes` lists the project, modules, tasks and runs. Look up `records[].file` under `files` for a relative path and SHA-256. For references across indexes, keep the task, run, contract, candidate version, check, field path and original hash. Local file IDs can change.

You can open originals directly. A trace compares the two directions of the index. It never reruns the checker, changes a prior decision, identifies authors or permits delivery. Generate a new dossier to check the current files.
