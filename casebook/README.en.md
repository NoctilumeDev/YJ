# Yanji casebook

[简体中文](README.md) · [Yanji home](../README.en.md) · [Review artifacts](https://github.com/NoctilumeDev/test/releases/tag/review-2026-12-14)

First state why two situations need different answers. Find the step at which they start looking alike. Check the original, send, receipt, read, actual use and display separately.

| Question | Start here | Requirements |
|---|---|---|
| How do I design a case, answer it and test the grader? | [82 questions and answers in V3.1](v3.1/README.en.md) | Python 3.10+ |
| Why did different decimals become eligible for delivery? | [One input under two contracts](cases/decimal-ingress/README.en.md) | Install this repository's Python package |
| Do exact integers remain distinguishable at the next step? | [Reading and displaying values in JavaScript](cases/integer-handoff/README.en.md) | Node.js 22.16.0 or 24.14.0 and Python for the cross-check |
| Can the records reveal an oversale even if the checker and verdict agree? | [Five bookings and 27 handoffs](cases/component-review/README.en.md) | Install this repository's Python package |

The additional examples extend the exercises. They leave the V3.1 questions, answers and historical verdicts intact. A successful reproduction means the registered outcomes were observed. It gives no delivery permission and does not imply two readings are equal.

## Where to keep each kind of material

- **Git** contains sources, protocols, questions, answers, small inputs, reproduction scripts and source coordinates. Add examples separately. Version any change to the grading contract.
- **Releases** carry public review packages, large samples, shareable historical records, receipts for both platforms, commit IDs and SHA-256 files. Document exclusions from public copies. Check the external hashes before opening a package.
- **Private archives** retain original records containing machine paths, environment details or material without publication approval. A published digest can identify a file but cannot reconstruct it.
- **Build output** belongs in temporary directories or in the repository's top-level `runs/` directory. Keep virtual environments, caches and regenerated papers out of Git. Register and retain any output that becomes the sole evidence of an event.

## Handing the work over

[Register a question and controls](v3.1/AUTHOR.en.md), then follow the original evidence. Matching runs need independent checks of what each received and actually used. Keep missing evidence, observed failures, reconciliation differences and human decisions separate. Leave unsupported conclusions open.

Use the [issue tracker](https://github.com/NoctilumeDev/test/issues) for open questions. Identify the version, input, observed step and evidence path for each reproduction.
