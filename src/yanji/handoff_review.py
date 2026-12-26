"""Read-only comparison of endpoint, read and adoption records with operation originals.

Nothing in this module is called to decide whether an action may run. A value
at one boundary does not establish a receipt, read or adoption at another.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from veritrail.jsonio import read_stable_bytes

from . import channels, exchange, json_values
from .artifacts import checked_path
from .record_io import load_record, read_bundle_plan


@dataclass(frozen=True)
class Value:
    payload: object
    paths: tuple = ()


@dataclass(frozen=True)
class Relation:
    sent: Value
    received: Value
    read: Value | None = None
    adoptions: tuple = ()
    repeat_reads: bool = False


def _same(a, b):
    return json_values.sha256_json(a, exact=True) == json_values.sha256_json(b, exact=True)


def _text(path):
    raw = read_stable_bytes(checked_path(path), label="published text", max_bytes=32 * 1024 * 1024)
    return raw.decode("utf-8").replace("\r\n", "\n")


def _offer(data, *files):
    # Availability in a person's inbox conveys no information about human reads.
    value = Value(data, files)
    return Relation(value, value)


def check_chronology(manifest, messages, uses, rows, findings):
    """Compare recorded local instants. Equal readings do not establish an order."""
    stamps = defaultdict(list)
    for msg in messages:
        stamps[msg["data"]["transfer_id"], msg["event"].removeprefix("channel_")].append(msg["recorded_at"])
    for use in uses:
        stamps[use["transfer_id"], use["stage"]].append(use["recorded_at"])

    def instant(t):
        return datetime.fromisoformat(t.replace("Z", "+00:00"))

    def compare_times(first, second):
        earlier, later = sorted(stamps[first], key=instant), sorted(stamps[second], key=instant)
        # A reusable permission can be read again after a previous adoption.
        if len(earlier) == 1:
            earlier *= len(later)
        for left, right in zip(earlier, later):
            if instant(left) > instant(right):
                findings.append(dict(code="TIME_ORDER", transfer_id=second[0], previous_transfer=first[0],
                                     previous_stage=first[1], stage=second[1], previous_at=left, recorded_at=right))

    for row in rows:
        key = row["transfer_id"]
        stamps[key, "plan"] = [manifest["recorded_at"]]
        before = key, "plan"
        for stage in ("sent", "received", "available", "read", "adopted"):
            current = key, stage
            if stamps[current]:
                if before[1] != "sent" or stage not in {"received", "available"}:
                    compare_times(before, current)  # The wire reader checks the two endpoints.
                before = current
        if row["channel"] in exchange.REVIEW_ROUTES:
            part, check = key.split("/", 1)
            if part.endswith("_input"):
                compare_times((key, "adopted"), (part[:2] + "_report/" + check, "sent"))
                if part == "m2_input":
                    compare_times(("checker_findings/" + check, "read"), (key, "sent"))
            elif part == "m1_report":
                compare_times((key, "sent"), ("check_request/" + check, "sent"))
    conflicts = {f.get("transfer_id") for f in findings if f["code"] == "TIME_ORDER"}
    for row in rows:
        if row["transfer_id"] in conflicts:
            row["comparison"] = "DIFFERENCE"


def _operator(expected, manifest, basis, channel, uses):
    if not expected.name.endswith(".expected.json"):
        raise ValueError("No corresponding operator document")
    path = expected.with_name(expected.name.removesuffix(".expected.json"))
    grant = load_record(path)
    value = Value(grant, (path,))
    if any(grant[k] != manifest[k] for k in ("task_id", "contract_sha256")):
        raise ValueError("Operator record belongs to another task or contract")
    if channel == "confirmation":
        if (grant["confirmation_id"] != manifest["run_id"] or grant["source"] != basis["source"]
                or not _same(grant, load_record(Path(grant["store"]) / grant["task_id"]
                                                / "control" / "confirmation-received.json"))):
            raise ValueError("Original and retained confirmation differ")
        adopted = Value({"confirmation": grant, "contract_sha256": grant["contract_sha256"]}, (path,))
        return Relation(value, value, value, (adopted,))

    identifier = grant["permission_id"]
    if (identifier != manifest["run_id"] or Path(identifier).name != identifier
            or any(not _same(grant[k], basis[k]) for k in ("operation", "run_scope", "destination"))):
        raise ValueError("Wrong permission scope")
    # The committed ledger, not the number of journal rows, sets the use count.
    if "authority" in basis:
        authority = Path(basis["authority"]["path"])
        if (authority.name != "authority.json" or authority.parent.name != "control"
                or load_record(authority)["task_nonce"] != grant["task_nonce"]):
            raise ValueError("Unrelated permission authority")
        paths = sorted((authority.parent / "uses" / identifier).glob("*.json"))
    else:
        # Older operation records retained the use references, but no independent
        # locator for their count. The task-level review checks the full ledger.
        paths = sorted({Path(ref["path"]) for use in uses for ref in use["originals"]})
        if not paths:
            raise ValueError("No independent location for legacy permission uses")
    adoptions = []
    for n, original in enumerate(paths, 1):
        record = load_record(original)
        if (original.parts[-4:] != ("control", "uses", identifier, f"{n:04d}.json")
                or not _same(record["permission"], grant) or record["source"] != str(path)
                or not _same(record["use_number"], n) or n > grant["max_uses"]):
            raise ValueError("Unrelated or non-contiguous permission use")
        adoptions.append(Value(record, (original,)))
    return Relation(value, value, value, tuple(adoptions), repeat_reads=True)


def _review_input(attempt, key, stage, inputs):
    """Reconstruct what was selected for this review without invoking a checker or M."""
    request, contract = load_record(attempt / "request.json"), load_record(attempt / "contract.json")
    check, = [c for c in contract["checks"] if c["id"] == key]
    rules = check["review"]["qualification" if stage == "m1" else "output"]
    review, query = inputs["contract"], inputs["request"]
    expected = {**request, "contract_sha256": json_values.sha256_json(review),
                "task_contract_sha256": request["contract_sha256"], "check_id": key,
                "stage": stage, "created_at": query["created_at"]}
    if (not _same(query, expected) or review["id"] != "review-" + stage or review["scope"] != key
            or not _same(review["checks"], [{"id": key, "adapter": check["adapter"]}])
            or review["controls"] != [request["contract_sha256"], request["tools_sha256"]]
            or review["artifact"] != contract["artifact"]):
        raise ValueError("Checker review is not bound to this task, checker and attempt")
    required = [["identity", "closure", "/facts/checker_id", "eq", key]]
    required.extend([r["id"], "invariant", r["path"], r["operator"], r["right"]] for r in rules)
    actual = [[r["id"], r["kind"], r["left"]["path"], r["operator"], r["right"]]
              for r in review["obligations"] if r["left"]["check"] == key]
    if len(actual) != len(review["obligations"]) or not _same(actual, required):
        raise ValueError("Checker review predicates differ from the selected rules")
    facts = {"checker_id": key, "candidate_sha256": request["candidate_sha256"],
             "tools_sha256": request["tools_sha256"]}
    if stage == "m1":
        selection = load_record(attempt / "selection.json")
        tool = selection["identity"]["authorities"][key]
        snapshot = load_record(attempt / "receipt.json")["candidate"]
        facts["entrypoint_present"] = contract["artifact"]["entrypoint"] in snapshot["files"]
        if tool["kind"] == "command":
            facts.update(pack_sha256=tool["pack"]["sha256"], executable_sha256=tool["executable"]["sha256"])
    else:
        observed = load_record(attempt / "observations.json")[key]
        facts.update({name: observed[name] for name in
                      ("execution_complete", "facts", "fact_validity", "raw_evidence", "error") if name in observed})
    if not _same(inputs["observations"], {key: {"facts": facts, "fact_validity": dict.fromkeys(facts, True),
                                                "execution_complete": True}}):
        raise ValueError("Checker review observations differ from the selected tool or actual output")


def _review_summary(attempt, key, stage, folder):
    summary = load_record(folder / "review.json")
    request = load_record(attempt / "request.json")
    if (summary["stage"] != stage or summary["check_id"] != key or any(
            summary[k] != request[k] for k in
            ("task_id", "attempt_id", "candidate_sha256", "contract_sha256", "tools_sha256"))):
        raise ValueError("The checker review belongs to another task, tool or attempt")
    return summary


def check_activity(attempt, slots):
    """Classify conditional checks from operation originals, independently of wire activity."""
    inactive = {}
    try:
        observations = load_record(attempt / "observations.json")
        checks = load_record(attempt / "contract.json")["checks"]
        stopped = False
        for check in checks:
            key = check["id"]
            value = observations.get(key, {})
            folder = attempt / "checks" / key
            reviews = attempt.parent.parent / "checker-reviews" / attempt.name / key
            if stopped and key not in observations and not folder.exists() and not reviews.exists():
                for slot in slots:
                    if slot["check_id"] == key:
                        inactive[slot["transfer_id"]] = "NOT_TRIGGERED"
                continue
            stopped |= value.get("error") == "ABORTED" or (value.get("process") or {}).get("status") == "ABORTED"
            for stage in ("m1", "m2"):
                path = reviews / stage
                if not (path / "review.json").exists() or (path / "acceptance" / "acceptance-report.json").exists():
                    continue
                summary = _review_summary(attempt, key, stage, path)
                if summary.get("status") == "UNAVAILABLE" and summary.get("reason") and "report" not in summary:
                    inactive[stage + "_report/" + key] = "UNAVAILABLE"
            # The adapter rejects an inexact legacy conversion before emitting a
            # receipt. Keep the raw reply and its precision finding in the attempt.
            if ("protocol" not in check["adapter"] and value.get("execution_complete") is False
                    and value.get("error") and not value.get("facts") and (folder / "response.json").is_file()):
                try:
                    load_record(folder / "response.json", legacy=True)
                except json_values.PrecisionLoss as exc:
                    if str(exc) == value["error"]:
                        inactive["checker_findings/" + key] = "REJECTED_INPUT"
    except (*channels.RECORD_ERRORS, AttributeError):
        pass  # Without independent grounds, preserve the expected transfer and all gaps.
    return inactive


def _checker_review(attempt, slot):
    """Bind each saved input to actual M operands and each offer to its own original report."""
    from .proof import build_evidence, make_plan

    key = slot["check_id"]
    stage, direction = slot["channel"].split("_")
    task = attempt.parent.parent
    folder = task / "checker-reviews" / attempt.name / key / stage
    path, report = folder / "input.json", folder / "acceptance" / "acceptance-report.json"
    if direction == "report":
        decision = load_record(report)
        summary = _review_summary(attempt, key, stage, folder)
        if summary["report"] != report.relative_to(task).as_posix() or summary["status"] != decision["verdict"]:
            raise ValueError("The reported checker decision does not match its original")
        return _offer(decision, report)
    inputs = load_record(path)
    _review_input(attempt, key, stage, inputs)
    original = Value(inputs, (path,))
    if not report.exists():
        # Input may have been read before M became unavailable. No evidence
        # of adoption or publication follows just from the recorded input.
        summary = _review_summary(attempt, key, stage, folder)
        if summary.get("status") != "UNAVAILABLE":
            raise ValueError("The original checker decision is missing")
        return Relation(original, original, original)
    evidence = []
    contract, request = inputs["contract"], inputs["request"]
    expected = make_plan(contract, request)["seal"]["digest"]
    plan = read_bundle_plan(report.parent, load_record(report), expected=expected, evidence=evidence)
    if not _same(evidence, [build_evidence(plan, request, key, inputs["observations"][key])]):
        raise ValueError("The evidence retained by M differs from this checker review input")
    return Relation(original, original, original, (Value(inputs, (path, report)),))


def _verification(attempt, slot):
    channel = slot["channel"]
    contract = attempt / "contract.json"
    report = attempt / "acceptance" / "acceptance-report.json"
    if channel == "original":
        return _offer({"attempt_id": attempt.name}, attempt / "request.json", contract,
                      attempt / "observations.json", attempt / "result.json")
    if channel == "verdict_report":
        result = load_record(attempt / "result.json")
        return _offer({"m_verdict": load_record(report)["verdict"], "coverage": result["coverage"]},
                      report, attempt / "result.json")
    if channel == "requirements":
        source = Value({"contract": load_record(contract)}, (contract,))
        plan = read_bundle_plan(report.parent, load_record(report), recorded=load_record(attempt / "result.json")["plan"])
        adopted = Value({**source.payload, "plan": plan}, (report,))
        return Relation(source, source, source, (adopted,))
    check = slot["check_id"]
    folder = attempt / "checks" / check
    if channel == "check_request":
        adapter = next(c["adapter"] for c in load_record(contract)["checks"] if c["id"] == check)
        plain = adapter.get("protocol") != exchange.PROTOCOL
        sent = Value(load_record(attempt / "request.json" if plain else
                                 attempt / "messages" / f"request-{check}.json"))
        received = Value(load_record(folder / "process" / "stdin.json"))
        if (not _same(sent.payload, load_record(folder / "request.json"))
                or not _same(sent.payload, received.payload)):
            raise ValueError("Command input does not match the original request and process stdin")
        return Relation(sent, received, None if channels.host_only(slot) else received)
    path = folder / "response.json"
    response = load_record(path)
    observation = load_record(attempt / "observations.json")[check]
    if not _same(load_record(folder / "observation.json"),
                 {k: v for k, v in observation.items() if k != "host_captured_at"}):
        raise ValueError("The observation used for checking differs from the checker adapter output")
    qualified = [k for k, ok in observation["fact_validity"].items() if ok is True]
    adopted = ()
    if qualified:
        normalized = load_record(attempt / "messages" / f"findings-{check}.json")
        if not _same(normalized["data"]["observation"], observation):
            raise ValueError("Normalized observation differs from the retained observation")
        adopted = (Value({"observation": observation, "qualified_fact_names": sorted(qualified),
                          "rule_results": load_record(report)["rule_results"]}, (report,)),)
    return Relation(Value(response), Value(response), Value(response, (path,)), adopted)


def check_agent_command(task, run, order, basis, expected, findings):
    """Compare the pre-launch selection to the actual process independent of the claim."""
    from .processes import expand_argv
    folder = task / "agent-runs" / run
    try:
        # Reconstruct the invocation at its recorded location, even when
        # independently inspecting an offline copy of the whole store.
        launch = Path(load_record(expected)["wire_root"])
        process = load_record(folder / "process" / "process.json")
        workspace = order["workspace"]
        spec = basis["agent_configuration"]
        runtime = basis.get("runtime")
        if runtime is None and "runtime" in basis:
            raise ValueError("Agent executable resolution unavailable")
        # Old plans have no separate executable witness. Compare their
        # retained argument template without resolving today's executable.
        python = runtime["python"] if runtime else process["argv"][0]
        if launch.parts[-3:] != (task.name, "communication", run):
            raise ValueError("The launch root does not identify this Agent run")
        original = launch.parent.parent
        arguments = original / "agent-runs" / run
        command = expand_argv(spec["argv"], {
            "python": python, "request": str(arguments / "request.json"),
            "response": str(arguments / "response.json"), "workspace": workspace,
            "handoff_plan": str(original / "expected" / expected.name)})
        if runtime:
            if runtime["requested"] != command[0]:
                findings.append({"code": "AGENT_CONFIGURATION_MISMATCH", "run_id": run})
                return
            command[0] = runtime["executable"]
        # The launcher normalizes seconds to a floating point duration (10 -> 10.0).
        # Read both retained numbers exactly and compare seconds, never truth values.
        timeout, observed = spec["timeout_seconds"], process["timeout_seconds"]
        if (command != process["argv"] or process["cwd"] != workspace
                or type(timeout) is bool or type(observed) is bool
                or not 0 < timeout <= 86400 or observed != timeout):
            findings.append({"code": "AGENT_CONFIGURATION_MISMATCH", "run_id": run})
    except (*channels.RECORD_ERRORS, IndexError, AttributeError) as exc:
        findings.append({"code": "AGENT_CONFIGURATION_UNKNOWN", "run_id": run, "error": str(exc)})


def _agent(folder, slot):
    from .agent_review import _action
    channel = slot["channel"]
    request = load_record(folder / "request.json")
    if channel == "assignment":
        received = Value(load_record(folder / "process" / "stdin.json"))
        return Relation(Value(request), received, None if channels.host_only(slot) else received)
    path = folder / "response.json"
    response = load_record(path)
    if channel == "agent_report":
        return _offer(response, path)
    # A claim that failed protocol validation is still read, but not acted on.
    try:
        if request.get("event") == "assignment":
            exchange.validate(response, event="agent_reply", parent=request)
            action = response["data"]["action"]
            if action == "candidate" and response["missing"]:
                raise ValueError("Candidate has unresolved inputs")
        else:
            action = _action(response)
        adopted = (Value({"dispatch_action": action, "response": response}, (path,)),) if action else ()
    except channels.RECORD_ERRORS:
        adopted = ()
    return Relation(Value(response), Value(response), Value(response, (path,)), adopted)


def _delivery(task, folder, channel):
    if channel == "delivery":
        path = folder / "outcome.json"
        return _offer(load_record(path), path)
    path = folder / "received.json"
    record = load_record(path)
    request = load_record(folder / "request.json")
    if (any(record[k] != request[k] for k in ("delivery_id", "task_id", "contract_sha256", "attempt_id"))
            or Path(request["attempt_id"]).name != request["attempt_id"]):
        raise ValueError("Receipt and request do not describe the same delivery")
    attempt = task / "attempts" / request["attempt_id"]
    result = load_record(attempt / "result.json")
    candidate = load_record(attempt / "receipt.json")["candidate"]
    if (candidate["sha256"] != record["candidate_sha256"]
            or not _same(record["request"], load_record(attempt / "request.json"))):
        raise ValueError("Delivery did not read the selected candidate and request")
    verdict = load_record(folder / "source" / "acceptance-report.json")["verdict"]
    sent = Value({"m_verdict": verdict})
    received = Value({"m_verdict": record["m_verdict"]}, (path,))
    read = {key: record[key] for key in ("m_verdict", "delivery_eligible", "execution_status", "reasons", "request")}
    read.update({key: result[key] for key in ("feedback", "method", "ledger")})
    observations = load_record(attempt / "observations.json")
    aborted = any(o.get("error") == "ABORTED" or (o.get("process") or {}).get("status") == "ABORTED"
                  for o in observations.values())
    read.update(candidate=candidate, aborted=aborted)
    adopted = ()
    if read["delivery_eligible"] is True and read["m_verdict"] == "PASS":
        adopted = (Value({key: read[key] for key in ("m_verdict", "delivery_eligible", "candidate")}, (path,)),)
    return Relation(sent, received, Value(read, (path,)), adopted)


def refused_before_verification(journal):
    """A request rejected at entry has no new M decision to hand to delivery.

    Require both the entry's rejection and the published outcome. An empty
    wire, a missing plan or a self-reported status alone cannot prove this.
    """
    run = journal.manifest["run_id"]
    task = journal.expected.parent.parent
    folder = task / "deliveries" / run
    try:
        outcome = load_record(folder / "outcome.json", legacy=True)
        if (outcome["delivery_id"] != run or outcome["status"] != "BLOCKED"
                or outcome["verification_started"] is not False or outcome["published"] is not False
                or (folder / "source").exists() or (folder / "received.json").exists()):
            return False
        refused = consumed = stopped_at_entry = False
        for path in (task / "events").glob("*.json"):
            event = load_record(path, legacy=True)
            data = event["data"]
            if data.get("delivery_id") != run:
                continue
            if event["kind"] == "DELIVERY_EXPORTED":
                return False
            if event["kind"] == "PERMISSION_CONSUMED":
                consumed = True
            if (event["kind"] == "DELIVERY_BLOCKED" and data.get("phase") == "before_verifier"
                    and data["attempt_id"] == outcome["attempt_id"]):
                stopped_at_entry = True
            if (event["kind"] == "PERMISSION_REJECTED" and data["operation"] == "deliver"
                    and data["action_started"] is False and data["attempt_id"] == outcome["attempt_id"]):
                refused = True
        return (refused and not consumed) or (stopped_at_entry and not refused)
    except (*channels.RECORD_ERRORS, AttributeError):
        return False


def _readback(root, slot, basis, endpoints):
    # Compare the historical reading with the independently retained report.
    # Never follow a path embedded in a message to re-read a live target.
    delivery_id = slot["delivery_id"]
    report = root.parent.parent / "reconciliation.json"
    if root.parent.name == "readbacks" and report.exists():
        row, = [r for r in load_record(report)["deliveries"] if r["delivery_id"] == delivery_id]
        keys = ("delivery_id", "attempt_id", "contract_sha256", "destination",
                "actual_sha256", "actual_receipt_sha256", "readback")
        reading = {k: row[k] for k in keys}
    else:
        # Standalone readbacks have no rendered report. The independent reader's
        # output is the source for the following handoff, not a new observation.
        reading, = [m["data"]["payload"]["value"] for _, m in endpoints if m["event"] == "channel_sent"]
    if reading["delivery_id"] != delivery_id or reading["destination"] != basis["destination"]:
        raise ValueError("Readback does not describe the selected delivery")
    value = Value(reading)
    return Relation(value, value, value)


def _relation(journal, basis, slot, row, endpoints):
    channel = slot["channel"]
    manifest, expected = journal.manifest, journal.expected
    root, run = expected.parent, manifest["run_id"]
    if channel in {"intent", "draft_preview"}:
        draft_path = root.with_name(root.name.removesuffix(".records"))
        draft = exchange.load(draft_path, event="draft")
        language = draft["data"]["context"]["language"]
        if channel == "intent":
            path = root / "intent.json"
            message = load_record(path)
            if (not _same(message, {"intent": draft["data"]["intent"], **draft["data"]["context"]})
                    or draft["task_id"] != manifest["task_id"]):
                raise ValueError("Intent does not match the draft")
            return Relation(Value(message, (path,)), Value(message), Value(message), (Value({"draft": draft}),))
        return _offer({"draft": draft, "language": language, "text": _text(root / "preview.txt")},
                      draft_path, root / "preview.txt")
    if channel in {"confirmation", "execution_permission", "delivery_permission"}:
        return _operator(expected, manifest, basis, channel, row["adopted_records"])
    if channel in exchange.REVIEW_ROUTES:
        return _checker_review(root.parent / "attempts" / run, slot)
    if channel in {"requirements", "check_request", "checker_findings", "original", "verdict_report"}:
        return _verification(root.parent / "attempts" / run, slot)
    if channel in {"assignment", "claim", "agent_report"}:
        return _agent(root.parent / "agent-runs" / run, slot)
    if channel in {"verdict", "delivery"}:
        return _delivery(root.parent, root.parent / "deliveries" / run, channel)
    if channel == "readback":
        return _readback(root, slot, basis, endpoints)
    if channel == "differences":
        path = root / "reconciliation.json"
        prefix = "reconciliation." if basis["operation"] == "explain" else ""
        return _offer(load_record(path), path, root / (prefix + "zh.md"), root / (prefix + "en.md"))
    if channel == "explanation":
        return _offer({lang: _text(root / (lang + ".md")) for lang in ("zh", "en")}, root / "zh.md", root / "en.md")
    if channel == "verdict_explanation":
        attempt = Path(basis["attempt"]["path"]).parent
        path = attempt / "messages" / "verdict.json"
        verdict = exchange.load(path, event="verdict")
        original = attempt / "acceptance" / "acceptance-report.json"
        if verdict["data"]["verdict"] != load_record(original)["verdict"]:
            raise ValueError("Verdict message differs from original M decision")
        adoption = Value({"verdict": verdict, "languages": ["zh", "en"]})
        return Relation(Value(verdict, (path, original)), Value(verdict), Value(verdict, (path,)), (adoption,))
    if channel == "difference_explanation":
        report = load_record(root / "reconciliation.json")
        adoption = Value({"report": report, "languages": ["zh", "en"]})
        return Relation(Value(report), Value(report), Value(report), (adoption,))
    raise ValueError("No local operation original for this route")


def _retained_paths(journal, value):
    """A copied store preserves original path identities, not its current mount."""
    if journal.expected is None or journal.expected.parent.name != "expected":
        return value.paths
    task = journal.expected.parent.parent
    return tuple(journal.root.parent.parent / p.relative_to(task) if p.is_relative_to(task) else p
                 for p in value.paths)


def _matches(journal, value, payload, refs):
    return (_same(value.payload, payload)
            and _retained_paths(journal, value) == tuple(Path(ref["path"]) for ref in refs))


def compare(journal, basis, scope, slot, row, endpoints, references, findings):
    """Only require stages exercised by this operation, using each owner's records."""
    def issue(code, **details):
        findings.append(dict(code=code, transfer_id=slot["transfer_id"], **details))

    if scope != "PLANNED":
        # A caller-selected pair exercises the wire, not the actual consumer.
        row["comparison"] = "UNKNOWN"
        if scope == "SELECTED_PLAN" and (row["read_records"] or row["adopted_records"]):
            issue("USE_UNVERIFIED", error="No operation basis for the claimed consumer")
        return
    before = len(findings)
    try:
        relation = _relation(journal, basis, slot, row, endpoints)
        for path, msg in endpoints:
            side = msg["event"].removeprefix("channel_")
            value = relation.sent if side == "sent" else relation.received
            links = [r["originals"] for r in references if r["message_sha256"] == msg["sha256"]]
            if (len(links) != int(bool(value.paths))
                    or not _matches(journal, value, msg["data"]["payload"]["value"], links[0] if links else ())):
                issue("ENDPOINT_MISMATCH", side=side, file=str(path))
        reads = row["read_records"]
        if relation.read is None:
            if reads:
                issue("EXTRA_READ")
        else:
            minimum = max(1, len(relation.adoptions)) if relation.repeat_reads else 1
            if len(reads) < minimum:
                issue("MISSING_READ", expected=minimum, actual=len(reads))
            if len(reads) > 1 and not relation.repeat_reads and row["read"] != "DUPLICATE":
                row["read"] = "DUPLICATE"
                issue("DUPLICATE_READ")
            for use in reads:
                if not _matches(journal, relation.read, use["payload"], use["originals"]):
                    issue("READ_MISMATCH")
        wanted = list(relation.adoptions)
        actual = row["adopted_records"]
        if len(actual) > len(wanted) and row["adopted"] != "DUPLICATE":
            row["adopted"] = "DUPLICATE" if wanted else "UNEXPECTED"
            issue("DUPLICATE_ADOPTED" if wanted else "EXTRA_ADOPTED")
        for use in actual:
            payload = use["payload"]
            if slot["channel"] == "checker_findings" and isinstance(payload, dict):
                # Qualification is a set of names. Preserve multiplicity while
                # ignoring JSON object key order in the originating observation.
                if isinstance(payload.get("qualified_fact_names"), list):
                    payload = {**payload, "qualified_fact_names": sorted(payload["qualified_fact_names"])}
            for n, value in enumerate(wanted):
                if _matches(journal, value, payload, use["originals"]):
                    wanted.pop(n)
                    break
            else:
                issue("ADOPTION_MISMATCH")
        if len(actual) < len(relation.adoptions):
            issue("MISSING_ADOPTED", expected=len(relation.adoptions), actual=len(actual))
        row["comparison"] = "MATCH" if (before == len(findings)
            and all(row.get(side) in (None, "RECORDED") for side in ("sent", "available", "received"))
            and "DUPLICATE" not in (row["read"], row["adopted"])) else "DIFFERENCE"
        if before == len(findings) and (row.get("peer_integration") in {"NOT_INTEGRATED", "UNKNOWN"} or
                slot["channel"] in {"m1_input", "m2_input"} and not relation.adoptions):
            row["comparison"] = "UNKNOWN"
    except (*channels.RECORD_ERRORS, AttributeError, IndexError) as exc:
        row["comparison"] = "UNKNOWN"
        issue("USE_UNVERIFIED", error=str(exc))


def operator_copies(task, control, reference):
    """Compare the task's archived C03–05 copies against formal uses.

    The original paths in an archive are labels only. Do not open a signer's
    external permission files or require their continued availability.
    """
    from collections import Counter

    required = {}
    confirmation = (control.get("confirmation") or {}).get("value")
    if isinstance(confirmation, dict) and confirmation.get("confirmation_id"):
        required[confirmation["confirmation_id"]] = (
            "confirmation", confirmation,
            [{"confirmation": confirmation, "contract_sha256": confirmation["contract_sha256"]}])
    for row in control.get("uses", []):
        use = row["value"]
        grant = use["permission"]
        channel = "delivery_permission" if grant["operation"] == "deliver" else "execution_permission"
        required.setdefault(grant["permission_id"], (channel, grant, []))[2].append(use)

    def digest(value):
        return json_values.sha256_json(value, exact=True)

    archives = task / "control" / "handoffs"
    for folder in sorted(archives.glob("*")):
        try:
            manifest = load_record(folder / "expected.json")["manifest"]
            exchange.validate(manifest, event="channel_host_plan")
            run = manifest["run_id"]
            channel, original, adopted = required[run]
            transfer, = manifest["data"]["transfers"]
            if (folder.name != manifest["sha256"] or manifest["task_id"] != task.name
                    or manifest["contract_sha256"] != original["contract_sha256"]
                    or transfer["channel"] != channel or transfer["transfer_id"] != channel):
                raise ValueError("Archived transfer identity mismatch")
            # Only use paths actually present in this archive. The saved
            # inventories must cover exactly these copies, including re-reads.
            records = folder / "records"
            files = [folder / "expected.json", *records.rglob("*.json")]
            captured = {p.relative_to(folder).as_posix(): reference(p)["sha256"] for p in files}
            named = set()
            for index in folder.glob("archive-*.json"):
                for ref in load_record(index)["files"]:
                    name = ref["copy"]
                    if captured.get(name) != ref["original"]["sha256"]:
                        raise ValueError("An archived handoff copy changed or is missing")
                    named.add(name)
            if named != set(captured):
                raise ValueError("An archived handoff has no original-copy record")
            sides = Counter()
            for path in (records / "wire").glob("*/*/record.json"):
                msg = exchange.load(path)
                if msg["event"] == "channel_host_plan":
                    if msg["sha256"] != folder.name:
                        raise ValueError("Archived plan identity changed")
                elif (msg["data"]["plan_sha256"] != folder.name
                      or msg["data"]["transfer_id"] != channel
                      or not _same(msg["data"]["payload"]["value"], original)):
                    raise ValueError("Operator send or receipt differs from original")
                sides[msg["event"]] += 1
            if sides != {"channel_host_plan": 1, "channel_sent": 1, "channel_received": 1}:
                raise ValueError("Expected one plan, send and receipt per operator record")
            reads, uses = set(), Counter()
            for path in (records / "uses").glob("*.json"):
                record = load_record(path)
                if (record["plan_sha256"] != folder.name or record["transfer_id"] != channel
                        or record["source"] != exchange.ROUTES[channel][1]
                        or any(record[k] != manifest[k] for k in
                               ("run_id", "task_id", "object_id", "version", "contract_sha256"))):
                    raise ValueError("Archived consumer identity mismatch")
                if record["stage"] == "read" and _same(record["payload"], original):
                    if digest(record) in reads:
                        raise ValueError("Duplicate operator read")
                    reads.add(digest(record))
                elif record["stage"] == "adopted":
                    uses[digest(record["payload"])] += 1
                else:
                    raise ValueError("Archived read differs from original")
            if len(reads) < len(adopted) or uses != Counter(map(digest, adopted)):
                raise ValueError("Archived operator stages disagree with actual consumers")
            required.pop(run)
        except (*channels.RECORD_ERRORS, AttributeError, IndexError) as exc:
            yield {"code": "OPERATOR_COPY_MISMATCH", "file": str(folder.relative_to(task)), "error": str(exc)}
    for run, (channel, _, _) in required.items():
        yield {"code": "OPERATOR_COPY_MISSING", "file": "control/handoffs", "run_id": run, "transfer_id": channel}
