"""Pure delivery message projection, shared by writers and historical readers."""
from . import exchange


DELIVERY_FILES = {"verdict": "source/acceptance-report.json", "received": "received.json",
                  "export": "outcome.json"}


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
