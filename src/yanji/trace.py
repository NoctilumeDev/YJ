"""Record a local delivery without giving the record reader control of delivery.

Each request has its own directory. M writes directly into source/ and the
delivery code records the value it received. Both writers run under the same
host account. The history helps detect missing files but cannot authenticate
that account or establish who authorized an action.
"""
from __future__ import annotations

from datetime import datetime, timezone
import os
from pathlib import Path
import uuid

from veritrail.canonical import sha256_bytes, sha256_json
from veritrail.errors import VeriTrailError
from veritrail.jsonio import read_stable_bytes

from . import exchange, json_values
from . import recording as handoffs
from .artifacts import checked_path, tree_identity
from .proof import ReportTarget
from .store import TaskStore, read_json, write_json


from .delivery_format import DELIVERY_FILES, delivery_message


def new_delivery_id():
    """Propose the request's correlation ID before creating any records."""
    return "delivery-" + uuid.uuid4().hex


def _save_messages(directory, request, recorded_at):
    """Report recording failures in history without changing the export decision."""
    originals, hashes, messages = {}, {}, {}
    for event, name in DELIVERY_FILES.items():
        try:
            path = checked_path(directory / name, exists=False)
            if not path.exists():
                continue
            raw = read_stable_bytes(path, label=name, max_bytes=32 * 1024 * 1024)
            hashes[name] = sha256_bytes(raw)
            originals[name] = json_values.legacy_object(raw)
            message = delivery_message(event, request, originals, hashes, recorded_at)
            root = checked_path(directory / "messages", exists=False)
            root.mkdir(exist_ok=True)
            output = root / f"{event}.json"
            exchange.save(output, message)
            messages[event] = sha256_bytes(read_stable_bytes(checked_path(output), label=event,
                                                            max_bytes=32 * 1024 * 1024))
        except (OSError, ValueError, KeyError, TypeError, RecursionError, VeriTrailError):
            messages[event] = None
    return hashes, messages


class DeliveryTrace:
    """Use exclusive writes. A stopped process may leave only the first records."""

    def __init__(self, store: TaskStore, state: dict, destination: Path, *, delivery_id=None):
        self.store = store
        self.task_id = state["id"]
        self.delivery_id = delivery_id or new_delivery_id()
        self.missing = []
        self.directory = store.task_dir(self.task_id) / "deliveries" / self.delivery_id
        # The caller isolates observer initialization failures. Do not continue
        # writing into an existing namespace or one we could not create.
        checked_path(self.directory, exists=False).mkdir(parents=True)
        try:
            # Use the same path as the export event, including Windows aliases.
            requested = str(checked_path(destination, exists=False))
        except (OSError, ValueError):
            # The exporter still checks the path. Keep the request even if it fails.
            requested = os.path.abspath(destination)
        self.fields = {
            "schema_version": 1, "delivery_id": self.delivery_id, "task_id": self.task_id,
            "attempt_id": state["latest_attempt"], "contract_revision": state["revision"],
            "contract_sha256": state["contract_sha256"], "destination": requested,
        }
        self.verification_started = False
        self.published = False
        self.receipt_sha256 = None
        self.candidate_sha256 = None
        contract = read_json(store.task_dir(self.task_id) / "contracts" / f"{state['revision']:04d}.json")
        self.request = self._record("request.json", object_id=contract["id"], message_protocol=exchange.PROTOCOL)
        self.journal = None
        if handoffs.uses_current_channels(state, contract):
            self.journal = handoffs.Journal.begin(store.task_dir(self.task_id) / "communication" / self.delivery_id,
                store.task_dir(self.task_id) / "expected" / (self.delivery_id + ".json"),
                handoffs.scope(self.task_id, contract, self.delivery_id, tree_identity(Path(state["workspace"]))["sha256"]),
                [("verdict", None), ("delivery", None)], basis={"request": self.request})
            handoffs.note(store, self.task_id, self.journal)
        handoffs.attempt(self.missing, 'delivery request history', lambda: store.append_event(self.task_id, "DELIVERY_REQUESTED", {
            "delivery_id": self.delivery_id, "request_sha256": sha256_json(self.request),
        }))

    def _record(self, name: str, **values) -> dict:
        record = {**self.fields, "created_at": datetime.now(timezone.utc).isoformat(), **values}
        handoffs.attempt(self.missing, name, lambda: write_json(self.directory / name, record))
        return record

    def capture_source(self) -> ReportTarget:
        self.verification_started = True
        return ReportTarget(self.directory / "source", self.delivery_id, self.journal, self.missing)

    def received(self, verified: dict) -> None:
        # Capture the delivery input before any gate or export code acts on it.
        candidate = verified.get("candidate")
        self._record("received.json",
                     m_verdict=verified.get("m_verdict"),
                     execution_status=verified.get("execution_status"),
                     delivery_eligible=verified.get("delivery_eligible"),
                     reasons=verified.get("reasons"), request=verified.get("request"),
                     candidate_sha256=candidate.get("sha256") if isinstance(candidate, dict) else None)
        if self.journal:
            self.journal.emit("received", "verdict", {"m_verdict": verified.get("m_verdict")}, originals=[self.directory / "received.json"])
            self.journal.emit("read", "verdict", verified, originals=[self.directory / "received.json"])

    def staged(self, receipt: dict, receipt_sha256: str) -> None:
        # Staging may succeed even if the final rename or a later check fails.
        self.receipt_sha256 = receipt_sha256
        self.candidate_sha256 = receipt["candidate"]["sha256"]
        handoffs.attempt(self.missing, 'receipt copy', lambda: write_json(self.directory / "receipt.json", receipt))

    def finish(self, status: str, error: BaseException | None = None) -> None:
        failure = {"error": type(error).__name__, "detail": str(error)} if error is not None else {}
        outcome = self._record("outcome.json", status=status, verification_started=self.verification_started,
                               staging=getattr(self, "staging", None),
                               published=self.published, receipt_sha256=self.receipt_sha256,
                               candidate_sha256=self.candidate_sha256, **failure)
        if self.journal:
            self.journal.available("delivery", outcome, originals=[self.directory / "outcome.json"])
        recorded_at = datetime.now(timezone.utc).isoformat()
        copies = handoffs.attempt(self.missing, 'delivery message copies', lambda: _save_messages(self.directory, self.request, recorded_at))
        hashes, messages = copies if copies is not None else ({}, {})
        handoffs.attempt(self.missing, 'delivery outcome history', lambda: self.store.append_event(self.task_id, "DELIVERY_FINISHED", {
            "delivery_id": self.delivery_id, "outcome_sha256": sha256_json(outcome),
            "source_sha256": hashes.get(DELIVERY_FILES["verdict"]),
            "received_sha256": hashes.get(DELIVERY_FILES["received"]),
            "message_sha256": messages, "messages_recorded_at": recorded_at,
        }))
