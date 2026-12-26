"""Keep a record at each end of a handoff. Reviewers have no delivery authority."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
import os
from pathlib import Path
import uuid

from veritrail.canonical import sha256_bytes
from veritrail.jsonio import read_stable_bytes
from veritrail.errors import VeriTrailError

from . import exchange, json_values
from .json_values import sha256_json
from .artifacts import checked_path


def compare_inventory(required, planned, sent, received):
    """Compare occurrence IDs within a single scope. None means unknown.

    The caller must derive required from an independent original and keep
    repetitions in every list. This function never grants a business verdict.
    """
    sources = dict(required=required, planned=planned, sent=sent, received=received)
    counts = {}
    for key, ids in sources.items():
        if ids is None:
            continue
        if not isinstance(ids, (tuple, list)) or any(not isinstance(i, str) or not i.strip() for i in ids):
            raise ValueError("Each handoff needs a nonempty occurrence ID")
        counts[key] = Counter(ids)
    duplicates = {k: sorted(i for i, n in c.items() if n > 1) for k, c in counts.items()}
    unknown = [k for k in sources if k not in counts]
    if duplicates.get("required"):
        unknown.append("required")
    basis = set(counts["required"]) if "required" not in unknown else None
    missing, extra = {}, {}
    if basis is not None:
        for key in ("planned", "sent", "received"):
            if key in counts:
                missing[key] = sorted(basis - counts[key].keys())
                extra[key] = sorted(counts[key].keys() - basis)
    return dict(unknown=unknown, duplicates=duplicates, missing=missing, extra=extra,
                counts={k: dict(c) for k, c in counts.items()})


def compare_cases(required, observed, reported):
    """Check one exact-value test set. Each row needs an explicit case ID.

    required is the original question list, independent of the test runner.
    Only this list can specify value_only, where the checker supplies a
    value for M to compare and owes no separate pass/fail statement.
    observed comes from the execution source. reported comes from the checker.
    Missing information stays visible even if two wrong values agree.
    """
    issues = []

    def issue(code, key, field):
        issues.append({"code": code, "case_id": key, "field": field})

    def check_fields(key, source, row, names):
        # Missing/ambiguous rows already have a row-level finding. A recorded
        # null is present. Account for each missing member only once.
        if row is not None:
            for name in names:
                if name not in row:
                    issue("MISSING_FIELD", key, source + "." + name)

    def compare(key, left, a, right, b, code, field):
        if a in left and b in right and sha256_json(left[a]) != sha256_json(right[b]):
            issue(code, key, field)

    def group(rows, side):
        index = defaultdict(list)
        calls = defaultdict(list)
        for row in rows:
            key = row.get("case_id") if isinstance(row, dict) else None
            if not isinstance(key, str) or not key.strip():
                issue("MISSING_ID", "", side + ".case_id")
                continue
            index[key].append(row)
            call = row.get("call_id")
            if isinstance(call, str) and call.strip():
                calls[call].append(key)
            elif side != "required" or "call_id" in row:
                issue("MISSING_ID", key, side + ".call_id")
        for keys in calls.values():
            if len(keys) > 1:
                for key in keys:
                    issue("REUSED_CALL", key, side + ".call_id")
        return index

    plan = group(required, "required")
    runs = group(observed, "observed")
    checks = group(reported, "reported")
    if not plan:
        issue("NO_REQUIREMENTS", "", "required")
    for key in sorted(set(plan) | set(runs) | set(checks)):
        rows = [plan[key], runs[key], checks[key]]
        for side, items in zip(("required", "observed", "reported"), rows):
            if len(items) != 1:
                issue("DUPLICATE" if items else "UNEXPECTED" if side == "required" else "MISSING", key, side)
        wanted, actual, claim = [items[0] if len(items) == 1 else None for items in rows]
        # The question establishes each source's obligations, even when
        # the other source is absent. Only compare values that exist.
        if wanted:
            check_fields(key, "required", wanted, ("args", "expected"))
            check_fields(key, "observed", actual, ("args", "value"))
            check_fields(key, "reported", claim, ("args", "value"))
            if wanted.get("report_mode") != "value_only":
                check_fields(key, "reported", claim, ("compared", "passed"))
        if wanted and actual:
            compare(key, wanted, "args", actual, "args", "WRONG_INPUT", "observed.args")
            for field in ("call_id", "task_id", "object_id", "version", "contract_sha256", "run_id",
                          "check_id", "request_sha256", "stdout_sha256"):
                if field in wanted:
                    if field != "call_id":
                        check_fields(key, "observed", actual, (field,))
                    compare(key, wanted, field, actual, field, "WRONG_TARGET", "observed." + field)
        elif wanted and claim:
            # Without the observer we can still compare a claim to the plan.
            # Keep the missing observation. A claim cannot fill that gap.
            for field in ("args", "call_id", "task_id", "object_id", "version", "contract_sha256", "run_id",
                          "check_id", "request_sha256", "stdout_sha256"):
                if field in wanted and field in claim:
                    compare(key, wanted, field, claim, field, "CLAIM_DIFFERS", "reported." + field)
        if actual and claim:
            for field in ("task_id", "object_id", "version", "contract_sha256", "run_id",
                          "check_id", "call_id", "request_sha256", "stdout_sha256"):
                if field in actual or field in claim:
                    # group() already reports missing call IDs. Planned
                    # source fields have already been checked above.
                    if field != "call_id":
                        if not wanted or field not in wanted:
                            check_fields(key, "observed", actual, (field,))
                        check_fields(key, "reported", claim, (field,))
                    compare(key, actual, field, claim, field, "WRONG_SOURCE", "reported." + field)
            compare(key, actual, "args", claim, "args", "REPORTED_INPUT", "reported.args")
            compare(key, actual, "value", claim, "value", "CHANGED_OUTPUT", "reported.value")
        if claim and wanted:
            value_only = wanted.get("report_mode") == "value_only"
            if not value_only or "compared" in claim:
                compare(key, claim, "value", claim, "compared", "CHANGED_COMPARISON", "reported.compared")
            # A value-only reporter owes no comparison. If it volunteers a
            # verdict, check it without filling in any fields on its behalf.
            field = "value" if value_only and "compared" not in claim else "compared"
            if "expected" in wanted and field in claim and "passed" in claim:
                if claim["passed"] is not (sha256_json(claim[field]) == sha256_json(wanted["expected"])):
                    issue("WRONG_COMPARISON", key, "reported.passed")
    return issues


_SCOPE = ("task_id", "object_id", "version", "contract_sha256", "run_id")
_SLOT = ("transfer_id", "channel", "check_id", "case_id", "call_id", "delivery_id")
_CASE = ("check_id", "case_id", "call_id")
RECORD_ERRORS = (OSError, ValueError, TypeError, KeyError, RecursionError, VeriTrailError)


def transfer(transfer_id, channel, *, check_id=None, case_id=None, call_id=None,
             delivery_id=None, required=None):
    """Declare one expected handoff. Repeated deliveries get separate IDs."""
    return dict(transfer_id=transfer_id, channel=channel, check_id=check_id,
                case_id=case_id, call_id=call_id, delivery_id=delivery_id,
                required={} if required is None else required)


def host_only(slot):
    """A plain command supplies a JSON file but no independent peer journal."""
    return (slot["channel"] in {"check_request", "checker_findings", "assignment", "claim", "agent_report"}
            and slot["required"] == {"peer": "NOT_INTEGRATED"})


def peer_side(slot):
    if host_only(slot):
        return "received" if slot["channel"] in {"check_request", "assignment"} else "sent"


def plan(*, task_id, object_id, version, contract_sha256, run_id, transfers,
         comparisons=(), links=(), actions=(), by_host=False, protocol=exchange.PROTOCOL):
    event = "channel_host_plan" if by_host else "channel_plan"
    return exchange.make(event, task_id=task_id, object_id=object_id, protocol=protocol,
                         version=version, run_id=run_id, contract_sha256=contract_sha256,
                         data={"transfers": list(transfers), "comparisons": list(comparisons), "actions": list(actions),
                               "links": list(links)})


def validate_plan(message):
    data = message["data"]
    index = {row["transfer_id"]: row for row in data["transfers"]}
    if len(index) != len(data["transfers"]) or message["missing"]:
        raise ValueError("Need a complete list of unique handoffs")
    requests = set()
    for row in index.values():
        if row["channel"] in exchange.REVIEW_ROUTES and (not row["check_id"] or not message["version"]):
            raise ValueError("A checker review needs a checker and an object version")
        if row["channel"] == "check_request" and "message" in row["required"]:
            request = exchange.validate(row["required"]["message"], event="check_request")
            if (any(request[k] != message[k] for k in _SCOPE) or row["check_id"] in requests
                    or request["data"]["check_id"] != row["check_id"]):
                raise ValueError("The original check request must match this run and be unique")
            requests.add(row["check_id"])
        if row["channel"] in ("verdict", "delivery", "delivery_permission", "readback") and not row["delivery_id"]:
            raise ValueError("A delivery needs its own ID")
        if row["channel"] in ("tool_request", "dispatch", "execution", "tool_result", "tool_reply") and not row["call_id"]:
            raise ValueError("A call needs its own ID")
        if row["channel"] in ("verdict", "delivery", "readback", "execution",
                              "business_evidence", "checker_findings") and not message["version"]:
            raise ValueError("This handoff needs an object version")
    for link in data["links"]:
        if (link["from_id"] == link["to_id"] or link["from_id"] not in index or link["to_id"] not in index):
            raise ValueError("A link needs two different planned handoffs")
    action_ids = set()
    for pair in data["actions"]:
        permission = index.get(pair["permission_id"])
        action = index.get(pair["action_id"])
        if not permission or not action or pair["action_id"] in action_ids:
            raise ValueError("Match an action to exactly one planned permission")
        action_ids.add(pair["action_id"])
        expected = {"delivery_permission": ("delivery", "delivery_id"),
                    "execution_permission": ("execution", "call_id")}.get(permission["channel"])
        if not expected or action["channel"] != expected[0] or action[expected[1]] != permission[expected[1]]:
            raise ValueError("The permission needs to refer to this action")
    keys, calls = set(), set()
    for comparison in data["comparisons"]:
        source = index.get(comparison["observation_id"])
        report = index.get(comparison["report_id"])
        if (not source or not report or source["channel"] not in ("execution", "business_evidence")
                or report["channel"] != "checker_findings"
                or any(not source[k] or source[k] != report[k] for k in _CASE)):
            raise ValueError("Match each case to its execution and checker report")
        key = (source["check_id"], source["case_id"])
        if key in keys or source["call_id"] in calls:
            raise ValueError("Exact comparisons require distinct cases and calls")
        keys.add(key)
        calls.add(source["call_id"])


def endpoint(side, *, task_id, object_id, version, contract_sha256, run_id, plan_sha256,
             route, payload, missing=(), evidence=(), protocol=exchange.PROTOCOL):
    """Each writer supplies what it actually sent or received, including IDs."""
    if side not in ("sent", "received", "available"):
        raise ValueError("Unknown end of a handoff")
    return exchange.make("channel_" + side, task_id=task_id, object_id=object_id, protocol=protocol,
                         version=version, run_id=run_id, contract_sha256=contract_sha256,
                         data={**{k: route[k] for k in _SLOT}, "plan_sha256": plan_sha256,
                               "payload": payload}, missing=missing, evidence=evidence)


def _files(directory, message):
    for item in message["evidence"]:
        # Attachments are local to a single writer and event.
        name = item["path"]
        reserved = os.path.isreserved(name) if hasattr(os.path, "isreserved") else (
            os.name == "nt" and Path(name).is_reserved())
        if "/" in name or name.casefold() == "record.json" or name.endswith((" ", ".")) or reserved:
            raise ValueError("Use a plain attachment filename")
        yield checked_path(directory / name, exists=False), item["sha256"]


def record(root, message, *, attachments=None):
    """Append one independent observation. A retry remains visible as a duplicate."""
    exchange.validate(message)
    if not message["event"].startswith("channel_"):
        raise ValueError("Expected a channel message")
    directory = checked_path(Path(root) / message["source"] / uuid.uuid4().hex, exists=False)
    attachments = attachments or {}
    files = list(_files(directory, message))
    if (set(attachments) != {path.name for path, _ in files}
            or any(sha256_bytes(attachments[p.name]) != digest for p, digest in files)):
        raise ValueError("Attachment bytes differ from the message")
    directory.mkdir(parents=True, exist_ok=False)
    for path, _ in files:
        with path.open("xb") as stream:
            stream.write(attachments[path.name])
    path = directory / "record.json"
    exchange.save(path, message)
    return path


def _inventory(root):
    entries = {}
    for role in sorted(root.iterdir()):
        try:
            if not checked_path(role).is_dir():
                raise ValueError
            directories = sorted(role.iterdir())
        except RECORD_ERRORS:
            entries[role.name] = None
            continue
        for folder in directories:
            name = folder.relative_to(root).as_posix()
            try:
                path = checked_path(folder / "record.json")
                name += "/record.json"
                raw = read_stable_bytes(path, label="handoff", max_bytes=32 * 1024 * 1024)
                entries[name] = sha256_bytes(raw)
            except RECORD_ERRORS:
                entries[name] = None
    return entries


def _now():
    return datetime.now(timezone.utc).isoformat()


def _same(a, b):
    return sha256_json(a) == sha256_json(b)


def review_channels(root: Path, *, pins=(), selected_plan=None):
    """Compare independent records against the agreed list. Never call delivery."""
    root = checked_path(Path(root))
    inventory = _inventory(root)
    records, issues, plans, endpoints, comparisons = [], [], {}, defaultdict(list), []
    last_read = {}

    def issue(code, file, zh, en, **details):
        issues.append(dict(code=code, file=file, zh=zh, en=en, task_id=None) | details)

    for name, digest in inventory.items():
        try:
            if digest is None:
                raise ValueError
            entry = root / name
            msg = exchange.load(entry)
            if not msg["event"].startswith("channel_") or msg["source"] != entry.parent.parent.name:
                raise ValueError
            side = msg["event"].removeprefix("channel_")
            if side == "host_plan":
                side = "plan"
            data = msg["data"]
            if selected_plan is not None and data.get("plan_sha256", msg["sha256"]) != selected_plan:
                continue  # An explicitly selected directory can serve more than one run.
            task = msg["task_id"]
            meta = {k: msg[k] for k in (*_SCOPE, "source", "recorded_at")}
            meta.update({k: data.get(k) for k in _SLOT})
            meta.update(path=name, sha256=digest, side=side, message_sha256=msg["sha256"],
                        plan_sha256=data.get("plan_sha256", msg["sha256"]))
            if "message" in data.get("payload", {}):
                meta["public_message_sha256"] = sha256_json(data["payload"]["message"])
            elif (msg["schema_version"] == exchange.HANDOFF_PROTOCOL
                  and meta["channel"] in {"check_request", "checker_findings"}
                  and "value" in data.get("payload", {})):
                meta["public_message_sha256"] = sha256_json(data["payload"]["value"])
            if side == "plan":
                meta["wire_protocol"] = msg["schema_version"]
                meta["transfers"] = [{k: slot[k] for k in _SLOT} for slot in data["transfers"]]
            records.append(meta)
            last_read[msg["source"]] = _now()
            if side == "plan":
                if msg["sha256"] in plans:
                    issue("DUPLICATE_PLAN", name, "同一份清单出现了多次。", "The same plan appears more than once.", task_id=task)
                else:
                    plans[msg["sha256"]] = (name, msg)
            else:
                endpoints[data["plan_sha256"]].append((name, msg))
            if msg["missing"]:
                issue("DECLARED_MISSING", name, "记录方说明有资料缺失。", "The writer reported missing information.",
                      task_id=task, missing=msg["missing"])
            try:
                for path, expected in _files(entry.parent, msg):
                    raw = read_stable_bytes(checked_path(path), label="attachment", max_bytes=32 * 1024 * 1024)
                    if sha256_bytes(raw) != expected:
                        raise ValueError
            except RECORD_ERRORS:
                issue("ATTACHMENT", name, "附件缺失、已改变或无法读取。",
                      "An attachment is missing, changed or unreadable.", task_id=task)
        except json_values.PrecisionLoss as exc:
            # This file is still available for inspection. Do not infer a task or writer.
            issue("PRECISION_LOSS", name,
                  f"旧格式无法保留 {exc.location} 的小数精度，请核对原件。",
                  f"The old format loses precision at {exc.location}. Check the original record.",
                  field=exc.pointer, file_sha256=digest)
        except RECORD_ERRORS:
            issue("INVALID_RECORD", name, "记录不完整、位置不对或内容与摘要不符。",
                  "A record is incomplete, misplaced or inconsistent with its digest.")

    if not plans:
        issue("NO_PLAN", ".", "没有找到原定清单，无法知道缺了哪些交接。",
              "No plan found. Missing handoffs cannot be counted.")
    pinned = set(pins)
    for digest in sorted(pinned - plans.keys()):
        issue("MISSING_PLAN", ".", "找不到事先保存的那份清单。",
              "The plan with the supplied digest is missing.", plan_sha256=digest)
    scopes = set()
    for digest, (name, msg) in plans.items():
        if pinned and digest not in pinned:
            issue("OTHER_PLAN", name, "这份清单不在指定范围内。", "This plan was not on the supplied list.",
                  task_id=msg["task_id"])
        scope = tuple(msg[k] for k in _SCOPE)
        if scope in scopes:
            issue("CONFLICTING_PLANS", name, "同一次运行有多份不同的清单。",
                  "This run has conflicting plans.", task_id=msg["task_id"])
        scopes.add(scope)
        _review_plan(name, msg, endpoints.pop(digest, []), issues, comparisons)
    for group in endpoints.values():
        for name, msg in group:
            issue("UNKNOWN_PLAN", name, "这条记录找不到对应的清单。",
                  "No matching plan for this record.", task_id=msg["task_id"])
    if _inventory(root) != inventory:
        issue("CHANGED_DURING_REVIEW", ".", "核对期间记录有变化，请重新核对。",
              "Records changed during review. Check again.")
    limits = ["local-files", "sender-identity-not-authenticated", "no-proof-of-human-reading",
              "standalone-review-does-not-establish-contract-coverage"]
    if not pinned:
        limits.append("no-independent-plan-digest")
    return dict(schema_version="yanji-channels/1", generated_at=_now(), last_read_at=last_read,
                plans=len(plans), expected_transfers=sum(len(p["data"]["transfers"]) for _, p in plans.values()),
                records=records, comparisons=comparisons, findings=issues, limits=limits)



def _review_plan(filename, message, entries, issues, comparisons):
    data = message["data"]
    slots = {s["transfer_id"]: s for s in data["transfers"]}
    ends = defaultdict(list)
    sent = {}
    scope = {k: message[k] for k in _SCOPE}
    requests = {s["check_id"]: s["required"]["message"] for s in slots.values()
                if s["channel"] == "check_request" and isinstance(s["required"].get("message"), dict)}

    def issue(code, file, tid, zh, en, **details):
        issues.append(dict(code=code, file=file, transfer_id=tid, zh=zh, en=en,
                           **scope, **details))

    for name, msg in entries:
        row = msg["data"]
        tid = row["transfer_id"]
        if tid not in slots:
            issue("UNEXPECTED", name, tid, "原清单里没有这次交接。", "This handoff was not planned.")
            continue
        slot = slots[tid]
        side = msg["event"].removeprefix("channel_")
        if msg["schema_version"] != message["schema_version"]:
            issue("WRONG_PROFILE", name, tid, "交接记录与清单约定的数值格式不同。",
                  "This record uses a different number format from the plan.",
                  side=side)
            continue
        wrong = [k for k in _SCOPE if msg[k] != scope[k]] + [k for k in _SLOT if row[k] != slot[k]]
        if wrong:
            issue("WRONG_TARGET", name, tid, "这条记录和原定的任务、对象或调用对不上。",
                  "The task, object or call differs from the plan.", fields=wrong, side=side, location="envelope")
            continue
        ends[tid, side].append((name, msg))
        payload = row["payload"]
        # Both ends can faithfully pass along the same wrong record.
        embedded = {k: payload[k] for k in (*_SCOPE, *_SLOT) if k in payload}
        wrong = [k for k, v in embedded.items() if not _same(v, (scope | slot)[k])]
        if wrong:
            issue("WRONG_TARGET", name, tid, "记录里的编号或版本和这次交接对不上。",
                  "The enclosed identifiers or version differ from this handoff.", fields=wrong, side=side, location="payload")
        if not payload and not msg["evidence"]:
            issue("EMPTY", name, tid, "这条记录没有留下内容或附件。",
                  "The record contains neither content nor an attachment.", side=side)
        if row["channel"] == "checker_findings" and row["check_id"] in requests:
            try:
                exchange.validate(payload.get("message"), event="observation", parent=requests[row["check_id"]])
            except RECORD_ERRORS:
                issue("WRONG_REPLY", name, tid, "检查器回复与原请求对不上。",
                      "The checker reply does not match the original request.", side=side)
        for k, v in slot["required"].items():
            if k not in row["payload"] or not _same(v, row["payload"][k]):
                issue("WRONG_CONTENT", name, tid, "收到或发出的内容与原先的约定不同。",
                      "The recorded content differs from the original requirement.", field=k, side=side)

    for tid, slot in slots.items():
        sender, recipient = exchange.HANDOFF_ROUTES[slot["channel"]]
        target = "available" if recipient == "operator" else "received"
        for side, role in (("sent", sender), (target, recipient)):
            copies = ends[tid, side]
            if message["schema_version"] == exchange.HANDOFF_PROTOCOL and side == peer_side(slot):
                if copies:
                    issue("UNEXPECTED_PEER", copies[0][0], tid, "这次命令未接入对端记录，无法核实对端声明。",
                          "This command did not use a peer recorder. The claimed peer record is unverified.", side=side)
                continue
            if not copies:
                issue("MISSING", filename, tid, "缺少这端的记录，不能确定发生了什么。",
                      "Missing record at this end. What happened is unknown.", side=side, source=role)
            elif len(copies) > 1:
                issue("DUPLICATE", copies[0][0], tid, "同一次交接有多份记录，不能任选一份。",
                      "Several records for the same handoff. None was selected.", side=side,
                      files=[p for p, _ in copies], source=role)
        if len(ends[tid, "sent"]) != 1:
            continue
        path, first = ends[tid, "sent"][0]
        sent[tid] = first["data"]["payload"]
        if len(ends[tid, target]) != 1:
            continue
        second_path, second = ends[tid, target][0]
        if (message["schema_version"] == exchange.HANDOFF_PROTOCOL
                and datetime.fromisoformat(first["recorded_at"].replace("Z", "+00:00"))
                > datetime.fromisoformat(second["recorded_at"].replace("Z", "+00:00"))):
            issue("TIME_ORDER", second_path, tid, "本机记录的发送时间晚于接收或可查阅时间。",
                  "The local send time is later than receipt or availability.", original=path,
                  sent_at=first["recorded_at"], recipient_at=second["recorded_at"], recipient_side=target)
        left, right = sent[tid], second["data"]["payload"]
        fields = [k for k in sorted(set(left) | set(right))
                  if k not in left or k not in right or not _same(left[k], right[k])]
        if sorted(first["missing"]) != sorted(second["missing"]):
            fields.append("missing")
        if ({e["path"]: e["sha256"] for e in first["evidence"]}
                != {e["path"]: e["sha256"] for e in second["evidence"]}):
            fields.append("evidence")
        if fields:
            changes = _differences(left, right)
            issue("DIFFERENT", second_path, tid, "两端保存的内容不同。", "The two ends recorded different content.",
                  original=path, fields=fields, changes=changes, recipient_side=target)

    for rule in data["links"]:
        a, b = sent.get(rule["from_id"], {}), sent.get(rule["to_id"], {})
        ka, kb = rule["from_field"], rule["to_field"]
        if ka not in a or kb not in b or not _same(a[ka], b[kb]):
            issue("LINK", filename, rule["to_id"], "两次交接的对应值不同或缺失。",
                  "Linked values differ or are missing.", link=rule)
    for pair in data["actions"]:
        pid, aid = pair["permission_id"], pair["action_id"]
        reason = _authority(sent.get(pid, {}), sent.get(aid, {}))
        if reason:
            issue("AUTHORIZATION", filename, aid, *reason, permission_id=pid)

    for rule in data["comparisons"]:
        oid, rid = rule["observation_id"], rule["report_id"]
        key = {k: slots[oid][k] for k in _CASE}
        required = dict(**key, args=rule["args"], expected=rule["expected"])
        if "report_mode" in rule:
            required["report_mode"] = rule["report_mode"]
        # IDs come from the observed envelope. A conflicting embedded ID must
        # remain visible. Never replace an observed argument with a planned one.
        def rows(tid):
            if tid not in sent:
                return []
            return [{**key, **sent[tid]}]

        actual, reported = rows(oid), rows(rid)
        differences = compare_cases([required], actual, reported)
        for finding in differences:
            field = finding["field"]
            tid = oid if field.startswith("observed") else rid
            file = filename
            text = _CASE_TEXT.get(finding["code"], _CASE_DEFAULT)
            details = {}
            if finding["code"] == "MISSING_FIELD":
                # The plan defines the comparison. Only a unique sender
                # record can locate a missing member in that sender's data.
                if field.startswith("required."):
                    tid = None
                    text = (f"约定中缺少字段 {field}。", f"The plan lacks {field}.")
                else:
                    file, sender = ends[tid, "sent"][0]
                    details = dict(side="sent", source=sender["source"])
                    if tid == oid:
                        text = (f"原始观察记录缺少字段 {field}。", f"The original observation lacks {field}.")
                    else:
                        text = (f"检查器上报记录缺少字段 {field}。", f"The checker report lacks {field}.")
            issue(finding["code"], file, tid, *text, check_id=key["check_id"],
                  case_id=key["case_id"], field=field, **details)
        comparisons.append(dict(**scope, **key, observation_id=oid, report_id=rid,
                                required=required, observed=actual, reported=reported,
                                differences=differences))


_CASE_DEFAULT = ("缺少记录或编号对不上，无法完整核对这项检查。", "Missing or mismatched records for this check.")
_CASE_TEXT = {
    "WRONG_INPUT": ("实际运行的输入与要求不同，不能用这次结果回答原问题。",
                    "The input changed. This run did not test the requested case."),
    "CHANGED_OUTPUT": ("检查器记录的输出和执行端的原件不同。",
                       "The checker recorded a different output from the execution source."),
    "CHANGED_COMPARISON": ("检查器拿来比较的值和它记录的输出不同。",
                           "The checker compared a different value from its recorded output."),
    "WRONG_COMPARISON": ("按约定比较后，结果和检查器的判断不一致。",
                         "The checker's answer disagrees with the exact comparison."),
    "REPORTED_INPUT": ("检查器记录的输入与执行端不同。", "The checker and runner recorded different inputs."),
    "WRONG_SOURCE": ("检查器引用的记录和这次调用对不上。", "The checker cited a different source or call."),
    "CLAIM_DIFFERS": ("上报内容与约定不同，实际情况缺少独立记录。",
                      "The claim differs from the plan. No independent observation confirms what ran."),
}


def _authority(permission, action):
    """Compare one explicit decision with the actual action time and target."""
    def time(value):
        t = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if t.tzinfo is None:
            raise ValueError
        return t

    try:
        if permission["decision"] != "allow":
            return "记录里没有同意这次操作。", "The recorded decision did not allow this action."
        for key in ("authorization_id", "action", "target"):
            if not isinstance(action[key], str) or not action[key].strip() or action[key] != permission[key]:
                return "授权编号、动作或对象对不上。", "The authorization ID, action or target differs."
        at = time(action["acted_at"])
        if not time(permission["valid_from"]) <= at < time(permission["expires_at"]):
            return "实际操作时授权尚未生效或已过期。", "The action was outside the permission period."
        if permission["revoked_at"] is not None and at >= time(permission["revoked_at"]):
            return "实际操作时授权已撤销。", "Permission had been revoked before or at the time of the action."
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
        return "缺少可核对的授权或操作记录。", "The authorization or action record is incomplete."


def _differences(left, right, path=""):
    """Show differences in content before timestamps or derived digests."""
    if isinstance(left, dict) and isinstance(right, dict):
        differences = []
        for k in sorted(set(left) | set(right), key=lambda key: (key in ("recorded_at", "sha256"), key)):
            pointer = path + "/" + k.replace("~", "~0").replace("/", "~1")
            if k in left and k in right:
                if not _same(left[k], right[k]):
                    differences.extend(_differences(left[k], right[k], pointer))
            elif k in left:
                differences.append({"field": pointer, "sent": left[k]})
            else:
                differences.append({"field": pointer, "received": right[k]})
        return differences
    return [{"field": path, "sent": left, "received": right}]


def describe_changes(item, language):
    def show(row, side):
        if side not in row:
            return "缺少" if language == "zh" else "missing"
        return json_values.dumps(row[side], ensure_ascii=False)

    values = []
    for row in item.get("changes", []):
        field = row["field"]
        if field in {"/message/recorded_at", "/message/sha256", "/value/recorded_at", "/value/sha256"}:
            continue  # The complete list remains in the JSON report.
        a, b = show(row, "sent"), show(row, "received")
        if item.get("recipient_side") == "available":
            values.append(f"{field} 发出 {a}，可供查阅 {b}。" if language == "zh"
                          else f"{field} · Sent {a}, available for review {b}.")
        else:
            values.append(f"{field} 发出 {a}，收到 {b}。" if language == "zh"
                          else f"{field} · Sent {a}, received {b}.")
    return " ".join(values)


def render_channels(report, language, details=False):
    def t(zh, en):
        return en if language == "en" else zh

    n, planned = len(report["findings"]), report["expected_transfers"]
    lines = [t(f"清单列了 {planned} 次交接，核对时发现 {n} 个问题。",
               f"Planned handoffs · {planned}   Issues found · {n}"), report["generated_at"]]
    for issue in report["findings"]:
        label = " · ".join(str(issue[k]) for k in ("task_id", "transfer_id", "case_id", "side") if issue.get(k))
        lines.append(" ".join(s for s in (label, issue[language], describe_changes(issue, language), issue["file"]) if s))
    for case in report["comparisons"]:
        if details or case["differences"]:
            lines.append(case["case_id"])
            for label, row in [(t("约定", "Requested"), case["required"]),
                               (t("实际", "Observed"), next(iter(case["observed"]), {})),
                               (t("上报", "Reported"), next(iter(case["reported"]), {}))]:
                lines.append(label + " " + json_values.dumps(row, ensure_ascii=False))
    if "no-independent-plan-digest" in report["limits"]:
        lines.append(t("未提供另存的清单摘要，无法确认清单是否齐全。",
                       "No separate plan digest supplied. The list may be incomplete."))
    if "contract_inventories" not in report:
        lines.append(t("这里只核对交接记录。清单有没有漏掉合同要求，还要查当时的合同。",
                       "This review covers handoffs only. Compare the list with the original contract to check for omissions."))
    lines.append(t("仅核对本机记录。不能确认记录者身份，也不能证明人读过或同意。由你决定怎么处理。",
                   "Local records only. Writer identity, reading and consent are unverified. You decide what to do."))
    return "\n".join(lines)
