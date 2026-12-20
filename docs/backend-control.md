# Controlled local backend

Contract confirmation, execution permission, M verdict, delivery permission and actual delivery are separate records. The M kernel and the ten-page architecture are unchanged. Reconciliation, dossier readers and language explanations cannot authorize an action.

Use `controlled-init` for controlled work. The original `init` and `Product.create` without confirmation remain explicit legacy test/demo paths. A controlled task requires permission at subsequent execution and export entries, including the lower exporter. Ordinary state updates cannot remove its control authority.

Create an operator key outside the task store, candidate and checking-tool directories with `python -m yanji operator-keygen --output KEY`. Using `python -m yanji --store STORE`, run these subcommands in sequence:

1. `confirm-task --task TASK --source SOURCE --workspace CANDIDATE --key KEY --output CONFIRMATION`
2. `controlled-init --task TASK --contract CONTRACT --workspace CANDIDATE --confirmation CONFIRMATION --operator-key KEY`
3. `authorize-action --task TASK --operation verify --key KEY --output CHECK_PERMISSION`
4. `verify --task TASK --permission CHECK_PERMISSION --operator-key KEY`
5. `authorize-action --task TASK --operation deliver --destination DESTINATION --key KEY --output DELIVERY_PERMISSION`
6. `deliver --task TASK --output DESTINATION --permission DELIVERY_PERMISSION --operator-key KEY`
7. `reconcile --task TASK --delivery DESTINATION --output NEW_REPORT_DIRECTORY`

SOURCE can be the direct machine contract or an existing supported-domain draft. `yanji_language draft/answer --record-handoffs` retains actual input and preview. Formal confirmation binds exact source bytes and the contract digest. Different drafts cannot share a confirmation merely because their compiled contracts agree. The old language `confirm` creates draft confirmation material, not controlled-task authorization.

Permission operations are `verify`, `agent_work` and `deliver`. Agent `run` accepts separate `--work-permission` and `--check-permission`. Default permission covers one use of the exact current candidate for 900 seconds. Explicit `--max-uses`, `--ttl-seconds` and `--version-scope task_workspace` bound execution preauthorization. Delivery always names an exact candidate, attempt and destination. Starting an operation spends one use, including an operation that later fails. Revoke with `revoke-action --permission FILE --key KEY`. Contract/tool changes continue through the existing signed, itemized revision workflow.

Optional journals use `yanji-handoff/2`; actual assignment/check messages still use `yanji-message/1`. Existing public and decimal-message profiles retain their meanings. The new profile supports host plans, sent, received and available records with exact JSON numbers. Separate use originals describe actual reading and adoption; none grant authority. Only pre-contract intent can have an unknown contract digest.

Before each operation, its contract/configuration/selection creates `expected/RUN.json`; task history pins that plan, independently of `communication/RUN` endpoints. Dynamic assignments, checks and deliveries append new plans. Missing endpoints and the missing local wire plan remain detectable against the independent plan. If that independent plan is unavailable, coverage is UNKNOWN. `control` retains confirmation, consumed grants, revocations and byte copies of actual operator records, with source references. Archived bytes are not invented endpoint observations.

External public programs receive `{handoff_plan}` and can use `yanji.peer.read_request` and `write_reply` at their actual boundaries. Uncooperative peers retain unknown receipt/source state. The host send hook occurs after successful process launch with input supplied; preparing a file does not establish sending, and launch does not establish reading.

Ordinary status, reconciliation, dossier and MCP queries remain read-only. Explicit `reconcile --output` publishes the base report and availability outside the source store without a language compiler. Language `report --output` additionally saves both translations and actual input handoffs. Availability or opening a report never implies human reading, agreement or permission. Historical permission inspection neither loads the secret key nor grants an action.

Core readers use neutral `record_io`, not reconciliation. A missing reconciliation module does not block otherwise authorized verification/export. Optional journal failures remain recording gaps; missing mandatory check evidence follows the original contract/M rules. Raw originals and base verdicts remain directly accessible without dossier or compiler.

C08–C14 and the vendor side of C04 remain NOT_INTEGRATED. Format, scope, source and absence tests are SIMULATED_BOUNDARY tests, not production integration. Same-account keys/files establish only the local control convention. Hashes do not authenticate authors or detect rewriting all local records without an independent trusted anchor. This qualification does not prove a domain checker's business interpretation.

Exact-version `agent_work` captures its input in `agent-inputs/RUN` and starts the actual process in a separate `agent-workspaces/RUN` copy. A captured version outside the grant is not started. Completed edits are applied only if the source workspace still matches the initial version; concurrent edits leave both copies retained and report a conflict. Publication retains the prior workspace in a sibling `.yanji-before-ID` directory, referenced by `agent-runs/RUN/workspace-publication.json`. Failed publication restores the source and retains the unpublished copy. This binds local input versions; it does not claim vendor sandbox isolation. Explicit `task_workspace` preauthorization continues to use the authorized mutable workspace.

Verification plans are independently checked against the original contract and selected configuration. Omitted routes, extra routes and contradictory applicability are reported; unavailable original basis leaves coverage unknown. C17 adopted payloads are compared with the attempt's actual observation, decision original and coordinates, rather than accepting correct reference hashes as proof of consistent content.

C23 availability is recorded only after the formal JSON and both base reports have been written, with references to those files. Interrupted publication retains partial files and `publication-error.json` without claiming success. Language publication also retains the base reconciliation report first. Optional reference-reading failures remain recording gaps and do not block M or delivery when authorization and required evidence are valid.

The frozen contract, plan, reproduction and review scripts are in `acceptance/backend-closeout-v1/`. See the [five-finding repair scope](../acceptance/five-findings/README.md) for the subsequent regressions. Previous qualification records are unchanged; limited test results do not establish complete contract satisfaction. Final acceptance, backend freeze and publication remain the user's decisions.
