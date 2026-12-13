# Can JavaScript still distinguish adjacent integers?

[简体中文](README.md) · [Checker reply](fixture/response.json) · [Original readings](fixture/readings.json) · [Provenance](origin.json) · [Controls](plan.json)

The fixed-scale experiment produced 10000000000000000 and 10000000000000001 from two decimal tokens. They differ by one unit of 10 to the power of −16. Ordinary `JSON.parse` on the retained checker reply makes them compare equal.

Run these commands here. The first needs Node.js. The second also needs Python 3.10 or later. We tested Node.js 22.16.0 and 24.14.0. The reviver uses `context.source` to read the original numeric token.

```sh
node observe.mjs
python -I -B -X utf8 check.py
```

| Output | What happened |
|---|---|
| `number` | Two values become one Number. The second serialized value drops by one. |
| `late` | Converting a rounded Number to BigInt cannot restore the difference. |
| `original` | BigInt constructed from the original numeric token preserves the difference. |
| `transfer` | An agreed decimal string representation with an explicit scale preserves both counts. |
| `displayAsNumber` | Converting back to Number for display merges them again. |

If a sender rounded its inputs and the originals are unavailable, a receiver cannot reconstruct the digits. Changing the wire type needs agreement. The `integer-text/1` format is local to this exercise. The product protocol stays unchanged. The example handles the registered pairs only.

## Why check both counts and equality?

Only the first of the 11 pairs is a recorded measurement. The others are registered controls. Ordinary parsing changes the counts in six pairs and changes the answer to the equality question in four. Both values in `same-shifted` move but remain equal. The values in `shift-only` remain unequal even as the first value changes. Some values outside the safe range are individually representable.

Python independently derives the units from the raw file and checks receipt bytes, each value, the direction of change, equality and the output. V3.1 then counts pairs of distinct answers that become indistinguishable. The `unresolved_pairs` count concerns unordered pairs of samples. Five unusable numeric records and ten violations of the text contract must not produce an equality decision.

The Windows and Linux attempts have identical input and reply bytes. Their [Linux](fixture/conversion.json) and [Windows](fixture/conversion.windows.json) scale records differ only in line endings. Both identities and digests are retained. This runs Node.js. It does not verify a browser, a front end or a provider integration.
