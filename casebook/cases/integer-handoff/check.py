"""Compare a real JSON reply with controlled integer handoffs. Requires Python 3.10+ and Node.js 22.16+."""
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
import argparse
import json
import runpy
import subprocess

HERE = Path(__file__).resolve().parent
FIXTURE = HERE / "fixture"
FIELDS = ("a", "b")


def require(condition, item):
    if not condition:
        raise ValueError(item)


def decode(raw):
    def unique(pairs):
        row = dict(pairs)
        require(len(row) == len(pairs), "duplicate key")
        return row
    return json.loads(raw, parse_float=Decimal, object_pairs_hook=unique)


def source():
    origin = decode((HERE / "origin.json").read_bytes())["recorded_attempts"]
    require(set(origin) == {"linux", "windows"}, "sources")
    for entry in origin.values():
        require(set(entry["files"]) == {"readings.json", "response.json", "conversion.json"}, "records")
        for file in entry["files"].values():
            require(sha256((FIXTURE / file["local"]).read_bytes()).hexdigest() == file["sha256"], "file")
        conversion = decode((FIXTURE / entry["files"]["conversion.json"]["local"]).read_bytes())
        require(conversion == {"scale": 16, "outside": []}, "quantity")
    raw = (FIXTURE / "response.json").read_bytes()
    message = decode(raw)
    pair = message["facts"]["pair"]
    require(message["execution_complete"] is True and message["fact_validity"]["pair"] is True, "observation")
    require(set(pair) == set(FIELDS) and all(type(v) is int for v in pair.values()), "integer counts")
    inputs = decode((FIXTURE / "readings.json").read_bytes())
    for key in FIELDS:
        numerator, denominator = inputs[key].as_integer_ratio()
        require(numerator * 10**16 == pair[key] * denominator, "unrounded conversion")
    require(pair == {"a": 10**16, "b": 10**16 + 1}, "adjacent counts")
    return raw.decode("utf8"), pair


def sample(pair):
    return json.dumps({"facts": {"pair": pair}}, separators=(",", ":"))


def view(worlds):
    tool = runpy.run_path(str(HERE.parents[1] / "v3.1" / "distinguish.py"))
    views = ["number", "late", "original", "transfer", "displayAsNumber"]
    task = {"format": "casebook-3/view/1", "topic": "Exact counts or equality?",
            "questions": ["equal", "pair"], "fields": views,
            "views": {key: [key] for key in views}, "worlds": worlds}
    result = tool["analyze"](task)
    counts = {}
    for question, row in result["questions"].items():
        # Count unordered witnesses separately from the original grouping algorithm.
        counts[question] = {}
        for name, value in row["views"].items():
            n = sum(1 for i, x in enumerate(worlds) for y in worlds[:i]
                    if x["answers"][question] != y["answers"][question]
                    and x["observed"][name] == y["observed"][name])
            require(n == value["unresolved_pairs"] and row["contrast_pairs"] > 0, name)
            require((n > 0) == (name in {"number", "late", "displayAsNumber"}), (question, name))
            counts[question][name] = n
    return counts


def check(node):
    original, actual = source()
    plan = decode((HERE / "plan.json").read_bytes())
    require(plan["scale"] == 16 and plan["source"] == "fixture/response.json", "plan")
    ids = [case["id"] for case in plan["pairs"]]
    require(len(set(ids)) == len(ids) == 11 and ids[0] == "actual", "coverage")
    expected = [actual] + [{f: int(row[f]) for f in FIELDS} for row in plan["pairs"][1:]]
    raw = [original] + [sample(pair) for pair in expected[1:]]
    bad = [sample(x) for x in ({"a": 1}, {"a": 1, "b": None}, {"a": 1, "b": True},
                                {"a": 1, "b": "1"}, {"a": 1, "b": 1.0})]
    text = {"format": "integer-text/1", "scale": "1e-16", "a": str(actual["a"]), "b": str(actual["b"])}
    corrupt = [{"b": i} for i in ("01", "1.0", "1e2", "-0", "1\n", 1, True, None)]
    corrupt.extend([{"format": "other"}, {"scale": "1e-15"}])
    transfers = [json.dumps(text)] + [json.dumps({**text, **delta}) for delta in corrupt]
    request = json.dumps({"records": raw + bad, "transfers": transfers}).encode("utf8")
    completed = subprocess.run([node, str(HERE / "observe.mjs"), "--batch"],
                               input=request, stdout=subprocess.PIPE, check=True, timeout=30)
    result = decode(completed.stdout)
    require(result["acceptedText"] == [True] + [False] * len(corrupt), "typed text protocol")
    rows = result["records"]
    require(len(rows) == len(raw) + len(bad), "record count")
    for record, message in zip(rows, raw + bad, strict=True):
        require(record["digest"] == sha256(message.encode()).hexdigest(), "received bytes")
    for record in rows[len(raw):]:
        require(set(record) == {"digest", "status"} and record["status"] == "UNAVAILABLE", "invalid reading")

    worlds, changed, wrong = [], [], []
    for expected_pair, case, record in zip(expected, plan["pairs"], rows[:len(raw)], strict=True):
        key = case["id"]
        require(record["status"] == "OBSERVED", key)
        answer = expected_pair["a"] == expected_pair["b"]
        values = {f: str(expected_pair[f]) for f in FIELDS}
        native = record["number"]
        reparsed = decode(native["serialized"])
        require(set(reparsed) == set(FIELDS) and all(type(x) is int for x in reparsed.values()), key)
        delta = [f for f in FIELDS if reparsed[f] != expected_pair[f]]
        require(delta == case["changed"], key)
        if delta:
            changed.append(key)
        require(native["equal"] is (reparsed["a"] == reparsed["b"]), key)
        require((native["equal"] != answer) is case["wrongEquality"], key)
        if native["equal"] != answer:
            wrong.append(key)
        require(native["safe"] == [abs(expected_pair[f]) < 2**53 for f in FIELDS], key)
        rounded = {f: str(reparsed[f]) for f in FIELDS}
        require(record["late"] == {"equal": native["equal"], "values": rounded}, key)
        require(record["displayAsNumber"] == rounded, key)
        for path in ("original", "transfer"):
            require(record[path]["equal"] is answer and record[path]["values"] == values, (key, path))
        require(decode(record["transfer"]["envelope"]) == {**text, **values}, key)
        observed = {path: record[path]["values"] for path in ("late", "original", "transfer")}
        observed.update(number=rounded, displayAsNumber=record["displayAsNumber"])
        worlds.append({"id": key, "source": "fixture/response.json" if key == "actual" else "plan.json#" + key,
                       "group": "same-scale", "observed": observed, "answers": {"pair": values, "equal": answer}})
    return {"node": result["node"], "pairs": len(raw), "observed": rows[0],
            "changed_values": changed, "changed_equality": wrong,
            "invalid_numeric_records": len(bad), "invalid_text_records": len(corrupt),
            "unresolved_pairs": view(worlds)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--node", default="node", help="Node.js executable")
    print(json.dumps(check(parser.parse_args().node), indent=2))
