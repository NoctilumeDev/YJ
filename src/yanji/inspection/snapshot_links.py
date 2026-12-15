"""Reconcile the saved reader's joins with each writer's own, node-local records."""
from __future__ import annotations

from collections import Counter

from .. import exchange, json_values
from ..proof import _id
from ..raw_bindings import compare, validate
from .bindings import field, show, text, NO_VALUE, source_rows
from .records import roles
from .snapshot_projection import check_projection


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
    event = "channel_host_plan" if is_plan else "channel_" + side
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
        return data["transfers"]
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


def _handoffs(node, previews, pins):
    # A plan can occur in many rows. Two independent records in one slot must stay two.
    plans, expected, actual = {}, Counter(), Counter()
    for ref in node["records"]:
        if ref.get("origin") != "channels" or ref.get("matched") is False:
            continue
        file_id = ref["file"]
        transfers = _check_endpoint(node, ref, previews[file_id].get("text"))
        if ref["side"] == "plan":
            plans[file_id] = (ref["plan_sha256"], transfers is not None)
            for slot in transfers or ():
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


def _decision(node, ref, previews, nodes):
    if (ref.get("origin") != "operator" or ref.get("role") != "delivery_decision"
            or ref.get("matched") is False or ref["decision"] not in ("export", "hold", "decline")
            or ref.get("pointer") != "/decision" or node["kind"] not in ("task", "attempt")):
        raise ValueError("decision role")
    attempt = nodes.get("attempt/" + node["task_id"] + "/" + ref["attempt_id"])
    if (not attempt or (node["kind"] == "attempt" and attempt is not node)
            or any(ref[k] != attempt[k] for k in ("candidate_sha256", "contract_sha256"))):
        raise ValueError("decision attempt")
    original = previews[ref["file"]].get("text")
    if original is not None:
        data = json_values.loads(original)
        if (data["action"] != "local_export" or data["task_id"] != node["task_id"]
                or any(data[k] != ref[k] for k in ("decision", "attempt_id", "contract_sha256", "candidate_sha256"))
                or ref.get("reason") != text(data.get("reason"))):
            raise ValueError("decision record")


def _operands(node, previews, files):
    """Cross-check each projected value against its own saved text, never against a neighbour."""
    if node["kind"] != "attempt" or not node["rules"]:
        return
    local = {r["name"]: r["file"] for r in node["records"] if not r.get("origin")}
    checks = {c["check_id"]: c for c in node["checks"]}
    decoded = {}
    report_name = "acceptance/acceptance-report.json"

    def at(name, pointer):
        fid = local.get(name)
        if fid is None:
            return NO_VALUE
        saved = previews[fid]
        if pointer in saved.get("absent", ()):
            return None
        if pointer in saved.get("fields", {}):
            return saved["fields"][pointer]
        if pointer in saved.get("long_fields", ()):
            if fid not in decoded:
                decoded[fid] = json_values.loads(saved["text"])
            return show(field(decoded[fid], pointer))
        return NO_VALUE  # Invalid, not indexed, or no saved original.

    def verify(name, pointer, token, step):
        current = at(name, pointer)
        if current is not NO_VALUE and current != token:
            raise ValueError("operand " + step)

    for rule in node["rules"]:
        row = None
        if rule["pointer"]:
            token = at(report_name, rule["pointer"])
            if token is not NO_VALUE:
                row = json_values.loads(token) if token else {}
                if (row.get("id") != rule["rule_id"] or row.get("operator") != rule["operator"]
                        or row.get("status") != rule["status"]):
                    raise ValueError("verdict rule")
        for side in ("left", "right"):
            op = rule[side]
            if "check_id" not in op:
                continue
            cid, path = op["check_id"], op["path"]
            check = checks[cid]
            if check["reply"] in ("linked", "local_only"):
                prefix = "/data" if check["reply"] == "linked" else ""
                verify(f"checks/{cid}/response.json", prefix + path, op["reported"], "reply")
            verify("observations.json", "/" + cid + path, op["observed"], "observation")
            if "validity_pointer" in op:
                pointer = "/" + cid + "/fact_validity/" + path.split("/")[2]
                if op["validity_pointer"] != pointer:
                    raise ValueError("validity pointer")
                flag = at("observations.json", pointer)
                if flag is not NO_VALUE and op["validity"] is not {"true": True, "false": False}.get(flag):
                    raise ValueError("operand validity")
            verify(check["evidence"], path, op["evidence"], "evidence")
            if row is not None:
                result = row.get(side) or {}
                used = (result.get("resolved") is True and result.get("kind") == "EVIDENCE"
                        and result.get("path") == path and result.get("requirement_id") == _id("check-", cid)
                        and "value" in result)
                if (show(result["value"]) if used else None) != op["adopted"]:
                    raise ValueError("operand adopted")
                if op["binding"] == "linked" and (
                        not used or op["adopted"] != op["evidence"] or check["evidence"] not in local
                        or files[local[check["evidence"]]]["sha256"] != result.get("evidence_sha256")):
                    raise ValueError("operand link")


def _sources(node, previews, files):
    """Re-read the host result and, when present, both original inputs inside this snapshot."""
    if node["kind"] != "attempt":
        return
    local = {r["name"]: r["file"] for r in node["records"] if not r.get("origin")}
    cache = {}

    def read(name):
        if name not in local or previews[local[name]]["state"] != "preview":
            return NO_VALUE
        if name not in cache:
            try:
                cache[name] = json_values.loads(previews[local[name]]["text"])
            except (ValueError, RecursionError):
                cache[name] = NO_VALUE
        return cache[name]

    def digest(name):
        return files[local[name]]["sha256"] if name in local else None

    contract = read("contract.json")
    if not isinstance(contract, dict) or not isinstance(contract.get("checks"), list):
        return
    checks = {c["check_id"]: c for c in node["checks"]}
    declared = {c.get("id") for c in contract["checks"] if isinstance(c, dict)
                and isinstance(c.get("adapter"), dict) and c["adapter"].get("raw_bindings")}
    if any("raw_checks" in c and cid not in declared for cid, c in checks.items()):
        raise ValueError("Undeclared source check")
    if not declared:
        return
    observations = read("observations.json")
    for check in contract["checks"]:
        if not isinstance(check, dict) or not isinstance(check.get("adapter"), dict):
            continue
        bindings = check["adapter"].get("raw_bindings")
        cid = check.get("id")
        if cid not in checks or not bindings or not isinstance(observations, dict):
            continue
        validate(bindings)
        item = observations.get(cid)
        expected = source_rows(bindings, item if isinstance(item, dict) else {}, cid, digest)
        if show(checks[cid].get("raw_checks")) != show(expected):
            raise ValueError("Host source check")
        reply = read(f"checks/{cid}/response.json")
        if not isinstance(reply, dict) or not isinstance(reply.get("data"), dict):
            continue
        facts = reply.get("data", {}).get("facts", {})
        if not isinstance(facts, dict):
            continue
        for row, spec in zip(expected, bindings):
            if row["status"] in {"unverified", "missing_file", "unreadable"}:
                continue
            value = read(row["file"])
            if value is not NO_VALUE:
                actual = compare(spec, value, facts.get(spec["fact"], NO_VALUE))
                if actual != (row["status"], row["pointer"]):
                    raise ValueError("Source field differs from the saved host check")
                if "source_length" in row:
                    items = field(value, row["pointer"])
                    if not isinstance(items, list) or len(items) != row["source_length"]:
                        raise ValueError("Source length differs from the saved array")


def check_links(nodes, previews, files, pins):
    """A new HTML digest alone cannot establish who wrote a value or authorized an export."""
    pins = set(pins)
    check_projection(nodes, previews, files)
    for node in nodes.values():
        _handoffs(node, previews, pins)
        _sources(node, previews, files)
        _operands(node, previews, files)
        for ref in node["records"]:
            if "decision" in ref or (ref.get("role") == "delivery_decision" and ref.get("matched") is not False):
                _decision(node, ref, previews, nodes)
