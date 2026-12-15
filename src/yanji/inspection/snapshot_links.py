"""Reconcile the saved reader's joins with each writer's own, node-local records."""
from __future__ import annotations

from .. import exchange, json_values
from ..proof import _id
from ..raw_bindings import compare, validate
from .bindings import field, show, text, NO_VALUE, source_rows
from .records import roles, validate_note
from .snapshot_channels import check_findings, check_handoffs
from .snapshot_projection import check_projection


def _note(node, ref, original, known):
    if (ref.get("origin") != "checker_note" or node["kind"] != "project"
            or ref["roles"] != roles(node["kind"], ref["section"], ref)):
        raise ValueError("checker note role")
    note = ref.get("declaration")
    if original is not None:
        try:
            saved = json_values.loads(original)
            validate_note(saved)
        except (ValueError, RecursionError):
            saved = None
        if show(saved) != show(note):
            raise ValueError("checker declaration")
    if note is not None:
        validate_note(note)
    linked = note is not None and (note["version_kind"], note["version_sha256"]) in known
    if ref["matched"] is not linked:
        raise ValueError("checker note version")


def _request(node, ref, original):
    role = ref.get("role")
    draft = role == "draft"
    if (ref.get("origin") != "operator" or role not in ("draft", "confirmation")
            or node["kind"] not in ("task", "attempt") or ref.get("matched") is False
            or ref["roles"] != roles(node["kind"], ref["section"], ref)
            or ref.get("pointer") != ("/data/intent" if draft else "/data/decision")):
        raise ValueError("operator request role")
    if original is None:
        return
    data = exchange.validate(json_values.legacy_object(original), event=role)
    if (ref.get("intent") != (text(data["data"].get("intent")) if draft else None)
            or ref["draft_sha256"] != (data["sha256"] if draft else data["reply_to"])
            or ref["contract_sha256"] != data["contract_sha256"] or node["task_id"] != data["task_id"]
            or (node["kind"] == "attempt" and (data["object_id"] != node["object_id"]
                or data["contract_sha256"] != node["contract_sha256"]
                or data["version"] not in (None, node["candidate_sha256"])))):
        raise ValueError("operator request")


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


def check_links(nodes, previews, files, pins, *, legacy=False):
    """A new HTML digest alone cannot establish who wrote a value or authorized an export."""
    pins = set(pins)
    check_projection(nodes, previews, files)
    known = {(c["version_kind"], c["version"]) for n in nodes.values() for c in n["checks"] if c.get("version")}
    verified = set()
    documents = []
    for node in nodes.values():
        documents.extend(check_handoffs(node, previews, pins, files, verified))
        _sources(node, previews, files)
        _operands(node, previews, files)
        for ref in node["records"]:
            original = previews[ref["file"]].get("text")
            if "declaration" in ref or ref.get("origin") == "checker_note":
                _note(node, ref, original, known)
            if "intent" in ref or ref.get("role") in ("draft", "confirmation"):
                _request(node, ref, original)
            if "decision" in ref or (ref.get("role") == "delivery_decision" and ref.get("matched") is not False):
                _decision(node, ref, previews, nodes)
    check_findings(nodes, documents, legacy=legacy)
    return verified
