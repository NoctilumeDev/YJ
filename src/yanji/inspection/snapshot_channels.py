"""Reconstruct the planned transfers, endpoints and attachment links in a pinned snapshot."""
from __future__ import annotations

from collections import Counter, defaultdict
from pathlib import PurePosixPath

from .. import exchange, json_values
from ..channels import _review_plan
from .bindings import field, show
from .records import finding_record, roles


_SLOT = ("transfer_id", "channel", "check_id", "case_id", "call_id", "delivery_id")
_SIDES = ("sent", "received", "available")


def _slot(row):
    return tuple(row.get(k) for k in _SLOT)


def _check_endpoint(node, ref, text):
    side = ref["side"]
    is_plan = side == "plan"
    if (ref["roles"] != roles(node["kind"], ref["section"], ref)
            or ref.get("pointer") != ("/data/transfers" if is_plan else "/data/payload")
            or ref["contract_sha256"] != node["contract_sha256"]):
        raise ValueError("handoff role")
    if not is_plan and (ref["sender"], ref["recipient"]) != exchange.ROUTES[ref["channel"]]:
        raise ValueError("handoff parties")
    if text is None:
        return None  # The index still has coordinates, but there is no saved original to reread.
    outer = json_values.loads(text)
    if is_plan:
        event = {"operator": "channel_plan", "host": "channel_host_plan"}[ref["source"]]
    else:
        event = "channel_" + side
    if outer["schema_version"] == exchange.PROTOCOL:
        outer = json_values.as_legacy(outer)
    exchange.validate(outer, event=event)
    if (any(outer[k] != node[k] for k in ("task_id", "run_id", "object_id", "contract_sha256"))
            or outer["version"] != node["candidate_sha256"] or outer["source"] != ref["source"]):
        raise ValueError("handoff run")
    data = outer["data"]
    if is_plan:
        if outer["sha256"] != ref["plan_sha256"]:
            raise ValueError("handoff plan")
        return outer
    if data["plan_sha256"] != ref["plan_sha256"] or _slot(data) != _slot(ref):
        raise ValueError("handoff slot")
    if "values" in ref:
        if ref["channel"] != "checker_findings":
            raise ValueError("handoff values")
        paths = {op["path"] for rule in node["rules"] for op in (rule["left"], rule["right"])
                 if op.get("check_id") == ref.get("check_id")}
        message = data["payload"]["message"]
        if ref["values"] != {p: show(field(message["data"], p)) for p in paths}:
            raise ValueError("handoff values")
    return outer


def _attachments(ref, parent, files, verified):
    """Only an embedded parent's evidence list can authorize a nested file lookup."""
    linked = ref.get("attachments", [])
    if not linked:
        return
    if ref.get("origin") != "channels" or not isinstance(linked, list):
        raise ValueError("attachment parent")
    supplied = Counter()
    for item in linked:
        fid = item["file"]
        info = files[fid]
        if PurePosixPath(info["path"]).name != item["name"] or fid == ref["file"]:
            raise ValueError("attachment name")
        supplied[item["name"], info["sha256"]] += 1
    if parent is None:
        return
    expected = Counter((r["path"], r["sha256"]) for r in parent["evidence"])
    if supplied - expected:
        raise ValueError("attachment evidence")
    for item in linked:
        verified.add((ref["file"], item["file"]))


def _differences(node, documents):
    """Replay each readable plan. A different payload must keep its direction and wording."""
    plans, entries, incomplete = {}, defaultdict(list), set()
    for ref, message in documents:
        sha = ref["plan_sha256"]
        if message is None:
            incomplete.add(sha)
        elif ref["side"] == "plan":
            plans[sha] = ref["name"], message
        else:
            entries[sha].append((ref["name"], message))
    ready = plans.keys() - incomplete
    if not ready:
        return
    replay = []
    for sha in ready:
        name, message = plans[sha]
        _review_plan(name, message, entries[sha], replay, [])
    readable = {ref["name"] for ref, _ in documents if ref["plan_sha256"] in ready}
    expected = Counter(show(finding_record(dict(issue, scope="channels"))) for issue in replay
                       if issue["code"] == "DIFFERENT")
    actual = Counter(show(item) for item in node["findings"] if item["code"] == "DIFFERENT"
                     and (item.get("file") in readable or len(ready) == len(plans)))
    if actual != expected:
        raise ValueError("handoff differences")


def check_handoffs(node, previews, pins, files, verified):
    # A plan can occur in many rows. Two independent records in one slot must stay two.
    plans, expected, actual = {}, Counter(), Counter()
    documents = []
    for ref in node["records"]:
        if ref.get("origin") != "channels":
            if ref.get("attachments"):
                raise ValueError("attachment parent")
            continue
        file_id = ref["file"]
        original = previews[file_id].get("text")
        if ref.get("matched") is False:
            if ref.get("attachments"):
                parent = exchange.validate(json_values.loads(original)) if original is not None else None
                _attachments(ref, parent, files, verified)
            continue
        message = _check_endpoint(node, ref, original)
        _attachments(ref, message, files, verified)
        documents.append((ref, message))
        if ref["side"] == "plan":
            plans[file_id] = (ref["plan_sha256"], message is not None)
            for slot in message["data"]["transfers"] if message is not None else ():
                expected[ref["plan_sha256"], _slot(slot), "plan", file_id] += 1
        else:
            expected[ref["plan_sha256"], _slot(ref), ref["side"], file_id] += 1
    seen = set()
    for row in node["handoffs"]:
        sha = row["plan_sha256"]
        slot = _slot(row)
        recipient = exchange.ROUTES[row["channel"]][1]
        if ((sha, slot) in seen or row["pinned"] is not (sha in pins)
                or row["recipient_side"] != ("available" if recipient == "operator" else "received")
                or not any(row[k] for k in (*_SIDES, "plan"))):
            raise ValueError("handoff row")
        seen.add((sha, slot))
        for file_id in row["plan"]:
            if file_id not in plans or plans[file_id][0] != sha:
                raise ValueError("handoff plan reference")
            if plans[file_id][1]:
                actual[sha, slot, "plan", file_id] += 1
        for side in _SIDES:
            for file_id in row[side]:
                actual[sha, slot, side, file_id] += 1
    if expected != actual:
        raise ValueError("handoff references")
    _differences(node, documents)
