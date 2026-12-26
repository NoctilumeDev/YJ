"""A local, read-only component view of the selected dossier. No new decisions."""
from __future__ import annotations

from collections import defaultdict

from ..exchange import HANDOFF_ROUTES
from .bindings import ERRORS, Originals, inspect_contract
from .catalog import catalogue, route_catalogue
from .records import Inventory, attach_checker_notes, finding_record
from .trace import reverse_index


def _node(kind, key, label, parent=None, **data):
    return dict(id=key, kind=kind, label=label, parent=parent, records=[], findings=[], checks=[], rules=[],
                handoffs=[], notes=[], **data)


def _review_node(out, originals, task_files, node, original, changed):
    files = Originals(out, original)
    if node["kind"] in ("task", "attempt"):
        try:
            inspect_contract(node, files, task_files or files, changed=changed)
        except ERRORS:
            # A damaged object may prevent a reliable join. Do not lose access to its bytes.
            node.update(coverage="unknown", checks=[], rules=[])
        if node["coverage"] == "unknown":
            node["notes"].append(dict(code="SCOPE_UNKNOWN",
                zh="无法从这份记录确认应查清单。请核对原合同、版本和本轮请求。",
                en="Cannot confirm the checklist. Check the original contract, version and request."))
    originals.add_node(node, original, files)
    for name in files.invalid:
        node["notes"].append(dict(code="UNREADABLE", file=name, zh="无法可靠读取这份原件。请核对内容和摘要。",
                                  en="Could not read this original reliably. Check its contents and digest."))
    return files


def _route_rows(node, item, pins):
    """Group endpoints by all slot coordinates, never by payload or list position."""
    slots = {}
    fields = ("transfer_id", "channel", "check_id", "case_id", "call_id", "delivery_id")

    def locate(sha, ref):
        key = (sha, *(ref.get(f) for f in fields))
        if key not in slots:
            target = HANDOFF_ROUTES[ref["channel"]][1]
            slots[key] = dict(plan_sha256=sha, pinned=sha in pins, plan=[], sent=[], received=[], available=[],
                              recipient_side="available" if target == "operator" else "received",
                              **{f: ref.get(f) for f in fields})
        return slots[key]

    records = {rec["name"]: rec for rec in node["records"] if rec.get("origin") == "channels"}
    for ref in item:
        sha = ref["plan_sha256"]
        if ref["side"] == "plan":
            for transfer in ref["transfers"]:
                locate(sha, transfer)["plan"].append(records[ref["name"]]["file"])
        else:
            locate(sha, ref)[ref["side"]].append(records[ref["name"]]["file"])
    node["handoffs"] = sorted(slots.values(), key=lambda r: (r["plan_sha256"], r["transfer_id"]))


def _attach_handoffs(report, inventory, nodes, by_dir):
    selected = report or {}
    by_node = defaultdict(list)
    for row in selected.get("records", []):
        if row.get("matched_run") in by_dir:
            by_node[row["matched_run"]].append(row)
        else:
            record = inventory.record(nodes[0], "00", {**row, "origin": "channels", "matched": False})
            record.update(task_id=row["task_id"], run_id=row["run_id"])
    for row in selected.get("unverified", []):
        inventory.record(nodes[0], "00", {**row, "origin": "channels", "matched": False})
    for directory, entries in by_node.items():
        _route_rows(by_dir[directory], entries, set(selected.get("pins", [])))


def _attach_findings(findings, nodes, report, by_dir):
    by_task = {n["task_id"]: n for n in nodes if n["kind"] == "task"}
    by_key = {(n["task_id"], n["kind"], n["run_id"]): n for n in nodes if n.get("run_id")}
    by_file = {r["name"]: by_dir[r["matched_run"]] for r in (report or {}).get("records", [])
               if r.get("matched_run") in by_dir}
    conflicts = {}
    for issue in findings:
        owner = issue.get("task_id")
        target = by_task.get(owner, nodes[0])
        if issue.get("scope") == "channels" and issue.get("file") in by_file:
            match = by_file[issue["file"]]
            if owner == match["task_id"] and issue.get("run_id", match["run_id"]) == match["run_id"]:
                target = match
        if target["kind"] in ("task", "project"):
            if issue.get("run_id"):
                matches = [by_key[owner, kind, issue["run_id"]] for kind in ("attempt", "delivery")
                           if (owner, kind, issue["run_id"]) in by_key]
                if len(matches) == 1:
                    target = matches[0]
            else:
                for kind, key in (("delivery", "delivery_id"), ("agent", "agent_id"), ("attempt", "attempt_id")):
                    if (owner, kind, issue.get(key)) in by_key:
                        target = by_key[owner, kind, issue[key]]
                        break
        target["findings"].append(finding_record(issue))
        if issue.get("scope") == "channels" and issue["code"] == "DIFFERENT" and target.get("run_id"):
            conflicts.setdefault(owner, []).append(target["id"])

    # A task-level link to affected runs, not a second comparison. Keep the
    # individual endpoint differences and their JSON pointers on the run.
    for owner, children in conflicts.items():
        by_task[owner]["findings"].append(dict(code="HANDOFF_CONFLICT", scope="channels", task_id=owner,
            file=".", runs=list(dict.fromkeys(children)), zh="部分交接的收发记录不一致，请查看对应轮次的两端原件。",
            en="Some handoff records disagree. See both endpoints on the affected runs."))


def build_review(index, output, sections, checker_notes=()):
    """Only consume a new in-memory index. Never open paths supplied by a saved review."""
    project = _node("project", "project", index["project"])
    nodes = [project]
    refs = Inventory()
    for ref in index.get("unassociated_reports", ()):
        refs.record(project, "06", ref)
    by_dir = {}
    selected = []
    for part in index["modules"]:
        module = part["module"]
        folder = _node("module", "module/" + module, module, "project", module=module)
        nodes.append(folder)
        for entry in part["tasks"]:
            task = entry["task_id"]
            selected.append(task)
            scope = dict(task_id=task, module=module)
            state = entry.get("state") or {}
            node = _node("task", "task/" + task, task, folder["id"], **scope, directory=entry["directory"],
                         **{k: state.get(k) for k in ("revision", "status", "contract_sha256", "latest_attempt")})
            node.update({k: entry[k] for k in ("reconciliation", "reports", "history", "task_files_sha256")})
            if node["reconciliation"] == "STALE":
                node["notes"].append(dict(code="STALE_REPORT", zh="仅有其他轮次或范围的报告，无法确认本轮对账结果。",
                    en="Saved reports cover a different scope or run. Reconciliation for this scope is unknown."))
            nodes.append(node)
            changed = entry.get("changed_during_indexing", False)
            task_files = _review_node(output, refs, None, node, entry, changed)
            children = []
            for run in entry["runs"]:
                kind, name = run["kind"], run["run_id"]
                attributes = {k: run[k] for k in (
                    "source_verdict", "received_verdict", "execution_status", "includes_diagnosis", "created_at",
                    "action", "process_status", "status", "published", "readback", "attempt_id",
                    "observations", "observation_sha256", "observed_at",
                    "actual_sha256", "receipt_sha256", "actual_receipt_sha256",
                    "contract_sha256", "candidate_sha256", "reviewed_candidate_sha256", "object_id", "directory")
                    if k in run}
                row = _node(kind, f"{kind}/{task}/{name}", name, node["id"], run_id=name, **scope, **attributes)
                by_dir[run["directory"]] = row
                children.append(row)
                _review_node(output, refs, task_files, row, run, changed)
            if children:
                order = entry["event_order"]
                node["event_order"] = order
                if order:
                    positions = {event["node"]: event["sequence"] for event in order}
                    children.sort(key=lambda child: positions[child["id"]])
                nodes.extend(children)

    _attach_handoffs(index["channels"], refs, nodes, by_dir)
    _attach_findings(index["findings"], nodes, index["channels"], by_dir)
    review = dict(schema_version="yanji-review/1", project=index["project"], generated_at=index["generated_at"],
                selected_tasks=selected, components=catalogue(), routes=route_catalogue(nodes), files=refs.files, nodes=nodes,
                handoff_details="yanji-handoff-details/1", store_paths=refs.store_paths,
                sections=[dict(id=k[:2], zh=zh, en=en) for k, (zh, en) in sections.items()],
                reverse=reverse_index(nodes), channels_selected=index["channels"] is not None,
                pins=(index["channels"] or {}).get("pins", []),
                limits=index["limits"] + ["selection-only", "authorship-unverified", "custody-unverified",
                                          "historical-verdict", "no-live-monitoring"])
    attach_checker_notes(review, refs, output, checker_notes)
    return review


def all_tasks(store):
    """Select task directories, including entries with history but no current state."""
    from ..artifacts import checked_path
    from ..store import _task_id

    store = checked_path(store)
    tasks = {}
    for path in sorted(store.iterdir()):
        if path.name == ".locks":
            continue
        resolved = checked_path(path)
        if not resolved.is_dir():
            continue
        # Refuse ambiguous selections instead of claiming that a partial scan was complete.
        if resolved.parent != store or resolved.name != path.name:
            raise ValueError("Task path does not match the store")
        tasks[_task_id(path.name)] = store.name or "project"
    return tasks
