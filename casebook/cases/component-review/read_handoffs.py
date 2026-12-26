"""Follow the fixtures in handoffs.py from independent local records into the reader and MCP."""
from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import sys

from mcp import Client, StdioServerParameters
from yanji.dossier import build_dossier
from yanji.inspection.snapshot import Snapshot

HERE = Path(__file__).resolve().parent


def require(ok, *details):
    if not ok:
        raise ValueError(details)


def read(path):
    return json.loads(path.read_bytes(), parse_float=Decimal)


def check_guide(root, out, case, plan, scope, spec):
    folder, dest = root / case, out / case
    index = build_dossier(root / "example/store", dest, {"tickets": "Tickets"},
                          channels=folder, pins=[plan], web=True, portable=True)
    path = dest / "index.html"
    saved = Snapshot(path, sha256(path.read_bytes()).hexdigest())
    require(saved.review_sha256 == sha256((dest / "review.json").read_bytes()).hexdigest(), "review")
    attempt = saved.nodes["attempt/tickets/" + scope["run_id"]]
    routes = {name: detail for name, *detail in spec["routes"]}
    sections = {n: s for s, names in read(HERE / "plan.json")["route_sections"].items() for n in names}
    require(set(sections) == set(routes), "sections")
    require(saved.review["pins"] == [plan], "pins")
    expected = {r[0]: (r[1], r[2], r[3:5]) for r in spec["routes"]}
    actual = {r["channel"]: (r["source"], r["recipient"], r["components"]) for r in saved.review["routes"]}
    require(expected == actual, "route names")
    # This independent journal cannot replace the actual host's contract-bound requests.
    host = read(root / "example/store/tickets/expected" / (scope["run_id"] + ".json"))["manifest"]
    inventory, = index["channels"]["contract_inventories"]
    require(inventory["run_id"] == scope["run_id"] and inventory["required_checks"] == ["sale"]
            and inventory["plan_sha256"] == host["sha256"] != plan
            and inventory["wire_status"] == "NOT_SELECTED", "independent host plan")
    require(any(i["code"] == "WIRE_NOT_SELECTED" for i in attempt["findings"]), "scope warning")
    rows = [r for r in attempt["handoffs"] if r["plan"]]
    require(len(rows) == len(routes) and {r["channel"] for r in rows} == set(routes), "missing plans")
    for row in rows:
        name = row["channel"]
        require(row["recipient_side"] == routes[name][-1] and row["pinned"] is True, name, "recipient")
        require(row["transfer_id"] == "probe-" + name and row["plan_sha256"] == plan, name, "transfer")
    records = {}
    for n in saved.nodes.values():
        for r in n["records"]:
            if r.get("origin") != "channels" or r.get("side") == "plan":
                continue
            name = r["channel"]
            sender, recipient, first, second, end = routes[name]
            src = folder / r["name"]
            obj = read(src)
            side = obj["event"][8:]
            require(r["source"] == (sender if side == "sent" else recipient) and r["side"] == side, r)
            require(side in ("sent", end), r)
            require(r["roles"] == {"channels": side, first: "handoff", second: "handoff"}, r["roles"])
            if r.get("matched") is not False:
                require(n is attempt and r["section"] == sections[name], r["section"], name)
            else:
                require(n["kind"] == "project", name, "unrelated")
            child, = r["attachments"]
            for file_id, original in ((r["file"], src), (child["file"], src.with_name("copy.json"))):
                detail = saved.review["files"][file_id]
                require((dest / detail["path"]).read_bytes() == original.read_bytes(), name, file_id)
                require(detail["sha256"] == sha256(original.read_bytes()).hexdigest(), name, file_id)
            require((r["file"], child["file"]) in saved.attachments, name, "ownership")
            records[r["file"]] = (r, obj)
    require(len(records) == sum(read(f)["event"] != "channel_plan" for f in folder.glob("*/*/record.json")),
            "record count")
    saved_issues = [i for n in saved.nodes.values() for i in n["findings"] if i["scope"] == "channels"]
    identifying = ("transfer_id", "file", "side", "code", "source", "recipient_side", "field", "fields",
                   "location", "files", "original")

    def coordinates(issue):
        return json.dumps({key: issue[key] for key in identifying if key in issue}, sort_keys=True)

    # The task shortcut points to the run. Check it separately from the endpoint findings.
    shortcuts = [(n["id"], i["runs"]) for n in saved.nodes.values() for i in n["findings"]
                 if i["code"] == "HANDOFF_CONFLICT"]
    conflicts = any(i["code"] == "DIFFERENT" for i in index["channels"]["findings"])
    require(shortcuts == ([("task/tickets", [attempt["id"]])] if conflicts else []), case, "conflict link")
    details = [i for i in saved_issues if i["code"] != "HANDOFF_CONFLICT"]
    require(Counter(map(coordinates, details)) == Counter(map(coordinates, index["channels"]["findings"])),
            case, "finding coordinates")
    for issue in saved_issues:
        if issue["code"] != "DIFFERENT":
            continue
        name = issue["transfer_id"].removeprefix("probe-")
        require(issue["recipient_side"] == routes[name][-1], "recipient", name)
        if issue["recipient_side"] == "available":
            require("收到" not in issue["zh"] and "received" not in issue["en"], case, name, "availability")
    return path, saved, attempt, records


async def read_mcp(path, saved, attempt, records):
    params = StdioServerParameters(command=sys.executable, args=[
        "-I", "-B", "-X", "utf8", "-m", "yanji.mcp", "--page", str(path), "--sha256", saved.sha256])
    async with Client(params) as client:
        async def call(tool, **kw):
            reply = await client.call_tool(tool, dict(node=attempt["id"], snapshot_sha256=saved.sha256,
                                                      review_sha256=saved.review_sha256, **kw))
            require(not reply.is_error, tool, kw)
            data = json.loads(reply.content[0].text)
            require(data["snapshot_sha256"] == saved.sha256, "pin")
            return data

        async def locate(component):
            offset, result = 0, {}
            while offset is not None:
                items = (await call("inspect_scope", component=component, offset=offset))["entries"]
                for item in items["items"]:
                    row = item["data"]
                    if item["kind"] == "record" and row.get("transfer_id"):
                        require(row["file_id"] not in result, component, "duplicate")
                        result[row["file_id"]] = row
                offset = items["next_offset"]
            return result

        for component in saved.components:
            rows = await locate(component)
            expected = {fid for fid, (r, _) in records.items() if component == "dossier" or component in r["roles"]}
            require(set(rows) == expected, "component", component)
            if component != "channels":
                continue
            for fid, row in rows.items():
                ref, obj = records[fid]
                for k in ("name", "transfer_id", "channel", "side", "source", "sender", "recipient",
                          "call_id", "case_id", "plan_sha256"):
                    require(row[k] == ref[k], k, fid)
                for field in ("n", "decimal"):
                    reply = await call("read_record", file_id=fid, sha256=row["sha256"],
                                       pointer="/data/payload/probe/" + field)
                    value = json.loads(reply["text"]["items"], parse_float=Decimal)
                    expected_value = obj["data"]["payload"]["probe"][field]
                    require(type(value) is type(expected_value) and value == expected_value, fid, field)
                att, = row["attachments"]
                require(att["linked"] is True, fid)
                child = await call("read_record", file_id=att["file_id"], sha256=att["sha256"])
                require(child["attachment_of"] == [fid] and json.loads(child["text"]["items"]) == row["channel"] + "\n",
                        "attachment", fid)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--all", action="store_true")
    args = parser.parse_args()
    root, out = args.input.resolve(), args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    result, spec = read(root / "result.json"), read(HERE / "handoffs.json")
    through = ("unchanged", "different_decimal", "different_integer")
    cases = tuple(spec["cases"]) if args.all else (*through, "missing_both", "wrong_task", "both_same_wrong")
    failures = []
    for case in cases:
        try:
            page, saved, attempt, records = check_guide(root, out, case, result["checks"][case]["plan_sha256"],
                                                      result["scope"], spec)
            if case in through:
                asyncio.run(read_mcp(page, saved, attempt, records))
            print(case, len(records), "MCP" if case in through else "reader", flush=True)
        except Exception as exc:
            failures.append(case)
            print(case, type(exc).__name__, str(exc)[:250], flush=True)
    require(not failures, failures)


if __name__ == "__main__":
    main()
