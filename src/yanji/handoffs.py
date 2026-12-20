"""Append actual local handoffs against a separately retained pre-action plan.

Original business messages stay yanji-message/1. The separate yanji-handoff/2
journal adds host plans and unknown pre-contract scope with exact numbers.
Reading and adoption are separate use records. No journal authorizes actions.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
from pathlib import Path
import uuid

from veritrail.jsonio import read_stable_bytes
from . import channels, exchange, json_values
from .artifacts import checked_path
from .record_io import load_record, write_record as write_json


# Contract IDs are independent of dictionary order. Endpoint roles have one
# source of truth: exchange.ROUTES, also used by public-message validation.
CHANNEL_IDS = dict(zip((
    "intent", "draft_preview", "confirmation", "execution_permission", "delivery_permission",
    "requirements", "assignment", "tool_request", "dispatch", "tool_result", "tool_reply",
    "tool_history", "execution", "business_evidence", "claim", "check_request", "checker_findings",
    "verdict", "delivery", "readback", "original", "verdict_report", "differences", "agent_report",
    "verdict_explanation", "difference_explanation", "explanation"),
    (f"C{i:02d}" for i in range(1, 28))))
EXTERNAL = frozenset({"tool_request", "dispatch", "tool_result", "tool_reply", "tool_history",
                      "execution", "business_evidence"})
SCOPE = ("task_id", "object_id", "version", "contract_sha256", "run_id")


def scope(task_id, contract, run_id, version=None):
    return dict(task_id=task_id, object_id=contract["id"], version=version,
                contract_sha256=json_values.sha256_json(contract), run_id=run_id)


def reference(path):
    path = checked_path(Path(path))
    raw = read_stable_bytes(path, label="handoff original", max_bytes=32*1024*1024)
    return {"path": str(path), "sha256": hashlib.sha256(raw).hexdigest()}


def optional_reference(path):
    """A failed optional lookup is a missing observation, not execution policy."""
    try:
        return reference(path)
    except channels.RECORD_ERRORS as exc:
        return {"path": str(Path(path).absolute()), "sha256": None,
                "reference_status": "UNAVAILABLE", "error": str(exc)}


def catalog(active=(), *, external_applicable=False):
    """A stage's applicability is declared from its operation, not its output."""
    active = set(active)
    if active - exchange.ROUTES.keys():
        raise ValueError("Unknown channel")
    return [{"id": CHANNEL_IDS[name], "channel": name, "sender": roles[0], "recipient": roles[1],
             "applicability": ("APPLICABLE" if name in active or name in EXTERNAL and external_applicable
                               else "NOT_APPLICABLE"),
             "integration": ("NOT_INTEGRATED" if name in EXTERNAL else
                             "LOCAL" if name in active else "NOT_USED"),
             "external_recipient": "NOT_INTEGRATED" if name == "execution_permission" else None,
             "production_integration": "NOT_VERIFIED" if name in EXTERNAL else "LOCAL_ONLY"}
            for name, roles in exchange.ROUTES.items()]


class Journal:
    def __init__(self, root, expected, manifest):
        self.root, self.expected, self.manifest = Path(root), Path(expected), manifest
        self.missing = []
        self.slots = {row["transfer_id"]: row for row in manifest["data"]["transfers"]}

    @classmethod
    def begin(cls, root, expected, identity, routes, *, basis, external_applicable=False, delivery_id=None):
        """Freeze the denominator before the corresponding component action.

        expected is outside the endpoint journal. Deleting both endpoint copies
        and their wire manifest therefore cannot erase this denominator.
        """
        slots = [channels.transfer(name if key is None else name + "/" + key, name,
                    check_id=key if name in {"check_request", "checker_findings"} else None,
                    call_id=identity["run_id"] if name in {"execution_permission", "assignment", "claim"} else None,
                    delivery_id=(delivery_id or identity["run_id"]) if name in {"verdict", "delivery", "readback", "delivery_permission"} else None)
                 for name, key in routes]
        manifest = channels.plan(**identity, transfers=slots, by_host=True, protocol=exchange.HANDOFF_PROTOCOL)
        journal = cls(root, expected, manifest)
        journal.missing.extend("basis:" + key + ":" + value["error"] for key, value in basis.items()
                               if isinstance(value, dict) and value.get("reference_status") == "UNAVAILABLE")
        record = {"schema_version": "yanji-expected-handoffs/1", "basis": basis,
                  "manifest": manifest, "wire_root": str(Path(root).absolute()),
                  "coverage": catalog((r["channel"] for r in slots), external_applicable=external_applicable)}
        # Failure leaves scope unknown and is reported; it cannot gate business execution.
        try:
            write_json(Path(expected), record)
        except channels.RECORD_ERRORS as exc:
            journal.missing.append("expected:" + str(exc))
        try:
            channels.record(Path(root) / "wire", manifest)
        except channels.RECORD_ERRORS as exc:
            journal.missing.append("wire-plan:" + str(exc))
        return journal

    @classmethod
    def open(cls, expected):
        record = load_record(Path(expected))
        if record["schema_version"] != "yanji-expected-handoffs/1":
            raise ValueError("Unsupported expected-handoff record")
        exchange.validate(record["manifest"], event="channel_host_plan")
        return cls(record["wire_root"], expected, record["manifest"])

    def emit(self, side, channel, payload, *, key=None, originals=()):
        """Called by the owning component with its real input/output at that point."""
        try:
            slot = self.slots[channel if key is None else channel + "/" + key]
            identity = {k: self.manifest[k] for k in SCOPE}
            refs = [reference(p) for p in originals]
            if side in {"read", "adopted"}:
                if exchange.ROUTES[channel][1] == "operator":
                    raise ValueError("A human inbox cannot assert human reading or adoption")
                record = {"schema_version": "yanji-handoff-use/1", **identity,
                          "plan_sha256": self.manifest["sha256"], "transfer_id": slot["transfer_id"],
                          "source": exchange.ROUTES[channel][1], "stage": side,
                          "recorded_at": datetime.now(timezone.utc).isoformat(),
                          "payload": payload, "originals": refs}
                write_json(self.root / "uses" / (uuid.uuid4().hex + ".json"), record)
            else:
                message = channels.endpoint(side, **identity, route=slot,
                    plan_sha256=self.manifest["sha256"], payload={"value": payload},
                    protocol=exchange.HANDOFF_PROTOCOL)
                channels.record(self.root / "wire", message)
                if refs:
                    write_json(self.root / "references" / (uuid.uuid4().hex + ".json"),
                               {"schema_version": "yanji-handoff-reference/1", "message_sha256": message["sha256"],
                                "originals": refs})
            return True
        except channels.RECORD_ERRORS as exc:
            self.missing.append(channel + "/" + side + ":" + str(exc))
            return False

    def capture(self, side, check, message):
        self.emit(side, "check_request" if side == "sent" else "checker_findings", message, key=check)

    def receive_grant(self, channel, value, path):
        """One immutable grant can be read repeatedly under its bounded use policy.

        A re-read is not another transmission. Changed input is still recorded
        as a second receipt; each actual authorization use has its own original.
        """
        found = False
        for original in (self.root / "wire").glob("*/*/record.json"):
            try:
                message = exchange.load(original)
                if (message["event"] == "channel_received" and message["data"]["channel"] == channel
                        and message["data"]["plan_sha256"] == self.manifest["sha256"]
                        and json_values.sha256_json(message["data"]["payload"]["value"]) == json_values.sha256_json(value)):
                    found = True
                    break
            except channels.RECORD_ERRORS:
                continue
        if not found:
            self.emit("received", channel, value, originals=[path])
        self.emit("read", channel, value, originals=[path])

    def available(self, channel, payload, *, originals=()):
        """Publish to an inbox. This creates no read receipt or authorization."""
        self.emit("sent", channel, payload, originals=originals)
        self.emit("available", channel, payload, originals=originals)

    def descriptor(self):
        return {"expected": str(self.expected), "plan_sha256": self.manifest["sha256"]}


def optional_open(expected):
    try:
        return Journal.open(expected)
    except channels.RECORD_ERRORS:
        return None


def note(store, task_id, journal):
    """Pin the pre-action manifest in existing history without gating execution."""
    try:
        store.append_event(task_id, "HANDOFFS_PLANNED", journal.descriptor())
    except channels.RECORD_ERRORS as exc:
        journal.missing.append("history-plan:" + str(exc))


def append_task_review(report, task, events):
    """The history denominator also reveals removal of an entire expected file."""
    declared = []
    for event in events:
        if event.get("kind") == "HANDOFFS_PLANNED":
            item = event.get("data")
            if not isinstance(item, dict) or not isinstance(item.get("expected"), str) or not isinstance(item.get("plan_sha256"), str):
                report["findings"].append({"code": "HANDOFF_UNKNOWN_SCOPE", "file": "events",
                    "zh": "应查清单的历史引用无法读取。", "en": "The historical expected-plan reference is unreadable."})
                continue
            declared.append(item)
    files = {p.name: p for p in (task / "expected").glob("*.json")}
    for item in declared:
        name = Path(item["expected"]).name
        files.setdefault(name, task / "expected" / name)
    if not files and not (task / "control" / "authority.json").exists():
        return
    reports = []
    for name, path in sorted(files.items()):
        value = review(path)
        try:
            manifest = Journal.open(path).manifest
            pins = [i["plan_sha256"] for i in declared if Path(i["expected"]).name == name]
            if pins != [manifest["sha256"]]:
                value["findings"].append({"code": "PLAN_HISTORY_MISMATCH"})
        except channels.RECORD_ERRORS:
            pass
        reports.append(value)
        for finding in value["findings"]:
            report["findings"].append({**finding, "code": "HANDOFF_" + finding["code"],
                "file": "expected/" + name, "task_id": report["task_id"],
                "zh": finding.get("zh", "交接记录缺失或对不上，请按交接编号查看原件。"),
                "en": finding.get("en", "Handoff records are missing or disagree. Follow the transfer ID to the originals.")})
    report["handoffs"] = reports
    report["control_records"] = control_records(task, events)
    report["findings"].extend(report["control_records"]["findings"])


def archive_operator(journal, task):
    """Archive bytes already written by their owners, never reconstruct endpoints."""
    try:
        target = Path(task) / "control" / "handoffs" / journal.manifest["sha256"]
        files = [(journal.expected, Path("expected.json"))]
        files.extend((p, Path("records") / p.relative_to(journal.root)) for p in journal.root.rglob("*.json"))
        copied = []
        for source, relative in files:
            original = reference(source)
            raw = read_stable_bytes(checked_path(source), label="operator original", max_bytes=32*1024*1024)
            if hashlib.sha256(raw).hexdigest() != original["sha256"]:
                raise ValueError("Operator original changed during archiving")
            destination = checked_path(target / relative, exists=False)
            destination.parent.mkdir(parents=True, exist_ok=True)
            if destination.exists():
                if destination.read_bytes() != raw:
                    raise ValueError("Previously archived operator original changed")
            else:
                with destination.open("xb") as stream:
                    stream.write(raw)
            copied.append({"original": original, "copy": relative.as_posix()})
        write_json(target / ("archive-" + uuid.uuid4().hex + ".json"),
            {"schema_version": "yanji-original-copies/1", "copied_at": datetime.now(timezone.utc).isoformat(),
             "files": copied, "meaning": "byte copies, not new endpoint observations"})
    except channels.RECORD_ERRORS as exc:
        journal.missing.append("operator-archive:" + str(exc))


def control_records(task, events):
    """Read actual confirmations and uses without a key or an authorization decision."""
    result = {"mode": "controlled-local", "confirmation": None, "uses": [], "findings": [],
              "signature_verification": "NOT_REQUESTED", "meaning": "historical records only; no permission granted"}
    def issue(code, path):
        result["findings"].append({"code": code, "file": str(path.relative_to(task)),
            "zh": "授权或消费记录与原件、任务历史对不上。", "en": "Authorization or use records disagree with originals or task history."})
    try:
        path = task / "control" / "confirmation-received.json"
        actual = load_record(path)
        authority = load_record(task / "control" / "authority.json")
        result["confirmation"] = {"original": reference(path), "value": actual}
        if (actual["task_id"] != task.name or json_values.sha256_json(actual) != authority["confirmation_sha256"]
                or reference(task / "control" / "confirmed-source.json")["sha256"] != actual["source"]["sha256"]):
            issue("CONFIRMATION_RECORD_MISMATCH", path)
    except channels.RECORD_ERRORS:
        issue("CONFIRMATION_RECORD_UNAVAILABLE", task / "control")
        authority = {}
    received = []
    for path in sorted((task / "control" / "uses").glob("*/*.json")):
        try:
            use = load_record(path)
            grant = use["permission"]
            row = {"original": reference(path), "value": use}
            result["uses"].append(row)
            received.append(tuple(use[k] for k in ("permission_sha256", "operation", "attempt_id", "candidate_sha256", "use_number")))
            if (use["task_id"] != task.name or grant["task_nonce"] != authority.get("task_nonce")
                    or use["permission_sha256"] != json_values.sha256_json(grant)
                    or use["operation"] != grant["operation"] or use["use_number"] > grant["max_uses"]):
                issue("PERMISSION_USE_MISMATCH", path)
        except channels.RECORD_ERRORS:
            issue("PERMISSION_USE_UNAVAILABLE", path)
    expected = [tuple(e["data"].get(k) for k in ("permission_sha256", "operation", "attempt_id", "candidate_sha256", "use_number"))
                for e in events if e["kind"] == "PERMISSION_CONSUMED"]
    if sorted(map(repr, expected)) != sorted(map(repr, received)):
        issue("PERMISSION_USE_HISTORY_MISMATCH", task / "control" / "uses")
    return result


def operator_journal(path, identity, channel, basis):
    path = Path(path).absolute()
    return Journal.begin(path.with_name(path.name + ".handoffs"),
                         path.with_name(path.name + ".expected.json"), identity, [(channel, None)], basis=basis)


def operator_receiver(path):
    path = Path(path).absolute()
    return optional_open(path.with_name(path.name + ".expected.json"))


def _verification_scope(source, journal, findings):
    """Derive required check routes from originals, independently of writer slots."""
    basis, manifest = source["basis"], journal.manifest
    if not manifest["run_id"].startswith("attempt-"):
        return list(journal.slots.values()), source["coverage"], "PLANNED"
    try:
        records = {}
        for name in ("contract", "selection"):
            ref = basis[name]
            if reference(ref["path"]) != ref:
                raise ValueError("Verification basis is unavailable or changed: " + name)
            records[name] = load_record(Path(ref["path"]), legacy=True)
        contract, selection, request = records["contract"], records["selection"], basis["request"]
        if (json_values.sha256_json(contract) != manifest["contract_sha256"]
                or contract["id"] != manifest["object_id"]
                or request["task_id"] != manifest["task_id"] or request["attempt_id"] != manifest["run_id"]
                or request["candidate_sha256"] != manifest["version"]
                or request["contract_sha256"] != manifest["contract_sha256"]
                or request["tools_sha256"] != selection["sha256"]
                or json_values.sha256_json(selection["identity"]) != selection["sha256"]):
            raise ValueError("Verification basis does not match this attempt")
        required = [channels.transfer(name, name) for name in ("requirements", "verdict_report", "original")]
        for check in contract["checks"]:
            if check["adapter"].get("protocol") == exchange.PROTOCOL:
                required.extend(channels.transfer(name + "/" + check["id"], name, check_id=check["id"])
                                for name in ("check_request", "checker_findings"))
        wanted = {slot["transfer_id"]: slot for slot in required}
        for key, slot in wanted.items():
            if key not in journal.slots:
                findings.append({"code": "PLAN_OMISSION", "transfer_id": key})
            elif journal.slots[key] != slot:
                findings.append({"code": "PLAN_ROUTE_MISMATCH", "transfer_id": key})
        for key in journal.slots.keys() - wanted.keys():
            findings.append({"code": "PLAN_EXTRA", "transfer_id": key})
        coverage = catalog((r["channel"] for r in required), external_applicable=True)
        if coverage != source["coverage"]:
            findings.append({"code": "COVERAGE_MISMATCH"})
        return required + [slot for key, slot in journal.slots.items() if key not in wanted], coverage, "PLANNED"
    except channels.RECORD_ERRORS as exc:
        findings.append({"code": "UNKNOWN_SCOPE", "error": str(exc)})
        coverage = [{**row, "applicability": "UNKNOWN"} for row in source["coverage"]]
        return list(journal.slots.values()), coverage, "UNKNOWN"


def _adoption_matches(value, slot, manifest):
    """Compare C17's claimed use to the actual observation and M report, without rejudging."""
    if value["stage"] != "adopted" or slot["channel"] != "checker_findings":
        return True
    reports = [Path(ref["path"]) for ref in value["originals"] if Path(ref["path"]).name == "acceptance-report.json"]
    if len(reports) != 1:
        return False
    report_path, = reports
    attempt = report_path.parent.parent
    request = load_record(attempt / "request.json", legacy=True)
    if any(request[key] != manifest[target] for key, target in (
            ("task_id", "task_id"), ("attempt_id", "run_id"),
            ("contract_sha256", "contract_sha256"), ("candidate_sha256", "version"))):
        return False
    observation = load_record(attempt / "observations.json", legacy=True)[slot["check_id"]]
    report = load_record(report_path, legacy=True)
    payload = value["payload"]
    return (json_values.sha256_json(payload["observation"]) == json_values.sha256_json(observation)
            and sorted(payload["qualified_fact_names"]) == sorted(k for k, valid in observation["fact_validity"].items() if valid is True)
            and json_values.sha256_json(payload["rule_results"]) == json_values.sha256_json(report["rule_results"]))


def review(expected):
    """Read independently saved scope first. Never construct it from endpoint records."""
    try:
        source = load_record(Path(expected))
        journal = Journal.open(expected)
    except channels.RECORD_ERRORS as exc:
        return {"scope": "UNKNOWN", "findings": [{"code": "UNKNOWN_SCOPE", "error": str(exc)}], "stages": []}
    manifest = journal.manifest
    findings = []
    review_slots, coverage, scope_status = _verification_scope(source, journal, findings)
    try:
        wire = channels.review_channels(journal.root / "wire", pins=[manifest["sha256"]])
        findings.extend(wire["findings"])
    except channels.RECORD_ERRORS as exc:
        findings.append({"code": "WIRE_UNAVAILABLE", "error": str(exc)})
    # Read the real records, not a summary generated by the writer.
    messages = []
    for path in sorted((journal.root / "wire").glob("*/*/record.json")):
        try:
            message = exchange.load(path)
            messages.append((path, message))
        except channels.RECORD_ERRORS:
            findings.append({"code": "UNREADABLE_ENDPOINT", "file": str(path)})
    staged = []
    references = []
    for path in sorted((journal.root / "references").glob("*.json")):
        try:
            value = load_record(path)
            if value["schema_version"] != "yanji-handoff-reference/1":
                raise ValueError("Invalid reference record")
            for ref in value["originals"]:
                if reference(ref["path"]) != ref:
                    findings.append({"code": "ORIGINAL_CHANGED", "file": ref["path"]})
            references.append(value)
        except channels.RECORD_ERRORS:
            findings.append({"code": "ORIGINAL_UNAVAILABLE", "file": str(path)})
    for path in sorted((journal.root / "uses").glob("*.json")):
        try:
            value = load_record(path)
            if (value["schema_version"] != "yanji-handoff-use/1" or value["stage"] not in {"read", "adopted"}
                    or value["plan_sha256"] != manifest["sha256"]
                    or any(value[k] != manifest[k] for k in SCOPE)):
                raise ValueError("wrong use record")
            slot = journal.slots[value["transfer_id"]]
            if value["source"] != exchange.ROUTES[slot["channel"]][1]:
                raise ValueError("Wrong use owner")
            for ref in value["originals"]:
                if reference(ref["path"]) != ref:
                    findings.append({"code": "ORIGINAL_CHANGED", "file": ref["path"]})
            if not _adoption_matches(value, slot, manifest):
                findings.append({"code": "ADOPTION_MISMATCH", "file": str(path), "transfer_id": value["transfer_id"]})
            staged.append(value)
        except channels.RECORD_ERRORS:
            findings.append({"code": "INVALID_USE", "file": str(path)})
    rows = []
    for slot in review_slots:
        identifier = slot["transfer_id"]
        endpoints = [(p, m) for p, m in messages if m["event"].startswith("channel_")
                     and m["event"] not in {"channel_plan", "channel_host_plan"}
                     and m["data"].get("transfer_id") == identifier
                     and m["data"].get("plan_sha256") == manifest["sha256"]
                     and all(m[k] == manifest[k] for k in SCOPE)]
        row = {"id": CHANNEL_IDS[slot["channel"]], "channel": slot["channel"], "transfer_id": identifier,
               "plan_sha256": manifest["sha256"], "records": [str(p) for p, _ in endpoints],
               "values": [{"stage": m["event"].removeprefix("channel_"), "source": m["source"],
                           "value": m["data"]["payload"].get("value", m["data"]["payload"])} for _, m in endpoints]}
        human = exchange.ROUTES[slot["channel"]][1] == "operator"
        for side in ("sent", "available" if human else "received"):
            copies = [m for _, m in endpoints if m["event"] == "channel_" + side]
            row[side] = "RECORDED" if len(copies) == 1 else "MISSING" if not copies else "DUPLICATE"
            if len(copies) != 1:
                findings.append({"code": row[side] + "_" + side.upper(), "transfer_id": identifier})
        for side in ("read", "adopted"):
            uses = [v for v in staged if v["transfer_id"] == identifier and v["stage"] == side]
            row[side] = "RECORDED" if uses else "UNKNOWN"
            row[side + "_records"] = uses
        rows.append(row)
    descriptions = {
        "PLAN_OMISSION": ("应查清单漏掉了原合同要求的交接。", "The plan omits a handoff required by the original contract."),
        "PLAN_EXTRA": ("清单包含本轮合同和配置未要求的交接。", "The plan includes a handoff not required by this contract and configuration."),
        "PLAN_ROUTE_MISMATCH": ("清单中的交接坐标与原合同不符。", "The planned handoff coordinates disagree with the original contract."),
        "COVERAGE_MISMATCH": ("清单标记的适用范围与原件不符。", "The plan's applicability disagrees with the originals."),
        "UNKNOWN_SCOPE": ("无法从原始合同和配置确定完整应查范围。", "The original contract and configuration cannot establish the full review scope."),
        "ADOPTION_MISMATCH": ("采用记录与本轮观察或 M 原判内容不符。", "The adoption record disagrees with this attempt's observation or M report."),
    }
    for finding in findings:
        if finding["code"] in descriptions:
            finding["zh"], finding["en"] = descriptions[finding["code"]]
    return {"scope": scope_status, "expected": reference(expected), "coverage": coverage,
            "stages": rows, "references": references, "findings": findings, "limits": ["same-local-account", "hashes-not-identity",
                     "no-external-anchor-does-not-detect-all-rewrites", "report-only"]}


def render_review(report, language="zh"):
    """Both languages carry the exact same machine facts, including unknown stages."""
    labels = {"zh": ("交接核对", "记录", "问题"), "en": ("Handoff review", "Records", "Findings")}[language]
    return (labels[0] + "\n" + labels[1] + "\n" + json_values.dumps(report["stages"], ensure_ascii=False, indent=2)
            + "\n" + labels[2] + "\n" + json_values.dumps(report["findings"], ensure_ascii=False, indent=2))


def plan_readbacks(store, task_id, output, destinations):
    """Select existing delivery requests before the observer reads any target."""
    task = checked_path(Path(store) / task_id)
    targets = {str(checked_path(Path(p), exists=False)) for p in destinations}
    result = {}
    for path in sorted((task / "deliveries").glob("*/request.json")):
        request = load_record(path, legacy=True)
        if request["destination"] not in targets or request["task_id"] != task_id:
            continue
        attempt = task / "attempts" / request["attempt_id"]
        actual = load_record(attempt / "request.json", legacy=True)
        contract = load_record(attempt / "contract.json", legacy=True)
        identifier = request["delivery_id"]
        readback_id = "readback-" + uuid.uuid4().hex
        result[identifier] = Journal.begin(Path(output) / identifier / "handoffs",
            Path(output) / identifier / "expected.json",
            scope(task_id, contract, readback_id, actual["candidate_sha256"]), [("readback", None)], delivery_id=identifier,
            basis={"operation": "explicit-readback", "delivery_request": reference(path),
                   "destination": request["destination"], "readback_id": readback_id})
    return result
