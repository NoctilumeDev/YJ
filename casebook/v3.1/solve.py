"""Example participant for the public V3 paper. Read only its questions and registration."""
import argparse
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
from pathlib import Path
import sys
from zipfile import ZipFile, BadZipFile


class InvalidPaper(ValueError):
    """A bad envelope or rule cannot supply an experimental conclusion."""


def require(ok, detail):
    if not ok:
        raise InvalidPaper(detail)


def decode(raw):
    def unique(items):
        obj = dict(items)
        require(len(items) == len(obj), "duplicate JSON key")
        return obj

    def decimal(text):
        try:
            number = Decimal(text)
        except InvalidOperation as exc:
            raise InvalidPaper("decimal out of range") from exc
        require(number.is_finite(), "non-finite number")
        return number

    try:
        return json.loads(raw, object_pairs_hook=unique, parse_float=decimal, parse_constant=decimal)
    except (ValueError, RecursionError) as exc:
        raise InvalidPaper(str(exc)) from exc


def decimal_token(x):
    """Exact value with a separate decimal type, independent of decimal context."""
    require(x.is_finite(), "non-finite number")
    if x.is_zero():
        return "0.0"
    sign, digits, exponent = x.as_tuple()
    coeff = "".join(map(str, digits)).rstrip("0")
    point = len(digits) + exponent
    prefix = "-" if sign else ""
    if point < -3 or point > 16:
        frac = "." + coeff[1:] if len(coeff) > 1 else ""
        return prefix + coeff[0] + frac + ("e%+03d" % (point - 1))
    if point <= 0:
        return prefix + "0." + "0" * (-point) + coeff
    if point >= len(coeff):
        return prefix + coeff.ljust(point, "0") + ".0"
    return prefix + coeff[:point] + "." + coeff[point:]


def pack(x):
    if isinstance(x, dict):
        require(all(isinstance(k, str) for k in x), "non-text key")
        return "{" + ",".join(pack(k) + ":" + pack(x[k]) for k in sorted(x)) + "}"
    if isinstance(x, list):
        return "[" + ",".join(map(pack, x)) + "]"
    if isinstance(x, Decimal):
        return decimal_token(x)
    require(type(x) in (int, bool, str, type(None)), "use decode on the original JSON")
    return json.dumps(x, ensure_ascii=True, allow_nan=False)


def text(x):
    return isinstance(x, str) and bool(x.strip())


def fields(value, names, where):
    require(isinstance(value, dict), where + " must be an object")
    for name in names:
        require(name in value, where + "/" + name)


def text_list(value, where, *, unique=False):
    require(isinstance(value, list) and value and all(map(text, value)), where)
    require(not unique or len(value) == len(set(value)), where + " duplicate")


def predicate(item, missing=None):
    fields(item, ("rule",), "predicate")
    r = item["rule"]
    fields(r, ("op", "left", "right"), "rule")
    tag = r["op"]
    require(tag in ("eq", "member", "bag", "disjoint") and text(r["left"]) and text(r["right"]), "rule")
    obs = item.get("observed", {})
    require(isinstance(obs, dict), "observed must be an object")
    absent = list(dict.fromkeys(r[k] for k in ("left", "right") if r[k] not in obs))
    if absent:
        if missing is not None:
            missing.extend("/observed/" + k.replace("~", "~0").replace("/", "~1") for k in absent)
        return ["unknown", "missing"]
    left, right = obs[r["left"]], obs[r["right"]]
    if tag != "eq":
        require(isinstance(right, list) and (tag == "member" or isinstance(left, list)), "array operand")
    if tag == "eq":
        ok = pack(left) == pack(right)
    elif tag == "member":
        ok = pack(left) in {pack(x) for x in right}
    elif tag == "bag":
        ok = Counter(map(pack, left)) == Counter(map(pack, right))
    else:
        ok = set(map(pack, left)).isdisjoint(map(pack, right))
    return ["consistent", "matched"] if ok else ["inconsistent", tag + "." + r["left"]]


def valid_events(rows):
    ids = [row.get("run") for row in rows]
    return all(map(text, ids)) and len(ids) == len(set(ids))


def trace_ok(trace, expect):
    if any(k not in trace or pack(trace[k]) != pack(v) for k, v in expect.items()):
        return False
    return (trace.get("verdict"), trace.get("used")) in (("PASS", "A"), ("FAIL", "A-prime"))


def check_setup(kind, registration):
    fields(registration, ("m7", "m8") if kind == "m8" else (kind,), "registration")
    if kind == "m6":
        fields(registration["m6"], ("projection",), "m6")
        projection = registration["m6"]["projection"]
        text_list(projection, "projection", unique=True)
        require(all(x in projection for x in ("status", "verdict", "reasons", "rule", "actual", "missing")),
                "missing M6 projection")
        return
    stable = registration["m7"]
    fields(stable, ("invariants",), "m7")
    fields(stable["invariants"], ("sent", "received", "read", "input", "result", "unit"), "invariants")
    if kind == "m7":
        fields(stable, ("roles", "primary"), "m7")
        require(stable["roles"] == ["BASELINE", "TREATMENT", "RESTORED_BASELINE", "NEGATIVE_CONTROL"], "roles")
        text_list(stable["primary"], "primary")
        require(len(stable["primary"]) == 4, "primary length")
    else:
        setup = registration["m8"]
        fields(setup, ("matrix_slots", "implementation", "seed"), "m8")
        slots = setup["matrix_slots"]
        text_list(slots, "matrix_slots", unique=True)
        require(set(slots) == {f"{n}/P{x}{y}" for n in range(3) for x in range(2) for y in range(2)},
                "expected three complete M8 blocks")
        require(text(setup["implementation"]), "M8 identity")


def answer(card, reg, missing=None):
    fields(card, ("task", "input", "input_digest"), "question")
    kind, rows = card["task"], card["input"]
    require(kind in ("predicate", "m6", "m7", "m8"), "unknown task")
    require(sha256(pack(rows).encode()).hexdigest() == card["input_digest"], "different inputs")
    if kind == "predicate":
        return predicate(rows, missing)
    check_setup(kind, reg)
    require(isinstance(rows, list) and all(isinstance(row, dict) for row in rows), "expected an array of records")
    gaps = []

    def note(row, names, prefix):
        for name in names:
            if name not in row:
                gaps.append(prefix + "/" + name.replace("~", "~0").replace("/", "~1"))

    if kind == "m6":
        require(len(rows) <= 2, "too many M6 records")
        projection = reg["m6"]["projection"]
        for i in range(2):
            if i >= len(rows):
                gaps.append("/" + str(i))
            else:
                note(rows[i], dict.fromkeys(["run", "plan", "seed", *projection]), "/" + str(i))
        if missing is not None:
            missing.extend(gaps)
        if len(rows) != 2:
            return [[], "INCONCLUSIVE"]
        a, b = rows
        differences = [x for x in projection if (x in a) != (x in b) or
                       (x in a and x in b and pack(a[x]) != pack(b[x]))]
        qualified = (not gaps and valid_events(rows) and a["status"] == b["status"] == "COMPLETED"
                     and all(pack(a[k]) == pack(b[k]) for k in ("plan", "seed")))
        if not qualified:
            return [differences, "INCONCLUSIVE"]
        return [differences, "DRIFT" if differences else "MATCH"]
    stable = reg["m7"]
    for i, row in enumerate(rows):
        prefix = "/" + str(i)
        extra = ("role", "primary", "fixture_policy") if kind == "m7" else ("slot", "configuration", "implementation", "seed")
        note(row, ("run", "trace", *extra), prefix)
        if "trace" in row:
            require(isinstance(row["trace"], dict), prefix + "/trace must be an object")
            note(row["trace"], (*stable["invariants"], "used", "verdict"), prefix + "/trace")
        if kind == "m8" and "configuration" in row:
            require(isinstance(row["configuration"], dict), prefix + "/configuration must be an object")
            note(row["configuration"], ("old_cache", "prefer_cache"), prefix + "/configuration")
    if missing is not None:
        missing.extend(gaps)
    valid = not gaps and valid_events(rows) and all(trace_ok(r["trace"], stable["invariants"]) for r in rows)
    if kind == "m7":
        if not valid or len(rows) != 4:
            return "INCONCLUSIVE"
        for row, role, policy in zip(rows, stable["roles"], stable["primary"], strict=True):
            if (row["role"], row["primary"], row["fixture_policy"]) != (role, policy, policy):
                return "INCONCLUSIVE"
            if role != "TREATMENT" and row["trace"]["used"] != "A":
                return "INCONCLUSIVE"
        return "SUPPORTED" if rows[1]["trace"]["used"] == "A-prime" else "CONTRADICTED"
    unavailable = ["INCONCLUSIVE", "INCONCLUSIVE"]
    if not valid:
        return unavailable
    setup = reg["m8"]
    places = {slot: i for i, slot in enumerate(setup["matrix_slots"])}
    last = -1
    used = defaultdict(set)
    for r in rows:
        slot = r["slot"]
        if not text(slot) or places.get(slot, -1) <= last:
            return unavailable
        last = places[slot]
        bits = slot.split("/")[1]
        pair = {"old_cache": bits[1] == "1", "prefer_cache": bits[2] == "1"}
        if pack(pair) != pack(r["configuration"]) or any(pack(setup[k]) != pack(r[k]) for k in ("implementation", "seed")):
            return unavailable
        used[bits].add(r["trace"]["used"])
    if len(rows) != len(places):
        return ["INCOMPLETE", "INCONCLUSIVE"]
    if any(len(vals) != 1 for vals in used.values()):
        return ["COMPLETE", "INCONCLUSIVE"]
    changed = {profile for profile, vals in used.items() if "A-prime" in vals}
    return ["COMPLETE", "SUPPORTED" if changed == {"P11"} else "CONTRADICTED"]


def solve(path, diagnostics=None):
    with ZipFile(path) as z:
        for name in ("semantic-questions.json", "registration.json"):
            require(z.namelist().count(name) == 1, "missing or repeated " + name)
        tasks = decode(z.read("semantic-questions.json"))
        registration = decode(z.read("registration.json"))
    require(isinstance(tasks, list) and tasks and isinstance(registration, dict), "paper format")
    ids = set()
    results = []
    for i, q in enumerate(tasks):
        fields(q, ("id",), f"question {i}")
        require(text(q["id"]) and q["id"] not in ids, f"bad or duplicate id at {i}")
        ids.add(q["id"])
        gaps = []
        try:
            result = answer(q, registration, gaps)
        except InvalidPaper as exc:
            raise InvalidPaper(f'{q["id"]} {exc}') from exc
        results.append(dict(id=q["id"], input_digest=q["input_digest"], output=result))
        if gaps and diagnostics is not None:
            diagnostics.append({"id": q["id"], "missing_in_input": gaps})
    return results


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("paper", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    try:
        details = []
        rows = solve(args.paper, details)
    except OSError as exc:
        print(json.dumps({"error": "INPUT_ERROR", "detail": str(exc)}), file=sys.stderr)
        sys.exit(3)
    except (ValueError, BadZipFile, RecursionError) as exc:
        print(json.dumps({"error": "INVALID_PAPER", "detail": str(exc)}), file=sys.stderr)
        sys.exit(2)
    try:
        with args.output.open("x", encoding="utf8", newline="\n") as fp:
            print(json.dumps(rows, indent=2), file=fp)
    except OSError as exc:
        print(json.dumps({"error": "OUTPUT_ERROR", "detail": str(exc)}), file=sys.stderr)
        sys.exit(3)
    print(json.dumps({"answers": len(rows), "missing_evidence": details}))
