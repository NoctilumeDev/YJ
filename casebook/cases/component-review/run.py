"""Run controlled exercises against an installed Yanji. Never edit a historical store."""
from __future__ import annotations

import argparse
from collections import defaultdict
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import runpy
import shutil
import sqlite3

from yanji import channels, exchange
from yanji.dossier import build_dossier

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
TICKET = runpy.run_path(str(ROOT / "scripts" / "try_ticket_loop.py"))
ANALYZE = runpy.run_path(str(HERE.parents[1] / "v3.1" / "distinguish.py"))["analyze"]


def read(path):
    return json.loads(path.read_bytes())


def save(path, value):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def ticket(root, mode, version):
    ready = TICKET["prepare"](root, mode)
    TICKET["approve"](root, ready["draft_sha256"])
    if version == "fixed":
        shutil.copyfile(TICKET["SAMPLE"] / "fixed/reserve.py", root / "workspace/reserve.py")
    check = TICKET["execute"](root, "check")
    run = check["attempt"]
    TICKET["decide"](root, run, "hold")
    attempt = root / "store/tickets/attempts" / run
    source = attempt / "checks/sale"
    uri = (source / "tickets.sqlite3").as_uri() + "?mode=ro&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        held, = db.execute("SELECT COUNT(*) FROM requests WHERE result = 'held'").fetchone()
        rows = db.execute("SELECT order_id, seen, result FROM requests ORDER BY order_id").fetchall()
    loaded = read(source / "readback.json")["after"]["requests"]
    if loaded != [list(row) for row in rows]:
        raise ValueError("The retained readback and the two requests disagree")
    reply = read(source / "response.json")["data"]["facts"]["successful_orders"]
    result = read(attempt / "acceptance/acceptance-report.json")["verdict"]
    pins = [p["plan_sha256"] for p in check["captures"]]
    records = [("tickets", root / name) for name in
               ("draft.json", "confirmation.json", "check-permission.json", "decision.json")]
    guide = build_dossier(root / "store", root / "guide", {"tickets": "Tickets"},
                          operator_records=records, channels=root / "channels", pins=pins)
    problems = sorted(item["code"] for item in guide["channels"]["findings"])
    world = dict(id=root.name, group="one-order", source=f"{root.name}/store/tickets/attempts/{run}",
                 answers=dict(successful_orders=held),
                 observed=dict(reply=reply, verdict=result, findings=problems, requests=loaded))
    return world, [mode, version, held, reply, result, problems], attempt


def inspect_routes(attempt, sections):
    """Generate public handoffs for navigation, without pretending that vendors supplied them."""
    routes = {name: section for section, names in sections.items() for name in names}
    if set(routes) != set(exchange.ROUTES) or len(routes) != sum(map(len, sections.values())):
        raise ValueError("Review the independent route inventory")
    home = attempt.parents[3]
    channel_dir = home / "protocol-only"
    req = read(attempt / "request.json")
    scope = dict(task_id="tickets", object_id=read(attempt / "contract.json")["id"],
                 version=req["candidate_sha256"], contract_sha256=req["contract_sha256"], run_id=attempt.name)
    slots = [channels.transfer("probe-" + name, name, check_id="sale", call_id="call-" + name,
                               delivery_id="probe" if name in {"delivery", "delivery_permission", "readback",
                                                               "verdict"} else None)
             for name in routes]
    plan = channels.plan(**scope, transfers=slots)
    channels.record(channel_dir, plan)
    for slot in reversed(slots):
        destination = exchange.ROUTES[slot["channel"]][1]
        for side in ("available" if destination == "operator" else "received", "sent"):
            channels.record(channel_dir, channels.endpoint(
                side, **scope, route=slot, plan_sha256=plan["sha256"], payload={"marker": 7}))
    index = build_dossier(home / "store", home / "route-guide", {"tickets": "Tickets"},
                          channels=channel_dir, pins=[plan["sha256"]])
    run, = index["modules"][0]["tasks"][0]["runs"]
    actual = defaultdict(list)
    for key, refs in run["sections"].items():
        for ref in refs:
            if ref.get("origin") == "channels" and ref["side"] != "plan":
                actual[ref["channel"]].append([key[:2], ref["side"]])
    errors = []
    for name, target in routes.items():
        other = "available" if exchange.ROUTES[name][1] == "operator" else "received"
        if sorted(actual[name]) != sorted([[target, "sent"], [target, other]]):
            errors.append(dict(route=name, expected=target, linked=actual[name]))
    return dict(plan=plan["sha256"], locations=actual, incorrect=errors)


def challenge(output, plan):
    observations, rows = [], []
    for i, (mode, source, *_) in enumerate(plan["ticket_runs"], 1):
        world, row, attempt = ticket(output / f"run-{i}", mode, source)
        rows.append(row)
        observations.append(world)
        print(row, flush=True)
    fields = ["reply", "verdict", "findings", "requests"]
    case = dict(format="casebook-3/view/1", topic="How many requests were held in the retained database?",
                questions=["successful_orders"], fields=fields, worlds=observations,
                views=dict(reply_and_verdict=fields[:2], with_channel_findings=fields[:3], with_requests=fields))
    save(output / "worlds.json", case)
    comparison = ANALYZE(case)["questions"]["successful_orders"]
    collisions = {key: value["unresolved_pairs"] for key, value in comparison["views"].items()}
    locations = inspect_routes(attempt, plan["route_sections"])
    result = dict(plan_sha256=sha256((HERE / "plan.json").read_bytes()).hexdigest(),
                  comparisons=comparison, tickets=rows, routes=locations,
                  ticket_control=rows == plan["ticket_runs"], collision_control=collisions == plan["expected_collisions"])
    save(output / "result.json", result)
    print(collisions, locations["incorrect"])
    return result["ticket_control"] and result["collision_control"] and not locations["incorrect"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="New local folder for disposable examples")
    home = parser.parse_args().output.resolve()
    home.mkdir(parents=True, exist_ok=False)
    raise SystemExit(0 if challenge(home, read(HERE / "plan.json")) else 1)
