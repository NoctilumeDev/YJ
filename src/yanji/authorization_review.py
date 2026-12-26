"""Read prior grants, consumed uses and actual actions independently.

Nothing in this module signs a grant, runs code, or changes a historical result.
All file reads are relative to the inspected task, including when it was moved.
"""
from __future__ import annotations

from collections import Counter
from pathlib import Path
import re

from veritrail.canonical import sha256_bytes, sha256_json
from veritrail.errors import VeriTrailError
from veritrail.jsonio import read_stable_bytes

from .artifacts import checked_path
from .record_io import load_record

_ERRORS = (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError, RecursionError, VeriTrailError)
_USE_FIELDS = ("permission_sha256", "operation", "attempt_id", "candidate_sha256", "use_number", "delivery_id")


def _reference(path):
    raw = read_stable_bytes(checked_path(path), label="authorization original", max_bytes=32 * 1024 * 1024)
    return {"path": str(path), "sha256": sha256_bytes(raw)}


def _object(value):
    return value if isinstance(value, dict) else {}


def _key(use):
    return sha256_json([use.get(k) for k in _USE_FIELDS])


def controlled(task, events):
    return (task / "control").exists() or any(
        e.get("kind") in {"CONTRACT_CONFIRMATION_CONSUMED", "PERMISSION_CONSUMED"}
        or (e.get("kind") == "_STATE_COMMITTED"
            and _object(e.get("data", {}).get("state")).get("control_required"))
        for e in events)


def _valid_use(path, use, authority, state):
    grant = use["permission"]
    task = path.parents[3]
    count, limit = use["use_number"], grant["max_uses"]
    start, end, when = grant["issued_at"], grant["expires_at"], use["consumed_at"]
    identifier = grant["permission_id"]
    if not (grant["schema_version"] == "yanji-permission/1" and grant["decision"] == "allow"
            and use["schema_version"] == "yanji-permission-use/1" and use["status"] == "AUTHORIZED_TO_START"
            and grant["signer_fingerprint"] == authority.get("fingerprint")
            and grant["task_nonce"] == authority["task_nonce"]
            and grant["task_id"] == use["task_id"] == task.name
            and re.fullmatch("permission-[a-f0-9]{32}", identifier) and path.parent.name == identifier
            and grant["operation"] == use["operation"] in ("agent_work", "verify", "deliver")
            and use["permission_sha256"] == sha256_json(grant)
            and all(type(x) is int for x in (count, limit, start, end, when))
            and 1 <= count <= limit <= 100 and path.name == f"{count:04d}.json"
            and start <= when < end and end - start <= 86400
            and grant["contract_sha256"] == state["contract_sha256"]):
        return False
    selection = load_record(task / "authorities" / f"{state['revision']:04d}" / "selection.json", legacy=True)
    if selection["sha256"] != grant["tools_sha256"]:
        return False
    revoked = task / "control" / "revocations" / (identifier + ".json")
    if revoked.exists():
        record = load_record(revoked)
        # Issuance, use and revocation have second resolution. A use at the
        # same second as later revocation does not establish reversed order.
        if (record["permission_sha256"] != use["permission_sha256"] or record["revoked_at"] < when
                or record["task_nonce"] != grant["task_nonce"] or record["permission_id"] != identifier):
            return False
    version = grant["version_scope"]
    if version["kind"] == "exact":
        if version["candidate_sha256"] != use["candidate_sha256"]:
            return False
    elif version != {"kind": "task_workspace", "candidate_sha256": None}:
        return False
    scope = grant["run_scope"]
    if use["operation"] == "deliver":
        return (version["kind"] == "exact" and grant["destination"] == use["destination"]
                and scope == {"kind": "exact", "attempt_id": use["attempt_id"]}
                and use["attempt_id"] == state["latest_attempt"])
    n = use["next_attempt_number"]
    return (scope["kind"] == "range" and type(n) is int and type(scope["first"]) is int
            and type(scope["last"]) is int and scope["first"] <= n <= scope["last"]
            and n == len(state["attempts"]) + 1
            and (scope["after_attempt"] is None or scope["after_attempt"] in state["attempts"])
            and grant["destination"] is None and use["destination"] is None)


def _check_launches(task, folder, issue):
    """An authorized attempt can stop before any of its children start."""
    try:
        checks = load_record(folder / "contract.json", legacy=True)["checks"]
        if not isinstance(checks, list):
            raise ValueError("Missing check list")
    except _ERRORS:
        issue("VERIFY_CHECK_SCOPE_UNKNOWN", folder / "contract.json")
        return []
    rows = []
    for check in checks:
        name = _object(check).get("id")
        kind = _object(_object(check).get("adapter")).get("kind")
        if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,63}", name):
            issue("VERIFY_CHECK_SCOPE_UNKNOWN", folder / "contract.json")
            continue
        row = {"check_id": name, "kind": kind, "process_start": "UNKNOWN"}
        rows.append(row)
        if kind == "builtin":
            row["process_start"] = "NOT_APPLICABLE"
            continue
        path = folder / "checks" / name / "process" / "process.json"
        row["file"] = str(path.relative_to(task))
        try:
            run = load_record(path, legacy=True)
            if type(run["pid"]) is int and run["pid"] > 0:
                row["process_start"] = "STARTED"
            elif run["pid"] is None and run["status"] == "ERROR":
                row["process_start"] = "NOT_STARTED"
        except _ERRORS:
            pass
        if row["process_start"] == "UNKNOWN":
            issue("VERIFY_CHECK_START_UNKNOWN", path)
    return rows


def _actions(task, events, issue):
    """An action can be evidenced even when both parts of the use ledger were lost."""
    attempts, publications = set(), {}
    for event in events:
        data = _object(event.get("data"))
        if event["kind"] == "_STATE_COMMITTED":
            state = _object(data.get("state"))
            rows = state.get("deliveries", [])
            ids = state.get("attempts", [])
            if isinstance(ids, list):
                attempts.update(i for i in ids if isinstance(i, str))
        elif event["kind"] == "DELIVERY_EXPORTED":
            rows = [data]
        else:
            continue
        for row in rows if isinstance(rows, list) else ():
            identifier = _object(row).get("delivery_id")
            if isinstance(identifier, str) and re.fullmatch("delivery-[0-9a-f]{32}", identifier):
                if identifier in publications and publications[identifier] != row:
                    issue("DELIVERY_PERMISSION_MISMATCH", task / "deliveries" / identifier)
                publications.setdefault(identifier, row)
    attempts.update(p.name for p in (task / "attempts").glob("attempt-*") if p.is_dir())
    for identifier in sorted(attempts):
        if not re.fullmatch(r"attempt-[0-9]{4,}-[0-9a-f]{8}", identifier):
            issue("ACTION_ID_UNKNOWN", task / "attempts")
            continue
        path = task / "attempts" / identifier / "request.json"
        try:
            req = load_record(path, legacy=True)
            if req["attempt_id"] != identifier or req["task_id"] != task.name:
                raise ValueError("Wrong check request")
            yield "verify", identifier, path, req, int(identifier.split("-")[1])
        except _ERRORS:
            issue("VERIFY_PERMISSION_UNKNOWN", path)
    for run in sorted((task / "agent-runs").glob("agent-*")):
        path = run / "process" / "process.json"
        if not re.fullmatch("agent-[0-9a-f]{32}", run.name):
            issue("ACTION_ID_UNKNOWN", task / "agent-runs")
            continue
        try:
            process = load_record(path, legacy=True)
            request = load_record(run / "request.json", legacy=True)
            order = request["data"]["order"] if request.get("event") == "assignment" else request
            if not process.get("pid") and not (run / "response.json").exists():
                continue  # A failed launch is not an executed command.
            yield "agent_work", run.name, path, {
                "contract_sha256": sha256_json(order["contract"]),
                "candidate_sha256": _object(order.get("authorized_candidate")).get("sha256")}, None
        except _ERRORS:
            issue("AGENT_PERMISSION_UNKNOWN", path)
    for path in sorted((task / "deliveries").glob("*/outcome.json")):
        try:
            outcome = load_record(path, legacy=True)
            if outcome.get("published") is True:
                identifier = path.parent.name
                if identifier in publications and any(outcome.get(k) != v for k, v in publications[identifier].items()):
                    issue("DELIVERY_PERMISSION_MISMATCH", path)
                publications.setdefault(identifier, outcome)
        except _ERRORS:
            issue("DELIVERY_PERMISSION_UNAVAILABLE", path)
    for identifier, row in publications.items():
        yield "deliver", identifier, task / "deliveries" / identifier, row, None


def _matches_action(use, operation, identifier, source, number):
    if use.get("operation") != operation:
        return False
    if operation == "deliver":
        if "delivery_id" in use:
            return use["delivery_id"] == identifier
        return (use.get("attempt_id") == source.get("attempt_id")
                and use.get("destination") == source.get("destination"))
    if operation == "verify" and use.get("attempt_id") is None:
        # Earlier verification uses only retained their ordinal.
        return use.get("next_attempt_number") == number
    return use.get("attempt_id") == identifier


def control_records(task, events):
    """Compare information only. The reader never loads a signing key."""
    result = {"mode": "controlled-local", "confirmation": None, "uses": [], "actions": [], "findings": [],
              "signature_verification": "NOT_REQUESTED", "meaning": "historical records only; no permission granted"}

    def issue(code, path):
        result["findings"].append({"code": code, "file": str(path.relative_to(task)),
            "zh": "授权、消费记录与实际动作的对应关系无法确认。",
            "en": "Could not match the authorization, recorded use and actual action."})

    authority = {}
    try:
        path = task / "control" / "confirmation-received.json"
        actual = _object(load_record(path))
        authority = _object(load_record(task / "control" / "authority.json"))
        result["confirmation"] = {"original": _reference(path), "value": actual}
        if (actual["task_id"] != task.name or sha256_json(actual) != authority["confirmation_sha256"]
                or actual["task_nonce"] != authority["task_nonce"]
                or actual["signer_fingerprint"] != authority["fingerprint"]
                or actual["decision"] != "confirm"
                or _reference(task / "control" / "confirmed-source.json")["sha256"] != actual["source"]["sha256"]):
            issue("CONFIRMATION_RECORD_MISMATCH", path)
    except _ERRORS:
        issue("CONFIRMATION_RECORD_UNAVAILABLE", task / "control")

    state, expected, indices, committed = {}, Counter(), {}, {}
    confirmations = []
    for event in events:
        data = _object(event.get("data"))
        if event.get("kind") == "_STATE_COMMITTED":
            state = _object(data.get("state"))
            if state.get("control_authority") and state["control_authority"] != authority:
                issue("CONFIRMATION_RECORD_MISMATCH", task / "events")
        elif event.get("kind") == "CONTRACT_CONFIRMATION_CONSUMED":
            confirmations.append(data)
        elif event.get("kind") == "PERMISSION_CONSUMED":
            key = _key(data)
            expected[key] += 1
            indices[key] = state
            committed[key] = data
    if result["confirmation"]:
        document = result["confirmation"]["value"]
        if confirmations != [{"confirmation_sha256": sha256_json(document),
                               "source": document.get("source"), "contract_sha256": document.get("contract_sha256")}]:
            issue("CONFIRMATION_HISTORY_MISMATCH", task / "events")

    received, valid = Counter(), set()
    for path in sorted((task / "control" / "uses").glob("*/*.json")):
        try:
            use = load_record(path)
            key = _key(use)
            received[key] += 1
            result["uses"].append({"original": _reference(path), "value": use})
            if (use["permission"]["version_scope"]["kind"] == "exact"
                    and use["candidate_sha256"] != use["permission"]["version_scope"]["candidate_sha256"]):
                issue("PERMISSION_VERSION_MISMATCH", path)
            if (key not in indices or not _valid_use(path, use, authority, indices[key])
                    or ("use_sha256" in committed[key] and committed[key]["use_sha256"] != sha256_json(use))):
                issue("PERMISSION_USE_MISMATCH", path)
            else:
                valid.add(key)
        except _ERRORS:
            issue("PERMISSION_USE_UNAVAILABLE", path)
    if expected != received:
        issue("PERMISSION_USE_HISTORY_MISMATCH", task / "control" / "uses")

    uses = [row["value"] for row in result["uses"]]
    for op, identifier, path, action, number in _actions(task, events, issue):
        prefix = {"deliver": "DELIVERY", "agent_work": "AGENT", "verify": "VERIFY"}[op]
        row = {"operation": op, "id": identifier, "file": str(path.relative_to(task)), "use": None}
        if op == "verify":
            row["checks"] = _check_launches(task, path.parent, issue)
        result["actions"].append(row)
        matches = [u for u in uses if _matches_action(u, op, identifier, action, number)]
        if len(matches) != 1:
            issue(prefix + "_PERMISSION_UNBOUND", path)
            continue
        use, = matches
        try:
            key, grant = _key(use), use["permission"]
            if (key not in valid or expected[key] != 1 or received[key] != 1
                    or grant["contract_sha256"] != action["contract_sha256"]
                    or (op == "verify" and (use["next_attempt_number"] != number
                                            or grant["tools_sha256"] != action["tools_sha256"]))
                    or (op == "deliver" and (use["attempt_id"] != action["attempt_id"]
                                             or use["destination"] != action["destination"]))
                    or (action.get("candidate_sha256") != use["candidate_sha256"]
                        and not (op == "agent_work" and grant["version_scope"]["kind"] == "task_workspace"
                                 and action.get("candidate_sha256") is None))):
                issue(prefix + "_PERMISSION_MISMATCH", path)
            else:
                row["use"] = {"permission_sha256": use["permission_sha256"], "number": use["use_number"]}
        except _ERRORS:
            issue(prefix + "_PERMISSION_UNAVAILABLE", path)
    return result
