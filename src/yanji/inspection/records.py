"""Index references by their function. A location is not a statement about a writer's identity."""
from __future__ import annotations

import re

from ..exchange import HANDOFF_ROUTES
from .catalog import ROUTE_COMPONENTS
from .bindings import digest, endpoint_values, obj, show, text


def check_id(name, ref):
    if ref.get("origin") == "channels":
        return ref.get("check_id")
    match = re.fullmatch(r"checks/([^/]+)/.+|messages/(?:request|findings)-(.+)\.json|checker-reviews/[^/]+/([^/]+)/.+", name)
    return next((part for part in match.groups() if part), None) if match else None


def roles(kind, section, ref):
    """Input, basis and output are separate even when they point at one original."""
    name = ref["name"]
    if ref.get("origin") == "checker_note":
        return {"checker": "declaration"}
    if ref.get("origin") == "channels":
        if "side" not in ref:
            # Unreadable v1 numbers leave a byte reference, never an inferred endpoint.
            return {"channels": "unverified"}
        result = {"channels": "basis" if ref["side"] == "plan" else ref["side"]}
        # Expose the actual public endpoint names separately from navigation.
        for key in ROUTE_COMPONENTS.get(ref.get("channel"), ()):
            result[key] = "handoff"
        return result
    if ref.get("origin") == "operator":
        return {
            "draft": {"intent": "input", "down": "output", "contract": "basis", "authorization": "basis"},
            "confirmation": {"intent": "output", "down": "basis", "contract": "basis", "authorization": "output"},
            "check_permission": {"authorization": "output", "host": "basis"},
            "repair_permission": {"authorization": "output", "agent": "basis"},
            "delivery_decision": {"authorization": "output", "delivery": "basis"},
        }.get(ref.get("role"), {"authorization": "unmatched"})
    if name.startswith("checker-reviews/"):
        return {"m": "input" if name.endswith("/input.json") else "output", "checker": "basis"}
    if name.startswith("rechecks/"):
        return {"m": "output", "host": "context"}
    if name == "destination-readback.json":
        return {"delivery": "basis", "dossier": "output"}
    if ref.get("generated") or ref.get("report_status"):
        return {"reconciliation": "output", "dossier": "basis"}
    if name.startswith(("communication/", "expected/")):
        return {"channels": "basis", "reconciliation": "basis"}
    if name.startswith("control/"):
        return {"authorization": "basis", "host": "context"}
    if kind == "agent":
        if name == "request.json":
            return {"agent": "input", "host": "output", "ai": "context"}
        if name == "response.json":
            return {"agent": "output", "host": "input", "ai": "context"}
        return {"agent": "basis", "host": "context"}
    if kind == "delivery":
        if name.startswith("source/"):
            return {"m": "output", "delivery": "input", "reconciliation": "basis"}
        if name in {"request.json", "received.json"}:
            return {"delivery": "input", "reconciliation": "basis"}
        return {"delivery": "output", "reconciliation": "basis"}
    if name.startswith("tool-sources/"):
        return {"host": "snapshot"}
    if section == "01":
        return {"contract": "output", "down": "context", "host": "input", "checker": "basis",
                "m": "basis", "up": "basis", "reconciliation": "basis"}
    if section == "07":
        return {"contract": "basis", "authorization": "output"}
    if section == "08":
        return {"delivery": "context"}
    if name == "selection.json" or name.startswith("authorities/"):
        return {"checker": "basis", "host": "basis"}
    if name == "request.json":
        return {"host": "output", "contract": "context", "checker": "input", "adapter": "basis"}
    if name.startswith("candidate/"):
        return {"host": "snapshot", "checker": "snapshot"}
    if name.startswith("messages/request-"):
        return {"host": "output", "checker": "input"}
    if name.startswith("messages/findings-") or name == "observations.json":
        return {"adapter": "output", "checker": "context", "m": "input", "up": "input"}
    if name.startswith("checks/"):
        subpath = name.split("/", 2)[-1]
        if subpath == "request.json":
            return {"checker": "input", "host": "output"}
        if subpath == "observation.json":
            return {"checker": "context", "adapter": "output"}
        if subpath in ("result.json", "response.json"):
            return {"checker": "output", "adapter": "input", "up": "context"}
        if subpath.startswith("process/"):
            return {"checker": "process", "host": "process", "sandbox": "context"}
        return {"provider": "original", "checker": "original", "adapter": "context"}
    if name.startswith("acceptance/evidence/"):
        return {"adapter": "output", "m": "input", "checker": "context"}
    if name.endswith(("sealed-acceptance-plan.json", "evidence-manifest.json")):
        return {"adapter": "basis", "m": "basis"}
    if name == "receipt.json":
        return {"host": "output", "reconciliation": "basis", "delivery": "context"}
    if section == "05":
        return {"m": "output", "up": "input", "reconciliation": "basis", "delivery": "context"}
    return {"host": "context"}


class Inventory:
    def __init__(self):
        self.ids = {}
        self.files = {}
        self.store_paths = {}

    def register(self, ref):
        key = (ref["path"], ref["sha256"])
        if key not in self.ids:
            fid = f"f{len(self.ids) + 1}"
            self.ids[key] = fid
            self.files[fid] = dict(path=key[0], sha256=key[1])
        fid = self.ids[key]
        if "store_path" in ref and self.store_paths.setdefault(fid, ref["store_path"]) != ref["store_path"]:
            raise ValueError("Conflicting original locations")
        return fid

    def record(self, node, section, ref):
        name = ref["name"]
        item = dict(file=self.register(ref), name=name, section=section, roles=roles(node["kind"], section, ref))
        for key in ("origin", "role", "pointer", "decision", "matched", "generated", "contract_sha256", "report_status",
                    "previous_attempt", "attempt_id", "draft_sha256", "candidate_sha256", "source",
                    "channel", "side", "plan_sha256", "transfer_id", "call_id", "case_id", "delivery_id", "field"):
            if key in ref:
                item[key] = ref[key]
        cid = check_id(name, ref)
        if cid:
            item["check_id"] = cid
        if ref.get("channel") in HANDOFF_ROUTES:
            item["sender"], item["recipient"] = HANDOFF_ROUTES[ref["channel"]]
        item["attachments"] = [dict(name=f["name"], file=self.register(f)) for f in ref.get("attachments", [])]
        node["records"].append(item)
        return item

    def add_node(self, node, original, files):
        for section, refs in original["sections"].items():
            for ref in refs:
                item = self.record(node, section[:2], ref)
                if item.get("origin") == "channels":
                    values = endpoint_values(node, ref, files)
                    if values is not None:
                        item["value_pointer"], item["values"] = values
                if item.get("origin") == "operator" and item.get("role") in ("draft", "delivery_decision"):
                    data = files.external(ref)
                    if item["role"] == "draft":
                        intent = obj(data.get("data")).get("intent")
                        if text(intent):
                            item["intent"] = intent
                    elif text(data.get("reason")):
                        item["reason"] = data["reason"]


def finding_record(issue):
    event = {k: issue[k] for k in ("code", "scope", "file", "task_id", "run_id", "check_id",
                                    "transfer_id", "side", "field", "case_id", "zh", "en") if k in issue}
    if issue["scope"] == "channels":
        for key in ("source", "fields", "original", "recipient_side", "files", "missing", "attempt_file", "location"):
            if key in issue:
                event[key] = issue[key]
    if issue.get("changes"):
        from ..channels import describe_changes
        event["changes"] = [{key: show(change[key]) if key in ("sent", "received") else change[key]
                             for key in ("field", "sent", "received") if key in change}
                            for change in issue["changes"]]
        for language in ("zh", "en"):
            changes = describe_changes(issue, language)
            if changes:
                event[language] += " " + changes
    return event


def validate_note(note):
    keys = {"schema_version", "version_kind", "version_sha256", "declared_by", "author", "statement"}
    if (not isinstance(note, dict) or set(note) != keys or note["schema_version"] != "yanji-checker-note/1"
            or note["version_kind"] not in ("pack", "builtin_bundle")
            or not digest(note["version_sha256"])
            or not all(text(note[k]) and note[k].strip() and len(note[k]) <= limit
                       for k, limit in (("author", 256), ("declared_by", 256), ("statement", 4096)))):
        raise ValueError("Invalid declaration")


def attach_checker_notes(review, inventory, output, paths):
    """A named declaration about a build is neither identity proof nor a claim about any run."""
    from pathlib import Path
    from veritrail.jsonio import read_stable_bytes
    from veritrail.canonical import sha256_bytes
    from ..artifacts import checked_path, _name
    from ..dossier_format import _relative
    from .. import json_values
    from .bindings import ERRORS

    root = review["nodes"][0]
    known = {(v["kind"], v["sha256"]) for v in review["reverse"]["versions"]}
    seen = set()
    for given in paths:
        path = Path(given)
        try:
            _name(path.name)
            path = checked_path(path)
            if path in seen:
                continue
            seen.add(path)
            if path.suffix.lower() != ".json" or path.is_relative_to(output):
                raise ValueError("Expected a separate JSON original")
            raw = read_stable_bytes(path, label="checker note", max_bytes=1024 * 1024)
            ref = dict(name=path.name, origin="checker_note", path=_relative(path, output), sha256=sha256_bytes(raw))
        except ERRORS:
            root["notes"].append(dict(code="CHECKER_NOTE_UNAVAILABLE", file=path.name,
                zh="这份检查器来源说明无法安全读取。请核对路径和文件。",
                en="Could not read this checker note safely. Check the file and its path."))
            continue
        item = inventory.record(root, "04", ref)
        item["matched"] = False
        try:
            note = json_values.loads(raw)
            validate_note(note)
            item["declaration"] = note
            item["matched"] = (note["version_kind"], note["version_sha256"]) in known
        except ERRORS:
            pass
        if not item["matched"]:
            root["notes"].append(dict(code="CHECKER_NOTE_UNMATCHED", file=path.name, file_id=item["file"],
                zh="检查器来源说明的格式或版本未对应。保留原件，不归入任一轮。",
                en="This checker note has an unknown format or version. Its original stays separate from runs."))
