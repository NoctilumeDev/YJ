"""Exercise public handoffs against an installed wheel. All peers here are fixtures."""
from __future__ import annotations

import argparse
from collections import Counter
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import runpy

from yanji import channels, exchange

HERE = Path(__file__).resolve().parent
PROFILE = exchange.DECIMAL_PROTOCOL
N = 10000000000000000


def require(ok, *details):
    if not ok:
        raise ValueError(details)


def read(path):
    return json.loads(path.read_bytes(), parse_float=Decimal)


def typed(x):
    """Compare independently of Python's True == 1, without a binary float conversion."""
    if isinstance(x, dict):
        return {k: typed(v) for k, v in x.items()}
    if isinstance(x, list):
        return [typed(v) for v in x]
    return type(x), x


def emit(folder, plan, scope, slot, side, writer, case):
    channel = slot["channel"]
    point, route = scope.copy(), slot.copy()
    profile, digest = PROFILE, plan["sha256"]
    probe = dict(n=N, decimal=Decimal("1.0"), flag=1, items=[5, 5, 6], nullable=None)
    payload = dict(expected_id=channel, probe=probe)
    content = channel + "\n"
    if case == "empty_list":
        probe["items"] = []
    if case == "both_same_wrong":
        payload["expected_id"] = "elsewhere"
    if side != "sent":
        if case in {"wrong_task", "wrong_run", "wrong_object"}:
            point[case[6:] + "_id"] = "other"
        if case in {"wrong_version", "wrong_contract"}:
            point["version" if case == "wrong_version" else "contract_sha256"] = "a" * 64
        if case in {"wrong_call", "wrong_check", "wrong_case", "wrong_delivery"}:
            route[case[6:] + "_id"] = "other"
        if case == "wrong_profile":
            profile = exchange.PROTOCOL
            probe["decimal"] = 1.0
        if case == "wrong_plan":
            digest = "b" * 64
        if case == "reverse_keys":
            payload["probe"] = dict(reversed(probe.items()))
        if case == "equivalent_decimal":
            probe["decimal"] = Decimal("1.00")
        if case == "different_integer":
            probe["n"] += 1
        if case == "different_decimal":
            probe["decimal"] = Decimal("1.0000000000000001")
        if case == "number_vs_text":
            probe["n"] = str(N)
        if case == "boolean_vs_one":
            probe["flag"] = True
        if case == "missing_vs_null":
            del probe["nullable"]
        if case == "duplicate_value":
            probe["items"] = [5, 6, 6]
        if case == "changed_order":
            probe["items"].reverse()
        if case == "changed_attachment":
            content += "changed\n"
    blob = json.dumps(content).encode()
    evidence = [dict(path="copy.json", sha256=sha256(blob).hexdigest())]
    message = channels.endpoint(side, **point, route=route, plan_sha256=digest, payload=payload,
                                evidence=evidence, protocol=profile)
    file = channels.record(folder, message, attachments={"copy.json": blob})
    saved = read(file)
    data = saved["data"]
    require(saved["source"] == writer and saved["event"] == "channel_" + side, channel, side)
    require(saved["schema_version"] == profile and data["plan_sha256"] == digest, case, channel)
    require(all(saved[k] == v for k, v in point.items())
            and all(data[k] == v for k, v in route.items() if k != "required"), case, route)
    if profile == exchange.PROTOCOL:
        probe["decimal"] = Decimal("1.0")
    require(typed(data["payload"]) == typed(payload), case, data["payload"], payload)
    require(saved["evidence"] == evidence and file.with_name("copy.json").read_bytes() == blob, channel)
    return file.relative_to(folder).as_posix()


def reason(issue, end, parties):
    code = issue["code"]
    if code in {"MISSING", "DUPLICATE", "WRONG_PROFILE"}:
        side = issue["side"]
        require(side in ("sent", end), code, side, end)
        if code != "WRONG_PROFILE":
            require(issue["source"] == parties[int(side != "sent")], issue)
        return code + (":sent" if side == "sent" else ":end")
    if code == "WRONG_TARGET":
        field, = issue["fields"]
        return code + ":" + field
    if code == "DIFFERENT":
        if not issue["changes"]:
            field, = issue["fields"]
        else:
            change, = issue["changes"]
            field = change["field"]
        return code + ":" + field
    if code == "WRONG_CONTENT":
        return code + ":" + issue["field"]
    return code


def exercise(folder, scope, catalog, case, expected):
    transfers = [channels.transfer("probe-" + name, name, check_id="sale", case_id="case-" + name,
                                  call_id="call-" + name, required={"expected_id": name},
                                  delivery_id="probe" if name in {"delivery", "delivery_permission",
                                                                  "readback", "verdict"} else None)
                 for name in catalog]
    plan = channels.plan(**scope, transfers=transfers, protocol=PROFILE)
    plan_path = channels.record(folder, plan)
    require(read(plan_path)["data"]["transfers"] == transfers, case)
    recorded, signatures = {}, {name: [] for name in catalog}
    for slot in reversed(transfers):
        name = slot["channel"]
        sender, recipient, _, _, end = catalog[name]
        for who, side, writer in (("recipient", end, recipient), ("sender", "sent", sender)):
            if case in ("missing_both", "missing_" + who):
                continue
            for _ in range(1 + int(case == "duplicate_" + who)):
                path = emit(folder, plan, scope, slot, side, writer, case)
                recorded[path] = name, side
    review = channels.review_channels(folder, pins=[plan["sha256"]])
    require(review["expected_transfers"] == len(catalog), case, "denominator")
    observed = {r["path"]: (r["channel"], r["side"]) for r in review["records"] if r["side"] != "plan"}
    require(observed == recorded, case, "readback", set(recorded) - set(observed), review["findings"][:1])
    for issue in review["findings"]:
        file = issue["file"]
        name = (issue["transfer_id"].removeprefix("probe-") if "transfer_id" in issue
                else recorded[file][0])
        if issue["code"] != "MISSING":
            require(recorded[file][0] == name, case, file)
        if issue["code"] == "DIFFERENT":
            require(recorded[issue["original"]] == (name, "sent")
                    and recorded[file] == (name, catalog[name][-1]), issue)
        signatures[name].append(reason(issue, catalog[name][-1], catalog[name][:2]))
    for name, actual in signatures.items():
        require(Counter(actual) == Counter(expected), case, name, actual, expected)
    return dict(plan_sha256=plan["sha256"], endpoints=len(recorded), observed=signatures)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    output = parser.parse_args().output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    spec = read(HERE / "handoffs.json")
    catalog = {name: detail for name, *detail in spec["routes"]}
    require(len(catalog) == len(spec["routes"]) and set(catalog) == set(exchange.ROUTES), "route list")
    _, _, attempt = runpy.run_path(str(HERE / "run.py"))["ticket"](output / "example", "normal", "fixed")
    req = read(attempt / "request.json")
    scope = dict(task_id="tickets", object_id=read(attempt / "contract.json")["id"],
                 version=req["candidate_sha256"], contract_sha256=req["contract_sha256"], run_id=attempt.name)
    checks = {}
    for case, expected in spec["cases"].items():
        checks[case] = exercise(output / case, scope, catalog, case, expected)
    result = dict(scope=scope, checks=checks)
    (output / "result.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print("Routes", len(catalog), "cases", len(checks), "pairs", len(catalog) * len(checks),
          "retained endpoints", sum(c["endpoints"] for c in checks.values()))


if __name__ == "__main__":
    main()
