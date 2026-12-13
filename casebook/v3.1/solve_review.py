"""Independent raw literals and single-field deletions for the V3 participant."""
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
from hashlib import sha256
from copy import deepcopy
from decimal import localcontext
import json
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
S = runpy.run_path(str(HERE / "solve.py"))


def need(x, why):
    if not x:
        raise ValueError(why)


def raw(x):
    return json.dumps(x, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def digest(text):
    return sha256(text.encode("ascii")).hexdigest()


def shell(root, paper, registration, expect=0):
    with TemporaryDirectory(dir=root) as folder:
        path, result = Path(folder) / "question.zip", Path(folder) / "answer.json"
        with ZipFile(path, "w") as out:
            out.writestr("semantic-questions.json", paper)
            out.writestr("registration.json", raw(registration))
        cmd = [sys.executable, "-I", "-B", "-S", "-X", "utf8", str(HERE / "solve.py"), str(path), str(result)]
        p = subprocess.run(cmd, capture_output=True)
        need(p.returncode == expect and b"Traceback" not in p.stderr, (p.returncode, p.stderr[-220:]))
        if expect:
            need(not result.exists() and json.loads(p.stderr)["error"] == "INVALID_PAPER", "unscorable paper")
            return
        return json.loads(result.read_bytes()), json.loads(p.stdout)


def field_cases():
    rows = json.loads((HERE / "source" / "semantic-questions.json").read_bytes())
    key = json.loads((HERE / "source" / "semantic-key.json").read_bytes())
    expected = {"m6": [[], "MATCH"], "m7": "SUPPORTED", "m8": ["COMPLETE", "SUPPORTED"]}
    good = {k: next(r for r in rows if r["task"] == k and key[r["id"]]["expected"] == v) for k, v in expected.items()}
    deleted = {}
    for kind, fields in (("m6", "status run plan seed actual missing rule reasons verdict"),
                         ("m7", "role primary fixture_policy trace run trace/read trace/used trace/verdict"),
                         ("m8", "slot implementation seed configuration trace run trace/sent trace/used configuration/old_cache")):
        for field in fields.split():
            for position in (0, len(good[kind]["input"]) - 1):
                q = deepcopy(good[kind])
                row = q["input"][position]
                for item in field.split("/")[:-1]:
                    row = row[item]
                del row[field.split("/")[-1]]
                q["input_digest"] = digest(raw(q["input"]))
                q["id"] = f"{kind}-{position}-{field}"
                names = [field] if field not in ("run", "plan", "seed") else []
                want = {"m6": [names, "INCONCLUSIVE"], "m7": "INCONCLUSIVE",
                        "m8": ["INCONCLUSIVE", "INCONCLUSIVE"]}[kind]
                deleted[q["id"]] = (q, want, [f"/{position}/{field}"])
    return good, deleted


def main(root):
    reg = json.loads((HERE / "source" / "registration.json").read_bytes())
    good, deleted = field_cases()
    batch = [r[0] for r in deleted.values()]
    answers, diagnostics = shell(root, raw(batch), reg)
    need([a["id"] for a in answers] == list(deleted), "deletion coverage")
    details = {r["id"]: r["missing_in_input"] for r in diagnostics["missing_evidence"]}
    for a in answers:
        q, want, places = deleted[a["id"]]
        need((a["output"], details[a["id"]]) == (want, places), a["id"])
    both = deepcopy(good["m6"])
    for row in both["input"]:
        del row["status"]
    both["input_digest"] = digest(raw(both["input"]))
    need(S["answer"](both, reg) == [[], "INCONCLUSIVE"], "shared absence cannot establish a match")
    partial = deepcopy(good["m8"])
    del partial["input"][1]
    partial["input_digest"] = digest(raw(partial["input"]))
    need(S["answer"](partial, reg) == ["INCOMPLETE", "INCONCLUSIVE"], "missing row")
    # Hash literal strings independently. No parser or candidate serializer supplies this oracle.
    pairs = [("1.0", "1.0", "1.0", True), ("1.0", "1.0000000000000001", "1.0000000000000001", False),
             ("1.0", "10e-1", "1.0", True), ("1.0", "1", "1", False), ("0.0", "-0.000", "0.0", True),
             ("0.0", "1e-800", "1e-800", False), ("1.0", "1e999999", "1e+999999", False),
             ("1.0", "true", "true", False), ("null", "null", "null", True),
             ("1.0", "1.00000000000000000000000000000000009", "1.00000000000000000000000000000000009", False)]
    cases = []
    outputs = []
    for i, (left, right, canonical, eq) in enumerate(pairs):
        def expr(token):
            return '{"observed":{"a":'+left+',"b":'+token+'},"rule":{"left":"a","op":"eq","right":"b"}}'
        h = digest(expr(canonical))
        cases.append('{"id":"d'+str(i)+'","task":"predicate","input":'+expr(right)+',"input_digest":"'+h+'"}')
        outputs.append(["consistent", "matched"] if eq else ["inconsistent", "eq.a"])
        with localcontext() as ctx:
            ctx.prec = 3
            need(S["pack"](S["decode"](expr(right))) == expr(canonical), "context rounding")
    results, _ = shell(root, "[" + ",".join(cases) + "]", reg)
    need([r["output"] for r in results] == outputs, "exact values")
    for op, a, b in [("bag", "[1.0,1.0]", "[1.0,1.0000000000000001]"),
                     ("member", "1.0", "[1.0000000000000001]"),
                     ("disjoint", "[1.0]", "[1.0000000000000001]")]:
        item = S["decode"]('{"observed":{"a":'+a+',"b":'+b+'},"rule":{"left":"a","op":"'+op+'","right":"b"}}')
        need((S["predicate"](item)[0] == "consistent") == (op == "disjoint"), op)
    invalid = [("[" + cases[1].replace("1.0000000000000001", "1.0") + "]", reg), ("[{}]", reg),
               ("[{} , null]", reg), ("[]", reg), ('[{"id":"x","id":"y"}]', reg),
               (raw([good["m6"], good["m6"]]), reg), (raw([good["m8"]]), {}),
               (raw([good["m7"]]), {"m7": {"roles": []}})]
    for token in ("NaN", "Infinity", "-Infinity"):
        invalid.append(("[" + cases[0].replace("1.0", token) + "]", reg))
    for kind, field, value in [("m7", "trace", []), ("m8", "configuration", "bad")]:
        broken = deepcopy(good[kind])
        broken["input"][0][field] = value
        broken["input_digest"] = digest(raw(broken["input"]))
        invalid.append((raw([broken]), reg))
    for paper, setup in invalid:
        shell(root, paper, setup, expect=2)
    return dict(exact_and_typed_pairs=len(pairs), collection_operations=3, single_field_deletions=len(batch),
                shared_absence=1, incomplete_matrix=1, malformed_or_unbound_papers=len(invalid))


if __name__ == "__main__":
    with TemporaryDirectory() as root:
        print(json.dumps(main(root), indent=2))
