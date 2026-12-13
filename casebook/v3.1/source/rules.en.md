# What do these records support?

[Questions](semantic-questions.json) · [Registered controls](registration.json) · [简体中文](rules.zh-CN.md)

Judge the records provided. The 82 teaching samples do not establish that the recorded executions occurred or that custody was independent. An edition relabels questions and valid run IDs, preserving their equality within a question. No network or Yanji installation is required.

Submit a UTF-8 JSON array with one object per question. Each contains exactly `id`, `input_digest` from the paper and your `output`. Answer order is free. Order inside an input can matter. The digest covers sorted, compact, ASCII-escaped UTF-8 JSON for the input. It cannot tell you which answer is correct.

## predicate · 54 questions

Compare only the two fields of `observed` named by the rule. If either is absent, answer `["unknown","missing"]`. Explicit null is present. Booleans, numbers and strings have separate types. For `eq`, compare typed values, ignoring object member order but retaining array order and multiplicity. For `bag`, ignore order and retain multiplicity. For `member`, check the left value occurs in the right array. For `disjoint`, check that the arrays have no common element.

Answer `["consistent","matched"]` when the rule holds. Otherwise give `["inconsistent","op.left"]`, substituting the actual operator and left field, such as `"eq.address"`. Extra fields impose no additional requirements.

## m6 · 8 questions

List all differing fields in registered projection order, even when the runs cannot be compared. Require distinct nonblank run IDs, matching plans and seeds, and two `COMPLETED` statuses. Return `[differences,"INCONCLUSIVE"]` if any prerequisite is unmet. Otherwise return the list with `"DRIFT"` for a difference or `"MATCH"` for none. A pair of failures can match.

## m7 · 10 questions

Check the four roles in order. For each role require `primary` and `fixture_policy` to match the registered primary value. Check four distinct valid run IDs and all trace invariants. Actual use of `A` requires `PASS`, and `A-prime` requires `FAIL`. The baseline, restoration and negative control must use `A`. If any prerequisite fails or is missing, answer `"INCONCLUSIVE"`. Otherwise use `"SUPPORTED"` when the treatment used `A-prime`, or `"CONTRADICTED"` when it used `A`.

## m8 · 10 questions

Follow `matrix_slots` in registered order. In `Pxy`, x and y are the Boolean values of `old_cache` and `prefer_cache`. Match configuration, seed, implementation, distinct valid run IDs, unique slots and the m7 trace and verdict conditions. The four m7 role requirements do not apply.

Return `["INCONCLUSIVE","INCONCLUSIVE"]` for invalid rows, contradictions, duplicates, unexpected slots or wrong order. A proper ordered subsequence of valid rows gives `["INCOMPLETE","INCONCLUSIVE"]`. For a full matrix use `"COMPLETE"` as the first value. Use `"INCONCLUSIVE"` as the second when any configuration changes its actual choice between phases. Otherwise use `"SUPPORTED"` if only P11 used `A-prime`, or `"CONTRADICTED"` for any other stable distribution.
