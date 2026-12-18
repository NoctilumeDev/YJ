# Yanji backend acceptance handoff

Candidate commit: `9135d361fc90cff092aecb8ab44e8e3acdf2bd73`, based on `3614e3a9` (v0.5.1).
The wheel retains 0.5.1 metadata. Identify this candidate by its SHA-256; this is not a new published release.

All six entries in the original three-layer local acceptance are complete. See the [progress table](验收进度.md) and [machine manifest](验收清单.json). Of 411 product tests, Windows passed 403 and skipped 8; Linux passed 400 and skipped 11. Both platforms passed all 37 frozen upstream tests. Every one of the combined 448 test cases executed successfully on at least one platform.

| Layer | Local acceptance | Whole-system acceptance |
|---|---|---|
| Information | Each of 18 review responsibilities has input, operation and output evidence. Existing numeric, missing-value and type controls are retained. | The final ticket flow checks 17 messages, 12 adopted values and 36 MCP field references. Twelve retained mutation cases and an unchanged control preserve findings through bilingual reports, dossiers and actual MCP reads. |
| Connections | The declared 27 routes have 783 controlled endpoint comparisons. | The installed product imports a new task, preserves two pinned editions, rejects two stale citations, refuses the first export and reads back the repaired export. |
| Internals | Normal, incorrect and missing-input assertions are mapped to implementations. Three authorization controls and a single missing-process-record control fill two identified evidence gaps. | Windows exports and reads back at four tested root lengths. Linux compiler, operating-system and distributed examples export actual files and receipts, independently checked from the retained archive. |

This covers the repository's existing local responsibilities. Provider internals, cloud isolation and independently held external records are outside these local observations.

Three product files changed: artifacts.py, proof.py and store.py. Windows evidence and temporary-file I/O now use extended paths. A bounded retry applies only to the atomic projection replacement when Windows reports a sharing conflict; it does not rerun a task or append history again. The regression tests use real Windows handles and a 160-character example root.

The wheel comparison changes only those three files and RECORD. All 39 registered upstream files retain their original digests. M, business rules and export qualification conditions are unchanged.

Open [the final ticket dossier](w-final/guide/index.html), then compare the failed first attempt, the repaired second attempt and export readback. The source files remain unchanged after review.

In the twelve mutation cases, seven are refused by existing export validation. Five remain exportable while reconciliation reports discrepancies. These outcomes are recorded separately; reconciliation has no new authority to block delivery. The unchanged control exports normally. Scripted execution and authorization fixtures do not establish real human approval.

For reproduction, install the included wheel in a new environment. Install the optional MCP dependency for the MCP probes. Use fresh output directories:

```text
python -m pip install wheels/final2/veritrail_testlab-0.5.1-py3-none-any.whl
python -m pip install "mcp>=2.3,<3"
python -B source/scripts/test_all.py
python -I -B whole.py source fresh-ticket
python -I -B walk.py fresh-ticket
python -I -B source/scripts/smoke_review.py --output fresh-flow
python -B signals_chain.py fresh-signals
python -I -B authorization_three.py fresh-authorization
python -I -B execution_record_pair.py source fresh-execution
```

Keep anomaly_review.py beside signals_chain.py. The code suite uses the fixed source tree; other probes use the installed wheel. The Linux examples require Linux and GCC.

Wheel SHA-256: `45762cddf5d14fd26b442e07da2c4cebbea896b2f48c1b24ba08c358ddd9c124`.

Frontend work has not started in this acceptance round.

