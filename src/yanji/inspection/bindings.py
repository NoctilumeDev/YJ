"""Follow one check from its frozen selection through the operands named by M.

All lookups are into the inventory built in this process. Paths written inside a
message, request, process record or receipt are never used for local file I/O.
"""
from __future__ import annotations

from collections import defaultdict
from pathlib import PurePosixPath, PureWindowsPath
import re

from veritrail.canonical import sha256_bytes, sha256_json
from veritrail.errors import VeriTrailError
from veritrail.jsonio import read_stable_bytes

from .. import exchange, json_values
from ..artifacts import checked_path, tree_identity
from ..contract import is_operand, validate_contract
from ..method import compiled_obligations
from ..processes import expand_argv
from ..proof import _id, make_plan
from ..record_io import bound_plan
from ..raw_bindings import ABSENT as NO_VALUE, field, valid_pointer


ERRORS = (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError, RecursionError, VeriTrailError)
SOURCE = "acceptance/acceptance-report.json"


def text(value):
    return value if isinstance(value, str) and value else None


def digest(value):
    return value if isinstance(value, str) and re.fullmatch("[a-f0-9]{64}", value) else None


def obj(value):
    return value if isinstance(value, dict) else {}


def rows(value):
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def show(value):
    """On the JS boundary an absent value is null. A JSON null is the text 'null'."""
    if value is NO_VALUE:
        return None
    return json_values.dumps(value, sort_keys=True, compact=True)


def unique(values, key):
    by_key = defaultdict(list)
    for i, item in enumerate(values if isinstance(values, list) else []):
        if isinstance(item, dict) and text(item.get(key)):
            by_key[item[key]].append((i, item))
    return {name: matches[0] for name, matches in by_key.items() if len(matches) == 1}


class Originals:
    """Read each named record from this node only, and check it against the dossier."""

    def __init__(self, output, node):
        self.output = output
        self.refs = {ref["name"]: ref for group in node["sections"].values() for ref in group
                     if not ref.get("origin") and not ref.get("generated")}
        self.cache = {}
        self.invalid = []

    def external(self, ref):
        try:
            raw = read_stable_bytes(checked_path(self.output / ref["path"]), label=ref["name"], max_bytes=32 << 20)
            if sha256_bytes(raw) == ref["sha256"]:
                return obj(json_values.loads(raw))
        except ERRORS:
            pass
        self.invalid.append(ref["name"])
        return {}

    def read(self, name):
        if name not in self.refs:
            return {}
        if name not in self.cache:
            ref = self.refs[name]
            try:
                raw = read_stable_bytes(checked_path(self.output / ref["path"]), label=name, max_bytes=32 << 20)
                if sha256_bytes(raw) != ref["sha256"]:
                    raise ValueError
                data = json_values.loads(raw)
                if not isinstance(data, dict):
                    raise ValueError
                self.cache[name] = data
            except ERRORS:
                self.invalid.append(name)
                self.cache[name] = {}
        return self.cache[name]

    def sha(self, name):
        return self.refs.get(name, {}).get("sha256")


def contract_at(files, name, expected):
    try:
        original = json_values.as_legacy(files.read(name))
        if digest(expected) and sha256_json(original) == expected:
            return validate_contract(original)
    except ERRORS:
        pass
    return {}


def selection_for(files, selection_name, tools, check):
    """Pack bytes identify one version. Selection and command arguments distinguish its uses."""
    try:
        doc = json_values.as_legacy(files.read(selection_name))
        identity = doc["identity"]
        if not (digest(tools) and tools == doc["sha256"] == sha256_json(identity)
                and sha256_json(identity["authorities"]) == sha256_json(doc["authorities"])):
            return {}
        chosen = doc["authorities"][check["id"]]
        adapter = check["adapter"]
        if adapter["kind"] == "command":
            version = digest(chosen["pack"]["sha256"])
            if (not version or chosen["kind"] != "command" or not chosen["pack"]["files"]
                    or sha256_json(chosen["spec"]) != sha256_json(adapter)
                    or chosen["sha256"] != sha256_json({k: v for k, v in chosen.items() if k != "sha256"})):
                return {}
            return dict(kind="pack", version=version, config=chosen["sha256"], selected=chosen)
        if sha256_json(chosen) == sha256_json(adapter) and identity["sources"]:
            # Built-ins have no individual pack. Use a conservative bundle key, never the domain name alone.
            bundle = dict(adapter=chosen, sources=identity["sources"], tools=identity["domain_tools"][chosen["domain"]],
                          platform=identity["platform"], python=identity["python"])
            return dict(kind="builtin_bundle", version=sha256_json(bundle), config=tools, selected=chosen)
    except ERRORS:
        pass
    return {}


def pack_status(selection, cid, task_files, files):
    """A previous digest can still be traced when its files have since disappeared."""
    if not selection:
        return "unverified", None
    if selection["kind"] == "builtin_bundle":
        sources = obj(obj(files.read("selection.json").get("identity")).get("sources"))
        if sources and all(files.sha("tool-sources/" + k) == v for k, v in sources.items()):
            return "sources_retained", None
        return "unverified", None
    authority = selection["selected"]
    matches = [name for name in task_files.refs if re.fullmatch(r"authorities/[0-9]{4,}/" + re.escape(cid)
                + r"/frozen\.json", name) and show(task_files.read(name)) == show(authority)]
    if len(matches) != 1:
        return "unverified", None
    name = matches[0]
    try:
        # Only the fixed sibling of a registered file. The recorded absolute root can be stale.
        frozen = checked_path(task_files.output / task_files.refs[name]["path"])
        snapshot = tree_identity(frozen.parent / "pack")
        if (snapshot["sha256"] == selection["version"]
                and snapshot["files"] == authority["pack"]["files"]):
            return "retained", name
        return "different", name
    except ERRORS:
        return "unverified", name


def public_question(files, cid, request, object_id):
    question = files.read(f"messages/request-{cid}.json")
    exchange.validate(question, event="check_request")
    if not (question["task_id"] == request["task_id"] and question["object_id"] == object_id
            and question["run_id"] == request["attempt_id"] and question["version"] == request["candidate_sha256"]
            and question["contract_sha256"] == request["contract_sha256"]
            and question["data"]["tools_sha256"] == request["tools_sha256"]
            and question["data"]["check_id"] == cid and question["data"]["created_at"] == request["created_at"]):
        raise ValueError("Checker request coordinates do not match")
    return question


def launch(files, cid, chosen, receipt, observation, request, object_id):
    """Check retained argv and stdin. A local process record cannot attest to internal use."""
    base = f"checks/{cid}/"
    process = files.read(base + "process/process.json")
    if not process:
        return "unobserved"
    if not chosen:
        return "unbound"
    try:
        current = process["cwd"]
        path = PureWindowsPath(current) if PureWindowsPath(current).drive else PurePosixPath(current)
        tokens = {
            "python": chosen["python"]["path"], "pack": chosen["pack"]["root"],
            "candidate": receipt["candidate"]["root"], "output": current,
            "request": str(path / "request.json"), "response": str(path / "response.json")}
        # Only a native public run has a plan. Reconstruct the retained
        # coordinate from the original cwd, including on a different OS.
        plans = [""]
        if len(path.parents) > 3:
            plans.append(str(path.parents[3] / "expected" / (request["attempt_id"] + ".json")))
        commands = []
        for plan in plans:
            command = expand_argv(chosen["spec"]["argv"], {**tokens, "handoff_plan": plan})
            command[0] = chosen["executable"]["path"]
            commands.append(command)
        question = (public_question(files, cid, request, object_id)
                    if "protocol" in chosen["spec"] else request)
        related = ["process/process.json", "process/stdin.json", "request.json"]
        if (not question or not all(files.sha(base + name) and
                files.sha(base + name) == receipt["files"].get(base + name) for name in related)
                or not path.is_absolute() or path.name != cid or path.parent.name != "checks"
                or path.parent.parent.name != request["attempt_id"]
                or show(process) != show(observation.get("process"))
                or show(question) != show(files.read(base + "request.json"))
                or show(question) != show(files.read(base + "process/stdin.json"))
                or process["argv"] not in commands):
            return "unbound"
        return "recorded" if type(process["pid"]) is int and process["pid"] > 0 else "unobserved"
    except ERRORS:
        return "unbound"


def retained(files, cid, observation, reply):
    """Take the union so that removing one link never erases the other side's claim."""
    claims = defaultdict(list)
    if isinstance(reply.get("raw_evidence"), list):
        for name in reply["raw_evidence"]:
            if text(name):
                claims[name].append(None)
    for item in rows(observation.get("raw_evidence")):
        if text(item.get("path")):
            claims[item["path"]].append(digest(item.get("sha256")))
    result = []
    for name, digests in claims.items():
        local = f"checks/{cid}/{name}"
        actual = files.sha(local)
        expected = [v for v in digests if v]
        state = ("absent" if not actual else "unverified" if len(expected) != 1 else
                 "retained" if actual == expected[0] else "different")
        result.append(dict(file=local, status=state))
    return result


def rule_source(files, request, contract):
    src = files.read(SOURCE)
    try:
        plan = make_plan(contract, request)
        saved = bound_plan(src, files.read("acceptance/sealed-acceptance-plan.json"),
                           recorded=files.read("result.json")["plan"], expected=plan["seal"]["digest"])
        if src["acceptance_id"] == _id("attempt-", request["attempt_id"]) and show(saved) == show(plan):
            return src
    except ERRORS:
        pass
    return {}


def binding(files, cid, source, request):
    """The same value under another check or another attempt is not the same evidence."""
    requirement = _id("check-", cid)
    _, row = unique(source.get("evidence_bindings"), "requirement_id").get(requirement, (None, {}))
    sha = digest(row.get("evidence_sha256"))
    _, entry = unique(source.get("evidence"), "sha256").get(sha, (None, {}))
    path = "acceptance/" + (text(entry.get("path")) or "")
    if not (sha and row.get("status") == "RESOLVED" and path.startswith("acceptance/evidence/")
            and files.sha(path) == sha and row.get("observation_spec_id") == _id("spec-", cid)
            and entry.get("evidence_type") == row.get("evidence_type") == _id("yanji.check.", cid)):
        return {}
    evidence = files.read(path)
    try:
        meta = evidence["metadata"]["veritrail_observation"]
        if (meta["collection_session_id"] == request["attempt_id"]
                and meta["request_seal_digest"] == sha256_json(request)
                and meta["plan_digest"] == source["plan"]["sha256"]
                and meta["observation_spec_digest"] == entry["observation_spec_digest"] == row["observation_spec_digest"]
                and evidence["evidence_type"] == entry["evidence_type"]
                and sha256_json(json_values.as_legacy(evidence["facts"])) == meta["facts_digest"] == entry["facts_digest"]):
            return dict(name=path, sha256=sha, facts=evidence["facts"])
    except ERRORS:
        pass
    return {}


def _compare_side(declared, actual, captured):
    """Record the exact check and path for each side. Never bind by array position."""
    if not is_operand(declared):
        return dict(literal=show(declared))
    cid, path = declared["check"], declared["path"]
    reply, observation, proof = captured[cid]
    key = path.split("/")[2].replace("~1", "/").replace("~0", "~")
    raw = field(reply, path)
    observed = field(observation, path)
    retained_value = field(proof, path)
    valid = obj(observation.get("fact_validity")).get(key)
    reported = (actual.get("requirement_id") == _id("check-", cid)
                and actual.get("path") == path and actual.get("kind") == "EVIDENCE"
                and actual.get("resolved") is True and "value" in actual)
    matches = bool(reported and proof and retained_value is not NO_VALUE
                   and actual.get("evidence_sha256") == proof["sha256"]
                   and show(actual["value"]) == show(retained_value))
    return dict(check_id=cid, path=path, reported=show(raw), observed=show(observed),
                validity=valid if type(valid) is bool else None,
                validity_pointer="/" + cid + "/fact_validity/" + path.split("/")[2],
                evidence=show(retained_value), adopted=show(actual["value"]) if reported else None,
                binding="linked" if matches else "unverified" if reported else "unresolved")


def _reply_state(files, cid, adapter, reply, request, object_id):
    if not reply:
        return "absent"
    if "protocol" not in adapter:
        return "local_only"
    try:
        question = public_question(files, cid, request, object_id)
        exchange.validate(reply, event="observation", parent=question)
        return "linked"
    except ERRORS:
        pass
    return "unverified"


def source_rows(bindings, observation, cid, file_digest):
    """Describe only the declared sources. Never use an attachment path for file I/O."""
    entries = rows(observation.get("raw_checks"))
    result = []
    for i, item in enumerate(bindings):
        name = f"checks/{cid}/" + item["file"]
        row = entries[i] if len(entries) == len(bindings) else {}
        pointer = row.get("pointer")
        status = row.get("status")
        linked = (all(row.get(k) == item[k] for k in ("fact", "file", "compare"))
                  and isinstance(status, str) and status in {
                      "match", "different", "missing_file", "missing_row", "duplicate_row", "invalid_rows",
                      "missing_field", "missing_fact", "expected_arrays", "expected_array", "expected_count", "unreadable"}
                  and (pointer is None or valid_pointer(pointer))
                  and (status == "missing_file" or
                       (digest(row.get("sha256")) and row["sha256"] == file_digest(name))))
        count = row.get("source_length")
        counted = item["compare"] == "array_length" and type(count) is int and count >= 0
        if item["compare"] == "array_length" and status in ("match", "different", "expected_count"):
            linked = linked and counted and pointer is not None
        source = dict(fact=item["fact"], file=name, compare=item["compare"],
                      status=status if linked else "unverified", pointer=pointer if linked else None,
                      host_pointer=f"/{cid}/raw_checks/{i}" if linked else None)
        if linked and counted and status in ("match", "different", "expected_count", "missing_fact"):
            source["source_length"] = count
        result.append(source)
    return result


def ledger_snapshots(files, check_id):
    """Only the built-in ledger observer defines these scenario folders and fields."""
    snapshots = {}
    for case in ("normal", "concurrent", "lost_ack", "rollback"):
        name = f"checks/{check_id}/{case}/snapshot.json"
        snapshots[case] = name if files.sha(name) else None
    return snapshots


def _collect(files, check, selection, request, source, receipt, object_id):
    cid = check["id"]
    base = "checks/" + cid + "/"
    observation = obj(files.read("observations.json").get(cid))
    reply_doc = files.read(base + "response.json")
    adapter = check["adapter"]
    reply = obj(reply_doc.get("data")) if "protocol" in adapter else reply_doc
    reply_state = _reply_state(files, cid, adapter, reply_doc, request, object_id)
    proof = binding(files, cid, source, request)
    process = files.read(base + "process/process.json")
    authority = selection.get("selected", {})
    execution = (launch(files, cid, authority, receipt, observation, request, object_id) if adapter["kind"] == "command"
                 else "observation_only" if observation else "unobserved")
    record = dict(check_id=cid, adapter=adapter["kind"], domain=adapter.get("domain"),
                  version=selection.get("version"), version_kind=selection.get("kind"),
                  configuration=selection.get("config"), execution=execution,
                  command_sha256=json_values.sha256_json(process["argv"]) if isinstance(process.get("argv"), list) else None,
                  process_status=text(process.get("status")), reply=reply_state, observation=bool(observation),
                  evidence=proof.get("name"), raw=retained(files, cid, observation, reply),
                  execution_complete=observation.get("execution_complete") if
                  type(observation.get("execution_complete")) is bool else None,
                  provenance={"checker_author": None, "candidate_author": None, "independent_custody": None,
                              "positive_control": None, "negative_control": None})
    if adapter["kind"] == "command":
        record["source_requirements"] = adapter.get("raw_bindings", [])
    if adapter.get("raw_bindings") and request:
        record["raw_checks"] = source_rows(adapter["raw_bindings"], observation, cid, files.sha)
    return record, ({} if reply_state == "unverified" else reply, observation, proof)


def _evidence_rules(check_id, results, request):
    """The plan requires three admission checks per checker, even if the report is incomplete."""
    for name, category, key, target in (
        ("complete", "SUFFICIENCY", "coverage", "COMPLETE"),
        ("request", "INTEGRITY", "request_seal_digest", sha256_json(request)),
        ("attempt", "INTEGRITY", "collection_session_id", request["attempt_id"]),
    ):
        rule_id = _id(name + "-", check_id)
        position, rule = results.get(rule_id, (None, {}))
        left, right = obj(rule.get("left")), obj(rule.get("right"))
        path = "/metadata/veritrail_observation/" + key
        matches = (rule.get("category") == category and rule.get("operator") == "eq"
                   and left.get("kind") == "EVIDENCE" and left.get("path") == path
                   and left.get("requirement_id") == _id("check-", check_id)
                   and right.get("kind") == "LITERAL" and right.get("value") == target)
        yield dict(rule_id=rule_id, field=path, expected=show(target),
                   observed=show(left["value"]) if matches and left.get("resolved") is True and "value" in left else None,
                   status=text(rule.get("status")) if matches else None,
                   pointer=f"/rule_results/{position}" if matches else None)


def inspect_contract(node, files, task_files, *, changed=False):
    """Keep the contract denominator when a check, reply, decision or entire attempt is missing."""
    attempt = node["kind"] == "attempt"
    request = files.read("request.json") if attempt else {}
    receipt = files.read("receipt.json") if attempt else {}
    if attempt:
        valid_request = (not changed and request.get("task_id") == node["task_id"]
                         and request.get("attempt_id") == node["run_id"]
                         and digest(request.get("candidate_sha256"))
                         and digest(request.get("contract_sha256"))
                         and digest(request.get("tools_sha256")))
        if not valid_request:
            node["coverage"] = "unknown"
            return
        contract_sha = request["contract_sha256"]
        node.update(contract_sha256=contract_sha, candidate_sha256=request["candidate_sha256"],
                    tools_sha256=request["tools_sha256"], created_at=text(request.get("created_at")))
        contract = contract_at(files, "contract.json", contract_sha)
        history = [name for name, ref in task_files.refs.items()
                   if ref.get("contract_sha256") == contract_sha and name.startswith("contracts/")]
        if not contract and len(history) == 1:
            contract = contract_at(task_files, history[0], contract_sha)
        selection_name = "selection.json"
        tools = request["tools_sha256"]
    else:
        rev = node.get("revision")
        if changed or type(rev) is not int or rev <= 0:
            node["coverage"] = "unknown"
            return
        contract = contract_at(files, f"contracts/{rev:04d}.json", node.get("contract_sha256"))
        selection_name = f"authorities/{rev:04d}/selection.json"
        tools = files.read(selection_name).get("sha256")
    if not contract:
        node["coverage"] = "unknown"
        return

    node.update(object_id=contract["id"], goal=contract["goal"], scope=contract["scope"],
                exclusions=contract["exclusions"], contract_version=str(contract["version"]),
                coverage="declared" if attempt else "current_contract", checks=[], rules=[])
    obligations = list(contract["obligations"])
    if attempt:
        try:
            obligations.extend(compiled_obligations(contract, request))
        except ERRORS:
            node["coverage"] = "partial"
    elif contract.get("diagnoses") or contract.get("experiments"):
        node["coverage"] = "partial"
    source = rule_source(files, request, contract) if attempt else {}
    if attempt and (not source or not files.sha("contract.json")):
        node["coverage"] = "partial"
    results = unique(source.get("rule_results"), "id")
    captured = {}
    for check in contract["checks"]:
        chosen = selection_for(files, selection_name, tools, check)
        record, captured[check["id"]] = _collect(
            files, check, chosen, request, source, receipt, contract["id"])
        record["archive"], record["frozen"] = pack_status(chosen, check["id"], task_files, files)
        if attempt:
            if record["adapter"] == "builtin" and record["domain"] == "ledger":
                record["ledger_snapshots"] = ledger_snapshots(files, record["check_id"])
            record["evidence_rules"] = list(_evidence_rules(check["id"], results, request))
            if any(r["status"] is None for r in record["evidence_rules"]):
                node["coverage"] = "partial"
        else:
            record["execution"] = "selection_only"
        node["checks"].append(record)
    if attempt and len(results) != len(rows(source.get("rule_results"))):
        node["coverage"] = "partial"
    for item in obligations:
        mid = _id("obligation-", item["id"])
        position, rule = results.get(mid, (None, {}))
        if rule.get("operator") != item["operator"]:
            position, rule = None, {}
            if attempt:
                node["coverage"] = "partial"
        row = dict(id=item["id"], kind=item["kind"], statement=item["statement"], operator=item["operator"],
                   rule_id=mid, status=text(rule.get("status")),
                   pointer=f"/rule_results/{position}" if position is not None else None)
        for side in ("left", "right"):
            row[side] = _compare_side(item[side], obj(rule.get(side)), captured)
        node["rules"].append(row)


def endpoint_values(node, ref, files):
    """Keep each writer's own reported values. Never reconstruct a missing end from the other."""
    cid = ref.get("check_id")
    if (ref.get("channel") != "checker_findings" or not cid
            or ref.get("side") not in ("sent", "received") or not node["rules"]):
        return None
    fields = sorted({op["path"] for rule in node["rules"] for op in (rule["left"], rule["right"])
                     if op.get("check_id") == cid})
    if not fields:
        return None
    try:
        outer = files.external(ref)
        current = outer["schema_version"] == exchange.HANDOFF_PROTOCOL
        message = outer["data"]["payload"]["value" if current else "message"]
        if current and isinstance(message, dict) and message.get("schema_version") != exchange.PROTOCOL:
            return "/data/payload/value", {p: show(field(message, p)) for p in fields}
        question = public_question(files, cid, files.read("request.json"), node["object_id"])
        exchange.validate(message, event="observation", parent=question)
        prefix = "/data/payload/value/data" if current else "/data/payload/message/data"
        return prefix, {p: show(field(message["data"], p)) for p in fields}
    except ERRORS:
        return None


def report_matches(report, history, state, inventory):
    """Match a saved observation to a task snapshot without redoing the review."""
    return bool(inventory and report.get("task_files_sha256") == inventory
                and history.get("status") == "COMMITTED"
                and show(report.get("history")) == show(history) and show(report.get("state")) == show(state))


def delivery_matches(row, run, task_id):
    """Check the identity of a saved observation without opening its target."""
    keys = ("attempt_id", "contract_sha256", "candidate_sha256", "receipt_sha256", "published", "status")
    if (row.get("task_id") != task_id or row.get("delivery_id") != run["run_id"]
            or row.get("destination") != run.get("destination")
            or any(k not in row or show(row[k]) != show(run.get(k)) for k in keys)):
        return False
    if row.get("readback") == "MATCH":
        return bool(row.get("destination") and digest(row["candidate_sha256"]) and digest(row["receipt_sha256"])
                    and row.get("actual_sha256") == row["candidate_sha256"]
                    and row.get("actual_receipt_sha256") == row["receipt_sha256"])
    return True


def delivery_observation(report, digest, position, row):
    return dict(report_sha256=digest, generated_at=report["generated_at"], scope=report["scope"],
                pointer=f"/deliveries/{position}", **{key: row.get(key) for key in (
                    "delivery_id", "attempt_id", "destination", "candidate_sha256", "readback",
                    "receipt_sha256", "actual_sha256", "actual_receipt_sha256")})
