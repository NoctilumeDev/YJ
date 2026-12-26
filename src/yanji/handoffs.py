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
from .artifacts import checked_path, staging_path
from .record_io import load_record, write_record as write_json
from .recording import scope


# Contract IDs are independent of dictionary order. Endpoint roles have one
# source of truth: exchange.HANDOFF_ROUTES, also used by endpoint validation.
CHANNEL_IDS = dict(zip((
    "intent", "draft_preview", "confirmation", "execution_permission", "delivery_permission",
    "requirements", "assignment", "tool_request", "dispatch", "tool_result", "tool_reply",
    "tool_history", "execution", "business_evidence", "claim", "check_request", "checker_findings",
    "verdict", "delivery", "readback", "original", "verdict_report", "differences", "agent_report",
    "verdict_explanation", "difference_explanation", "explanation"),
    (f"C{i:02d}" for i in range(1, 28))))
REVIEW_IDS = {name: name.upper() for name in exchange.REVIEW_ROUTES}
EXTERNAL = frozenset({"tool_request", "dispatch", "tool_result", "tool_reply", "tool_history",
                      "execution", "business_evidence"})
SCOPE = ("task_id", "object_id", "version", "contract_sha256", "run_id")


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


def catalog(active=(), *, external_applicable=False, local_only=()):
    """A stage's applicability is declared from its operation, not its output."""
    active = set(active)
    if active - exchange.HANDOFF_ROUTES.keys():
        raise ValueError("Unknown channel")
    return [{"id": CHANNEL_IDS.get(name, REVIEW_IDS.get(name)), "channel": name, "sender": roles[0], "recipient": roles[1],
             "applicability": ("APPLICABLE" if name in active or name in EXTERNAL and external_applicable
                               else "NOT_APPLICABLE"),
             "integration": ("NOT_INTEGRATED" if name in EXTERNAL else "HOST_ONLY" if name in local_only else
                             "LOCAL" if name in active else "NOT_USED"),
             "external_recipient": "NOT_INTEGRATED" if name == "execution_permission" else None,
             "production_integration": "NOT_VERIFIED" if name in EXTERNAL else "LOCAL_ONLY"}
            for name, roles in exchange.HANDOFF_ROUTES.items()
            if name in CHANNEL_IDS or name in active]


def _peer_mode(config, root, expected, wire=None):
    """Message support and independent recording are distinct capabilities.

    A declared recorder remains responsible even when it is silent. For older
    public adapters, reconstruct the supported peer inputs at dispatch.
    A chosen directory is not itself evidence that a process received it.
    """
    if not config:
        return "unknown"
    if config.get("protocol") != exchange.PROTOCOL:
        return "host_only"
    if "peer_recording" in config:
        return config["peer_recording"]
    # Legacy command adapters have no separate capability field. Check the
    # actual supported recording coordinates passed to this public process.
    # Keep both host observations and mark undeclared coverage unknown.
    from .processes import expand_argv
    address = Path(wire) if wire is not None else root / "wire"
    bindings = {"handoff_plan": str(expected.absolute()), "handoff_wire": str(address.absolute())}
    arguments = expand_argv(config["argv"], bindings)
    if any(value in arg for value in bindings.values() for arg in arguments):
        return "independent"
    return "unknown"


def verification(task, expected, attempt, request, contract, selected):
    """Select a wire location once, retaining the same obligations."""
    root = task / "communication" / attempt.name
    checks = contract["checks"]
    routes = [("requirements", None), ("verdict_report", None), ("original", None)]
    local_only = set()
    for check in checks:
        key = check["id"]
        if check["adapter"]["kind"] == "command":
            for name in ("check_request", "checker_findings"):
                routes.append((name, key))
                if _peer_mode(check["adapter"], root, expected, selected) != "independent":
                    local_only.add((name, key))
        for option, stage in (("qualification", "m1"), ("output", "m2")):
            if check.get("review", {}).get(option):
                routes.extend([(stage + "_input", key), (stage + "_report", key)])
    basis = {"request": request, "contract": optional_reference(attempt / "contract.json"),
                                "selection": optional_reference(attempt / "selection.json")}
    return Journal.begin(root, expected,
        scope(request["task_id"], contract, attempt.name, request["candidate_sha256"]), routes,
        basis=basis, external_applicable=True, wire=selected, local_only=local_only)


class Journal:
    def __init__(self, root, expected, manifest, *, wire=None):
        self.root, self.expected = Path(root), Path(expected) if expected is not None else None
        self.wire = Path(wire) if wire is not None else self.root / "wire"
        self.manifest = manifest
        self.missing = []
        self.slots = {row["transfer_id"]: row for row in manifest["data"]["transfers"]}
        self.checks = [r["check_id"] for r in self.slots.values() if r["channel"] == "check_request"]
        self.pending = {side + "/" + key for key in self.checks if key for side in ("sent", "received")}

    @classmethod
    def begin(cls, root, expected, identity, routes, *, basis, external_applicable=False, delivery_id=None,
              wire=None, local_only=()):
        """Freeze the denominator before the corresponding component action.

        expected is outside the endpoint journal. Deleting both endpoint copies
        and their wire manifest therefore cannot erase this denominator.
        """
        if ("agent_configuration" in basis
                and _peer_mode(basis["agent_configuration"], root, expected) != "independent"):
            local_only = set(routes)
        slots = [channels.transfer(name if key is None else name + "/" + key, name,
                    check_id=key if name in {"check_request", "checker_findings"} | exchange.REVIEW_ROUTES.keys() else None,
                    required={"peer": "NOT_INTEGRATED"} if (name, key) in local_only else {},
                    call_id=identity["run_id"] if name in {"execution_permission", "assignment", "claim"} else None,
                    delivery_id=(delivery_id or identity["run_id"]) if name in {"verdict", "delivery", "readback", "delivery_permission"} else None)
                 for name, key in routes]
        manifest = channels.plan(**identity, transfers=slots, by_host=True, protocol=exchange.HANDOFF_PROTOCOL)
        journal = cls(root, expected, manifest, wire=wire)
        journal.missing.extend("basis:" + key + ":" + value["error"] for key, value in basis.items()
                               if isinstance(value, dict) and value.get("reference_status") == "UNAVAILABLE")
        record = {"schema_version": "yanji-expected-handoffs/1", "basis": basis,
                  "manifest": manifest, "wire_root": str(Path(root).absolute()),
                  "coverage": catalog((r["channel"] for r in slots), external_applicable=external_applicable,
                                      local_only={name for name, _ in local_only})}
        if wire is not None:
            record["selected_wire"] = str(journal.wire.absolute())
        # Failure leaves scope unknown and is reported; it cannot gate business execution.
        try:
            if expected is not None:
                write_json(Path(expected), record)
        except channels.RECORD_ERRORS as exc:
            journal.missing.append("expected:" + str(exc))
        try:
            channels.record(journal.wire, manifest)
        except channels.RECORD_ERRORS as exc:
            journal.pending.add("plan")
            journal.missing.append("wire-plan:" + str(exc))
        return journal

    @classmethod
    def open(cls, expected):
        record = load_record(Path(expected))
        if record["schema_version"] != "yanji-expected-handoffs/1":
            raise ValueError("Unsupported expected-handoff record")
        exchange.validate(record["manifest"], event="channel_host_plan")
        return cls(record["wire_root"], expected, record["manifest"], wire=record.get("selected_wire"))

    def _use(self, identity, slot, side, payload, refs):
        return {"schema_version": "yanji-handoff-use/1", **identity,
                  "plan_sha256": self.manifest["sha256"], "transfer_id": slot["transfer_id"],
                  "source": exchange.HANDOFF_ROUTES[slot["channel"]][1], "stage": side,
                  "recorded_at": datetime.now(timezone.utc).isoformat(),
                  "payload": payload, "originals": refs}

    def emit(self, side, channel, payload, *, key=None, originals=(), read_input=False):
        """Called by the owning component with its real input/output at that point."""
        try:
            if self.expected is None and (side in {"read", "adopted"} or
                                          channel not in {"check_request", "checker_findings"}):
                return False
            slot = self.slots[channel if key is None else channel + "/" + key]
            identity = {k: self.manifest[k] for k in SCOPE}
            refs = [reference(p) for p in originals]
            if side in {"read", "adopted"}:
                if exchange.HANDOFF_ROUTES[channel][1] == "operator":
                    raise ValueError("A human inbox cannot assert human reading or adoption")
                record = self._use(identity, slot, side, payload, refs)
                write_json(self.root / "uses" / (uuid.uuid4().hex + ".json"), record)
            else:
                protocol = self.manifest["schema_version"]
                # v1 process metadata can include a decimal duration. Preserve
                # its JSON spelling before applying the exact journal digest.
                body = ({"value": json_values.loads(json_values.dumps(payload))}
                        if protocol == exchange.HANDOFF_PROTOCOL else {"message": payload})
                if channels.host_only(slot):
                    body["peer"] = "NOT_INTEGRATED"
                message = channels.endpoint(side, **identity, route=slot,
                    plan_sha256=self.manifest["sha256"], payload=body, protocol=protocol)
                recorded = channels.record(self.wire, message)
                if read_input and side == "received" and channel == "check_request":
                    # A wire-only checker has no access to the host use journal.
                    # Store its own parsed input with that receipt, never at the sender.
                    write_json(recorded.with_name("read.json"), self._use(identity, slot, "read", payload, refs))
                if refs:
                    write_json(self.root / "references" / (uuid.uuid4().hex + ".json"),
                               {"schema_version": "yanji-handoff-reference/1", "message_sha256": message["sha256"],
                                "originals": refs})
            return True
        except channels.RECORD_ERRORS as exc:
            self.missing.append(channel + "/" + side + ":" + str(exc))
            return False

    def capture(self, side, check, message):
        if self.emit(side, "check_request" if side == "sent" else "checker_findings", message, key=check):
            self.pending.discard(side + "/" + check)

    def summary(self):
        return {"plan_sha256": self.manifest["sha256"], "missing": sorted(self.pending),
                "scope": "host-ends-only", "checks": self.checks}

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

    def available(self, channel, payload, *, key=None, originals=()):
        """Publish to an inbox. This creates no read receipt or authorization."""
        self.emit("sent", channel, payload, key=key, originals=originals)
        self.emit("available", channel, payload, key=key, originals=originals)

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
    # Enumerate from the action owners. A failed writer or a missing event
    # cannot erase an already started operation, even for a local contract.
    run_ids = set()
    for event in events:
        data = event.get("data", {})
        if event.get("kind") == "_STATE_COMMITTED":
            state = data.get("state", {})
            run_ids.update(a for a in state.get("attempts", []) if isinstance(a, str))
            for item in state.get("deliveries", []):
                if isinstance(item, dict) and isinstance(item.get("delivery_id"), str):
                    run_ids.add(item["delivery_id"])
        if event.get("kind") in ("DELIVERY_PLANNED", "DELIVERY_EXPORTED") and isinstance(data.get("delivery_id"), str):
            run_ids.add(data["delivery_id"])
    for area in ("attempts", "deliveries", "agent-runs"):
        for folder in (task / area).glob("*"):
            if not folder.is_dir():
                continue
            if area == "agent-runs":
                try:
                    request = load_record(folder / "request.json", legacy=True)
                    if request.get("event") != "assignment":
                        continue
                except channels.RECORD_ERRORS:
                    pass
            run_ids.add(folder.name)
    for run in run_ids:
        if Path(run).name == run:
            files.setdefault(run + ".json", task / "expected" / (run + ".json"))
    for item in declared:
        name = Path(item["expected"]).name
        files.setdefault(name, task / "expected" / name)
    if not files and not declared:
        return
    reports = []
    for name, path in sorted(files.items()):
        value = review(path)
        value["run_id"] = path.stem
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
    if "control_records" in report:
        from .handoff_review import operator_copies
        for finding in operator_copies(task, report["control_records"], reference):
            report["findings"].append({**finding, "task_id": report["task_id"],
                "zh": "确认或许可的交接副本与正式使用记录无法对应。",
                "en": "An archived confirmation or permission cannot be matched to its actual uses."})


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
    """Compatibility for callers of the original public reader."""
    from .authorization_review import control_records as review_control
    return review_control(task, events)


def operator_journal(path, identity, channel, basis):
    path = Path(path).absolute()
    return Journal.begin(path.with_name(path.name + ".handoffs"),
                         path.with_name(path.name + ".expected.json"), identity, [(channel, None)], basis=basis)


def operator_receiver(path):
    path = Path(path).absolute()
    return optional_open(path.with_name(path.name + ".expected.json"))


def _planned(source, journal, required, external, findings):
    """Compare every operation's original requirements with its recorded plan."""
    wanted = {slot["transfer_id"]: slot for slot in required}
    for key, slot in wanted.items():
        if key not in journal.slots:
            findings.append({"code": "PLAN_OMISSION", "transfer_id": key})
        elif journal.slots[key] != slot:
            findings.append({"code": "PLAN_ROUTE_MISMATCH", "transfer_id": key})
    for key in journal.slots.keys() - wanted.keys():
        findings.append({"code": "PLAN_EXTRA", "transfer_id": key})
    coverage = catalog((r["channel"] for r in required), external_applicable=external,
                       local_only={s["channel"] for s in required if channels.host_only(s)})
    if coverage != source.get("coverage"):
        findings.append({"code": "COVERAGE_MISMATCH"})
    return required + [s for key, s in journal.slots.items() if key not in wanted], coverage, "PLANNED"


def _frozen_contract(task, state):
    from .contract import validate_contract
    path = task / "contracts" / f'{state["revision"]:04d}.json'
    contract = validate_contract(load_record(path, legacy=True))
    if json_values.sha256_json(contract) != state["contract_sha256"]:
        raise ValueError("The selected contract differs from the committed revision")
    return contract


def _required_checks(contract, expected, wire=None):
    """The authoritative task contract supplies the denominator, even without a wire plan."""
    required = [channels.transfer(name, name) for name in ("requirements", "verdict_report", "original")]
    for check in contract["checks"]:
        key, adapter = check["id"], check["adapter"]
        if adapter["kind"] == "command":
            root = expected.parent.parent / "communication" / expected.stem
            peer = {} if _peer_mode(adapter, root, expected, wire) == "independent" else {"peer": "NOT_INTEGRATED"}
            required.extend(channels.transfer(name + "/" + key, name, check_id=key, required=peer)
                            for name in ("check_request", "checker_findings"))
        review = check.get("review", {})
        for name in exchange.REVIEW_ROUTES:
            if review.get("qualification" if name.startswith("m1_") else "output"):
                required.append(channels.transfer(name + "/" + key, name, check_id=key))
    return required


def _attempt_requirements(expected):
    from .store import inspect_history
    task = expected.parent.parent
    state = inspect_history(task).started[expected.stem]
    return _frozen_contract(task, state)


def _local_path(journal, path):
    """Read a task-owned original from this snapshot, not a previous store."""
    origin = journal.root.parent.parent
    path = Path(path)
    if journal.expected is not None and journal.expected.parent.name == "expected" and path.is_relative_to(origin):
        return journal.expected.parent.parent / path.relative_to(origin)
    return path


def _same_ref(journal, ref):
    actual = reference(_local_path(journal, ref["path"]))
    return actual["sha256"] == ref["sha256"] and set(actual) == set(ref)


def _verify_ref(journal, ref):
    target = _local_path(journal, ref["path"])
    if {**reference(target), "path": ref["path"]} != ref:
        raise ValueError("Changed handoff original")
    return target


def _verification_scope(source, journal, findings):
    """Derive required check routes from originals, independently of writer slots."""
    manifest = journal.manifest
    if not manifest["run_id"].startswith("attempt-"):
        return _other_scope(source, journal, findings)
    required = []
    try:
        if journal.expected.parent.name == "expected":
            current = _attempt_requirements(journal.expected)
            required = _required_checks(current, journal.expected, source.get("selected_wire"))
            if json_values.sha256_json(current) != manifest["contract_sha256"]:
                raise ValueError("Verification plan differs from the contract at attempt start")
        basis = source['basis']
        records = {}
        for name in ("contract", "selection"):
            ref = basis[name]
            records[name] = load_record(_verify_ref(journal, ref), legacy=True)
        contract, selection, request = records["contract"], records["selection"], basis["request"]
        if journal.expected.parent.name == "expected":
            attempt = journal.expected.parent.parent / "attempts" / manifest["run_id"]
            if (any(_local_path(journal, basis[name]["path"]) != attempt / (name + ".json") for name in records)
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
        return _planned(source, journal, required or _required_checks(contract, journal.expected, source.get("selected_wire")), True, findings)
    except channels.RECORD_ERRORS as exc:
        findings.append({"code": "UNKNOWN_SCOPE", "error": str(exc)})
        coverage = [{**row, "applicability": "UNKNOWN"} for row in catalog(s["channel"] for s in required)]
        return required or list(journal.slots.values()), coverage, "UNKNOWN"


def _other_scope(source, journal, findings):
    """Read the operation's original; the writer's slots cannot define coverage."""
    manifest = journal.manifest
    run_id = manifest['run_id']
    task = journal.expected.parent.parent
    try:
        if run_id.startswith('delivery-'):
            request = load_record(task / 'deliveries' / run_id / 'request.json', legacy=True)
            if (request['delivery_id'] != run_id or request['task_id'] != manifest['task_id']
                    or request['contract_sha256'] != manifest['contract_sha256']
                    or request["object_id"] != manifest["object_id"]
                    or json_values.sha256_json(source["basis"]["request"]) != json_values.sha256_json(request)):
                raise ValueError('Delivery scope differs from its actual request')
            required = [channels.transfer(name, name, delivery_id=run_id) for name in ('verdict', 'delivery')]
            external = False
        elif run_id.startswith('agent-'):
            request = load_record(task / 'agent-runs' / run_id / 'request.json')
            public = request.get("event") == "assignment"
            if public:
                exchange.validate(request, event="assignment")
                if any(request[k] != manifest[k] for k in SCOPE):
                    raise ValueError('Assignment scope differs from its actual input')
            order = dict(request["data"]["order"] if public else request)
            if (manifest["task_id"] != order["task_id"] or manifest["object_id"] != order["contract"]["id"]
                    or manifest["contract_sha256"] != json_values.sha256_json(order["contract"])):
                raise ValueError("The agent command describes another task")
            from .handoff_review import check_agent_command
            check_agent_command(task, run_id, order, source["basis"], journal.expected, findings)
            if "authorized_candidate" in order:
                # Exact-version runs execute a private copy of this source.
                if (Path(order["workspace"]) != task / "agent-workspaces" / run_id
                        or Path(order["authorized_candidate"]["root"]) != task / "agent-inputs" / run_id):
                    raise ValueError("Assignment and authorized workspaces do not match")
                order.pop("authorized_candidate")
                order["workspace"] = order.pop("source_workspace")
            if (json_values.sha256_json(order, exact=True) != json_values.sha256_json(source["basis"]["order"], exact=True)
                    or source["basis"]["agent_configuration"].get("protocol") != (exchange.PROTOCOL if public else None)):
                raise ValueError("The assignment input differs from its selected task")
            required = [channels.transfer(name, name, call_id=run_id if name in {'assignment','claim'} else None,
                        required={} if _peer_mode(source["basis"]["agent_configuration"], journal.root, journal.expected) == "independent" else {"peer": "NOT_INTEGRATED"})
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
                if (journal.expected.parent.name != 'expected' and basis and operation is None
                        and not run_id.startswith(('permission-', 'confirmation-', 'draft-', 'input-',
                                                   'review-', 'readback-', 'explanation-'))):
                    # A caller-selected standalone protocol probe does not claim
                    # to cover a task lifecycle. Keep that old interface, with
                    # an explicit scope distinct from independently derived work.
                    return list(journal.slots.values()), source['coverage'], 'SELECTED_PLAN'
                raise ValueError('No independent operation basis')
            for key in ("source", "draft", "contract", "attempt", "authority"):
                if key in basis:
                    ref = basis[key]
                    actual = reference(ref["path"])
                    if actual["sha256"] != ref["sha256"]:
                        raise ValueError("Original operation basis unavailable or changed: " + key)
            required = [channels.transfer(name, name,
                call_id=run_id if name == 'execution_permission' else None,
                delivery_id=(basis.get('delivery_id') or run_id) if name in {'delivery_permission','readback'} else None)
                for name in names]
            # The request or a retained export establishes the ID independently.
            if operation == 'explicit-readback':
                ref = basis.get('delivery_request') or basis['export_event']
                if reference(ref['path']) != ref:
                    raise ValueError('Readback source unavailable')
                request = load_record(Path(ref['path']), legacy=True)
                if 'export_event' in basis:
                    from .delivery_format import recorded_exports
                    request, = [r for r in recorded_exports(request) if r['delivery_id'] == basis['delivery_id']]
                if (request['destination'] != basis['destination'] or run_id != basis['readback_id']
                        or request['contract_sha256'] != manifest['contract_sha256']
                        or request['delivery_id'] != basis.get('delivery_id', request['delivery_id'])):
                    raise ValueError('Readback destination differs from its selected target')
                required = [channels.transfer('readback','readback',delivery_id=request['delivery_id'])]
            external = False
        return _planned(source, journal, required, external, findings)
    except channels.RECORD_ERRORS as exc:
        findings.append(dict(code='UNKNOWN_SCOPE',error=str(exc)))
        return list(journal.slots.values()), [{**r,'applicability':'UNKNOWN'} for r in catalog()], 'UNKNOWN'


def review(expected):
    """A damaged optional record is an unknown scope, never an empty clean result."""
    try:
        return _review(expected)
    except (*channels.RECORD_ERRORS, AttributeError, IndexError) as exc:
        return {'scope':'UNKNOWN', 'stages':[], 'findings':[dict(
            code='UNKNOWN_SCOPE', file=str(expected), error=f'{type(exc).__name__}: {exc}') ]}


def _review(expected):
    """Read independently saved scope first. Never construct it from endpoint records."""
    from .handoff_review import check_activity, compare, refused_before_verification, check_chronology
    try:
        expected = checked_path(Path(expected))
        source = load_record(expected)
        journal = Journal.open(expected)
    except channels.RECORD_ERRORS as exc:
        result = {"scope": "UNKNOWN", "findings": [{"code": "UNKNOWN_SCOPE", "error": str(exc)}], "stages": []}
        path = Path(expected)
        if path.parent.name == "expected" and path.stem.startswith("attempt-"):
            try:
                slots = _required_checks(_attempt_requirements(path), path)
                result["required_transfers"] = [s["transfer_id"] for s in slots]
                result["coverage"] = catalog((s["channel"] for s in slots), external_applicable=True,
                    local_only={s["channel"] for s in slots if channels.host_only(s)})
            except channels.RECORD_ERRORS:
                pass
        return result
    manifest = journal.manifest
    findings = []
    if journal.expected.parent.name == 'expected' and journal.expected.stem != manifest['run_id']:
        return {'scope':'UNKNOWN', 'stages':[], 'findings':[dict(
            code='UNKNOWN_SCOPE', error='Manifest run differs from its actual task record location')]}
    review_slots, coverage, scope_status = _verification_scope(source, journal, findings)
    adapters = {}
    inactive = {}
    if scope_status == "PLANNED" and manifest["run_id"].startswith("attempt-"):
        adapters = {c["id"]: c["adapter"] for c in _attempt_requirements(expected)["checks"]}
        inactive = check_activity(expected.parent.parent / "attempts" / manifest["run_id"], review_slots)
    refused = (scope_status == "PLANNED" and manifest["run_id"].startswith("delivery-")
               and refused_before_verification(journal))
    try:
        wire = channels.review_channels(journal.wire, pins=[manifest["sha256"]],
                                        selected_plan=manifest["sha256"] if "selected_wire" in source else None)
        # The pre-action wire plan includes conditional transfers. Preserve
        # every conflict, but do not demand a verdict for a refused request.
        findings.extend(f for f in wire["findings"] if not (f["code"] == "MISSING" and
            (f.get("transfer_id") in inactive or refused and f.get("transfer_id") == "verdict")))
    except channels.RECORD_ERRORS as exc:
        findings.append({"code": "WIRE_UNAVAILABLE", "error": str(exc)})
    # Read the real records, not a summary generated by the writer.
    messages = []
    for path in sorted(staging_path(journal.wire).glob("*/*/record.json")):
        try:
            message = exchange.load(path)
            if message["source"] != path.parent.parent.name:
                raise ValueError("Endpoint is stored under another writer")
            messages.append((path, message))
        except channels.RECORD_ERRORS:
            findings.append({"code": "UNREADABLE_ENDPOINT", "file": str(path)})
    staged = []
    references = []
    message_ids = {message["sha256"] for _, message in messages}
    for path in sorted(staging_path(journal.root / "references").glob("*.json")):
        try:
            value = load_record(path)
            if (value["schema_version"] != "yanji-handoff-reference/1"
                    or value["message_sha256"] not in message_ids):
                raise ValueError("Invalid reference record")
            if path.name == "read.json":
                receiver = exchange.load(path.with_name("record.json"))
                if (value["transfer_id"] != receiver["data"]["transfer_id"] or value["stage"] != "read"
                        or value["source"] != receiver["source"]):
                    raise ValueError("Wrong independent read binding")
            for ref in value["originals"]:
                if not _same_ref(journal, ref):
                    findings.append({"code": "ORIGINAL_CHANGED", "file": ref["path"]})
            references.append(value)
        except channels.RECORD_ERRORS:
            findings.append({"code": "ORIGINAL_UNAVAILABLE", "file": str(path)})
    uses = list(staging_path(journal.root / "uses").glob("*.json"))
    for path, message in messages:
        if (message["event"] == "channel_received" and message["data"].get("channel") == "check_request"
                and message["data"]["plan_sha256"] == manifest["sha256"]):
            peer_use = path.with_name("read.json")
            if peer_use.is_file():
                uses.append(peer_use)
    for path in sorted(uses):
        try:
            value = load_record(path)
            if (value["schema_version"] != "yanji-handoff-use/1" or value["stage"] not in {"read", "adopted"}
                    or value["plan_sha256"] != manifest["sha256"]
                    or not isinstance(value["originals"], list) or "payload" not in value
                    or datetime.fromisoformat(value["recorded_at"].replace("Z", "+00:00")).tzinfo is None
                    or any(value[k] != manifest[k] for k in SCOPE)):
                raise ValueError("wrong use record")
            slot = journal.slots[value["transfer_id"]]
            if value["source"] != exchange.HANDOFF_ROUTES[slot["channel"]][1] or value["source"] == "operator":
                raise ValueError("Wrong use owner")
            for ref in value["originals"]:
                if not _same_ref(journal, ref):
                    findings.append({"code": "ORIGINAL_CHANGED", "file": ref["path"]})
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
        row = {"id": CHANNEL_IDS.get(slot["channel"], REVIEW_IDS.get(slot["channel"])),
               "channel": slot["channel"], "transfer_id": identifier,
               "plan_sha256": manifest["sha256"], "records": [str(p) for p, _ in endpoints],
               "values": [{"stage": m["event"].removeprefix("channel_"), "source": m["source"],
                           "value": m["data"]["payload"].get("value", m["data"]["payload"])} for _, m in endpoints]}
        human = exchange.HANDOFF_ROUTES[slot["channel"]][1] == "operator"
        if identifier in inactive:
            activity = row["activity"] = inactive[identifier]
            if endpoints or any(u["transfer_id"] == identifier for u in staged):
                findings.append({"code": "UNEXPECTED_ACTIVITY", "transfer_id": identifier})
            else:
                if activity == "UNAVAILABLE":
                    findings.append({"code": "REVIEW_UNAVAILABLE", "transfer_id": identifier})
                status = "NOT_TRIGGERED" if activity == "NOT_TRIGGERED" else "UNKNOWN"
                row.update(sent=status, read="UNKNOWN", adopted="UNKNOWN",
                           read_records=[], adopted_records=[], comparison=status)
                row["available" if human else "received"] = status
                rows.append(row)
                continue
        if refused and slot["channel"] == "verdict":
            row["activity"] = "NOT_TRIGGERED"
            if endpoints or any(u["transfer_id"] == identifier for u in staged):
                findings.append({"code": "UNEXPECTED_VERDICT", "transfer_id": identifier})
            else:
                row.update(sent="NOT_TRIGGERED", received="NOT_TRIGGERED", read="UNKNOWN", adopted="UNKNOWN",
                           read_records=[], adopted_records=[], comparison="NOT_TRIGGERED")
                rows.append(row)
                continue
        for side in ("sent", "available" if human else "received"):
            copies = [m for _, m in endpoints if m["event"] == "channel_" + side]
            if channels.peer_side(slot) == side:
                row[side] = "UNKNOWN"
                row["peer_integration"] = "NOT_INTEGRATED"
                config = source.get("basis", {}).get("agent_configuration") or adapters.get(slot["check_id"], {})
                if scope_status != "PLANNED" or _peer_mode(config, journal.root, journal.expected, source.get("selected_wire")) == "unknown":
                    row["peer_integration"] = "UNKNOWN"
                continue
            row[side] = "RECORDED" if len(copies) == 1 else "MISSING" if not copies else "DUPLICATE"
            if len(copies) != 1:
                findings.append({"code": row[side] + "_" + side.upper(), "transfer_id": identifier})
        for side in ("read", "adopted"):
            uses = [v for v in staged if v["transfer_id"] == identifier and v["stage"] == side]
            # Re-reading a grant is legitimate; submitting the same immutable
            # use record twice is still duplication, including identical time.
            duplicate = len({json_values.sha256_json(v, exact=True) for v in uses}) != len(uses)
            row[side] = 'DUPLICATE' if duplicate else "RECORDED" if uses else "UNKNOWN"
            if duplicate:
                findings.append({'code': 'DUPLICATE_' + side.upper(), 'transfer_id': identifier})
            row[side + "_records"] = uses
        compare(journal, source.get("basis"), scope_status, slot, row, endpoints, references, findings)
        rows.append(row)
    check_chronology(manifest, [m for _, m in messages if m["data"].get("plan_sha256") == manifest["sha256"]
                               and all(m[k] == manifest[k] for k in SCOPE)], staged, rows, findings)
    descriptions = {
        "PLAN_OMISSION": ("应查清单漏掉了原合同要求的交接。", "The plan omits a handoff required by the original contract."),
        "PLAN_EXTRA": ("清单包含本轮合同和配置未要求的交接。", "The plan includes a handoff not required by this contract and configuration."),
        "PLAN_ROUTE_MISMATCH": ("清单中的交接坐标与原合同不符。", "The planned handoff coordinates disagree with the original contract."),
        "COVERAGE_MISMATCH": ("清单标记的适用范围与原件不符。", "The plan's applicability disagrees with the originals."),
        "UNKNOWN_SCOPE": ("无法从原始合同和配置确定完整应查范围。", "The original contract and configuration cannot establish the full review scope."),
        "ADOPTION_MISMATCH": ("采用记录与本次交接的原件不符。", "The adopted value disagrees with this handoff's original records."),
        "READ_MISMATCH": ("读取记录与本次交接的原件不符。", "The read value disagrees with this handoff's original records."),
        "MISSING_READ": ("缺少本次操作应有的读取记录。", "An expected read record is missing."),
        "MISSING_ADOPTED": ("缺少本次操作应有的采用记录。", "An expected adoption record is missing."),
        "ENDPOINT_MISMATCH": ("端点内容或引用与本次交接的原件不符。", "Endpoint content or references disagree with the originals."),
        "USE_UNVERIFIED": ("缺少独立依据，无法核对该交接的实际使用情况。", "Independent evidence for this handoff is insufficient."),
        "TIME_ORDER": ("本机留存的交接时间先后矛盾，请核对两项原件。",
                       "The recorded order of these local handoff stages conflicts. Check both originals."),
        "REVIEW_UNAVAILABLE": ("这次检查器裁决不可用，无法核对原判。", "This checker decision was unavailable."),
        "UNEXPECTED_ACTIVITY": ("交接记录与实际检查进度不符。", "The handoff conflicts with the recorded check activity."),
    }
    for finding in findings:
        if finding["code"] in descriptions:
            finding["zh"], finding["en"] = descriptions[finding["code"]]
    unknown = {r["channel"] for r in rows if r.get("peer_integration") == "UNKNOWN"}
    for route in coverage:
        if route["channel"] in unknown:
            route["integration"] = "UNKNOWN"
    return {"scope": scope_status, "expected": reference(expected), "coverage": coverage,
            "stages": rows, "references": references, "findings": findings, "limits": ["same-local-account", "hashes-not-identity",
                     "no-external-anchor-does-not-detect-all-rewrites", "report-only"] +
                     (['selected-plan-only-no-task-coverage'] if scope_status=='SELECTED_PLAN' else [])}


def render_review(report, language="zh"):
    """Both languages carry the exact same machine facts, including unknown stages."""
    labels = {"zh": ("交接核对", "记录", "问题"), "en": ("Handoff review", "Records", "Findings")}[language]
    return (labels[0] + "\n" + labels[1] + "\n" + json_values.dumps(report["stages"], ensure_ascii=False, indent=2)
            + "\n" + labels[2] + "\n" + json_values.dumps(report["findings"], ensure_ascii=False, indent=2))


def plan_readbacks(store, task_id, output, destinations, *, missing=None):
    """Plan a C20 observation per selected export. Reading the target is independent."""
    import os
    import re
    from .delivery_format import recorded_exports
    from .delivery_review import destination_names
    from .store import inspect_history

    missing = [] if missing is None else missing
    task = checked_path(Path(store) / task_id)
    targets = {name for p in destinations for name in destination_names(p)}
    if not targets:
        return {}
    candidates, result = {}, {}
    for path in sorted((task / "deliveries").glob("*/request.json")):
        try:
            request = load_record(path, legacy=True)
            if (request["task_id"] == task_id and request["delivery_id"] == path.parent.name
                    and re.fullmatch("delivery-[0-9a-f]{32}", path.parent.name)):
                candidates[path.parent.name] = (request, "delivery_request", path)
        except channels.RECORD_ERRORS:
            continue  # The base report describes the damaged request.
    for name, event in inspect_history(task).events.items():
        path = task / "events" / name
        try:
            for row in recorded_exports(event):
                key = row["delivery_id"]
                prior = candidates.get(key)
                if not prior or any(prior[0].get(k) != row[k] for k in ("destination", "attempt_id")):
                    candidates[key] = (row, "export_event", path)
        except channels.RECORD_ERRORS:
            continue
    for identifier, (request, source, path) in candidates.items():
        try:
            if os.path.normcase(request["destination"]) not in targets:
                continue
            if not re.fullmatch(r"attempt-[0-9]{4,}-[0-9a-f]{8}", request["attempt_id"]):
                raise ValueError("No usable check identity for this readback")
            attempt = task / "attempts" / request["attempt_id"]
            actual = load_record(attempt / "request.json", legacy=True)
            contract = load_record(attempt / "contract.json", legacy=True)
            readback_id = "readback-" + uuid.uuid4().hex
            result[identifier] = Journal.begin(Path(output) / identifier / "handoffs",
                Path(output) / identifier / "expected.json",
                scope(task_id, contract, readback_id, actual["candidate_sha256"]), [("readback", None)],
                delivery_id=identifier, basis={"operation": "explicit-readback", source: reference(path),
                    "delivery_id": identifier, "destination": request["destination"], "readback_id": readback_id})
        except channels.RECORD_ERRORS as exc:
            missing.append(f"readback {identifier}: {exc}")
    return result
