"""Read back the fixed local order example with Python's standard library. No imports from Yanji."""
import argparse
from contextlib import closing
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import sqlite3


# Per run: actual count, sent, received, valid, adopted, verdict, recorded decision.
EXPECTED = {
    ("stock", "0001"): (2, 1, 1, True, 1, "PASS", "hold"),
    ("confirm", "0001"): (2, 2, 2, True, 2, "FAIL", None),
    ("confirm", "0002"): (1, 1, 1, True, 1, "PASS", "hold"),
    ("retry", "0001"): (2, 2, 1, True, 1, "PASS", None),
    ("receipt", "0001"): (2, 2, 2, False, None, "PENDING", None),
}


def load(path):
    return json.loads(path.read_bytes(), parse_float=Decimal)


def require(value, where):
    if not value:
        raise ValueError(str(where))


def audit(root, *, bind_rows=False):
    root = root.resolve(strict=True)
    guide = root / "guide"
    index = load(guide / "review.json")
    portable = (guide / "originals").is_dir()
    expected = dict(EXPECTED)
    if bind_rows:
        # Same database and replies. The host declines to pass those two counts to M.
        expected[("stock", "0001")] = (2, 1, 1, True, None, "PENDING", "hold")
        expected[("retry", "0001")] = (2, 2, 1, True, None, "PENDING", None)
    files = {}
    for fid, ref in index["files"].items():
        path = (guide / ref["path"]).resolve(strict=True)
        require(path.is_relative_to(guide if portable else root), ("outside sample", fid))
        require(sha256(path.read_bytes()).hexdigest() == ref["sha256"], ("digest", fid))
        files[fid] = path
    nodes = {n["id"]: n for n in index["nodes"]}
    require(len(nodes) == len(index["nodes"]), "duplicate node")
    seen, results = set(), []
    version, = index["reverse"]["versions"]
    require(bool(version["sha256"]) and not index["reverse"]["unresolved"], "version")
    tasks = {task for task, _ in EXPECTED} | {"planned"}
    registrations = [u for u in version["uses"] if u["run_id"] is None]
    require(sorted(u["task_id"] for u in registrations) == sorted(tasks), "registrations")
    require(len(version["uses"]) == len(tasks) + len(EXPECTED), "run and registration totals")
    for node in nodes.values():
        if node["kind"] != "attempt":
            continue
        task, run = node["task_id"], node["run_id"]
        key = task, run.split("-")[1]
        require(key in EXPECTED and key not in seen, key)
        seen.add(key)
        use, = [u for u in version["uses"] if u["task_id"] == task and u["run_id"] == run]
        require(use["node"] == node["id"] and use["execution"] == "recorded", key)

        def original(name):
            ref, = [r for r in node["records"] if r["name"] == name]
            path = files[ref["file"]]
            if name == "decision.json":
                source = root / "operator" / task / name
            else:
                source = root / index["project"] / task / "attempts" / run / name
            require(source.resolve().is_relative_to(root), name)
            if portable:
                require(path.is_relative_to(guide / "originals") and path.name == source.name, name)
                require(source.read_bytes() == path.read_bytes(), ("wrong copy", key, name))
            else:
                require(path == source, name)
            return path

        name = "orders" if task == "stock" else "notifications"
        spec = load(original("contract.json"))
        rule, = [r for r in spec["obligations"] if r["id"] == "one-" + name]
        require(rule["right"] == 1 and rule["operator"] == "eq"
                and rule["left"] == {"check": "retry", "path": "/facts/" + name}, key)
        dbpath = original("checks/retry/orders.sqlite3")
        tables = {}
        with closing(sqlite3.connect(dbpath.as_uri() + "?mode=ro&immutable=1", uri=True)) as connection:
            for table in ("orders", "notifications"):
                rows = connection.execute(f"SELECT order_id, attempt FROM {table} ORDER BY rowid").fetchall()
                tables[table] = [list(row) for row in rows]
        require(tables == load(original("checks/retry/readback.json")), ("rows", key))
        handoff, = [r for r in node["handoffs"] if r["channel"] == "checker_findings"]
        values = []
        for role in ("sent", "received"):
            fid, = handoff[role]
            record = load(files[fid])
            require(record["event"] == "channel_" + role and record["task_id"] == task
                    and record["run_id"] == run and record["data"]["check_id"] == "retry", key)
            data = record["data"]
            require(record["contract_sha256"] == node["contract_sha256"]
                    and record["version"] == node["candidate_sha256"] and record["object_id"] == node["object_id"]
                    and data["plan_sha256"] == handoff["plan_sha256"]
                    and data["transfer_id"] == handoff["transfer_id"] and data["channel"] == handoff["channel"], key)
            field = {"yanji-handoff/2": "value", "yanji-message/1": "message",
                     "yanji-message/1+decimal": "message"}[record["schema_version"]]
            message = data["payload"][field]
            require(message["event"] == "observation" and message["run_id"] == run, key)
            values.append(message["data"]["facts"][name])
        reply = load(original("checks/retry/response.json"))["data"]
        require(type(reply["facts"][name]) is int and reply["facts"][name] == values[1], ("receipt", key))
        measured = load(original("observations.json"))["retry"]
        requested = spec["checks"][0]["adapter"].get("raw_bindings")
        if bind_rows:
            require(requested == [dict(fact=name, file="readback.json", pointer="/" + name,
                                       compare="array_length")], ("count contract", key))
            source, = measured["raw_checks"]
            same_count = len(tables[name]) == values[1]
            require(source["status"] == ("match" if same_count else "different"), key)
            require(type(source["source_length"]) is int and source["source_length"] == len(tables[name]), key)
            require(source["sha256"] == sha256(original("checks/retry/readback.json").read_bytes()).hexdigest(), key)
            require(measured["fact_validity"][name] is (same_count and reply["fact_validity"][name]), key)
        else:
            require(requested is None and "raw_checks" not in measured, ("unexpected comparison", key))
        m = load(original("acceptance/acceptance-report.json"))
        row, = [r for r in m["rule_results"] if r["id"] == "obligation-" + rule["id"]]
        picked = row["left"].get("value") if row["left"]["resolved"] else None
        adopted = None if picked is None else str(picked)
        description, = [r for r in node["rules"] if r["id"] == rule["id"]]
        require(description["left"]["adopted"] == adopted and description["status"] == row["status"], key)
        decisions = [r for r in node["records"] if r.get("role") == "delivery_decision"]
        choice = None
        if decisions:
            one, = decisions
            decision = load(original("decision.json"))
            require(decision["attempt_id"] == run and decision["task_id"] == task, key)
            choice = decision["decision"]
            require(choice == one["decision"], key)
        actual = (len(tables[name]), *values, reply["fact_validity"][name], picked, m["verdict"], choice)
        require(all(type(x) is type(y) and x == y for x, y in zip(actual, expected[key], strict=True)), (key, actual))
        results.append(dict(task=task, run=run, field=name, db=actual[0], sent=actual[1], received=actual[2],
                            valid=actual[3], adopted=picked, verdict=m["verdict"], decision=choice))
    require(seen == set(EXPECTED), "missing run")
    return {"files": len(files), "version": version["sha256"], "runs": results}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--bind-rows", action="store_true", help="Expect a contract with a row count check")
    args = parser.parse_args()
    print(json.dumps(audit(args.root, bind_rows=args.bind_rows), indent=2))
