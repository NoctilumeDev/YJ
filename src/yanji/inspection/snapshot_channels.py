"""Reconstruct the planned transfers, endpoints and attachment links in a pinned snapshot."""
from __future__ import annotations

from collections import Counter, defaultdict
from pathlib import PurePosixPath

from .. import exchange, json_values
from .bindings import field, show
from .records import finding_record, roles


_SLOT = ("transfer_id", "channel", "check_id", "case_id", "call_id", "delivery_id")
_SIDES = ("sent", "received", "available")


def _slot(row):
    return tuple(row.get(k) for k in _SLOT)


def _check_endpoint(node, ref, text):
    side = ref["side"]
    is_plan = side == "plan"
    unrelated = ref.get("matched") is False
    pointer = None if unrelated else "/data/transfers" if is_plan else "/data/payload"
    if (ref["roles"] != roles(node["kind"], ref["section"], ref) or ref.get("pointer") != pointer
            or unrelated != (node["kind"] == "project")
            or not unrelated and ref["contract_sha256"] != node["contract_sha256"]):
        raise ValueError("handoff role")
    if not is_plan and (ref["sender"], ref["recipient"]) != exchange.HANDOFF_ROUTES[ref["channel"]]:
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
    context = ref if unrelated else node
    version = node.get("candidate_sha256") or node.get("reviewed_candidate_sha256")
    if (any(outer[k] != context[k] for k in ("task_id", "run_id", "contract_sha256"))
            or outer["source"] != ref["source"] or not unrelated and (
                outer["object_id"] != node["object_id"] or outer["version"] != version)):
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
        key = "value" if outer["schema_version"] == exchange.HANDOFF_PROTOCOL else "message"
        message = data["payload"][key]
        public = message.get("schema_version") == exchange.PROTOCOL
        pointer = "/data/payload/" + key + ("/data" if public else "")
        if ref.get("value_pointer", pointer) != pointer:
            raise ValueError("handoff value location")
        value = message.get("data") if public else message
        if ref["values"] != {p: show(field(value, p)) for p in paths}:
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


def check_findings(nodes, documents, *, legacy):
    """Replay readable plans across the whole selection, including misdirected records."""
    plans, entries, incomplete = {}, defaultdict(list), set()
    for ref, message in sorted(documents, key=lambda pair: pair[0]["name"]):
        sha = ref["plan_sha256"]
        if message is None:
            incomplete.add(sha)
        elif ref["side"] == "plan":
            plans.setdefault(sha, (ref["name"], message))
        else:
            entries[sha].append((ref["name"], message))
    ready = plans.keys() - incomplete
    if not ready:
        return
    from ..channels import _review_plan
    owners = {(n["task_id"], n["run_id"]): n["id"] for n in nodes.values()
              if n["kind"] in ("attempt", "delivery")}
    expected = Counter()
    for sha in ready:
        name, message = plans[sha]
        replay = []
        _review_plan(name, message, entries[sha], replay, [])
        task = message["task_id"]
        fallback = "task/" + task if "task/" + task in nodes else "project"
        owner = owners.get((task, message["run_id"]), fallback)
        for issue in replay:
            if legacy:
                # Older summaries did not carry these locations. Check their original projection.
                for key in ("source", "fields", "original", "recipient_side", "files"):
                    issue.pop(key, None)
                if issue.pop("location", None) == "envelope" or issue["code"] == "WRONG_CONTENT":
                    issue.pop("side", None)
            expected[owner, show(finding_record(dict(issue, scope="channels")))] += 1
    readable = {ref["name"] for ref, _ in documents if ref["plan_sha256"] in ready}
    actual = Counter((node["id"], show(item)) for node in nodes.values() for item in node["findings"]
                     if item.get("scope") == "channels" and "transfer_id" in item
                     and item["code"] != "ATTEMPT_COPY" and (item.get("file") in readable or not incomplete))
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
        if ref.get("matched") is False and "side" not in ref:
            if ref.get("attachments") or ref["roles"] != {"channels": "unverified"}:
                raise ValueError("unverified record")
            continue
        message = _check_endpoint(node, ref, original)
        _attachments(ref, message, files, verified)
        documents.append((ref, message))
        if ref.get("matched") is False:
            continue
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
        recipient = exchange.HANDOFF_ROUTES[row["channel"]][1]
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
    return documents
