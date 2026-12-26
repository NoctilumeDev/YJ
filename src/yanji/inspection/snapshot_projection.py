"""Check saved summaries against the records they describe, without opening local paths."""
from __future__ import annotations

from .. import json_values
from ..contract import is_operand
from ..method import compiled_obligations
from ..proof import _id
from .bindings import (ERRORS, NO_VALUE, SOURCE, _evidence_rules, _reply_state, contract_at, field,
                       launch, ledger_snapshots, obj, rows, rule_source, selection_for, show, text, unique)
from .history import event_key, event_order


def _expect(row, label, **fields):
    for key, expected in fields.items():
        if show(row.get(key, NO_VALUE)) != show(expected):
            raise ValueError(f"{label}: {key}")


class _Saved:
    """Expose only text already verified by the reader. A missing preview is not an empty file."""

    def __init__(self, previews, files):
        self.previews = previews
        self.files = files
        self.decoded = {}
        self.local = {}

    def select(self, node):
        self.local = {r["name"]: r["file"] for r in node["records"] if not r.get("origin")}

    def available(self, name):
        return name in self.local and "text" in self.previews[self.local[name]]

    def sha(self, name):
        return self.files[self.local[name]]["sha256"] if name in self.local else None

    def read(self, name):
        if not self.available(name):
            return {}
        fid = self.local[name]
        if fid not in self.decoded:
            try:
                self.decoded[fid] = obj(json_values.loads(self.previews[fid]["text"]))
            except ERRORS:
                self.decoded[fid] = {}
        return self.decoded[fid]


def _originals(node, row, saved):
    """Recheck what the receipt and delivery writers bound, including on older portable pages."""
    reported = {r.get("code") for r in rows(row.get("issues"))}
    visible = {r.get("code") for r in rows(node.get("findings"))}
    # A real discrepancy already reported to the reader must stay inspectable.
    differences = reported & visible
    if node["kind"] == "attempt" and "ATTEMPT_FILES_MISMATCH" not in differences:
        receipt = saved.read("receipt.json")
        inventory = obj(receipt.get("files"))
        if any(saved.sha(name) != expected for name, expected in inventory.items()):
            raise ValueError("Attempt receipt inventory")
    if node["kind"] != "delivery":
        return
    if "DELIVERY_IDENTITY_MISMATCH" not in differences:
        for name in ("request.json", "outcome.json", "received.json"):
            record = saved.read(name)
            if record:
                _expect(record, "Delivery record", **{k: row[k] for k in (
                    "task_id", "delivery_id", "attempt_id", "contract_sha256", "contract_revision",
                    "destination") if k in row})
    digest = row.get("receipt_sha256")
    if "DELIVERY_RECEIPT_MISMATCH" not in differences:
        receipt = saved.read("receipt.json")
        if "delivery_id" in receipt:
            _expect(receipt, "Delivery receipt", delivery_id=node["run_id"])
        if digest is not None and saved.sha("receipt.json") != digest:
            # Only an explicitly reported gap in this file can explain its absence.
            missing = any(r.get("code") == "DELIVERY_MISSING_FILE" and r.get("file") == "receipt.json"
                          for r in rows(row.get("issues")))
            if saved.sha("receipt.json") is not None or not missing or "DELIVERY_MISSING_FILE" not in differences:
                raise ValueError("Delivery receipt digest")


def _summary(node, saved):
    report = saved.read("reconciliation.json")
    if not report:
        return
    _expect(report, "Reconciliation", task_id=node["task_id"])
    if node["kind"] == "task":
        state = obj(report.get("state"))
        _expect(node, "Task state", **{k: state.get(k) for k in (
            "status", "revision", "latest_attempt", "contract_sha256")})
        return
    group, key = {"agent": ("agent_runs", "agent_id"), "attempt": ("attempts", "attempt_id"),
                  "delivery": ("deliveries", "delivery_id")}[node["kind"]]
    ref = next(r for r in node["records"] if r["file"] == saved.local["reconciliation.json"])
    ptr = ref.get("pointer") or ""
    row = field(report, ptr)
    if not ptr.startswith("/" + group + "/") or not isinstance(row, dict) or row.get(key) != node["run_id"]:
        raise ValueError("Reconciliation row")
    _originals(node, row, saved)
    # Compare each writer to its own entry. A genuine disagreement must remain readable.
    _expect(node, "Run summary", **{k: row[k] for k in (
        "source_verdict", "received_verdict", "execution_status", "includes_diagnosis",
        "attempt_id", "action", "process_status", "status", "published", "readback") if k in row})
    if node["kind"] == "delivery":
        _expect(node, "Export", **{k: row.get(k, NO_VALUE) for k in (
            "contract_sha256", "candidate_sha256", "reviewed_candidate_sha256")})
        observed = ("actual_sha256", "receipt_sha256", "actual_receipt_sha256")
        if any(k in node for k in observed) or row.get("readback") in ("MATCH", "CHANGED", "MISSING", "UNREADABLE"):
            _expect(node, "Destination", **{k: row.get(k, NO_VALUE) for k in observed})


def _refusal(node, saved, nodes):
    if "reviewed_candidate_sha256" not in node:
        return
    version = node["reviewed_candidate_sha256"]
    attempt = nodes.get("attempt/" + node["task_id"] + "/" + node["attempt_id"])
    if (node["kind"] != "delivery" or node["status"] != "BLOCKED" or node["published"] is not False
            or not attempt or version != attempt["candidate_sha256"]
            or node["contract_sha256"] != attempt["contract_sha256"]):
        raise ValueError("Refused export reference")
    for name in ("request.json", "received.json", "outcome.json"):
        if saved.available(name):
            record = saved.read(name)
            _expect(record, "Refused export", task_id=node["task_id"], delivery_id=node["run_id"],
                    attempt_id=node["attempt_id"], contract_sha256=node["contract_sha256"])
            if name == "received.json":
                _expect(record, "Reviewed version", candidate_sha256=version)
            if name == "outcome.json":
                _expect(record, "Refused export", published=False, status="BLOCKED")
    if saved.available("source/acceptance-report.json"):
        original = saved.read("source/acceptance-report.json")
        _expect(original, "Pre-export report", acceptance_id=node["run_id"])
        _expect(obj(original.get("subject")), "Reviewed candidate", version=version, source_ref="sha256:" + version)


def _rule(row, item):
    _expect(row, "Contract rule", rule_id=_id("obligation-", item["id"]),
            **{k: item[k] for k in ("id", "kind", "statement", "operator")})
    for side in ("left", "right"):
        ref, op = item[side], row[side]
        if is_operand(ref):
            _expect(op, "Contract field", check_id=ref["check"], path=ref["path"])
            if "literal" in op:
                raise ValueError("Ambiguous operand")
        elif show(op) != show(dict(literal=show(ref))):
            raise ValueError("Contract literal")


def _invocation(saved, spec, check, request, chosen, object_id):
    cid, adapter = spec["id"], spec["adapter"]
    base = f"checks/{cid}/"
    message = f"messages/request-{cid}.json"
    if "protocol" in adapter and not saved.available(message):
        return
    if saved.available(base + "response.json"):
        reply = saved.read(base + "response.json")
        _expect(check, "Reply", reply=_reply_state(saved, cid, adapter, reply, request, object_id))
    required = ("observations.json", "receipt.json", base + "process/process.json",
                base + "process/stdin.json", base + "request.json")
    if adapter["kind"] == "command" and chosen and all(saved.available(name) for name in required):
        observed = obj(saved.read("observations.json").get(cid))
        execution = launch(saved, cid, chosen["selected"], saved.read("receipt.json"), observed, request, object_id)
        _expect(check, "Invocation", execution=execution)


def _contract(node, saved):
    attempt = node["kind"] == "attempt"
    if node.get("coverage") == "unknown":
        if node["rules"] or node["checks"]:
            raise ValueError("Undeclared checklist")
        return
    if node.get("coverage") not in ("partial", "declared" if attempt else "current_contract"):
        raise ValueError("Contract coverage")
    if attempt:
        name, selection = "contract.json", "selection.json"
        request = saved.read("request.json")
        if request:
            _expect(request, "Request", task_id=node["task_id"], attempt_id=node["run_id"],
                    candidate_sha256=node["candidate_sha256"], contract_sha256=node["contract_sha256"],
                    tools_sha256=node["tools_sha256"])
            _expect(node, "Request", created_at=text(request.get("created_at")))
        # The host and M can legitimately report different verdicts.
        for source, key, projection in ((SOURCE, "verdict", "source_verdict"),
                                        ("result.json", "m_verdict", "received_verdict")):
            original = saved.read(source)
            if original.get(key) in ("PASS", "FAIL", "PENDING", "INCONCLUSIVE"):
                _expect(node, "Saved verdict", **{projection: original[key]})
            if source == SOURCE and original.get("execution_status") in ("PLANNED", "COMPLETED", "ERROR"):
                _expect(node, "Execution", execution_status=original["execution_status"])
    else:
        rev = node["revision"]
        name, selection = f"contracts/{rev:04d}.json", f"authorities/{rev:04d}/selection.json"
        request = {}
    contract = contract_at(saved, name, node["contract_sha256"])
    if not contract:  # Large or unreadable original, or an attempt using its historical fallback.
        return
    _expect(node, "Contract", object_id=contract["id"], goal=contract["goal"], scope=contract["scope"],
            exclusions=contract["exclusions"], contract_version=str(contract["version"]))
    items = list(contract["obligations"])
    partial = not attempt and bool(contract.get("diagnoses") or contract.get("experiments"))
    if request:
        try:
            items.extend(compiled_obligations(contract, request))
        except ERRORS:
            partial = True
    if len(node["rules"]) < len(items) or ((request or not attempt) and len(node["rules"]) != len(items)):
        raise ValueError("Contract obligations")
    for row, item in zip(node["rules"], items):
        _rule(row, item)
    if len(node["checks"]) != len(contract["checks"]):
        raise ValueError("Contract checks")
    tools = node["tools_sha256"] if attempt else saved.read(selection).get("sha256")
    source = rule_source(saved, request, contract) if request else {}
    results = unique(source.get("rule_results"), "id")
    if source:
        partial |= len(results) != len(rows(source.get("rule_results")))
        for rule in node["rules"]:
            pos, result = results.get(rule["rule_id"], (None, {}))
            if result.get("operator") != rule["operator"]:
                partial = True
                pos, result = None, {}
            _expect(rule, "Verdict location", pointer=f"/rule_results/{pos}" if pos is not None else None,
                    status=text(result.get("status")))
    for check, spec in zip(node["checks"], contract["checks"]):
        cid = spec["id"]
        _expect(check, "Checker", check_id=cid, adapter=spec["adapter"]["kind"], domain=spec["adapter"].get("domain"))
        if "ledger_snapshots" in check:
            if not attempt or check["adapter"] != "builtin" or check["domain"] != "ledger":
                raise ValueError("Ledger observer")
            _expect(check, "Ledger snapshots", ledger_snapshots=ledger_snapshots(saved, cid))
        if "source_requirements" in check:
            _expect(check, "Original comparison", source_requirements=spec["adapter"].get("raw_bindings", []))
        if saved.available(selection):
            chosen = selection_for(saved, selection, tools, spec)
            _expect(check, "Checker", version=chosen.get("version"), version_kind=chosen.get("kind"),
                    configuration=chosen.get("config"))
            if request:
                _invocation(saved, spec, check, request, chosen, contract["id"])
        if not attempt:
            continue
        process = saved.read(f"checks/{cid}/process/process.json")
        if process:
            argv = process.get("argv")
            _expect(check, "Process", process_status=text(process.get("status")),
                    command_sha256=json_values.sha256_json(argv) if isinstance(argv, list) else None)
        if saved.available("observations.json"):
            observed = obj(saved.read("observations.json").get(cid))
            complete = observed.get("execution_complete")
            _expect(check, "Observation", observation=bool(observed),
                    execution_complete=complete if type(complete) is bool else None)
        if source:
            evidence = list(_evidence_rules(cid, results, request))
            _expect(check, "Evidence rules", evidence_rules=evidence)
            partial |= any(r["status"] is None for r in evidence)
    if source or not attempt:
        expected = "partial" if partial else ("declared" if attempt else "current_contract")
        _expect(node, "Contract", coverage=expected)


def check_projection(nodes, previews, files):
    saved = _Saved(previews, files)
    children = {}
    for row in nodes.values():
        children.setdefault(row["parent"], []).append(row)
    for node in nodes.values():
        if node["kind"] in ("project", "module"):
            continue
        saved.select(node)
        _summary(node, saved)
        _refusal(node, saved, nodes)
        if node["kind"] == "task" and node.get("event_order") is not None:
            order = node["event_order"]
            runs = children.get(node["id"], [])
            if sorted(item["node"] for item in order) != sorted(r["id"] for r in runs):
                raise ValueError("Task run order")
            names = [name for name in saved.local if name.startswith("events/")]
            if all(saved.available(name) for name in names):
                _expect(node, "History", event_order=event_order(node["task_id"], names, saved.read, runs))
            else:
                previous = 0
                for item in order:
                    child = nodes[item["node"]]
                    key, seq = item["file"], item["sequence"]
                    if key not in names or type(seq) is not int or seq <= previous:
                        raise ValueError("History reference")
                    if saved.available(key):
                        event = saved.read(key)
                        _expect(event, "History", sequence=seq)
                        if event_key(node["task_id"], event) != (child["kind"], child["run_id"]):
                            raise ValueError("History run")
                    previous = seq
        if node["kind"] in ("task", "attempt"):
            _contract(node, saved)
