# How unequal readings became eligible for delivery

[简体中文](README.md) · [Input](../integer-handoff/fixture/readings.json) · [Contracts and runner](run.py) · [Checker](instruments/meter.py) · [Fixed units](instruments/scale_reader.py)

The previous reader converted `1.0000000000000001` to `1.0`. Identical evidence reached the verifier, which reported a pass and delivery eligibility. No delivery took place. The revised reader keeps the original reply and identifies the second reading as unrepresentable in the legacy format. That attempt returns `PENDING`.

Use a dedicated Python 3.10+ environment at the repository root. Supply a fresh output directory. Prefer a short path on Windows.

```sh
python -m pip install .
python -I -B casebook/cases/decimal-ingress/run.py --output runs/decimal
```

1. Open `runs/decimal/original/attempt/en/README.md` and follow the dossier to the actual reply, observation and Evidence. The report identifies `/data/facts/pair/b`. The host withheld the readings from that reply.
2. Open `runs/decimal/units/attempt/en/README.md`. A separate contract specifies units of 10 to the power of −16. The same bytes yield adjacent integers and `FAIL`. This run uses a standalone command checker without public message channels. Neither attempt is eligible for delivery.
3. The reproduction exits 0 when both outcomes match expectations. It never authorizes or exports a delivery. Inspect the local paths in generated evidence before sharing it.

The [review artifacts](https://github.com/NoctilumeDev/test/releases/tag/review-2026-12-14) compare the two wheels. The numeric domain of M stays unchanged. Next, [follow the integers into JavaScript](../integer-handoff/README.en.md).
