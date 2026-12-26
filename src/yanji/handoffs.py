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
    # Operation originals and committed history are independent of the optional
    # plan writer. A failed plan plus failed plan-reference event cannot erase a run.
    controlled = (task / 'control').exists() or any(
        event.get('kind') == '_STATE_COMMITTED' and
        (event.get('data', {}).get('state', {}).get('control_required') or
         event.get('data', {}).get('state', {}).get('control_authority')) for event in events)
    if controlled:
        run_ids = set()
        for event in events:
            data = event.get('data', {})
            if event.get('kind') == '_STATE_COMMITTED':
                state = data.get('state', {})
                run_ids.update(r for r in state.get('attempts', []) if isinstance(r, str))
                for item in state.get('deliveries', []):
                    if isinstance(item, dict) and isinstance(item.get('delivery_id'), str):
                        run_ids.add(item['delivery_id'])
            if event.get('kind') in ('DELIVERY_REQUESTED', 'DELIVERY_EXPORTED') and isinstance(data.get('delivery_id'), str):
                run_ids.add(data['delivery_id'])
        for folder in ('attempts', 'deliveries', 'agent-runs'):
            for directory in (task / folder).glob('*'):
                if not directory.is_dir():
                    continue
                if folder == 'agent-runs':
                    try:
                        request = load_record(directory / 'request.json', legacy=True)
                        if request.get('event') != 'assignment':
                            continue
                    except channels.RECORD_ERRORS:
                        pass
                run_ids.add(directory.name)
        for run_id in run_ids:
            if Path(run_id).name == run_id:
                files.setdefault(run_id + '.json', task / 'expected' / (run_id + '.json'))
    for item in declared:
        name = Path(item["expected"]).name
        files.setdefault(name, task / "expected" / name)
    if not files and not controlled:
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
    use_fields = ("permission_sha256", "operation", "attempt_id", "candidate_sha256", "use_number", "delivery_id")
    received = []
    for path in sorted((task / "control" / "uses").glob("*/*.json")):
        try:
            use = load_record(path)
            grant = use["permission"]
            received.append(tuple(use.get(k) for k in use_fields))
            result["uses"].append({"original": reference(path), "value": use})
            if (use["task_id"] != task.name or grant["task_nonce"] != authority.get("task_nonce")
                    or use["permission_sha256"] != json_values.sha256_json(grant)
                    or use["operation"] != grant["operation"] or use["use_number"] > grant["max_uses"]):
                issue("PERMISSION_USE_MISMATCH", path)
            if (grant['version_scope']['kind']=='exact'
                    and use['candidate_sha256']!=grant['version_scope']['candidate_sha256']):
                issue('PERMISSION_VERSION_MISMATCH',path)
        except channels.RECORD_ERRORS:
            issue("PERMISSION_USE_UNAVAILABLE", path)
    expected = [tuple(e["data"].get(k) for k in use_fields)
                for e in events if e["kind"] == "PERMISSION_CONSUMED"]
    if sorted(map(repr, expected)) != sorted(map(repr, received)):
        issue("PERMISSION_USE_HISTORY_MISMATCH", task / "control" / "uses")
    # Read publication from each available source. An absent outcome copy
    # cannot erase a task's committed delivery from permission review.
    publications = {}
    for event in events:
        data = event['data']
        if event['kind'] == '_STATE_COMMITTED':
            rows = data.get('state', {}).get('deliveries', [])
        elif event['kind'] == 'DELIVERY_EXPORTED':
            rows = [data]
        else:
            continue
        for row in rows if isinstance(rows, list) else ():
            if isinstance(row, dict) and isinstance(row.get('delivery_id'), str):
                publications[row['delivery_id']] = row

    def check_publication(identifier, published, path):
        uses = [r['value'] for r in result['uses'] if r['value'].get('operation') == 'deliver']
        matches = [u for u in uses if u.get('delivery_id') == identifier]
        if not matches and identifier not in publications:
            # Unversioned historical records did not retain a delivery ID.
            matches = [u for u in uses if 'delivery_id' not in u
                       and u.get('attempt_id') == published['attempt_id']
                       and u.get('destination') == published['destination']]
        if len(matches) != 1:
            issue('DELIVERY_PERMISSION_UNBOUND', path)
            return
        use, = matches
        grant = use['permission']
        if (published['candidate_sha256'] != use['candidate_sha256']
                or published['candidate_sha256'] != grant['version_scope']['candidate_sha256']
                or published['contract_sha256'] != grant['contract_sha256']
                or published['attempt_id'] != use['attempt_id']
                or published['attempt_id'] != grant['run_scope']['attempt_id']
                or published['destination'] != use['destination']
                or published['destination'] != grant['destination']):
            issue('DELIVERY_PERMISSION_MISMATCH', path)

    for identifier, published in publications.items():
        try:
            check_publication(identifier, published, task / 'events')
        except channels.RECORD_ERRORS:
            issue('DELIVERY_PERMISSION_UNAVAILABLE', task / 'events')
    for path in sorted((task/'deliveries').glob('*/outcome.json')):
        try:
            outcome=load_record(path,legacy=True)
            if outcome.get('published') is not True:
                continue
            request=load_record(path.parent/'request.json',legacy=True)
            check_publication(path.parent.name, {**request, 'candidate_sha256': outcome['candidate_sha256']}, path)
        except channels.RECORD_ERRORS:
            issue('DELIVERY_PERMISSION_UNAVAILABLE',path)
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
    manifest = journal.manifest
    if not manifest["run_id"].startswith("attempt-"):
        return _other_scope(source, journal, findings)
    try:
        basis = source['basis']
        records = {}
        for name in ("contract", "selection"):
            ref = basis[name]
            if reference(ref["path"]) != ref:
                raise ValueError("Verification basis is unavailable or changed: " + name)
            records[name] = load_record(Path(ref["path"]), legacy=True)
        contract, selection, request = records["contract"], records["selection"], basis["request"]
        if journal.expected.parent.name == "expected":
            attempt = journal.expected.parent.parent / "attempts" / manifest["run_id"]
            if (any(Path(basis[name]["path"]) != attempt / (name + ".json") for name in records)
                    or json_values.sha256_json(request) != json_values.sha256_json(
                        load_record(attempt / "request.json", legacy=True))):
                raise ValueError("The plan points outside its original attempt or changes its request")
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
        coverage = [{**row, "applicability": "UNKNOWN"} for row in catalog()]
        return list(journal.slots.values()), coverage, "UNKNOWN"


def _other_scope(source, journal, findings):
    """Read the operation's original; the writer's slots cannot define coverage."""
    manifest = journal.manifest
    run_id = manifest['run_id']
    task = journal.expected.parent.parent
    try:
        if run_id.startswith('delivery-'):
            request = load_record(task / 'deliveries' / run_id / 'request.json', legacy=True)
            if (request['delivery_id'] != run_id or request['task_id'] != manifest['task_id']
                    or request['contract_sha256'] != manifest['contract_sha256']):
                raise ValueError('Delivery scope differs from its actual request')
            required = [channels.transfer(name, name, delivery_id=run_id) for name in ('verdict', 'delivery')]
            external = False
        elif run_id.startswith('agent-'):
            request = exchange.load(task / 'agent-runs' / run_id / 'request.json', event='assignment')
            if any(request[k] != manifest[k] for k in SCOPE):
                raise ValueError('Assignment scope differs from its actual input')
            required = [channels.transfer(name, name, call_id=run_id if name in {'assignment','claim'} else None)
                        for name in ('assignment', 'claim', 'agent_report')]
            external = True
        else:
            # Standalone operator/report plans have no enclosing task directory.
            # Their retained operation basis specifies the direction, not its slots.
            basis = source['basis']
            operation = basis.get('operation')
            names = {'confirm_contract': ('confirmation',), 'verify': ('execution_permission',),
                     'agent_work': ('execution_permission',), 'deliver': ('delivery_permission',),
                     'local-user-input': ('intent',), 'preview': ('draft_preview',),
                     'publish-base-review': ('differences',), 'explicit-readback': ('readback',),
                     'explain': ('verdict_explanation','difference_explanation','differences','explanation')}.get(operation)
            if names is None:
                if journal.expected.parent.name != 'expected':
                    # A caller-selected standalone protocol probe does not claim
                    # to cover a task lifecycle. Keep that old interface, with
                    # an explicit scope distinct from independently derived work.
                    return list(journal.slots.values()), source['coverage'], 'SELECTED_PLAN'
                raise ValueError('No independent operation basis')
            required = [channels.transfer(name, name,
                call_id=run_id if name == 'execution_permission' else None,
                delivery_id=(basis.get('delivery_id') or run_id) if name in {'delivery_permission','readback'} else None)
                for name in names]
            # Readback's delivery identity is taken from the actual request.
            if operation == 'explicit-readback':
                ref = basis['delivery_request']
                if reference(ref['path']) != ref:
                    raise ValueError('Readback source unavailable')
                request = load_record(Path(ref['path']), legacy=True)
                required = [channels.transfer('readback','readback',delivery_id=request['delivery_id'])]
            external = False
        wanted = {slot['transfer_id']:slot for slot in required}
        for key, slot in wanted.items():
            if key not in journal.slots:
                findings.append(dict(code='PLAN_OMISSION',transfer_id=key))
            elif slot != journal.slots[key]:
                findings.append(dict(code='PLAN_ROUTE_MISMATCH',transfer_id=key))
        for key in journal.slots.keys() - wanted.keys():
            findings.append(dict(code='PLAN_EXTRA',transfer_id=key))
        coverage = catalog((s['channel'] for s in required), external_applicable=external)
        if coverage != source.get('coverage'):
            findings.append(dict(code='COVERAGE_MISMATCH'))
        return required, coverage, 'PLANNED'
    except channels.RECORD_ERRORS as exc:
        findings.append(dict(code='UNKNOWN_SCOPE',error=str(exc)))
        return list(journal.slots.values()), [{**r,'applicability':'UNKNOWN'} for r in catalog()], 'UNKNOWN'


def _use_matches(value, slot, journal):
    """Check retained inputs at their own boundary. A read never implies adoption."""
    manifest = journal.manifest
    refs = [Path(ref["path"]) for ref in value["originals"]]
    channel, payload = slot["channel"], value["payload"]
    adopted = value["stage"] == "adopted"
    def same(a, b):
        return json_values.sha256_json(a) == json_values.sha256_json(b)

    task = journal.expected.parent.parent if journal.expected.parent.name == "expected" else None
    if channel in {"confirmation", "execution_permission", "delivery_permission", "claim", "verdict"}:
        if len(refs) != 1:
            return False
        original = load_record(refs[0], legacy=True)
        if channel == "verdict":
            if (task and refs[0] != task / "deliveries" / manifest["run_id"] / "received.json"):
                return False
            fields = ("m_verdict", "delivery_eligible") if adopted else (
                "m_verdict", "delivery_eligible", "execution_status", "reasons", "request")
            return (original["delivery_id"] == manifest["run_id"] and original["task_id"] == manifest["task_id"]
                    and original["contract_sha256"] == manifest["contract_sha256"]
                    and all(same(payload.get(k), original.get(k)) for k in fields)
                    and (payload.get("candidate") or {}).get("sha256") == original["candidate_sha256"])
        if channel == "claim":
            if task and refs[0] != task / "agent-runs" / manifest["run_id"] / "response.json":
                return False
            return same(payload, {"dispatch_action": original["data"]["action"], "response": original}
                        if adopted else original)
        if channel == "confirmation" and adopted:
            return same(payload, {"confirmation": original, "contract_sha256": manifest["contract_sha256"]})
        return same(payload, original)
    if channel not in {"requirements", "checker_findings"}:
        return True
    if not adopted:
        if not refs:
            return True  # A standalone stage probe may have only the wire records.
        original = load_record(refs[0], legacy=True)
        return len(refs) == 1 and same(payload, {"contract": original} if channel == "requirements" else original)
    if len(refs) != 1 or refs[0].name != "acceptance-report.json":
        return False
    report_path, = refs
    attempt = report_path.parent.parent
    if task and report_path != task / "attempts" / manifest["run_id"] / "acceptance" / "acceptance-report.json":
        return False
    request = load_record(attempt / "request.json", legacy=True)
    if any(request[key] != manifest[target] for key, target in (
            ("task_id", "task_id"), ("attempt_id", "run_id"),
            ("contract_sha256", "contract_sha256"), ("candidate_sha256", "version"))):
        return False
    if channel == "requirements":
        contract = load_record(attempt / "contract.json", legacy=True)
        plan = load_record(attempt / "acceptance/sealed-acceptance-plan.json", legacy=True)
        return same(payload, {"contract": contract, "plan": plan})
    observation = load_record(attempt / "observations.json", legacy=True)[slot["check_id"]]
    report = load_record(report_path, legacy=True)
    return (same(payload["observation"], observation)
            and sorted(payload["qualified_fact_names"]) == sorted(k for k, valid in observation["fact_validity"].items() if valid is True)
            and same(payload["rule_results"], report["rule_results"]))


def review(expected):
    """A damaged optional record is an unknown scope, never an empty clean result."""
    try:
        return _review(expected)
    except (*channels.RECORD_ERRORS, AttributeError, IndexError) as exc:
        return {'scope':'UNKNOWN', 'stages':[], 'findings':[dict(
            code='UNKNOWN_SCOPE', file=str(expected), error=f'{type(exc).__name__}: {exc}') ]}


def _review(expected):
    """Read independently saved scope first. Never construct it from endpoint records."""
    try:
        expected = checked_path(Path(expected))
        source = load_record(expected)
        journal = Journal.open(expected)
    except channels.RECORD_ERRORS as exc:
        return {"scope": "UNKNOWN", "findings": [{"code": "UNKNOWN_SCOPE", "error": str(exc)}], "stages": []}
    manifest = journal.manifest
    findings = []
    if journal.expected.parent.name == 'expected' and journal.expected.stem != manifest['run_id']:
        return {'scope':'UNKNOWN', 'stages':[], 'findings':[dict(
            code='UNKNOWN_SCOPE', error='Manifest run differs from its actual task record location')]}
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
            if not _use_matches(value, slot, journal):
                code = "ADOPTION_MISMATCH" if value["stage"] == "adopted" else "READ_MISMATCH"
                findings.append({"code": code, "file": str(path), "transfer_id": value["transfer_id"]})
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
            # Re-reading a grant is legitimate; submitting the same immutable
            # use record twice is still duplication, including identical time.
            duplicate = len({json_values.sha256_json(v) for v in uses}) != len(uses)
            if side == 'adopted' and slot['channel'] in {'requirements', 'checker_findings', 'claim', 'verdict'}:
                duplicate = len(uses) > 1
            row[side] = 'DUPLICATE' if duplicate else "RECORDED" if uses else "UNKNOWN"
            if duplicate:
                findings.append({'code': 'DUPLICATE_' + side.upper(), 'transfer_id': identifier})
            row[side + "_records"] = uses
        rows.append(row)
    descriptions = {
        "PLAN_OMISSION": ("应查清单漏掉了原合同要求的交接。", "The plan omits a handoff required by the original contract."),
        "PLAN_EXTRA": ("清单包含本轮合同和配置未要求的交接。", "The plan includes a handoff not required by this contract and configuration."),
        "PLAN_ROUTE_MISMATCH": ("清单中的交接坐标与原合同不符。", "The planned handoff coordinates disagree with the original contract."),
        "COVERAGE_MISMATCH": ("清单标记的适用范围与原件不符。", "The plan's applicability disagrees with the originals."),
        "UNKNOWN_SCOPE": ("无法从原始合同和配置确定完整应查范围。", "The original contract and configuration cannot establish the full review scope."),
        "ADOPTION_MISMATCH": ("采用记录与本次交接的原件不符。", "The adopted value disagrees with this handoff's original records."),
        "READ_MISMATCH": ("读取记录与本次交接的原件不符。", "The read value disagrees with this handoff's original records."),
    }
    for finding in findings:
        if finding["code"] in descriptions:
            finding["zh"], finding["en"] = descriptions[finding["code"]]
    return {"scope": scope_status, "expected": reference(expected), "coverage": coverage,
            "stages": rows, "references": references, "findings": findings, "limits": ["same-local-account", "hashes-not-identity",
                     "no-external-anchor-does-not-detect-all-rewrites", "report-only"] +
                     (['selected-plan-only-no-task-coverage'] if scope_status=='SELECTED_PLAN' else [])}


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
        try:
            request = load_record(path, legacy=True)
            if not isinstance(request.get('destination'), str) or request.get('task_id') != task_id:
                continue
        except channels.RECORD_ERRORS:
            # review_delivery reports the damaged original. It cannot stop
            # other destinations or publication of those very findings.
            continue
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
