"""Independent advisories about a checker. Only the task contract admits evidence."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from veritrail.canonical import sha256_json

from .artifacts import checked_path, tree_identity
from .proof import evaluate
from .record_io import load_record, write_record


def _facts(stage, check, request, selection, candidate, entrypoint, observed):
    tool = selection["authorities"].get(check["id"])
    facts = {"checker_id": check["id"], "tools_sha256": request["tools_sha256"],
             "candidate_sha256": request["candidate_sha256"]}
    if stage == "m1":
        facts["entrypoint_present"] = checked_path(candidate / entrypoint, exists=False).is_file()
        if tool and tool["kind"] == "command":
            # Measure the selected copy, never the checker's assertion of its own version.
            facts["pack_sha256"] = tree_identity(Path(tool["pack"]["root"]))["sha256"]
            facts["executable_sha256"] = tool["executable"]["sha256"]
    else:
        # These are observations about what came back, even when the task cannot use it.
        for name in ("execution_complete", "facts", "fact_validity", "raw_evidence", "error"):
            if name in observed:
                facts[name] = observed[name]
    return facts


def _input(stage, task_contract, check, rules, request, selection, candidate, observed):
    key = check["id"]
    entry = task_contract["artifact"]["entrypoint"]
    facts = _facts(stage, check, request, selection, candidate, entry, observed)
    # Keep the selected check's actual adapter and bind only the provider's predicates.
    # A structural closure rule makes single-predicate contracts usable with the same M.
    obligations = [{"id": "identity", "kind": "closure", "statement": "The selected checker is in scope",
                    "left": {"check": key, "path": "/facts/checker_id"}, "operator": "eq", "right": key}]
    for rule in rules:
        obligations.append({"id": rule["id"], "kind": "invariant",
            "statement": rule.get("statement", rule["path"]),
            "left": {"check": key, "path": rule["path"]},
            "operator": rule["operator"], "right": rule["right"]})
    contract = {"schema_version": 1, "id": "review-" + stage, "version": 1,
        "goal": "Checker qualification" if stage == "m1" else "Checker output conformance",
        "scope": key, "assumptions": [], "exclusions": ["Task acceptance and permission"],
        "controls": [request["contract_sha256"], request["tools_sha256"]], "open_questions": [],
        "artifact": {"entrypoint": entry}, "checks": [{"id": key, "adapter": check["adapter"]}],
        "obligations": obligations}
    review_request = {**request, "task_contract_sha256": request["contract_sha256"],
                      "contract_sha256": sha256_json(contract), "stage": stage, "check_id": key,
                      "created_at": datetime.now(timezone.utc).isoformat()}
    return {"contract": contract, "request": review_request, "observations": {key: {
        "facts": facts, "fact_validity": dict.fromkeys(facts, True), "execution_complete": True}}}


def _decide(folder, stage, key, flow):
    path = folder / "input.json"
    received = load_record(path)
    channel = stage + "_input"
    if flow:
        flow.emit("received", channel, received, key=key, originals=[path])
    contract, request, observations = (received[k] for k in ("contract", "request", "observations"))
    if flow:
        flow.emit("read", channel, received, key=key, originals=[path])
    target = folder / "acceptance"
    result = evaluate(contract, request, observations, target)
    if flow:
        report = target / "acceptance-report.json"
        flow.emit("adopted", channel, received, key=key, originals=[path, report])
        flow.available(stage + "_report", load_record(report, legacy=True), key=key, originals=[report])
    return result["m_verdict"]


def review(stage, task, task_contract, check, request, selection, candidate, flow, observed=None):
    """Run an advisory once and return its provenance independently of the task verdict."""
    key = check["id"]
    folder = task / "checker-reviews" / request["attempt_id"] / key / stage
    rules = check.get("review", {}).get("qualification" if stage == "m1" else "output")
    record = {"check_id": key, "stage": stage, "attempt_id": request["attempt_id"],
              "task_id": request["task_id"], "candidate_sha256": request["candidate_sha256"],
              "tools_sha256": request["tools_sha256"], "contract_sha256": request["contract_sha256"]}
    if not rules:
        record.update(status="MISSING", reason="NO_CHECKER_REQUIREMENTS")
    else:
        try:
            inputs = _input(stage, task_contract, check, rules, request, selection, candidate, observed)
            path = folder / "input.json"
            write_record(path, inputs)
            if flow:
                flow.emit("sent", stage + "_input", inputs, key=key, originals=[path])
            record.update(status=_decide(folder, stage, key, flow),
                          report=(folder / "acceptance/acceptance-report.json").relative_to(task).as_posix())
        except Exception as exc:
            record.update(status="UNAVAILABLE", reason=f"{type(exc).__name__}: {exc}")
    write_record(folder / "review.json", record)
    return record
