"""Check the current code again before exporting it."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import re
import uuid

from veritrail.canonical import sha256_json
from yanji.artifacts import checked_path, paths_overlap, snapshot_tree, tree_identity, verify_snapshot
from yanji.store import TaskStore, write_json
from yanji import permissions
from yanji.recording import attempt, DeliveryObservation


class DeliveryError(ValueError):
    pass


class PublishedDeliveryError(OSError):
    """The rename succeeded. Retrying as if nothing happened would be unsafe."""
    def __init__(self, delivery, step, cause):
        self.delivery = {**delivery, "published": True, "failed_step": step}
        super().__init__(f"Files published at {delivery['destination']}. "
                         f"Could not confirm {step}. {cause}")


def _request_id(store, state, missing):
    # Keep the existing request ID source when available. A missing recorder
    # cannot prevent a request. Only the task owner checks reuse under its lock.
    def propose():
        from .trace import new_delivery_id
        return new_delivery_id()

    identifier = attempt(missing, "delivery request ID", propose)
    if not isinstance(identifier, str) or not re.fullmatch(r"delivery-[0-9a-f]{32}", identifier):
        identifier = "delivery-" + uuid.uuid4().hex
    # Identity is consumed even by a refused request. Legacy logs have request
    # and finish events instead of a dedicated reservation. A new task never
    # needs a healthy observer, or any of its previous payloads, for this test.
    owners = {"DELIVERY_ID_RESERVED", "PERMISSION_CONSUMED", "DELIVERY_REQUESTED",
              "DELIVERY_EXPORTED", "DELIVERY_FINISHED"}
    if (any(d.get("delivery_id") == identifier for d in state.get("deliveries", []))
            or any(e["data"].get("delivery_id") == identifier for e in store.authority_events(state["id"])
                   if e["kind"] in owners)):
        raise FileExistsError(f"Delivery ID already used for this task: {identifier}")
    store.append_event(state["id"], "DELIVERY_ID_RESERVED", {"delivery_id": identifier})
    return identifier


def export(store: TaskStore, task_id: str, destination: Path, verifier, *, capture_source=False,
           permission=None, operator_key=None) -> dict:
    """Ask the trusted verifier to rerun M and check the saved inputs before export.

    A saved report or a caller's PASS alone cannot approve an export. This app
    does not edit an exported directory; another process with the same account
    permissions may still change it.
    """
    with store.locked(task_id):
        state = store.load(task_id)
        missing = []
        delivery_id = _request_id(store, state, missing)
        trace = DeliveryObservation(store, state, destination, delivery_id, missing)
        try:
            destination = checked_path(destination, exists=False)
            authorized_candidate = tree_identity(Path(state["workspace"]))["sha256"]
            permissions.require(store, state, "deliver", permission=permission, key_path=operator_key,
                candidate_sha256=authorized_candidate,
                attempt_id=state["latest_attempt"], destination=destination, delivery_id=delivery_id)
            result = _export_locked(store, state, destination, verifier, trace, capture_source,
                                    authorized_candidate, delivery_id)
        except (Exception, KeyboardInterrupt) as exc:
            if isinstance(exc, KeyboardInterrupt):
                status = "INTERRUPTED"
            elif isinstance(exc, (DeliveryError, FileExistsError, permissions.PermissionError)) and not trace.published:
                status = "BLOCKED"
                if not trace.verification_requested:
                    attempt(missing, "entry rejection", lambda: store.append_event(task_id, "DELIVERY_BLOCKED", {
                        "phase": "before_verifier", "delivery_id": delivery_id,
                        "attempt_id": state["latest_attempt"], "reason": type(exc).__name__}))
            else:
                status = "ERROR"
            try:
                trace.finish(status, exc)
            except Exception as trace_error:
                # Preserve the original rejection or error if storage also failed.
                raise exc from trace_error
            raise
        trace.finish("DELIVERED")
        if trace.missing:
            result['recording_missing'] = trace.missing
        if trace.journal and trace.journal.missing:
            result['handoff_missing'] = trace.journal.missing
        return result


def _export_locked(store, state, destination, verifier, trace, capture_source,
                   authorized_candidate, delivery_id):
    task_id = state["id"]
    destination = checked_path(destination, exists=False)
    workspace = checked_path(Path(state["workspace"]))
    if paths_overlap(destination, workspace) or paths_overlap(destination, store.root):
        raise DeliveryError("Export destination must not contain, or be contained by, workspace/task storage")
    if destination.exists():
        raise FileExistsError(f"Export destination already exists: {destination}")
    if state["latest_attempt"] is None:
        raise DeliveryError("No attempt exists to independently verify")
    trace.verification_requested = True
    verified = verifier(task_id, trace=trace) if capture_source else verifier(task_id)
    trace.received(verified)
    if verified.get("delivery_eligible") is not True or verified.get("m_verdict") != "PASS":
        attempt(trace.missing, "delivery rejection", lambda: store.append_event(task_id, "DELIVERY_BLOCKED", {
            "reasons": verified.get("reasons", []), "m_verdict": verified.get("m_verdict")}))
        raise DeliveryError("Independent current verification did not authorize delivery")
    current = store.load(task_id)
    if any(current[key] != state[key] for key in ("revision", "contract_sha256", "latest_attempt", "workspace")):
        raise DeliveryError("Task coordinates changed during verification")
    if current["questions"]:
        raise DeliveryError("Unresolved questions prohibit delivery")
    request, candidate = verified.get("request"), verified.get("candidate")
    if not isinstance(candidate, dict) or candidate.get('sha256') != authorized_candidate:
        raise DeliveryError('Actual delivery candidate differs from the authorized version')
    if not isinstance(request, dict) or request.get("contract_sha256") != current["contract_sha256"]:
        raise DeliveryError("Verified request is not bound to the current frozen contract")
    verify_snapshot(candidate)
    snapshot_root = checked_path(Path(candidate["root"]))
    attempt_root = checked_path(store.task_dir(task_id) / "attempts" / current["latest_attempt"])
    if snapshot_root == attempt_root or not snapshot_root.is_relative_to(attempt_root):
        raise DeliveryError("Verified snapshot does not belong to the latest attempt")
    if tree_identity(workspace)["sha256"] != candidate["sha256"]:
        raise DeliveryError("Current workspace differs from the verified candidate")
    if trace.journal:
        trace.journal.emit("adopted", "verdict", {"m_verdict": verified["m_verdict"], "candidate": candidate,
            "delivery_eligible": verified["delivery_eligible"]}, originals=[trace.directory / "received.json"])
    destination.parent.mkdir(parents=True, exist_ok=True)
    staging = destination.parent / (".yanji-export-incomplete-" + uuid.uuid4().hex)
    staging.mkdir()
    trace.staging = str(staging)
    exported = snapshot_tree(snapshot_root, staging / "artifact")
    verify_snapshot(candidate)
    if exported["sha256"] != candidate["sha256"] or tree_identity(workspace)["sha256"] != candidate["sha256"]:
        raise DeliveryError(f"Candidate changed during export; incomplete output retained at {staging}")
    receipt = {"schema_version": 1, "task_id": task_id, "delivery_id": delivery_id,
               "attempt_id": current["latest_attempt"],
               "contract_revision": current["revision"], "contract_sha256": current["contract_sha256"],
               "request": request, "request_sha256": sha256_json(request),
               "candidate": {"sha256": candidate["sha256"], "files": candidate["files"], "root": "artifact"},
               "m_verdict": verified["m_verdict"], "delivery_eligible": True,
               "created_at": datetime.now(timezone.utc).isoformat()}
    write_json(staging / "receipt.json", receipt)
    receipt_sha = hashlib.sha256((staging / "receipt.json").read_bytes()).hexdigest()
    trace.staged(receipt, receipt_sha)
    verify_snapshot(exported)
    if hashlib.sha256((staging / "receipt.json").read_bytes()).hexdigest() != receipt_sha:
        raise DeliveryError("Staged receipt changed before publication")
    if destination.exists():
        raise FileExistsError(f"Export destination appeared before publication: {destination}")
    os.rename(staging, destination)
    trace.published = True
    delivered = {**exported, "root": str(destination / "artifact")}
    delivery = {"delivery_id": delivery_id, "destination": str(destination), "receipt_sha256": receipt_sha,
                "candidate_sha256": candidate["sha256"], "contract_sha256": current["contract_sha256"],
                "attempt_id": current["latest_attempt"]}
    # This is the canonical task transition. The event is a separate witness.
    # A storage failure can happen after publication and even after the commit.
    step = "target verification"
    try:
        verify_snapshot(delivered)
        if hashlib.sha256((destination / "receipt.json").read_bytes()).hexdigest() != receipt_sha:
            raise DeliveryError("Published receipt changed")
        step = "task state update"
        current.update(status="DELIVERED", delivery=delivery)
        current.setdefault("deliveries", []).append(delivery)
        store.save(task_id, current)
    except Exception as exc:
        raise PublishedDeliveryError(delivery, step, exc) from exc
    finally:
        attempt(trace.missing, 'delivered event', lambda: store.append_event(task_id, "DELIVERY_EXPORTED", delivery))
    return {**delivery, "receipt": receipt, "candidate": delivered}
