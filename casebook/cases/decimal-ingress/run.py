"""Check one pair under two contracts with the installed product. Never request delivery."""
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
import argparse
import json
import shutil

from yanji.dossier import build_dossier
from yanji.reconcile import reconcile
from yanji.workflow import Product

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent / "integer-handoff" / "fixture" / "readings.json"


def require(value, why):
    if not value:
        raise ValueError(why)


def contract(root, scaled):
    def fact(field):
        return {"check": "meter", "path": "/facts/" + field}

    args = ["{python}", "-I", "-B", "{pack}/scale_reader.py" if scaled else "{pack}/meter.py",
            "{candidate}", "{response}", "16" if scaled else str(root)]
    adapter = dict(kind="command", pack=str(root / "peer"), argv=args, timeout_seconds=20)
    if not scaled:
        adapter["protocol"] = "yanji-message/1"
    scope = ("Both readings must be exact whole units of 10^-16. Never round."
             if scaled else "Compare the original decimals without rounding. Spelling is immaterial.")
    return dict(schema_version=1, id="measure", version=1,
                goal="Check whether both readings are equal.", scope=scope,
                assumptions=[], exclusions=[], controls=[], open_questions=[],
                artifact={"entrypoint": "pair.json"}, checks=[{"id": "meter", "adapter": adapter}],
                obligations=[dict(id="read", kind="closure", statement="The pair was read.",
                                  left=fact("present"), operator="eq", right=True),
                             dict(id="same", kind="invariant", statement="Both measurements are equal.",
                                  left=fact("pair/a"), operator="eq", right=fact("pair/b"))])


def read(path):
    return json.loads(path.read_bytes(), parse_float=Decimal)


def run(root, scaled):
    lane = root / ("units" if scaled else "original") / "attempt"
    store = lane / "store"
    sample = lane / "candidate"
    sample.mkdir(parents=True)
    shutil.copyfile(SOURCE, sample / "pair.json")
    product = Product(store)
    product.create("measure", contract(root, scaled), sample)
    wire = None if scaled else lane / "wire"
    result = product.verify("measure", channels=wire)
    args = {} if scaled else {"channels": wire, "pins": [result["channel_capture"]["plan_sha256"]]}
    report = reconcile(store, "measure", **args)
    for lang in ("zh", "en"):
        build_dossier(store, lane / lang, {"measure": "meter"}, lang=lang, **args)

    attempt, = (store / "measure/attempts").iterdir()
    meter = attempt / "checks/meter"
    receipt = read(attempt / "receipt.json")
    raw = read(meter / "response.json")
    require(read(meter / "process/process.json")["status"] == "COMPLETED", "checker")
    require(SOURCE.read_bytes() == (meter / "readings.json").read_bytes()
            == (attempt / "candidate/pair.json").read_bytes(), "source bytes")
    require(sha256((meter / "response.json").read_bytes()).hexdigest()
            == receipt["files"]["checks/meter/response.json"], "retained reply")
    evidence, = (attempt / "acceptance/evidence").glob("*.json")
    facts = read(evidence)["facts"]
    require(not report["deliveries"] and result["delivery_eligible"] is False, "delivery")
    expected = "FAIL" if scaled else "PENDING"
    require(expected == result["m_verdict"] == receipt["m_verdict"]
            == read(attempt / "acceptance/acceptance-report.json")["verdict"], "verdict")
    if scaled:
        require(facts["pair"] == raw["facts"]["pair"] == {"a": 10**16, "b": 10**16 + 1}
                and all(type(n) is int for n in facts["pair"].values()), "integer facts")
        require(not report["findings"], "scale review")
    else:
        require(raw["data"]["facts"]["pair"] == read(SOURCE) and not facts, "decimal facts")
        gap, = (f for f in report["findings"] if f["code"] == "ATTEMPT_PRECISION_LOSS")
        require(gap["field"] == "/data/facts/pair/b" and gap["file"].endswith("/checks/meter/response.json"),
                "location")
    return {"run": attempt.name, "contract": receipt["contract_sha256"], "verdict": result["m_verdict"],
            "eligible": result["delivery_eligible"], "deliveries": len(report["deliveries"]),
            "reply": (meter / "response.json").relative_to(root).as_posix(),
            "evidence": evidence.relative_to(root).as_posix()}


def main(root):
    root.mkdir(parents=True, exist_ok=False)
    peer = root / "peer"
    peer.mkdir()
    for filename in ("meter.py", "scale_reader.py"):
        shutil.copyfile(HERE / "instruments" / filename, peer / filename)
    original, units = run(root, False), run(root, True)
    require(original["contract"] != units["contract"] and original["run"] != units["run"], "distinct trials")
    return {"source_sha256": sha256(SOURCE.read_bytes()).hexdigest(), "original": original, "units": units}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="new local directory to retain records")
    print(json.dumps(main(parser.parse_args().output.resolve()), indent=2))
