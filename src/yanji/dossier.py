"""Build a separate, read-only guide to existing Yanji records."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
from urllib.parse import quote

from veritrail.canonical import sha256_bytes, sha256_json
from veritrail.errors import VeriTrailError
from veritrail.jsonio import read_stable_bytes

from . import json_values
from .artifacts import _file_hash, _name, checked_path, paths_overlap
from .original_index import _files, _omitted, inventory_digest
from .dossier_format import _FOLDERS, _json, _relative
from .store import _task_id, read_json, inspect_history, state_summary


_SECTIONS = {
    "00-index": ("记录清单与任务历史", "Inventory and history"),
    "01-contract": ("任务要求与修订申请", "Requirements and proposed changes"),
    "02-agent-execution": ("执行与助手回复", "Execution and agent replies"),
    "03-original-observations": ("实际输入、输出与原始观察", "Recorded inputs, outputs and observations"),
    "04-checker": ("检查工具与检查结果", "Checkers and their results"),
    "05-verdict": ("验迹（M）原始判定与接收方记录", "Original Yanji (M) verdict and recipient records"),
    "06-reconciliation": ("已保存的对账报告", "Saved reconciliation reports"),
    "07-human-decision-authorization": ("人工答复、授权与交付决定", "Human answers, permissions and delivery decisions"),
    "08-delivery": ("交付请求、导出结果与收据", "Delivery requests, export outcomes and receipts"),
}
_RUNS = {"attempts": ("attempt", "attempt_id"), "agent_runs": ("agent", "agent_id"),
         "deliveries": ("delivery", "delivery_id")}
_CHANNEL_SECTIONS = {
    1: {"intent", "draft_preview", "requirements"},
    2: {"assignment", "tool_request", "dispatch", "tool_result", "tool_reply", "tool_history", "claim", "agent_report"},
    3: {"execution", "business_evidence", "original"},
    4: {"check_request", "checker_findings"},
    5: {"verdict", "verdict_report", "verdict_explanation", "explanation"},
    6: {"differences", "difference_explanation"},
    7: {"confirmation", "execution_permission", "delivery_permission"},
    8: {"delivery", "readback"},
}
_ERRORS = (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, RecursionError, VeriTrailError)


def _write(path, raw):
    with checked_path(path, exists=False).open("xb") as file:
        file.write(raw)


def _category(kind, name):
    """Return the record family and, where useful, a field to locate in the original."""
    if name.startswith("rechecks/"):
        return 5, "verdict" if name.endswith("/acceptance-report.json") else None
    if name.startswith("checker-reviews/"):
        return (5, "verdict") if name.endswith("/acceptance-report.json") else (4, None)
    if name.startswith(("expected/", "communication/")):
        return 6, None
    if kind == "task":
        if name.startswith("control/"):
            return 7, None
        if name.startswith(("expected/", "communication/")):
            return 6, None
        if re.fullmatch(r"contracts/[0-9]{4,}\.json", name):
            return 1, "id"
        if name.startswith(("contracts/", "revision-proposals/")):
            return 1, None
        if name.startswith("authorities/"):
            return 4, None
        if name.startswith("revision-records/"):
            return 7, "authorization"
        return 0, "data" if name.startswith("events/") else None
    if kind == "agent":
        return 2, None
    if name in ("source/acceptance-report.json", "acceptance/acceptance-report.json"):
        return 5, "verdict"
    if name in ("received.json", "result.json"):
        return 5, "m_verdict"
    if name.startswith(("acceptance/", "source/", "messages/verdict", "messages/received")):
        return 5, None
    if kind == "delivery":
        return 8, {"outcome.json": "published", "request.json": "object_id"}.get(name)
    if name in ("contract.json", "messages/requirements.json"):
        return 1, "id" if name == "contract.json" else None
    if name == "request.json":
        return 0, "candidate_sha256"
    if re.fullmatch(r"checks/[^/]+/observation\.json", name):
        return 4, None
    if name.startswith("checks/") and not name.endswith(("/result.json", "/response.json")):
        return 3, None
    if name.startswith(("checks/", "messages/", "tool-sources/")) or name in ("observations.json", "selection.json"):
        return 4, None
    if name == "receipt.json":
        return 5, "m_verdict"
    return (2 if name.startswith("candidate/") else 0), None


def _record(node, path, name, digest, output, task_id, store_path):
    number, field = _category(node.get("kind", "task"), name)
    ref = {"path": _relative(path, output), "sha256": digest, "name": name,
           "store_path": store_path}
    if field:
        raw = read_stable_bytes(path, label=name, max_bytes=32 * 1024 * 1024)
        if sha256_bytes(raw) != digest:
            raise ValueError
        try:
            doc = json_values.legacy_object(raw)
        except _ERRORS:
            doc = {}  # A damaged original can still be opened and compared byte for byte.
        if field in doc:
            ref["pointer"] = "/" + field
        if field == "id" and doc.get("id"):
            if "kind" not in node:
                ref["contract_sha256"] = sha256_json(doc)
            elif sha256_json(doc) == node.get("contract_sha256"):
                node["object_id"] = doc["id"]
        if (field == "object_id" and doc.get("task_id") == task_id
                and doc.get("delivery_id") == node["run_id"]
                and doc.get("contract_sha256") == node.get("contract_sha256")):
            node["object_id"] = doc.get("object_id")
        if field == "data":
            kind = doc.get("kind")
            if kind in ("ANSWER_RECORDED", "REVISION_AUTHORIZED"):
                number = 7
            elif isinstance(kind, str) and kind.startswith("DELIVERY_"):
                number = 8
    node["sections"][tuple(_SECTIONS)[number]].append(ref)


def _sections():
    return {key: [] for key in _SECTIONS}


def _task(task, directory, output, findings):
    page = output / directory
    page.mkdir()
    node = {"task_id": task.name, "directory": directory, "runs": [], "sections": _sections()}
    runs = {}
    # This reader has no task lock. Do not join a handoff to a run if the
    # reviewed files differ from those linked below.
    before = dict(_files(task, []))
    from .inspection.index_runs import index_runs
    view = inspect_history(task)
    node.update(state=state_summary(view.latest), history=view.history, reports=[], reconciliation="UNKNOWN")
    if not view.history["complete"]:
        findings.append(dict(code="FORMAL_HISTORY_INCOMPLETE", task_id=task.name, file="commits",
            zh="有记录无法归入正式提交。仅列出已核实的状态，未提交和未确认的记录另列。",
            en="Some records cannot be tied to a commit. Only verified states are shown. See the separate observations."))
    if view.latest and view.history["projection"] != "MATCH":
        findings.append(dict(code="STATE_MISMATCH", task_id=task.name, file="state.json",
            zh="状态副本缺失或与正式提交不符，以下采用正式历史。",
            en="The state copy is missing or stale. This index uses formal history."))
    groups = index_runs(task, before, view, findings)
    for group, (kind, key) in _RUNS.items():
        for row in groups[group]:
            run = {"kind": kind, "run_id": row[key], "sections": _sections()}
            run.update({k: row[k] for k in ("source_verdict", "received_verdict", "execution_status",
                        "includes_diagnosis", "action", "process_status", "status", "published",
                        "readback", "destination", "attempt_id", "delivery_id", "contract_sha256", "candidate_sha256",
                        "reviewed_candidate_sha256", "receipt_sha256") if k in row})
            if kind == "delivery":
                run["observations"] = []
            request = row.get("request") or {}
            if request.get("task_id") == task.name and request.get("attempt_id") == row[key]:
                run.update({k: request[k] for k in ("contract_sha256", "candidate_sha256", "created_at")
                            if k in request})
            runs[group, row[key]] = run
            node["runs"].append(run)

    omitted = []
    after = dict(_files(task, omitted))
    findings.extend(omitted)
    node["task_files_sha256"] = inventory_digest(task, after) if before == after and not omitted else None
    if before != after:
        node["changed_during_indexing"] = True
        findings.append({"code": "DOSSIER_CHANGED", "file": ".", "task_id": task.name,
                         "zh": "生成索引期间原件发生变动。对账结果可能已过时，未关联交接记录。请重新生成索引。",
                         "en": "Records changed during indexing. Reconciliation may be stale. "
                               "Handoffs were left separate. Build a new index."})
    for path, digest in after.items():
        relative = path.relative_to(task)
        parts = relative.parts
        target = node
        if parts[0] in {"communication", "expected", "checker-reviews"} and len(parts) > 1:
            run_id = parts[1] if parts[0] != "expected" else Path(parts[1]).stem
            matches = [run for (_, identifier), run in runs.items() if identifier == run_id]
            if len(matches) == 1:
                target = matches[0]
            else:
                node.setdefault("unassociated_records", []).append(relative.as_posix())
        if parts[0] in _FOLDERS and len(parts) > 2:
            group = _FOLDERS[parts[0]]
            key = group, parts[1]
            if key not in runs:
                runs[key] = {"kind": _RUNS[group][0], "run_id": parts[1], "sections": _sections()}
                node["runs"].append(runs[key])
            target = runs[key]
            parts = parts[2:]
        try:
            _record(target, path, "/".join(parts), digest, output, task.name, path.relative_to(task.parent).as_posix())
        except _ERRORS:
            findings.append(_omitted(relative.as_posix(), task.name))

    if node["runs"]:
        from .inspection.history import indexed_order
        node["event_order"] = indexed_order(output, node)
    for i, run in enumerate(node["runs"], 1):
        run["directory"] = directory + f"/R{i:03d}"
        (output / run["directory"]).mkdir()
    return node


def _reports(modules, reports, output, findings, destinations):
    """Only a matching review of this exact task inventory can describe the current scope."""
    from .inspection.bindings import delivery_observation, delivery_matches, report_matches

    tasks = {node["task_id"]: node for module in modules for node in module["tasks"]}
    unmatched = []
    seen = set()
    for i, path in enumerate(dict.fromkeys(map(Path, reports)), 1):
        try:
            path = checked_path(path)
            raw = read_stable_bytes(path, label="saved review", max_bytes=32 << 20)
            ref = dict(name=f"reports/{i}/reconciliation.json", path=_relative(path, output),
                       sha256=sha256_bytes(raw), report_status="UNKNOWN", origin="report")
        except _ERRORS:
            findings.append(_omitted(str(path), None))
            continue
        try:
            report = json_values.loads(raw)
            task = tasks[report["task_id"]]
            if (report["schema_version"] != "yanji-reconciliation/1" or report["scope"] != "local-task-history"
                    or not isinstance(report["state"], dict) or not isinstance(report["generated_at"], str)
                    or not isinstance(report["findings"], list)
                    or not all(isinstance(report[group], list) for group in _RUNS)):
                raise ValueError
        except _ERRORS:
            unmatched.append(ref)
            findings.append(dict(code="DOSSIER_UNMATCHED_REPORT", file=str(path), task_id=None,
                zh="这份报告与所选任务无法对应，原件另列。", en="The report could not be linked to a selected task."))
            continue
        if ref["sha256"] in seen:
            continue
        seen.add(ref["sha256"])
        current = report_matches(report, task["history"], task["state"], task["task_files_sha256"])
        if current:
            deliveries = {r["run_id"]: r for r in task["runs"] if r["kind"] == "delivery"}
            rows = report["deliveries"]
            if (len(rows) != len(deliveries)
                    or not all(isinstance(row, dict) and isinstance(row.get("delivery_id"), str)
                               and row["delivery_id"] in deliveries
                               and delivery_matches(row, deliveries[row["delivery_id"]], task["task_id"])
                               for row in rows)
                    or {row["delivery_id"] for row in rows} != deliveries.keys()):
                unmatched.append(ref)
                findings.append(dict(code="DOSSIER_REPORT_CONFLICT", task_id=task["task_id"], file=ref["name"],
                    zh="报告与交付原件不符，已保留报告供核对。",
                    en="The report disagrees with the delivery records. See the saved report."))
                continue
        status = "CURRENT" if current else "STALE"
        task["reports"].append(dict(status=status, sha256=ref["sha256"], generated_at=report["generated_at"],
                                    scope=report["scope"], task_files_sha256=report.get("task_files_sha256"),
                                    latest_attempt=report["state"].get("latest_attempt")))
        ref.update(report_status=status, pointer="/findings")
        if current:
            if task["reconciliation"] != "CURRENT":
                ref.update(name="reconciliation.json")
                ref.pop("origin")
            task["reconciliation"] = status
            for finding in report["findings"]:
                if (isinstance(finding, dict) and all(isinstance(finding.get(k), str) for k in ("code", "file", "en"))
                        and not any(f.get("code") == finding["code"] and f.get("file") == finding["file"]
                                    and f.get("task_id") == task["task_id"] for f in findings)):
                    findings.append({**finding, "task_id": task["task_id"], "zh": finding.get("zh", finding["en"])})
            owners = {(r["kind"], r["run_id"]): r for r in task["runs"]}
            for group, (kind, key) in _RUNS.items():
                for pos, row in enumerate(report[group]):
                    if isinstance(row, dict) and isinstance(row.get(key), str):
                        run = owners.get((kind, row[key]))
                        if run:
                            if (row.get("task_id", task["task_id"]) != task["task_id"]
                                    or any(row[k] != run[k] for k in ("attempt_id", "contract_sha256", "candidate_sha256",
                                               "published", "receipt_sha256", "source_verdict", "received_verdict")
                                           if k in row and k in run)):
                                findings.append(dict(code="DOSSIER_REPORT_CONFLICT", task_id=task["task_id"],
                                    run_id=run["run_id"], file=ref["name"], zh="报告与本轮原件不符，已保留报告供核对。",
                                    en="The report disagrees with the run originals. See the saved report."))
                                continue
                            run["sections"]["06-reconciliation"].append({**ref, "pointer": f"/{group}/{pos}"})
                            if kind == "delivery":
                                run["observations"].append(delivery_observation(report, ref["sha256"], pos, row))
        elif task["reconciliation"] != "CURRENT":
            task["reconciliation"] = "STALE"
        task["sections"]["06-reconciliation"].append(ref)
    for owner, paths in destinations.items():
        # This is a filter over saved observations. It gives no authority to open a target.
        for run in tasks[owner]["runs"]:
            selected = [o for o in run.get("observations", ()) if isinstance(o["destination"], str)
                        and Path(o["destination"]) in paths and o["readback"] not in ("NOT_REQUESTED", "NOT_PUBLISHED")]
            if len(selected) == 1:
                observation = selected[0]
                run.update(observation_sha256=observation["report_sha256"], observed_at=observation["generated_at"],
                           **{k: observation[k] for k in ("readback", "actual_sha256", "actual_receipt_sha256")})
    for task in tasks.values():
        for run in task["runs"]:
            if run.get("published") is True and run.get("readback") == "NOT_REQUESTED" and not run["observations"]:
                findings.append(dict(code="DELIVERY_NOT_REQUESTED", task_id=task["task_id"],
                    delivery_id=run["run_id"], file=f"deliveries/{run['run_id']}/outcome.json",
                    zh="已导出，卷宗中尚无对应的目标核对记录。",
                    en="Published. No matching destination observation is recorded in this dossier."))
    return unmatched


def _operator_records(task, paths, output, findings):
    """Link explicitly selected originals. Never open destinations or grant permissions."""
    from .exchange import validate

    owner = task["task_id"]
    contracts = {ref["contract_sha256"] for ref in task["sections"]["01-contract"] if "contract_sha256" in ref}
    attempts = [run for run in task["runs"] if run["kind"] == "attempt" and run.get("object_id")
                and run.get("attempt_id") == run["run_id"] and run.get("contract_sha256") in contracts]
    drafts, entries, seen = {}, [], set()

    def unmatched(ref):
        task["sections"]["00-index"].append({**ref, "matched": False})
        findings.append({"code": "DOSSIER_UNMATCHED", "task_id": owner, "file": ref["name"],
                         "zh": "这份原件的格式或关联信息对不上。已在任务清单中单列，请核实。",
                         "en": "The format or references did not match. Check the separate entry in the task inventory."})

    for file in paths:
        try:
            _name(file.name)
            path = checked_path(file)
            if path in seen:
                continue
            raw = read_stable_bytes(path, label="operator record", max_bytes=32 * 1024 * 1024)
            ref = {"origin": "operator", "name": path.name, "path": _relative(path, output),
                   "sha256": sha256_bytes(raw)}
            seen.add(path)
        except _ERRORS:
            findings.append(_omitted(file.name, owner))
            continue
        try:
            doc = json_values.legacy_object(raw)
            if (task.get("changed_during_indexing") or doc.get("task_id") != owner
                    or doc.get("contract_sha256") not in contracts):
                raise ValueError
            if doc.get("event") == "draft":
                validate(doc, event="draft")
                drafts[doc["sha256"]] = doc
            entries.append((ref, doc))
        except _ERRORS:
            unmatched(ref)

    # A confirmation can precede its draft on the command line.
    for ref, doc in entries:
        digest = doc["contract_sha256"]
        ref["contract_sha256"] = digest
        runs = [run for run in attempts if run["contract_sha256"] == digest]
        try:
            if doc.get("event") in ("draft", "confirmation"):
                draft = doc["event"] == "draft"
                if not draft:
                    validate(doc, event="confirmation", parent=drafts[doc["reply_to"]])
                ref.update(role=doc["event"], pointer="/data/intent" if draft else "/data/decision",
                           draft_sha256=doc["sha256"] if draft else doc["reply_to"])
                runs = [run for run in runs if run["object_id"] == doc["object_id"]
                        and (doc["version"] is None or doc["version"] == run.get("candidate_sha256"))]
            elif doc.get("action") in ("check", "repair"):
                # These files name a contract and sometimes a prior attempt, never the next run.
                previous = doc["previous_attempt"]
                if (set(doc) != {"task_id", "contract_sha256", "action", "decision", "previous_attempt",
                                 "issued_at", "scope"} or doc["decision"] != "allow"
                        or not all(isinstance(doc[k], str) and doc[k].strip() for k in ("issued_at", "scope"))
                        or (doc["action"] == "check" and previous is not None)
                        or (doc["action"] == "repair" and not any(r["run_id"] == previous for r in runs))):
                    raise ValueError
                ref.update(role=doc["action"] + "_permission", pointer="/decision", previous_attempt=previous)
                runs = []
            else:
                runs = [run for run in runs if run["run_id"] == doc.get("attempt_id")
                        and run.get("candidate_sha256") == doc.get("candidate_sha256")]
                if (len(runs) != 1 or doc.get("action") != "local_export"
                        or doc.get("decision") not in ("export", "hold", "decline")
                        or not re.fullmatch("[0-9a-f]{64}", doc["candidate_sha256"])
                        or set(doc) - {"task_id", "contract_sha256", "attempt_id", "candidate_sha256", "action",
                                       "destination", "decision", "recorded_at", "reason"}
                        or not all(isinstance(doc[k], str) and doc[k].strip() for k in ("recorded_at", "destination"))):
                    raise ValueError
                ref.update(role="delivery_decision", pointer="/decision", decision=doc["decision"],
                           attempt_id=doc["attempt_id"], candidate_sha256=doc["candidate_sha256"])
        except _ERRORS:
            unmatched(ref)
            continue
        section = "01-contract" if ref["role"] == "draft" else "07-human-decision-authorization"
        for node in [task, *runs]:
            node["sections"][section].append(ref)
    for run in attempts:
        if len(set(_choices(run))) > 1:
            findings.append({"code": "DOSSIER_DECISIONS", "task_id": owner, "run_id": run["run_id"],
                             "file": run["run_id"], "zh": "同一轮有不同的交付决定，请查看各份原件。",
                             "en": "Delivery decisions differ for this run. Check each original."})


def _choices(run):
    return [ref["decision"] for ref in run["sections"]["07-human-decision-authorization"]
            if ref.get("role") == "delivery_decision" and ref.get("origin") == "operator"]


def _match(row, run, findings):
    """Matching coordinates locate records. They cannot authenticate a writer or a claim."""
    version = run.get("candidate_sha256") or run.get("reviewed_candidate_sha256")
    expected = {"object_id": run.get("object_id"), "version": version,
                "contract_sha256": run.get("contract_sha256")}
    if run["kind"] == "delivery" and row.get("delivery_id") is not None:
        expected["delivery_id"] = run["run_id"]
    wrong = [k for k, value in expected.items() if not isinstance(value, str) or not value or value != row.get(k)]
    if wrong:
        findings.append({"code": "DOSSIER_COORDINATES", "file": row["name"], "fields": wrong,
                         "task_id": row["task_id"], "run_id": row["run_id"],
                         "zh": "任务和轮次编号相同，但有些标识缺失或不同，未关联原件。",
                         "en": "Task and run IDs match, but other identifiers differ or are missing. "
                               "The record is listed separately."})
        return
    row["matched_run"] = run["directory"]
    from .exchange import REVIEW_ROUTES
    number = 4 if row["channel"] in REVIEW_ROUTES else next(
        (n for n, channels in _CHANNEL_SECTIONS.items() if row["channel"] in channels), 0)
    pointer = "/data/transfers" if row["side"] == "plan" else "/data/payload"
    run["sections"][tuple(_SECTIONS)[number]].append({**row, "origin": "channels", "pointer": pointer})


def _attachments(doc, parent, output, row, findings):
    """Only link ordinary files alongside the writer's record with matching byte hashes."""
    refs = []
    for item in doc["evidence"]:
        name = item["path"]
        try:
            _name(name)
            path = checked_path(parent / name)
            if path.parent != parent or name.casefold() == "record.json" or _file_hash(path)[0] != item["sha256"]:
                raise ValueError
            refs.append({"path": _relative(path, output), "name": name, "sha256": item["sha256"]})
        except _ERRORS:
            findings.append(_omitted(row["path"].rpartition("/")[0] + "/" + name, row["task_id"]))
    return refs


def _handoffs(root, output, modules, pins, *, prefix=""):
    from .channels import review_channels

    tasks = {task["task_id"]: task for module in modules for task in module["tasks"]}
    runs = {(task_id, run["run_id"]): run for task_id, task in tasks.items() if not task.get("changed_during_indexing")
            for run in task["runs"] if run["kind"] in ("attempt", "delivery")}
    report = review_channels(root, pins=pins)
    if prefix:
        for finding in report['findings']:
            finding['file'] = prefix + '/' + finding['file']
            if isinstance(finding.get('original'), str):
                finding['original'] = prefix + '/' + finding['original']
            if isinstance(finding.get('files'), list):
                finding['files'] = [prefix + '/' + name for name in finding['files']]
    records = []
    findings = list(report["findings"])

    def original(relative, digest):
        for part in relative.split("/"):
            _name(part)
        path = checked_path(root / relative)
        if not path.is_relative_to(root):
            raise ValueError
        raw = read_stable_bytes(path, label="handoff", max_bytes=32 * 1024 * 1024)
        if sha256_bytes(raw) != digest:
            raise ValueError
        return path, raw

    # The file has an identity even when the message cannot establish its own scope.
    unverified = []
    for issue in report["findings"]:
        if issue["code"] == "PRECISION_LOSS":
            name = issue["file"].removeprefix(prefix + '/') if prefix else issue["file"]
            try:
                path, _ = original(name, issue["file_sha256"])
                unverified.append({"name": prefix + '/' + name if prefix else name, "path": _relative(path, output),
                                   "sha256": issue["file_sha256"], "field": issue["field"]})
            except _ERRORS:
                findings.append(_omitted(name, None))
    for row in report["records"]:
        relative = row["path"]
        try:
            path, raw = original(relative, row["sha256"])
            doc = json_values.loads(raw)
        except _ERRORS:
            findings.append(_omitted(relative, row["task_id"]))
            continue
        ref = {**row, "name": prefix + '/' + relative if prefix else relative, "path": _relative(path, output),
               "collection": "native" if prefix else "selected",
               "task_id_in_selection": row["task_id"] in tasks,
               "attachments": _attachments(doc, path.parent, output, row, findings)}
        run = runs.get((row["task_id"], row["run_id"]))
        if run is not None:
            _match(ref, run, findings)
        records.append(ref)
    if unverified:
        report["unverified"] = unverified
    return {**report, "records": records, "findings": findings, "pins": list(pins)}


def _handoff_inventories(tasks, runs, records, findings, store, selected):
    from .check_channels import check_inventories, match_check_files, run_route

    inventories = []
    for task_id, task in tasks.items():
        folder = store / task_id
        ids = {run for (owner, run), node in runs.items() if owner == task_id and node["kind"] == "attempt"}
        groups = {"native": set(), "selected": set()}
        outside = {}
        # Classify an attempt once, from its actual route. An independent
        # historical plan in a second collection retains its own identity.
        for record in records:
            if record["task_id"] == task_id and record["side"] == "plan" and record["run_id"] in ids:
                groups[record["collection"]].add(record["run_id"])
        for run in ids:
            route = run_route(folder, run)
            if route:
                address, plan = route
                if address == folder / "communication" / run / "wire":
                    groups["native"].add(run)
                else:
                    groups["selected"].add(run)
                    if address != selected:
                        outside[run] = plan
            elif run not in groups["native"] | groups["selected"]:
                groups["selected" if selected else "native"].add(run)

        for origin, scope in groups.items():
            group = [r for r in records if r["collection"] == origin and r["task_id"] == task_id]
            summaries, gaps = check_inventories(folder, task_id, scope, group,
                                                unselected=outside if origin == "selected" else None)
            findings.extend({**gap, "collection": origin} for gap in gaps)
            for item in summaries:
                item["collection"] = origin
                run = runs[task_id, item["run_id"]]
                inventories.append(item)
                if "contract_inventory" in run:
                    continue
                run["contract_inventory"] = item
                for ref in task["sections"]["01-contract"]:
                    if ref["name"] == item["contract_file"] and item.get("contract_sha256"):
                        run["sections"]["01-contract"].append({**ref, "pointer": "/checks"})
            findings.extend(match_check_files(folder, task_id, ids, group))
    return inventories


def _all_handoffs(channels, output, modules, pins, store):
    """Index actual native journals as well as explicitly supplied peer records.

    Discover paths from task directories, never from a journal's claimed root.
    Expected-plan hashes remain separate from the endpoint originals.
    """
    tasks = {t['task_id']: t for m in modules for t in m['tasks']}
    sources = [(channels, pins, '')] if channels is not None else []
    for owner in tasks:
        task = store / owner
        native = [(p, task / 'expected' / (p.parent.name + '.json'))
                  for p in (task / 'communication').glob('*/wire')]
        native += [(p, p.parent.parent / 'expected.json')
                   for p in (task / 'control/handoffs').glob('*/records/wire')]
        for root, expected in sorted(native):
            if channels is not None and root.absolute() == Path(channels).absolute():
                continue  # The explicitly supplied source will be read once with the caller's pins.
            selected = ()
            try:
                selected = (read_json(expected)['manifest']['sha256'],)
            except (*_ERRORS, KeyError, TypeError):
                pass  # No independently retained digest; the report states this.
            sources.append((root, selected, root.relative_to(store).as_posix()))
    # A separately supplied v1 collection has its own pins and record
    # coordinates. Native v2 runs still participate in the task inventories.
    from .exchange import HANDOFF_PROTOCOL
    combined = None
    archived = False
    native = []
    for root, selected, prefix in sources:
        try:
            report = _handoffs(checked_path(root), output, modules, selected, prefix=prefix)
        except (*_ERRORS, ImportError) as exc:
            report = dict(schema_version='yanji-channels/1', generated_at=datetime.now(timezone.utc).isoformat(),
                scope='UNAVAILABLE', records=[], comparisons=[], pins=list(selected), plans=0, expected_transfers=0,
                last_read_at={}, limits=['unreadable-channel-source'], findings=[dict(
                    code='DOSSIER_CHANNELS_UNAVAILABLE', file=prefix or '.', error=str(exc), task_id=None,
                    zh='这部分交接记录无法读取，不能据此认为没有交接或没有差异。',
                    en='These handoff records are unavailable; absence of handoffs or differences is not established.')])
        if archived and prefix:
            native.append(report)
            continue
        if combined is None:
            combined = report
            plans = [r for r in report["records"] if r["side"] == "plan"]
            archived = bool(channels is not None and plans and
                            all(r.get("wire_protocol") != HANDOFF_PROTOCOL for r in plans))
            continue
        for name in ('records', 'findings', 'comparisons', 'unverified', 'pins'):
            combined.setdefault(name, []).extend(report.get(name, []))
        for name in ('plans', 'expected_transfers'):
            combined[name] += report[name]
        combined['last_read_at'].update(report['last_read_at'])
        combined['limits'] = list(dict.fromkeys([*combined['limits'], *report['limits']]))
    runs = {(owner, run['run_id']): run for owner, task in tasks.items()
            if not task.get('changed_during_indexing') for run in task['runs']
            if run['kind'] in ('attempt', 'delivery')}
    if combined is None:
        if not any((store / owner / "expected").is_dir() or (store / owner / "communication").is_dir()
                   or (store / owner / "control").exists() and task["runs"] for owner, task in tasks.items()):
            return None
        combined = dict(schema_version="yanji-channels/1", generated_at=datetime.now(timezone.utc).isoformat(),
                        scope="UNAVAILABLE", records=[], comparisons=[], pins=[], plans=0, expected_transfers=0,
                        last_read_at={}, limits=["missing-channel-source"], findings=[])
    try:
        records = list(combined['records'])
        if native:
            combined['native'] = native
            for item in native:
                records.extend(item['records'])
                combined['findings'].extend(item['findings'])
        combined['contract_inventories'] = _handoff_inventories(
            tasks, runs, records, combined['findings'], store, channels)
    except (*_ERRORS, ImportError) as exc:
        combined['contract_inventories'] = []
        combined['findings'].append(dict(code='DOSSIER_COVERAGE_UNAVAILABLE', file='.', error=str(exc), task_id=None,
            zh='无法核定交接覆盖范围，请查阅原件。', en='Handoff coverage could not be established. Consult the originals.'))
    return combined


def _text(value):
    """Keep labels, filenames and findings from becoming Markdown links or headings."""
    text = json.dumps(str(value), ensure_ascii=False)[1:-1]
    return re.sub(r"([\\\x60*[\]<>!#|])", r"\\\1", text)


def _pages(index, output, lang, review=False, web=False):
    def say(zh, en):
        return en if lang == "en" else zh

    def save(folder, lines):
        _write(output / folder / "README.md", ("\n".join(lines) + "\n").encode("utf-8"))

    def link(label, target, folder=""):
        path = _relative(output / target, output / folder)
        return f"[{_text(label)}]({quote(path)})"

    decisions = {"hold": say("暂缓交付", "Hold delivery"), "decline": say("拒绝交付", "Decline delivery"),
                 "export": say("允许本机导出", "Allow local export")}

    def record(ref, folder=""):
        line = "- " + link(ref["name"], ref["path"], folder)
        if ref.get("origin") == "channels":
            line += " · " + say("交接记录", "Handoff") + " · " + handoff(ref)
        if ref.get("origin") == "operator":
            labels = {"draft": say("原始需求与合同草案", "Request and draft contract"),
                      "confirmation": say("确认草案", "Draft confirmation"),
                      "check_permission": say("检查授权", "Permission to check"),
                      "repair_permission": say("返工授权，所指的上一轮", "Permission to repair after"),
                      "delivery_decision": decisions.get(ref.get("decision"))}
            line += " · " + labels.get(ref.get("role"), say("未关联，请核实", "Unmatched, please check"))
            if ref.get("previous_attempt") or ref.get("attempt_id"):
                line += " · " + _text(ref.get("previous_attempt") or ref["attempt_id"])
        if ref.get("pointer"):
            line += " · " + ref["pointer"]
        for item in ref.get("attachments", []):
            line += " · " + say("附件 ", "Attachment ") + link(item["name"], item["path"], folder)
        return line

    def handoff(ref):
        side = {"plan": say("清单", "Plan"), "sent": say("发送端", "Sent"),
                "received": say("接收端", "Received"), "available": say("可供查看", "Available to read")}
        fields = ("channel", "source", "transfer_id", "check_id", "case_id", "call_id", "delivery_id")
        return " · ".join([side[ref["side"]], *[_text(ref[k]) for k in fields if ref.get(k)]])

    def summary(run):
        unknown = say("未知", "unknown")
        if run["kind"] == "agent":
            return say("助手命令", "Agent command") + " " + _text(run.get("process_status") or unknown) + \
                say("，助手回复 ", ", reply ") + _text(run.get("action") or unknown)
        original = _text(run.get("source_verdict") or unknown)
        received = _text(run.get("received_verdict") or unknown)
        verdicts = say(f"M 原始判定 {original}，接收方记录 {received}。",
                       f"M reported {original}. The recipient recorded {received}.")
        if run["kind"] == "delivery":
            exported = {True: say("记录显示已导出。", "The record says files were exported."),
                        False: say("记录显示未导出。", "The record says no files were exported.")}
            status = _text(run.get("status") or unknown)
            from .reconciliation_text import readback_text
            statement = exported.get(run.get("published"), say("是否导出未知。", "Export unknown."))
            return " ".join((verdicts, status, "·", statement, readback_text(run.get("readback"), lang)))
        execution = _text(run.get("execution_status") or unknown)
        note = say(" 本轮包含排查，不能据此确认已修复。", " A diagnosis here cannot establish a fix.") \
            if run.get("includes_diagnosis") else ""
        choices = list(dict.fromkeys(decisions[c] for c in _choices(run)))
        decision = (say(" 交付决定 · ", " Recorded delivery decision · ") + " / ".join(choices)
                    if choices else say(" 没有找到与本轮对应的交付决定。", " No delivery decision linked to this run."))
        return say(f"执行状态 {execution}。", f"Execution {execution}. ") + verdicts + note + decision

    def details(node):
        lines = []
        for key, refs in node["sections"].items():
            lines.extend(["", "## " + key[:2] + " " + say(*_SECTIONS[key]), ""])
            sources = [ref for ref in refs if ref["name"].startswith("tool-sources/")]
            lines.extend(record(ref, node["directory"]) for ref in refs if not ref["name"].startswith("tool-sources/"))
            if sources:
                lines.extend(["", "<details><summary>" + say("查看工具源码", "View tool sources") + "</summary>", ""])
                lines.extend(record(ref, node["directory"]) for ref in sources)
                lines.extend(["", "</details>"])
            if not refs:
                lines.append(say("此处没有可链接的记录。", "No records to link here."))
        return lines

    def issues(items):
        from .channels import describe_changes
        fields = ("transfer_id", "case_id", "side", "field")
        return ["- " + " · ".join(_text(value) for value in
                (item.get("task_id") or say("全局", "All tasks"), item[lang], describe_changes(item, lang), item["code"],
                 *(item[k] for k in fields if item.get(k)), item["file"]) if value) for item in items]

    parent = say("[返回上一级](../README.md)", "[Up one level](../README.md)")
    limits = say("卷宗只列出选中的本机记录，未核实签发人。修订授权只适用于相应的修改。没有链接的决定仍属未知。",
                 "This index covers selected local records. The issuer is unverified. "
                 "Revision approvals cover only those changes. An unlinked decision remains unknown. ")
    if "no-destination-readback" in index["limits"]:
        limits += say("本次未核对导出目录。", "Export folders were not inspected.")
    else:
        limits += say("本次只核对明确指定且与交付记录对应的目录。结果见各次交付。",
                      "Only selected directories matching a delivery record were checked. See each delivery.")
    findings = index["findings"]
    overview = (say(f"对账与索引中有 {len(findings)} 处需要核实。", f"Reconciliation and index findings · {len(findings)}")
               if findings else say("在选中的记录中，没有发现对账或索引差异。", "No discrepancies found in the selected records."))
    extra = index.get("review_notes", 0)
    if extra:
        overview = say(f"对账与原件目录列出 {len(findings)} 处差异。[组件索引](review.json) 另有 {extra} 条待核实提示。",
                      f"Reconciliation and directory findings · {len(findings)}. "
                      f"Additional [component index](review.json) notes · {extra}.")
    root = ["# " + say("项目 ", "Project ") + _text(index["project"]), "", overview,
            "", limits, "",
            say("生成时间 ", "Generated at ") + index["generated_at"], "",
            say("[机器索引](index.json) 列出相对路径和文件的 SHA-256。链接后的斜杠路径指向 JSON 中的具体位置。",
                "The [machine index](index.json) lists relative paths and file SHA-256 hashes. "
                "A slash path after a link points to a field inside the JSON file."), ""]
    if web:
        root[2:2] = [say("[打开验迹](index.html) · 先选卷宗范围，或直接查看全工程的组件。",
                         "[Open Yanji](index.html) · Choose a scope or inspect a component across the project."), ""]
    if review:
        root.extend([say("[组件与版本反查](review.json) 按合同要求关联原件。可先核对检查器的取值和本轮原始结果。",
                         "The [component and version index](review.json) links records by requirement. "
                         "Start with the checker reading and the original result of this run."), ""])
    if index["channels"] is None:
        root.append(say("这次没有指定交接目录。", "No handoff folder was selected."))
    else:
        root.append(say("[交接记录](handoffs/README.md) 可能包含其他任务。仅当任务、轮次、对象、版本和合同摘要都相符时才在该轮列出。",
                        "[Handoffs](handoffs/README.md) may include other tasks. Links on a run require matching "
                        "task, run, object, version and contract digest."))
        if not index["channels"]["pins"]:
            root.append(say("**未提供独立保存的清单摘要，无法确认交接清单是否完整。**",
                            "**No independent plan digest was supplied. The list of handoffs may be incomplete.**"))
    root.extend(["", *issues(findings)])
    for module in index["modules"]:
        folder = module["directory"]
        title = say("模块 ", "Module ") + module["module"]
        root.extend(["", "## " + link(title, folder + "/README.md"), ""])
        contents = ["# " + _text(title), "", parent, ""]
        for task in module["tasks"]:
            sub = task["directory"]
            name = say("任务 ", "Task ") + task["task_id"]
            contents.append("- " + link(name, sub + "/README.md", folder))
            status = _text(task.get("state", {}).get("status") or say("未知", "unknown"))
            saved = say("上次保存的状态 ", "Last saved state ") + status
            root.append("- " + link(name, sub + "/README.md") + " · " + saved)
            if not any(ref.get("role") == "draft" for ref in task["sections"]["01-contract"]):
                root.append("  - " + say("没有找到对应的原始需求草案。", "No matching draft linked."))
            task_issues = [f for f in findings if f.get("task_id") == task["task_id"] or
                           (f["scope"] == "channels" and not f.get("task_id"))]
            page = ["# " + _text(name), "", parent, "", saved, "", limits, "", *issues(task_issues), "",
                    say("## 各次运行", "## Runs"), ""]
            if not task["runs"]:
                for lines in (page, root):
                    lines.append("  - " + say("没有可列出的运行记录。", "No runs to show."))
            # Rnnn folders are stable directory addresses. Only the event chain gives a sequence.
            ordered = task["runs"]
            events = {entry["node"]: entry for entry in task.get("event_order") or ()}
            def run_key(run):
                return "/".join((run["kind"], task["task_id"], run["run_id"]))
            if events:
                ordered = sorted(ordered, key=lambda run: events[run_key(run)]["sequence"])
            elif ordered:
                for lines in (page, root):
                    lines.append(say("无法核实事件顺序，以下按目录列出。",
                                     "Event order is unconfirmed. Listed by folder."))
            for run in ordered:
                directory = run["directory"]
                label = run["run_id"]
                result = summary(run)
                if events:
                    number = events[run_key(run)]["sequence"]
                    result = say(f"任务事件 #{number}", f"Task event #{number}") + " · " + result
                for lines, start, indent in ((page, sub, ""), (root, "", "  ")):
                    lines.append(indent + "- " + link(label, directory + "/README.md", start) + " · " + result)
                related = [f for f in task_issues if label in (f.get("agent_id"), f.get("delivery_id"),
                           f.get("attempt_id"), f.get("run_id")) or
                           (f["scope"] == "channels" and not f.get("run_id"))]
                context = []
                if index["channels"] is not None:
                    context.append(link(say("另查交接两端", "Compare both ends"), "handoffs/README.md", directory))
                    if not index["channels"]["pins"]:
                        context.append(say("没有另存的清单摘要，无法确认清单是否改过。",
                                           "No independent digest. Changes to the plan may go undetected."))
                inventory = run.get("contract_inventory")
                if inventory and inventory["required_checks"] is not None:
                    size = len(inventory["required_checks"])
                    context.append(say(f"原合同列了 {size} 项外部检查。以下只统计记录份数。",
                                       f"The contract lists {size} external checks. The figures below count records only."))
                    for route, counts in inventory["by_channel"].items():
                        kind = say("请求", "Requests") if route == "check_request" else say("回复", "Replies")
                        n, s, r = (sum(counts["counts"][k].values()) for k in ("planned", "sent", "received"))
                        context.append(say(f"- {kind} · 清单 {n}，发出 {s}，收到 {r}",
                                           f"- {kind} · planned {n}, sent {s}, received {r}"))
                if run.get("created_at"):
                    context.append(say("请求时间 ", "Requested at ") + _text(run["created_at"]))
                if run["kind"] == "delivery" and run.get("attempt_id"):
                    context.append(say("交付请求引用的验收轮次 ", "Check named in the delivery request ") + _text(run["attempt_id"]))
                save(directory, ["# " + _text(label), "", parent, "", result, "", limits, "",
                                 *context, "", *issues(related), *details(run)])
            save(sub, page + details(task))
        save(folder, contents)

    if index["channels"] is not None:
        from .channels import render_channels

        channels = index["channels"]
        (output / "handoffs").mkdir()
        report = render_channels(channels, lang, details=True)
        lines = [say("# 交接核对", "# Handoff review"), "", parent, "",
                 *("    " + line for line in report.splitlines()), "",
                 say("## 交接原件", "## Handoff records"), ""]
        for row in channels["records"]:
            label = _text(row["task_id"]) + " · " + _text(row["run_id"]) + " · " + handoff(row)
            if not row["task_id_in_selection"]:
                label += say(" · 未选中的任务", " · Task outside the selection")
            if row.get("matched_run"):
                label += " · " + link(say("查看对应轮次", "Open matching run"), row["matched_run"] + "/README.md", "handoffs")
            lines.append(record(row, "handoffs") + " · " + label)
        if channels.get("unverified"):
            lines.extend(["", say("## 小数精度无法保留，原件归属待核实",
                                  "## Decimal precision loss · unverified originals"), ""])
            for ref in channels["unverified"]:
                lines.append(record(ref, "handoffs") + " · " + _text(ref["field"]))
        save("handoffs", lines)
    save("", root)


def build_dossier(store: Path, output: Path, tasks: dict[str, str], *, channels: Path | None = None,
                  pins=(), lang: str = "en", operator_records=(), review: bool = False, web: bool = False,
                  checker_notes=(), portable: bool = False, include_checker_source: bool = False,
                  deliveries=(), reports=()) -> dict:
    """Group selected task IDs by module. Only the new output directory is writable."""
    if lang not in ("en", "zh") or not isinstance(tasks, dict) or not tasks:
        raise ValueError("Select tasks and use en or zh")
    if include_checker_source and not web:
        raise ValueError("Checker previews require a web dossier")
    store = checked_path(store)
    output = checked_path(output, exists=False)
    reports = tuple(reports)
    if any(Path(os.path.abspath(path)).is_relative_to(output) for path in reports):
        raise ValueError("Keep report originals outside the dossier output")
    if output.exists():
        raise FileExistsError("Choose a new directory for the index")
    pins = tuple(pins)
    if pins and channels is None:
        raise ValueError("Select a handoff directory for the plan digests")
    if channels is not None:
        channels = checked_path(channels)
        if not channels.is_dir() or paths_overlap(store, channels):
            raise ValueError("Select a separate handoff directory")
    for root in (store, channels):
        if root is not None:
            if paths_overlap(root, output):
                raise ValueError("The index must be outside the record directories")
            _relative(root, output)  # Check volume compatibility before creating any files.
    destinations = {}
    for owner, directory in deliveries:
        if owner not in tasks:
            raise ValueError("Select the task for this delivery")
        path = Path(os.path.abspath(directory))
        if paths_overlap(path, output):
            raise ValueError("The index must be outside the selected delivery directories")
        destinations.setdefault(owner, []).append(path)
    selected = {}
    for owner, file in operator_records:
        path = Path(file)
        if owner not in tasks or path.suffix.lower() != ".json":
            raise ValueError("Select a task and a JSON file for each operator record")
        if Path(os.path.abspath(path)).is_relative_to(output):
            raise ValueError("Choose an output directory outside the selected records")
        selected.setdefault(owner, []).append(path)
    grouped = {}
    for task_id, module in tasks.items():
        if not isinstance(module, str) or not module.strip():
            raise ValueError("Provide a module name for every task")
        task = checked_path(store / _task_id(task_id))
        if task.parent != store or task.name != task_id or not task.is_dir() or not any(task.iterdir()):
            raise ValueError("Task records not found")
        grouped.setdefault(module, []).append(task)

    output.mkdir(mode=0o700 if portable else 0o777, parents=True, exist_ok=False)
    modules, findings = [], []
    for i, label in enumerate(sorted(grouped), 1):
        directory = f"M{i:03d}"
        (output / directory).mkdir()
        nodes = [_task(task, directory + f"/T{j:03d}", output, findings)
                 for j, task in enumerate(sorted(grouped[label]), 1)]
        for node in nodes:
            if node["task_id"] in selected:
                _operator_records(node, selected[node["task_id"]], output, findings)
        modules.append({"module": label, "directory": directory, "tasks": nodes})
    unmatched = _reports(modules, reports, output, findings, destinations)
    handoffs = _all_handoffs(channels, output, modules, pins, store)
    result = {"schema_version": "yanji-dossier/1", "generated_at": datetime.now(timezone.utc).isoformat(),
              "project": store.name, "modules": modules, "channels": handoffs, "unassociated_reports": unmatched,
              "findings": [{**item, "scope": "task"} for item in findings] +
                          [{**item, "scope": "channels"} for item in (handoffs or {}).get("findings", [])],
              "limits": ["local-records-only", "selected-destination-readback" if destinations and reports else "no-destination-readback",
                         "no-authorization-decision",
                         "matching-identifiers-only"]}
    review = bool(review or web or checker_notes or portable)
    if review:
        from .inspection import build_review
        inspection = build_review(result, output, _SECTIONS, checker_notes)
        if portable:
            from .inspection.archive import preserve
            preserve(output, result, inspection)
        result["review_notes"] = sum(len(row["notes"]) for row in inspection["nodes"])
        _write(output / "review.json", _json(inspection))
        if web:
            from .inspection.page import render
            _write(output / "index.html", render(output, inspection, lang,
                                                include_checker_source=include_checker_source))
    _pages(result, output, lang, review, web)
    for item in result["findings"] + (handoffs or {}).get("findings", []):
        item.pop("zh", None)
    _write(output / "index.json", _json(result))
    return result
