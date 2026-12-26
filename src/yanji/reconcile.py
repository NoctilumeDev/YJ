"""Read local history in both directions. Nothing here can approve or stop delivery."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
import os
from pathlib import Path
import re

from veritrail.canonical import sha256_json
from veritrail.errors import VeriTrailError
from veritrail.jsonio import read_stable_bytes

from . import json_values
from .agent_review import review_agents
from .artifacts import checked_path
from .attempt_review import review_attempt
from .delivery_review import destination_names, review_delivery
from .delivery_format import recorded_exports
from .record_io import load_record
from .store import _task_id, inspect_history, state_summary


__all__ = ["load_record", "reconcile", "render_reconciliation"]
_ATTEMPT = re.compile(r"attempt-[0-9]{4,}-[0-9a-f]{8}")
_DELIVERY = re.compile(r"delivery-[0-9a-f]{32}")
_PROPOSAL = re.compile(r"proposal-[0-9a-f]{32}")
_EVENT = re.compile(r"[0-9]{8,}-[0-9a-f]{32}\.json")
_ERRORS = (OSError, ValueError, TypeError, KeyError, RecursionError, VeriTrailError)
_EXPORT = ("destination", "attempt_id", "contract_sha256", "candidate_sha256", "receipt_sha256")


def render_reconciliation(*args, **kwargs):
    """Keep the public renderer without loading it for machine-only review."""
    from .reconciliation_text import render_reconciliation as render
    return render(*args, **kwargs)


def _now():
    return datetime.now(timezone.utc).isoformat()


def _same(a, b):
    return sha256_json(a) == sha256_json(b)


def _object(value):
    return value if isinstance(value, dict) else {}


def _matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value)


def _revision(value):
    return type(value) is int and value > 0


def _issue(code, file, zh, en):
    return {"code": code, "file": file, "zh": zh, "en": en}


class _History:
    def __init__(self, task):
        self.task = task
        self.findings = []
        self.progress = {"last_event_sequence": None, "last_event_at": None, "events_seen": 0}
        self.events = []
        self.by_kind = defaultdict(list)
        self.states = []
        self.before = {}
        self.revisions = {}
        self.started = {}
        self._read_events()

    def issue(self, *args):
        self.findings.append(_issue(*args))

    def read(self, relative):
        try:
            data = load_record(self.task / relative, legacy=True)
            if not isinstance(data, dict):
                raise ValueError
            return data
        except _ERRORS:
            self.issue("UNREADABLE_RECORD", relative, f"找不到或无法可靠读取 {relative}。",
                       f"Could not find or safely read {relative}.")
            return {}

    def entries(self, name, pattern, optional=False):
        try:
            directory = checked_path(self.task / name, exists=False)
            if optional and not directory.exists():
                return []
            items = sorted(p.name for p in directory.iterdir())
            if any(not pattern.fullmatch(item) for item in items):
                self.issue("UNEXPECTED_ENTRY", name, f"{name} 中有无法识别的文件或目录。",
                           f"Unexpected file or directory in {name}.")
            return [item for item in items if pattern.fullmatch(item)]
        except _ERRORS:
            self.issue("UNREADABLE_DIRECTORY", name, f"无法读取 {name} 目录。", f"Cannot read the {name} directory.")
            return []

    def _read_events(self):
        previous, ids, consecutive = None, set(), True
        self.event_names = self.entries("events", _EVENT)
        timeline = {}
        for index, name in enumerate(self.event_names, 1):
            file = f"events/{name}"
            event = timeline[name] = self.read(file)
            seq, eid, created = (event.get(k) for k in ("sequence", "id", "created_at"))
            actual = (isinstance(eid, str) and eid not in ids and type(seq) is int and seq == index
                      and name == f"{index:08d}-{eid}.json" and _same(event.get("schema_version"), 1)
                      and "previous_sha256" in event and event["previous_sha256"] == previous
                      and isinstance(created, str) and isinstance(event.get("data"), dict)
                      and isinstance(event.get("kind"), str))
            if not actual:
                consecutive = False
                self.issue("EVENT_CHAIN_MISMATCH", file, "任务历史有缺失、重复、顺序错误或内容变动。",
                           "A task event is missing, repeated, out of order or changed.")
            if consecutive:
                self.progress.update(last_event_sequence=seq, last_event_at=created)
            previous = sha256_json(event)
            if not isinstance(event.get("data"), dict) or not isinstance(event.get("kind"), str):
                continue
            if isinstance(eid, str):
                ids.add(eid)
        self.progress["events_seen"] = len(timeline)
        view = inspect_history(self.task, timeline=timeline)
        self.history = view.history
        if not self.history["complete"]:
            self.issue("FORMAL_HISTORY_INCOMPLETE", "commits", "正式历史与现有记录不完全对应。只列出可验证的已提交状态。",
                       "Some records cannot be matched to a formal commit. Only verified states are shown as committed.")
        for item in self.history["uncommitted"]:
            self.issue("UNCOMMITTED_EVENT", item["file"], "这条记录在正式指针之外，未计入已提交状态。",
                       "This record lies beyond the published head and is excluded from committed state.")
        for name, event in view.events.items():
            self.before[id(event)] = self.states[-1] if self.states else {}
            self.events.append(event)
            self.by_kind[event["kind"]].append(event)
            if event["kind"] == "_STATE_COMMITTED":
                self._state(event["data"]["state"], "events/" + name)
        self.latest = view.latest
        if not self.states:
            self.issue("STATE_UNKNOWN", "commits", "无法确认当前已提交状态。以下核对仍保留可读的原件。",
                       "The committed state is unknown. Readable originals are still included below.")
        elif self.history["projection"] != "MATCH":
            self.issue("STATE_MISMATCH", "state.json", "状态副本缺失或与正式提交不符，以下采用正式历史。",
                       "The state copy is missing or out of date. This report uses the formal history.")

    def _state(self, state, file):
        prev = self.states[-1] if self.states else {}
        self.states.append(state)
        attempts, rev = state.get("attempts"), state.get("revision")
        if (state.get("id") != self.task.name or not _same(state.get("schema_version"), 1)
                or not _revision(rev) or not isinstance(attempts, list)
                or any(not _matches(_ATTEMPT, a) for a in attempts) or len(set(attempts)) != len(attempts)
                or state.get("latest_attempt") != (attempts[-1] if attempts else None)
                or not isinstance(state.get("deliveries", []), list)):
            self.issue("INVALID_STATE", file, "任务编号、合同版本或检查清单有问题。",
                       "The task ID, contract revision or check history is invalid.")
            return
        prior = prev.get("attempts")
        if isinstance(prior, list) and (attempts[:len(prior)] != prior or len(attempts) > len(prior) + 1):
            self.issue("ATTEMPT_HISTORY_MISMATCH", file, "历史中的验收次数或顺序被改动。", "The check history changed order or length.")
        for item in attempts:
            self.started.setdefault(item, state)
        first = self.revisions.setdefault(rev, state)
        if (first.get("contract_sha256") != state.get("contract_sha256")
                or (_revision(prev.get("revision")) and rev < prev["revision"])
                or any(not _same(state.get(k), self.states[0].get(k))
                       for k in ("original_contract_sha256", "revision_authority", "workspace"))):
            self.issue("STATE_VERSION_MISMATCH", file, "同一任务的合同、工具环境或权限记录前后不符。",
                       "The contract, workspace or authority changed inconsistently in task history.")
        old, new = prev.get("deliveries", []), state.get("deliveries", [])
        if ((isinstance(old, list) and not _same(new[:len(old)], old))
                or (state.get("status") == "DELIVERED" and (not new or not _same(new[-1], state.get("delivery"))))):
            self.issue("DELIVERY_HISTORY_MISMATCH", file, "历史中的交付记录前后不符。",
                       "Saved states disagree about the exports.")

    def index(self, kinds, key, pattern):
        index = defaultdict(list)
        for kind in kinds:
            for event in self.by_kind[kind]:
                name = event["data"].get(key)
                if _matches(pattern, name):
                    index[name].append(event)
                else:
                    self.issue("INVALID_EVENT_ID", "events", f"{kind} 记录没有有效的 {key}。",
                               f"A {kind} event has no valid {key}.")
        return index

    def contracts(self):
        revisions = {f"{rev:04d}" for rev in self.revisions}
        files = self.entries("contracts", re.compile(r"[0-9]{4,}\.json"))
        tools = self.entries("authorities", re.compile(r"[0-9]{4,}"))
        records = self.entries("revision-records", re.compile(r"[0-9]{4,}\.json"), optional=True)
        if ({f[:-5] for f in files} != revisions or set(tools) != revisions
                or {f[:-5] for f in records} != revisions - {"0001"}):
            self.issue("REVISION_INVENTORY", "contracts", "保存的合同、检查工具或修订记录与任务历史对不上。",
                       "Saved contracts, tools or revisions do not match task history.")
        selections = {}
        for rev, state in self.revisions.items():
            name = f"contracts/{rev:04d}.json"
            contract = self.read(name)
            if (not contract or sha256_json(contract) != state.get("contract_sha256")
                    or (rev == 1 and "original_contract_sha256" in state
                        and state["original_contract_sha256"] != state.get("contract_sha256"))):
                self.issue("CONTRACT_MISMATCH", name, "合同与当时确认的版本不同或无法读取。",
                           "The contract differs from the saved revision or cannot be read.")
            selection = f"authorities/{rev:04d}/selection.json"
            value = self.read(selection)
            identity = _object(value.get("identity"))
            if (not identity or sha256_json(identity) != value.get("sha256")
                    or not _same(identity.get("authorities"), value.get("authorities"))):
                self.issue("SELECTION_MISMATCH", selection, "检查工具与保存的版本对不上。",
                           "The verification tools do not match the saved version.")
            selections[rev] = value.get("sha256")
        self._changes()
        return selections

    def _changes(self):
        proposed = self.index(["REVISION_PROPOSED"], "proposal_id", _PROPOSAL)
        approved = self.index(["REVISION_AUTHORIZED"], "proposal_id", _PROPOSAL)
        ids = self.entries("revision-proposals", _PROPOSAL, optional=True)
        proposals = {}
        for name in dict.fromkeys([*ids, *proposed, *approved]):
            file = f"revision-proposals/{name}/proposal.json"
            value = proposals[name] = self.read(file)
            digest = value.get("proposal_sha256")
            if (len(proposed[name]) != 1 or proposed[name][0]["data"].get("proposal_sha256") != digest
                    or value.get("task_id") != self.task.name or value.get("proposal_id") != name
                    or sha256_json({k: v for k, v in value.items() if k != "proposal_sha256"}) != digest
                    or sha256_json(value.get("contract")) != value.get("contract_sha256")
                    or sha256_json(value.get("base_contract")) != value.get("base_contract_sha256")):
                self.issue("PROPOSAL_MISMATCH", file, "合同修改申请与任务历史不符。",
                           "The proposed change disagrees with task history.")
        changes = []
        for rev, state in self.revisions.items():
            if rev == 1:
                continue
            file = f"revision-records/{rev:04d}.json"
            record = self.read(file)
            changes.append(record)
            proposal_id = record.get("proposal_id")
            auth = _object(record.get("authorization"))
            if not auth:
                self.issue("REVISION_APPROVAL_UNAVAILABLE", file,
                           f"合同已改到第 {rev} 版。修订文件里没找到可用的授权记录。",
                           f"The contract changed to revision {rev}. Its revision file does not show a verifiable approval.")
            if (not _matches(_PROPOSAL, proposal_id) or proposal_id not in proposals
                    or len(approved[proposal_id]) != 1 or approved[proposal_id][0]["data"].get("revision") != rev
                    or approved[proposal_id][0]["data"].get("contract_sha256") != state.get("contract_sha256")
                    or record.get("revision") != rev or not auth or auth.get("task_id") != self.task.name
                    or record.get("contract_sha256") != state.get("contract_sha256")
                    or sha256_json(auth) != record.get("authorization_sha256")
                    or any(record.get(k) != proposals[proposal_id].get(k)
                           for k in ("base_contract_sha256", "contract_sha256", "proposal_sha256"))
                    or any(record.get(k) != auth.get(k) for k in ("proposal_id", "proposal_sha256", "signer_fingerprint"))
                    or not _same(state.get("revision_history"), changes)):
                self.issue("REVISION_MISMATCH", file, "合同修订和对应的授权记录对不上。",
                           "The contract revision and approval records do not agree.")
        if (len(changes) != len(approved) or not _same(self.latest.get("revision_history", []), changes)
                or not _same(self.latest.get("applied_revision_proposals", []), [c.get("proposal_id") for c in changes])):
            self.issue("REVISION_HISTORY_MISMATCH", "events", "修订清单与历史中的授权记录不符。",
                       "The revision list differs from the recorded approvals.")


def _attempts(history, tools):
    names = history.entries("attempts", _ATTEMPT)
    endings = history.index(["VERIFIED", "ATTEMPT_INTERRUPTED"], "attempt_id", _ATTEMPT)
    rows = {}
    for name in dict.fromkeys([*history.started, *endings, *names]):
        row = rows[name] = review_attempt(history.task / "attempts" / name, history.task.name)
        issues = row["issues"]
        state = history.started.get(name, {})
        request = row.get("request") or {}
        if (not state or state.get("latest_attempt") != name or state.get("status") != "RUNNING"
                or request.get("contract_sha256") != state.get("contract_sha256")
                or request.get("tools_sha256") != tools.get(state.get("revision"))):
            issues.append(_issue("ATTEMPT_HISTORY_MISMATCH", "request.json", "这轮验收与开始时的任务、合同或检查工具对不上。",
                                 "This check disagrees with the task, contract or tools recorded at its start."))
        if len(endings[name]) != 1:
            issues.append(_issue("ATTEMPT_END_COUNT", "", "缺少这轮验收的结束记录，或有多条结束记录。",
                                 "This check has no closing event or more than one."))
            continue
        event = endings[name][0]
        data, previous = event["data"], history.before[id(event)]
        if event["kind"] == "ATTEMPT_INTERRUPTED":
            issues.append(_issue("ATTEMPT_INTERRUPTED", "", "这次验收中断了。", "Verification stopped early."))
        elif (data.get("m_verdict") != row["received_verdict"] or type(data.get("delivery_eligible")) is not bool
              or previous.get("latest_attempt") != name
              or previous.get("status") != ("PASSED" if data["delivery_eligible"] else
                                            "NEEDS_REPAIR" if data.get("m_verdict") == "FAIL" else "PENDING")
              or (data["delivery_eligible"] and (row["received_verdict"] != "PASS" or row["execution_status"] != "COMPLETED"))):
            issues.append(_issue("ATTEMPT_EVENT_MISMATCH", "result.json", "任务历史里的验收结果与这轮记录不符。",
                                 "The saved result and the task history disagree about this check."))
    return rows


def _deliveries(history, attempts, destinations, readback_journals=None):
    starts = history.index(["DELIVERY_REQUESTED"], "delivery_id", _DELIVERY)
    ends = history.index(["DELIVERY_FINISHED"], "delivery_id", _DELIVERY)
    names = history.entries("deliveries", _DELIVERY, optional=True)
    exports = [event["data"] for event in history.by_kind["DELIVERY_EXPORTED"]]
    if not _same(history.latest.get("deliveries", []), exports):
        history.issue("EXPORT_HISTORY_MISMATCH", "state.json", "任务中的交付清单与实际导出记录对不上。",
                      "The task's delivery list and the export events disagree.")
    positions = {id(event): i for i, event in enumerate(history.events)}
    matched, rows = set(), []
    # A formal export can survive a lost or never-created observation directory.
    # The trace, when present, is checked independently against this witness.
    published = {}
    for event in history.by_kind["_STATE_COMMITTED"] + history.by_kind["DELIVERY_EXPORTED"]:
        for export in recorded_exports(event):
            prior = published.setdefault(export["delivery_id"], export)
            if not _same(prior, export):
                history.issue("EXPORT_HISTORY_MISMATCH", "events", "同一交付编号有不同的导出记录。",
                              "The same delivery ID has conflicting export records.")
    traced = dict.fromkeys([*starts, *ends, *names])
    for name in dict.fromkeys([*traced, *published]):
        start = starts[name][0] if len(starts[name]) == 1 else None
        end = ends[name][0] if len(ends[name]) == 1 else None
        row = review_delivery(history.task / "deliveries" / name, history.task.name, attempts,
                              start and start["data"], end and end["data"], destinations,
                              export=published.get(name),
                              **({"journal": readback_journals[name]} if readback_journals and name in readback_journals else {}))
        rows.append(row)
        issues = row["issues"]
        if len(starts[name]) > 1 or len(ends[name]) > 1 or (start and end and positions[id(start)] >= positions[id(end)]):
            issues.append(_issue("DELIVERY_EVENT_ORDER", "", "同一次交付的开始或结束记录重复，或顺序不对。",
                                 "Delivery events are duplicated or out of order."))
        if start:
            state = history.before[id(start)]
            if (state.get("latest_attempt") != row["attempt_id"] or state.get("revision") != row["contract_revision"]
                    or state.get("contract_sha256") != row["contract_sha256"]):
                issues.append(_issue("DELIVERY_STATE_MISMATCH", "request.json", "交付用的验收记录或合同与当时的任务版本不同。",
                                     "The check or contract does not match the task at delivery time."))
        # Match identity before comparing content. A lost outcome does not
        # erase the independently committed export or establish a mismatch.
        legacy = {k: row.get(k) for k in _EXPORT}
        exported = [e for e in history.by_kind["DELIVERY_EXPORTED"]
                    if e["data"].get("delivery_id") == name
                    or ("delivery_id" not in e["data"] and _same(e["data"], legacy))]
        if exported or row["status"] == "DELIVERED":
            if (len(exported) != 1 or row["published"] is False or id(exported[0]) in matched
                    or any(not _same(exported[0]["data"].get(k), v) for k, v in legacy.items()
                           if v is not None or row["published"] is not None)
                    or (start and positions[id(exported[0])] < positions[id(start)])
                    or (end and positions[id(exported[0])] > positions[id(end)])):
                issues.append(_issue("DELIVERY_EXPORT_MISMATCH", "outcome.json", "这次交付与任务历史里的导出记录对不上。",
                                     "This delivery disagrees with the export events in task history."))
            if name in traced:
                matched.update(map(id, exported))
    # Early hosts saved only an export event. Do not invent a delivery ID or
    # treat the receipt's PASS as the missing source and receiver records.
    unmatched = [e["data"] for e in history.by_kind["DELIVERY_EXPORTED"] if id(e) not in matched]
    for record in unmatched:
        history.issue("UNTRACED_EXPORT", "events", "有一次导出缺少对应的逐次交付记录，无法核对两端收到的结果。",
                      "One export lacks a matching delivery record. The two verdicts cannot be compared.")
    known = {os.path.normcase(r[key]) for r in rows for key in ("destination", "staging") if r.get(key)}
    for target in destinations:
        if known.isdisjoint(destination_names(target)):
            history.issue("UNMATCHED_DESTINATION", "deliveries", "指定的目录与已记录的交付位置对不上，未读取该目录。",
                          "A selected directory matches no recorded delivery and was not read.")
    return rows, [{k: item.get(k) for k in _EXPORT} for item in unmatched]


def reconcile(root: Path, task_id: str, destinations=(), *, channels=None, pins=(), journal=None, readback_journals=None) -> dict:
    """Compare the local task records. No lock, update, agent or external checker runs."""
    task = checked_path(Path(root) / _task_id(task_id))
    if not task.is_dir() or task.name != task_id or not any(task.iterdir()):
        raise ValueError("Task records not found")
    history = _History(task)
    attempts = _attempts(history, history.contracts())
    deliveries, unmatched = _deliveries(history, attempts, tuple(destinations or ()), readback_journals)
    agents = review_agents(task, history.events)
    for rows, key, folder in ((attempts.values(), "attempt_id", "attempts"),
                              (deliveries, "delivery_id", "deliveries"), (agents, "agent_id", None)):
        for row in rows:
            for issue in row["issues"]:
                file = issue["file"]
                if folder:
                    file = f"{folder}/{row[key]}/{file}".rstrip("/")
                history.findings.append({**issue, "file": file, key: row[key]})
    if history.entries("events", _EVENT) != history.event_names:
        history.issue("HISTORY_CHANGED", "events", "核对期间任务历史有更新。请重新核对。",
                      "Task history changed during this review. Run it again.")
    history.progress["last_read_at"] = _now()
    report = {
        "schema_version": "yanji-reconciliation/1", "task_id": task_id, "generated_at": _now(),
        "scope": "local-task-history", "progress": history.progress,
        "state": state_summary(history.latest), "history": history.history,
        "attempts": list(attempts.values()), "deliveries": deliveries, "unmatched_exports": unmatched,
        "agent_runs": agents, "findings": history.findings,
        "limits": ["local-records-only", "explicit-delivery-paths-only", "same-account", "no-authorization-decision"],
    }
    if channels is not None:
        try:
            from .check_channels import append_findings
            append_findings(report, task, channels, pins)
        except (ImportError, AttributeError, IndexError, RuntimeError, *_ERRORS) as exc:
            report["findings"].append({"code": "CHANNEL_UNAVAILABLE", "file": str(channels),
                "zh": "所选信道记录无法完整核对。", "en": "Selected channel records could not be fully reviewed.",
                "error": f"{type(exc).__name__}: {exc}"})
        report["generated_at"] = _now()
    elif pins:
        raise ValueError("Provide --channels with --pin")
    try:
        from .authorization_review import controlled, control_records
        if controlled(task, history.events):
            report["control_records"] = control_records(task, history.events)
            report["findings"].extend(report["control_records"]["findings"])
    except (ImportError, AttributeError, IndexError, *_ERRORS) as exc:
        report["findings"].append({"code": "AUTHORIZATION_REVIEW_UNKNOWN", "file": "control",
            "zh": "授权与实际动作未能完整核对。", "en": "Action and authorization coverage is unknown.",
            "error": f"{type(exc).__name__}: {exc}"})
    try:
        from .handoffs import append_task_review
        append_task_review(report, task, history.events)
    except (ImportError, AttributeError, IndexError, *_ERRORS) as exc:
        report["findings"].append({"code": "HANDOFF_REVIEW_UNAVAILABLE", "file": "expected",
            "zh": "交接记录未能核对。请直接查阅任务原件。",
            "en": "Handoffs could not be reviewed. Check the original task files.",
            "error": f"{type(exc).__name__}: {exc}"})
    if journal:
        if "difference_explanation" in journal.slots:
            journal.emit("sent", "difference_explanation", report)
    return report


def publish_base(report, output, journal, *, prefix=""):
    """Availability follows successful formal publication, with actual file references."""
    from .record_io import write_record
    output = Path(output)
    originals = [output / "reconciliation.json"]
    try:
        write_record(originals[0], report)
        for language in ("zh", "en"):
            target = output / (prefix + language + ".md")
            target.write_text(render_reconciliation(report, language), encoding="utf-8")
            originals.append(target)
    except Exception as exc:
        try:
            write_record(output / "publication-error.json", {"error": type(exc).__name__, "detail": str(exc)})
        except (OSError, ValueError):
            pass
        raise
    journal.available("differences", report, originals=originals)


def save_report(root, task_id, output, destinations=(), *, channels=None, pins=()):
    """Explicitly publish the base report and its availability without a compiler."""
    from uuid import uuid4
    from . import recording as handoffs
    from .artifacts import paths_overlap
    from .original_index import inventory_digest
    root, output = checked_path(Path(root)), checked_path(Path(output), exists=False)
    if paths_overlap(root, output):
        raise ValueError("Publish reports outside the original task store")
    output.mkdir(parents=True, exist_ok=False)
    task = checked_path(root / _task_id(task_id))
    before = inventory_digest(task)
    destinations = tuple(destinations or ())

    def publication_journal():
        # These coordinates identify an optional transmission. Missing historical
        # inputs are themselves reportable observations, not publication gates.
        from .handoffs import Journal, reference
        latest = inspect_history(task).latest
        contract_path = task / "contracts" / f"{latest['revision']:04d}.json"
        contract = load_record(contract_path)
        if sha256_json(contract) != latest["contract_sha256"]:
            raise ValueError("Cannot establish the report's contract identity")
        return Journal.begin(output / "handoffs", output / "expected.json",
            handoffs.scope(task_id, contract, "review-" + uuid4().hex), [("differences", None)],
            basis={"operation": "publish-base-review", "contract": reference(contract_path),
                   "selected_destinations": [str(p) for p in destinations]})

    journal = handoffs.Recorder(publication_journal, output / "expected.json")
    readbacks = handoffs.plan_readbacks(root, task_id, output / "readbacks", destinations, missing=journal.missing)
    report = reconcile(root, task_id, destinations, channels=channels, pins=pins,
                       journal=journal, readback_journals=readbacks)
    after = inventory_digest(task)
    report["task_files_sha256"] = after if before == after else None
    if before != after:
        report["findings"].append(_issue("HISTORY_CHANGED", ".", "核对期间原件有变动，无法确定报告对应的版本。",
                                         "Records changed during review. The report version cannot be confirmed."))
    for record in readbacks.values():
        journal.missing.extend(record.missing)
    if journal.missing:
        report['findings'].append(dict(code='REPORT_RECORDING_MISSING', file='handoffs',
            zh='报告的旁路交接记录不完整。', en='Optional handoff records for this report are incomplete.',
            missing=list(journal.missing)))
    publish_base(report, output, journal)
    return report
