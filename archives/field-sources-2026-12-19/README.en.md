# Field-source experiment: file review

[简体中文](README.md)

These two files form an unfinished experiment. The original files are retained on this archive branch and are not part of the product restoration PR.

Original snapshot: [b111742](https://github.com/NoctilumeDev/YJ/commit/b1117423e62e983e20bd07a179b6f9d1ffa92445). The isolated run used source from 5b40ecd with only these two original files overlaid. No product implementation was changed to satisfy the experimental assertions.

| File | Proposed change | Review result | Disposition |
|---|---|---|---|
| `src/yanji/raw_bindings.py` | Adds 32 lines defining `describe()`, which presents a fact's declared source binding and existing comparison record | Other functions are unchanged. Product code has no caller. The supplied nested-field/keyed-row test passes, but reports, dossiers and MCP do not use the function | Retain as an unintegrated experiment |
| `tests/test_field_sources.py` | Adds 127 lines and four tests requiring source descriptions in drafts/reports and a new `source_check` projection across dossier, reverse lookup and snapshot validation | Running the files as supplied yields one pass, two errors and one failure; the required integration is absent | Retain the proposed expectations and observed results; do not expand product work to satisfy them |

## Observed run

Command: `python -B -m unittest discover -s tests -p test_field_sources.py -v`

| Test | Result | Observation |
|---|---|---|
| `test_keyed_rows_and_nested_operands_preserve_both_pointers` | PASS | The helper retains both declared and resolved pointers |
| `test_draft_and_report_disclose_the_selected_field_and_unrelated_bindings` | ERROR | The expected `/facts/orders` text line is absent, causing an unpacking error |
| `test_one_attempt_one_source_and_separate_channel_endpoints` | ERROR | The current projection has no proposed `source_check` field |
| `test_repinned_projection_cannot_promote_an_unbound_sibling` | FAIL | The current snapshot reader does not implement the proposed `Field source` exception rule |

The last three tests require interfaces proposed by this experiment. They do not establish regressions against the agreed current product. These two files are insufficient to deliver the proposed feature; the completed three-layer acceptance remains unchanged.

The merged 3f70f33 change already distinguishes an undeclared comparison, a missing comparison record and unknown requirements per field in the frontend, with Chinese and English readback records. That authorized presentation fix is separate from this unfinished report/dossier interface proposal.

This review did not complete, delete or integrate the experiment. Its original snapshot remains in this branch's history. Adoption is a separate decision.
