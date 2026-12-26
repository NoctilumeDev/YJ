"""Pure delivery message projection, shared by writers and historical readers."""
import re

from . import exchange


DELIVERY_FILES = {"verdict": "source/acceptance-report.json", "received": "received.json",
                  "export": "outcome.json"}


def recorded_exports(event):
    """Return only identified exports. Never infer an ID from a path or a version."""
    data = event.get("data")
    if not isinstance(data, dict):
        return
    if event.get("kind") == "_STATE_COMMITTED" and isinstance(data.get("state"), dict):
        rows = data["state"].get("deliveries")
    elif event.get("kind") == "DELIVERY_EXPORTED":
        rows = [data]
    else:
        return
    for row in rows if isinstance(rows, list) else ():
        if (isinstance(row, dict) and isinstance(row.get("delivery_id"), str)
                and re.fullmatch(r"delivery-[0-9a-f]{32}", row["delivery_id"])
                and isinstance(row.get("attempt_id"), str)
                and re.fullmatch(r"attempt-[0-9]{4,}-[0-9a-f]{8}", row["attempt_id"])
                and isinstance(row.get("destination"), str) and row["destination"]):
            yield row


def delivery_message(event, request, originals, hashes, recorded_at):
    """Keep M's verdict and the value seen by delivery in separate messages."""
    name = DELIVERY_FILES[event]
    original = originals[name]
    evidence = [{"path": name, "sha256": hashes[name]}]
    missing = []
    if event == "verdict":
        version = original["subject"]["version"]
        data = {k: original[k] for k in ("verdict", "execution_status", "rule_results")}
        missing = original["missing_evidence"]
    elif event == "received":
        version = original["candidate_sha256"]
        data = {k: original[k] for k in ("attempt_id", "m_verdict", "execution_status",
                                         "delivery_eligible", "reasons")}
    else:
        version = original["candidate_sha256"]
        # A rejected delivery can have a checked version but no staged copy.
        if version is None and originals.get("received.json", {}).get("candidate_sha256"):
            version = originals["received.json"]["candidate_sha256"]
            evidence.append({"path": "received.json", "sha256": hashes["received.json"]})
        data = {k: original[k] for k in ("attempt_id", "status", "published", "destination", "receipt_sha256")}
    return exchange.make(event, task_id=request["task_id"], object_id=request["object_id"],
                         contract_sha256=request["contract_sha256"], run_id=request["delivery_id"],
                         version=version, recorded_at=recorded_at,
                         data=data, missing=missing, evidence=evidence)
