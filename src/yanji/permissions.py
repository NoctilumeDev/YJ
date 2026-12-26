"""Local operator confirmation and bounded permissions, separate from M and reports.

Reuse the existing external operator key rules. This protects the controlled
entry points under the stated local-account trust boundary, not a cloud identity.
"""
from __future__ import annotations

import hashlib
import hmac
import re
from pathlib import Path
import time
import uuid

from veritrail.canonical import canonical_json_bytes, sha256_json
from veritrail.jsonio import read_stable_bytes

from . import json_values, revision
from . import recording as handoffs
from .artifacts import checked_path, tree_identity
from .contract import validate_contract
from .record_io import load_record
from .store import read_json, write_json


class PermissionError(ValueError):
    """An explicit local permission does not cover the requested action."""


_OPERATIONS = {"verify", "agent_work", "deliver"}


def _signed(body, key_path, forbidden=()):
    key = revision._key_bytes(key_path, forbidden)
    value = {**body, "signer_fingerprint": hashlib.sha256(key).hexdigest()}
    value["signature"] = hmac.new(key, canonical_json_bytes(value), hashlib.sha256).hexdigest()
    return value


def _verify(value, key_path, fingerprint=None, forbidden=()):
    if not isinstance(value, dict) or not isinstance(value.get("signature"), str):
        raise PermissionError("A signed operator record is required")
    key = revision._key_bytes(key_path, forbidden)
    actual = hashlib.sha256(key).hexdigest()
    if value.get("signer_fingerprint") != actual or (fingerprint is not None and fingerprint != actual):
        raise PermissionError("Operator key does not match the selected authority")
    body = {k: v for k, v in value.items() if k != "signature"}
    expected = hmac.new(key, canonical_json_bytes(body), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(value["signature"], expected):
        raise PermissionError("Operator record signature is invalid")
    return value


def _ttl(seconds):
    if type(seconds) is not int or not 1 <= seconds <= 86400:
        raise PermissionError("Permission lifetime must be 1..86400 seconds")
    return seconds


def _source(path):
    path = checked_path(Path(path))
    raw = read_stable_bytes(path, label="confirmation source", max_bytes=32*1024*1024)
    value = json_values.loads(raw, legacy=True)
    kind = "contract"
    if isinstance(value, dict) and value.get("event") == "draft":
        from yanji_language.down import validate_draft
        validate_draft(value)
        if value["missing"]:
            raise PermissionError("Resolve the draft's open questions before confirmation")
        contract = value["data"]["contract"]
        kind = "draft"
    else:
        contract = value
    contract = validate_contract(contract)
    if contract["open_questions"]:
        raise PermissionError("Resolve the contract's open questions before confirmation")
    return contract, {"kind": kind, "path": str(path), "sha256": hashlib.sha256(raw).hexdigest()}, raw


def confirm(source, *, task_id, store, workspace, key_path, output, ttl_seconds=86400):
    """Explicit operator entry: confirm exactly this draft or direct contract."""
    from .store import _task_id
    _task_id(task_id)
    contract, reference, raw = _source(source)
    store = checked_path(Path(store), exists=False)
    workspace = checked_path(Path(workspace))
    now = int(time.time())
    body = {"schema_version": "yanji-confirmation/1", "confirmation_id": "confirmation-" + uuid.uuid4().hex,
            "task_id": task_id, "task_nonce": uuid.uuid4().hex, "store": str(store),
            "workspace": str(workspace), "source": reference, "contract_sha256": sha256_json(contract),
            "decision": "confirm", "issued_at": now, "expires_at": now + _ttl(ttl_seconds)}
    forbidden = [store, workspace] + [Path(c["adapter"]["pack"]) for c in contract["checks"]
                                     if c["adapter"]["kind"] == "command"]
    record = _signed(body, key_path, forbidden)
    output = checked_path(Path(output), exists=False)
    journal = handoffs.operator_journal(output,
        handoffs.scope(task_id, contract, record["confirmation_id"]), "confirmation",
        {"source": reference, "operation": "confirm_contract"})
    write_json(output, record)
    # The operator keeps the exact input, rather than a compiler's later summary.
    retained = output.with_name(output.name + ".source")
    with retained.open("xb") as stream:
        stream.write(raw)
    journal.emit("sent", "confirmation", record, originals=[output])
    return record


def accept_confirmation(path, *, contract, task_id, store, workspace, key_path):
    """Host entry: actually read the operator record and its selected source."""
    record = load_record(Path(path), legacy=True)
    journal = handoffs.operator_receiver(path)
    if journal:
        journal.emit("received", "confirmation", record, originals=[path])
        journal.emit("read", "confirmation", record, originals=[path])
    _verify(record, key_path, forbidden=[store, workspace] + [Path(c["adapter"]["pack"])
            for c in contract["checks"] if c["adapter"]["kind"] == "command"])
    expected = {"schema_version", "confirmation_id", "task_id", "task_nonce", "store", "workspace", "source",
                "contract_sha256", "decision", "issued_at", "expires_at", "signer_fingerprint", "signature"}
    if set(record) != expected or record["schema_version"] != "yanji-confirmation/1" or record["decision"] != "confirm":
        raise PermissionError("Unsupported confirmation record")
    if (record["task_id"] != task_id or record["store"] != str(store)
            or record["workspace"] != str(workspace) or record["contract_sha256"] != sha256_json(contract)):
        raise PermissionError("Confirmation belongs to a different task, workspace or contract")
    _live(record)
    actual, reference, raw = _source(record["source"]["path"])
    if reference != record["source"] or sha256_json(actual) != sha256_json(contract):
        raise PermissionError("The confirmed source changed, including the draft identity")
    if journal:
        journal.emit("adopted", "confirmation", {"confirmation": record, "contract_sha256": sha256_json(contract)}, originals=[path])
    return record, raw


def bind_confirmation(store, task_id, record, raw, operator_path):
    """Persist the receiver's actual confirmation input, then bind control to it."""
    directory = store.task_dir(task_id) / "control"
    write_json(directory / "confirmation-received.json", record)
    with (directory / "confirmed-source.json").open("xb") as stream:
        stream.write(raw)
    authority = {"scheme": "hmac-sha256", "fingerprint": record["signer_fingerprint"],
                 "task_nonce": record["task_nonce"], "confirmation_sha256": sha256_json(record),
                 "operator_record": str(checked_path(Path(operator_path))), "mode": "controlled-local"}
    write_json(directory / "authority.json", authority)
    state = store.load(task_id)
    if state.get("control_authority") not in (None, authority) or state["attempts"]:
        raise PermissionError("Control can only be bound at confirmed task creation")
    state["control_authority"] = authority
    store._commit(task_id, state)  # Dedicated one-time binding; ordinary save cannot change it.
    store.append_event(task_id, "CONTRACT_CONFIRMATION_CONSUMED", {
        "confirmation_sha256": sha256_json(record), "source": record["source"],
        "contract_sha256": record["contract_sha256"]})
    journal = handoffs.operator_receiver(operator_path)
    if journal:
        handoffs.archive_operator(journal, store.task_dir(task_id))


def _authority(store, state):
    authority = state.get("control_authority")
    if not authority:
        raise PermissionError("This is a legacy test task, not a controlled task")
    retained = read_json(store.task_dir(state["id"]) / "control" / "authority.json")
    if retained != authority:
        raise PermissionError("Selected control authority changed")
    confirmation = read_json(store.task_dir(state["id"]) / "control" / "confirmation-received.json")
    if sha256_json(confirmation) != authority["confirmation_sha256"]:
        raise PermissionError("Retained confirmation changed")
    consumed = [row["data"] for row in store.authority_events(state["id"])
                if row["kind"] == "CONTRACT_CONFIRMATION_CONSUMED"]
    if consumed != [{"confirmation_sha256": authority["confirmation_sha256"],
                     "source": confirmation["source"], "contract_sha256": confirmation["contract_sha256"]}]:
        raise PermissionError("Incomplete operator confirmation history")
    return authority


def _live(record):
    now = int(time.time())
    if (type(record.get("issued_at")) is not int or type(record.get("expires_at")) is not int
            or not 0 < record["expires_at"] - record["issued_at"] <= 86400
            or not record["issued_at"] <= now < record["expires_at"]):
        raise PermissionError("Operator record expired or is not yet valid")
    return now


def issue(store, task_id, operation, *, key_path, output, destination=None,
          ttl_seconds=900, max_uses=1, version_scope="exact", decision="allow"):
    """Explicit operator entry, including a limited, expiring execution preauthorization."""
    if operation not in _OPERATIONS or decision not in {"allow", "deny"}:
        raise PermissionError("Select verify, agent_work or deliver, and allow or deny")
    if type(max_uses) is not int or not 1 <= max_uses <= 100:
        raise PermissionError("Permission uses must be 1..100")
    if version_scope not in {"exact", "task_workspace"}:
        raise PermissionError("Choose an exact candidate or explicitly authorize this task workspace")
    with store.locked(task_id):
        state = store.load(task_id)
        authority = _authority(store, state)
        candidate = tree_identity(Path(state["workspace"]))["sha256"]
        contract = store.current_contract(task_id)
        selection = read_json(store.task_dir(task_id) / "authorities" / f"{state['revision']:04d}" / "selection.json")
        if operation == "deliver":
            if destination is None or not state["latest_attempt"] or version_scope != "exact":
                raise PermissionError("Delivery permission needs an exact candidate, attempt and destination")
            target = str(checked_path(Path(destination), exists=False))
            run_scope = {"kind": "exact", "attempt_id": state["latest_attempt"]}
        else:
            if destination is not None:
                raise PermissionError("Execution permission has no delivery destination")
            target = None
            run_scope = {"kind": "range", "first": len(state["attempts"]) + 1,
                         "last": len(state["attempts"]) + max_uses,
                         "after_attempt": state["latest_attempt"]}
        now = int(time.time())
        body = {"schema_version": "yanji-permission/1", "permission_id": "permission-" + uuid.uuid4().hex,
                "task_id": task_id, "task_nonce": authority["task_nonce"], "contract_sha256": state["contract_sha256"],
                "tools_sha256": selection["sha256"], "operation": operation, "decision": decision,
                "version_scope": {"kind": version_scope, "candidate_sha256": candidate if version_scope == "exact" else None},
                "run_scope": run_scope, "destination": target, "max_uses": max_uses,
                "issued_at": now, "expires_at": now + _ttl(ttl_seconds)}
        forbidden = [store.root, Path(state["workspace"])] + [Path(c["adapter"]["pack"])
                     for c in contract["checks"] if c["adapter"]["kind"] == "command"]
        record = _signed(body, key_path, forbidden)
        if record["signer_fingerprint"] != authority["fingerprint"]:
            raise PermissionError("Operator key does not match this task")
        channel = "delivery_permission" if operation == "deliver" else "execution_permission"
        journal = handoffs.operator_journal(output, handoffs.scope(task_id, contract, record["permission_id"], candidate),
            channel, {"confirmation_sha256": authority["confirmation_sha256"], "operation": operation,
                      "authority": handoffs.optional_reference(store.task_dir(task_id) / "control" / "authority.json"),
                      "contract_sha256": state["contract_sha256"], "run_scope": run_scope, "destination": target})
        write_json(Path(output), record)
        journal.emit("sent", channel, record, originals=[output])
        return record


def revoke(store, task_id, permission, *, key_path):
    """Operator revocation has its own signed original; it does not edit the grant."""
    with store.locked(task_id):
        state = store.load(task_id)
        authority = _authority(store, state)
        grant = load_record(Path(permission), legacy=True)
        _verify(grant, key_path, authority["fingerprint"])
        if grant["task_id"] != task_id or grant["task_nonce"] != authority["task_nonce"]:
            raise PermissionError("Permission belongs to another task")
        if not isinstance(grant.get("permission_id"), str) or not re.fullmatch(r"permission-[0-9a-f]{32}", grant["permission_id"]):
            raise PermissionError("Invalid permission ID")
        record = _signed({"schema_version": "yanji-revocation/1", "task_id": task_id,
                          "task_nonce": authority["task_nonce"], "permission_id": grant["permission_id"],
                          "permission_sha256": sha256_json(grant), "revoked_at": int(time.time())}, key_path)
        write_json(store.task_dir(task_id) / "control" / "revocations" / (grant["permission_id"] + ".json"), record)
        return record


def _prior_uses(store, task_id, grant, directory):
    """A damaged counter or an interrupted write cannot restore a spent use."""
    digest = sha256_json(grant)
    commits = [e["data"] for e in store.authority_events(task_id)
               if e["kind"] == "PERMISSION_CONSUMED" and e["data"]["permission_sha256"] == digest]
    paths = sorted(directory.glob("*.json"))
    if len(paths) != len(commits):
        raise PermissionError("Incomplete permission consumption history")
    for i, (path, committed) in enumerate(zip(paths, commits), 1):
        use = read_json(path)
        if (path.name != f"{i:04d}.json" or type(use["use_number"]) is not int or use["use_number"] != i
                or sha256_json(use["permission"]) != digest
                or any(use[k] != v for k, v in committed.items() if k != "use_sha256")
                or ("use_sha256" in committed and sha256_json(use) != committed["use_sha256"])):
            raise PermissionError("Permission usage history changed")
    return len(commits)


def consume(store, state, operation, *, permission, key_path, candidate_sha256,
            attempt_id=None, destination=None, delivery_id=None):
    """Called by the actual controlled entry before any permitted action executes.

    This ledger enforces bounded use; it is not the optional channel journal.
    The caller holds the task lock. A started action consumes one use even if it fails.
    """
    if not state.get("control_authority"):
        if state.get('control_required') or (store.task_dir(state["id"]) / "control").exists():
            raise PermissionError("Incomplete controlled task; no legacy authorization fallback")
        return None  # Explicitly documented legacy demonstration/unit-level path.
    task_id = state["id"]
    authority = _authority(store, state)
    if permission is None or key_path is None:
        raise PermissionError("This controlled task requires an explicit permission and operator key")
    grant = load_record(Path(permission), legacy=True)
    journal = handoffs.operator_receiver(permission)
    channel = "delivery_permission" if operation == "deliver" else "execution_permission"
    if journal:
        journal.receive_grant(channel, grant, permission)
    contract = store.current_contract(task_id)
    forbidden = [store.root, Path(state["workspace"])] + [Path(c["adapter"]["pack"])
                 for c in contract["checks"] if c["adapter"]["kind"] == "command"]
    _verify(grant, key_path, authority["fingerprint"], forbidden)
    fields = {"schema_version", "permission_id", "task_id", "task_nonce", "contract_sha256", "tools_sha256",
              "operation", "decision", "version_scope", "run_scope", "destination", "max_uses", "issued_at",
              "expires_at", "signer_fingerprint", "signature"}
    if set(grant) != fields or grant["schema_version"] != "yanji-permission/1":
        raise PermissionError("Unsupported permission record")
    if (grant["task_id"] != task_id or grant["task_nonce"] != authority["task_nonce"]
            or grant["contract_sha256"] != state["contract_sha256"] or grant["operation"] != operation):
        raise PermissionError("Permission does not cover this task, contract or operation")
    selection = read_json(store.task_dir(task_id) / "authorities" / f"{state['revision']:04d}" / "selection.json")
    if grant["tools_sha256"] != selection["sha256"]:
        raise PermissionError("Permission does not cover the selected checking tools")
    if grant["decision"] != "allow":
        raise PermissionError("The operator denied this action")
    version = grant["version_scope"]
    if (set(version) != {"kind", "candidate_sha256"} or version["kind"] not in {"exact", "task_workspace"}
            or (version["kind"] == "exact" and version["candidate_sha256"] != candidate_sha256)
            or (version["kind"] == "task_workspace" and version["candidate_sha256"] is not None)):
        raise PermissionError("Permission does not cover this candidate version")
    run = grant["run_scope"]
    if operation == "deliver":
        if (version["kind"] != "exact" or run != {"kind": "exact", "attempt_id": attempt_id}
                or grant["destination"] != str(checked_path(Path(destination), exists=False))):
            raise PermissionError("Permission does not cover this attempt or delivery destination")
    else:
        number = len(state["attempts"]) + 1
        if (set(run) != {"kind", "first", "last", "after_attempt"} or run["kind"] != "range"
                or type(run["first"]) is not int or type(run["last"]) is not int
                or not 1 <= run["first"] <= number <= run["last"]
                or (run["after_attempt"] is not None and run["after_attempt"] not in state["attempts"])
                or grant["destination"] is not None):
            raise PermissionError("Permission does not cover this execution round")
    identifier = grant["permission_id"]
    if not isinstance(identifier, str) or not re.fullmatch(r"permission-[0-9a-f]{32}", identifier):
        raise PermissionError("Invalid permission ID")
    revoked = store.task_dir(task_id) / "control" / "revocations" / (identifier + ".json")
    if revoked.exists():
        record = read_json(revoked)
        _verify(record, key_path, authority["fingerprint"], forbidden)
        if record.get("permission_sha256") != sha256_json(grant):
            raise PermissionError("Revocation record does not match the permission")
        raise PermissionError("Permission was revoked")
    uses = store.task_dir(task_id) / "control" / "uses" / identifier
    count = _prior_uses(store, task_id, grant, uses)
    if type(grant["max_uses"]) is not int or not 1 <= grant["max_uses"] <= 100 or count >= grant["max_uses"]:
        raise PermissionError("Permission has no remaining uses")
    consumed_at = _live(grant)
    record = {"schema_version": "yanji-permission-use/1", "permission_sha256": sha256_json(grant),
              "permission": grant, "source": str(checked_path(Path(permission))), "task_id": task_id,
              "operation": operation, "attempt_id": attempt_id, "candidate_sha256": candidate_sha256,
              "next_attempt_number": len(state["attempts"]) + 1 if operation != "deliver" else None,
              "destination": str(destination) if destination is not None else None,
              "use_number": count + 1, "consumed_at": consumed_at, "status": "AUTHORIZED_TO_START"}
    fields = ("permission_sha256", "operation", "attempt_id", "candidate_sha256", "use_number")
    if operation == "deliver" and delivery_id is not None:
        record["delivery_id"] = delivery_id
        fields += ("delivery_id",)
    original = uses / f"{count+1:04d}.json"
    write_json(original, record)
    commitment = {k: record[k] for k in fields}
    commitment["use_sha256"] = sha256_json(record)
    store.append_event(task_id, "PERMISSION_CONSUMED", commitment)
    if _prior_uses(store, task_id, grant, uses) != count + 1:
        raise PermissionError("Permission consumption was not committed")
    if journal:
        journal.emit("adopted", channel, record, originals=[original])
        handoffs.archive_operator(journal, store.task_dir(task_id))
    return record


def require(store, state, operation, **kwargs):
    """Retain authorization rejection separately from check and delivery results."""
    try:
        return consume(store, state, operation, **kwargs)
    except (ValueError, OSError, TypeError, KeyError) as exc:
        try:
            store.append_event(state["id"], "PERMISSION_REJECTED", {
                "operation": operation, "attempt_id": kwargs.get("attempt_id"),
                "delivery_id": kwargs.get("delivery_id"),
                "permission": str(kwargs.get("permission")) if kwargs.get("permission") is not None else None,
                "error": str(exc), "action_started": False})
        except (OSError, ValueError):
            pass  # A failed rejection log cannot authorize the requested action.
        raise
