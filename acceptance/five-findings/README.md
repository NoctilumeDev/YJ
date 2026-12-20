# Five backend defect repairs

[简体中文](README.zh-CN.md)

The base is `4972d1ae1c15de4647b920269cb631382e44de9f`. Scope is limited to the independently reproduced F01–F05. M, the ten-page architecture, frontend and historical `backend-closeout-v1` contracts and evidence are unchanged.

| Finding | Resulting behavior | Regression |
|---|---|---|
| F01 Initially incomplete plan | Derive required verification handoffs from the original contract/configuration. Report omissions and applicability conflicts; missing basis leaves scope unknown. | `test_F01_*` |
| F02 Contradictory adopted content | Compare actual observations, adopted payloads and M originals without changing verdicts. | `test_F02_*` |
| F03 Version changes after authorization | Exact grants use a working copy of retained input. Concurrent source edits are preserved; failed publication can restore the source. | `test_F03_*` |
| F04 Failed publication marked available | Record availability only after the formal JSON and both reports are written, with real file references and separate failure records. | `test_F04_*` |
| F05 Optional reference failure blocks M | Preserve unknown basis and recording gaps while M and authorized delivery follow their existing rules. | `test_F05_*` |

Run `python scripts/test_all.py` for existing regressions and `tests/test_closeout_repairs.py`. New tests include a real Agent repair, verification, actual export, destination readback and global reconciliation. Faults are injected at actual boundaries. Set `YJ_RETAIN_TEST_EVIDENCE=1` to retain new-test task directories, whose paths appear in the log.

Pre-repair failures and post-repair results are retained separately. No old contracts, obligations or verdicts are rewritten. Passing scenarios establish only the listed coverage, not automatic satisfaction of the entire backend contract or actual vendor integration.
