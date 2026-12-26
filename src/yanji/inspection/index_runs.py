"""Locate run facts in the writers' originals. Never evaluate M or run a task review."""
from __future__ import annotations

from collections import defaultdict
import os

from .. import exchange
from ..agent_review import _action
from ..attempt_review import _Reader, _inventory, _SOURCE, _BUNDLE, _PLAN
from ..delivery_format import recorded_exports
from ..delivery_review import destination_names, review_delivery
from ..record_io import bound_plan, load_record
from .bindings import ERRORS, obj


def _attempt(folder, task_id):
    reader = _Reader(folder)
    request, receipt = reader.read("request.json"), reader.read("receipt.json")
    source, result = reader.read(_SOURCE), reader.read("result.json")
    _inventory(reader, request, reader.read("selection.json"), receipt, reader.read(_BUNDLE))
    if request.get("task_id") != task_id or request.get("attempt_id") != folder.name:
        reader.issue("REQUEST_MISMATCH", "request.json", "请求中的任务或轮次与原件位置不符。",
                     "The request identifies another task or attempt.")
        request = {}
    verdicts = ("PASS", "FAIL", "PENDING", "INCONCLUSIVE")
    original, received = source.get("verdict"), result.get("m_verdict")
    if original in verdicts and received in verdicts and original != received:
        reader.issue("VERDICT_MISMATCH", "result.json", "原判和接收方记录不符。",
                     "The original verdict and the recipient record disagree.")
    try:
        digest = bound_plan(source, reader.read(_PLAN), recorded=result["plan"])["seal"]["digest"]
    except ERRORS:
        digest = None
        reader.issue("PLAN_MISMATCH", _PLAN, "报告引用与封存的计划原件不符或缺失。",
                     "The plan reference or sealed original is missing or inconsistent.")
    return dict(attempt_id=folder.name, request=request, plan_sha256=digest,
                source_verdict=original if original in verdicts else None,
                received_verdict=received if received in verdicts else None,
                execution_status=source.get("execution_status"),
                includes_diagnosis=bool(reader.read("contract.json").get("diagnoses")), issues=reader.issues)


def _agent(folder):
    def read(name):
        try:
            return obj(load_record(folder / name))
        except ERRORS:
            return {}

    response = read("response.json")
    if response.get("schema_version") == exchange.PROTOCOL:
        response = obj(response.get("data")) if response.get("run_id") == folder.name else {}
    return dict(agent_id=folder.name, action=_action(response), process_status=read("process/process.json").get("status"))


def index_runs(task, files, view, destinations, findings):
    """Use only local inventories and selected destinations. Preserve each export's identity."""
    names = defaultdict(dict)
    for path in files:
        parts = path.relative_to(task).parts
        if len(parts) > 2 and parts[0] in ("attempts", "agent-runs", "deliveries"):
            names[parts[0]][parts[1]] = None

    def collect(row, folder, key):
        for issue in row.pop("issues", []):
            path = f"{folder}/{row[key]}/{issue['file']}".rstrip("/")
            findings.append({**issue, "file": path, "task_id": task.name, key: row[key]})
        return row

    attempts = {name: collect(_attempt(task / "attempts" / name, task.name), "attempts", "attempt_id")
                for name in names["attempts"]}
    agents = [_agent(task / "agent-runs" / name) for name in names["agent-runs"]]
    actions, exports = defaultdict(list), {}
    for event in view.events.values():
        data = event["data"]
        if event["kind"] in ("DELIVERY_REQUESTED", "DELIVERY_FINISHED") and isinstance(data.get("delivery_id"), str):
            actions[data["delivery_id"], event["kind"]].append(data)
        for row in recorded_exports(event):
            exports.setdefault(row["delivery_id"], row)

    def single(key, kind):
        matches = actions[key, kind]
        return matches[0] if len(matches) == 1 else None

    deliveries = []
    for name in dict.fromkeys([*names["deliveries"], *exports]):
        row = review_delivery(task / "deliveries" / name, task.name, attempts, single(name, "DELIVERY_REQUESTED"),
                              single(name, "DELIVERY_FINISHED"), destinations, export=exports.get(name))
        deliveries.append(collect(row, "deliveries", "delivery_id"))
    known = {os.path.normcase(r[k]) for r in deliveries for k in ("destination", "staging") if r.get(k)}
    for target in destinations:
        if known.isdisjoint(destination_names(target)):
            findings.append(dict(task_id=task.name, code="UNMATCHED_DESTINATION", file="deliveries",
                                 zh="指定目录与交付记录不符，未读该目录。",
                                 en="The selected destination matches no delivery. It was not read."))
    return dict(attempts=list(attempts.values()), agent_runs=agents, deliveries=deliveries)
