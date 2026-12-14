"""Read one explicitly pinned --web snapshot. Paths in its records are never opened."""
from __future__ import annotations

from hashlib import sha256
from pathlib import Path

from veritrail.jsonio import read_stable_bytes

from .. import json_values
from ..artifacts import checked_path
from . import page, trace
from .bindings import NO_VALUE, digest, field, show
from .catalog import catalogue

START = b'<script id="payload" type="application/json">'
MAX_PAGE = 32 << 20
PAGE_SIZE = 20
CHUNK = 4096


def _portion(items, offset, size=PAGE_SIZE):
    if type(offset) is not int or not 0 <= offset <= len(items):
        raise ValueError("offset")
    end = min(offset + size, len(items))
    return dict(total=len(items), offset=offset, next_offset=end if end < len(items) else None,
                items=items[offset:end])


def _check_tree(review):
    """Reject ambiguous node coordinates, cycles, and contradictory reverse links."""
    if review["schema_version"] != "yanji-review/1":
        raise ValueError("schema")
    nodes = {n["id"]: n for n in review["nodes"]}
    if len(nodes) != len(review["nodes"]) or nodes["project"]["kind"] != "project":
        raise ValueError("node IDs")
    if nodes["project"]["parent"] is not None:
        raise ValueError("project parent")
    # These are the coordinates assigned by build_review, independent of array order.
    for key, node in nodes.items():
        kind = node["kind"]
        if key == "project":
            continue
        parent = nodes[node["parent"]]
        if kind == "module":
            valid = parent["id"] == "project" and key == "module/" + node["module"]
        elif kind == "task":
            valid = (parent["kind"] == "module" and node["module"] == parent["module"]
                     and key == "task/" + node["task_id"])
        elif kind in {"agent", "attempt", "delivery"}:
            valid = (parent["kind"] == "task" and node["task_id"] == parent["task_id"]
                     and node["module"] == parent["module"]
                     and key == "/".join([kind, node["task_id"], node["run_id"]]))
        else:
            valid = False
        if not valid:
            raise ValueError("node binding")
    components = [c["id"] for c in review["components"]]
    if sorted(components) != sorted(c["id"] for c in catalogue()):
        raise ValueError("component inventory")
    if sorted(review["selected_tasks"]) != sorted(n["task_id"] for n in nodes.values() if n["kind"] == "task"):
        raise ValueError("task inventory")
    if show(trace.reverse_index(review["nodes"])) != show(review["reverse"]):
        raise ValueError("checker index")
    for node in nodes.values():
        for ref in node["records"]:
            if ref["file"] not in review["files"] or not set(ref["roles"]).issubset(components):
                raise ValueError("record ID")
    return nodes


def _previews(review, saved):
    """Derive display values from the pinned text. Never trust HTML, URLs, or computed fields in it."""
    if saved.keys() != review["files"].keys():
        raise ValueError("preview inventory")
    pointers = page._fields(review)
    result = {}
    remaining = page.MAX_TOTAL
    for fid, info in review["files"].items():
        item = saved[fid]
        state = item["state"]
        if not digest(info["sha256"]) or state not in {"preview", "large", "link", "changed", "unavailable"}:
            raise ValueError("preview")
        current = result[fid] = dict(state=state)
        if state == "preview":
            text = item["text"]
            raw = text.encode("utf8")
            if len(raw) > min(remaining, page.MAX_FILE) or sha256(raw).hexdigest() != info["sha256"]:
                raise ValueError("preview digest")
            remaining -= len(raw)
            current["text"] = text
            if info["path"].lower().endswith(".json"):
                page._describe(current, pointers[fid])
            for key in ("arrays", "fields", "more_arrays"):
                if show(item.get(key, NO_VALUE)) != show(current.get(key, NO_VALUE)):
                    raise ValueError("preview field")
        elif "text" in item:
            raise ValueError("unexpected preview")
    return result


class Snapshot:
    """A saved observation of a dossier, not a view of the live filesystem."""

    def __init__(self, path: Path, expected: str):
        if not digest(expected):
            raise ValueError("digest")
        self.path = checked_path(path)
        content = read_stable_bytes(self.path, label="dossier", max_bytes=MAX_PAGE)
        if sha256(content).hexdigest() != expected or content.count(START) != 1:
            raise ValueError("snapshot")
        raw, marker, _ = content.split(START, 1)[1].partition(b"</script>")
        if not marker:
            raise ValueError("payload")
        data = json_values.loads(raw)
        self.sha256 = expected
        self.review = data["review"]
        if not all(isinstance(self.review[k], str) for k in ("project", "generated_at")):
            raise ValueError("project")
        self.nodes = _check_tree(self.review)
        self.previews = _previews(self.review, data["previews"])
        self.components = {c["id"]: c for c in self.review["components"]}

    def _summary(self, node):
        keys = ("id", "parent", "label", "kind", "task_id", "run_id", "goal", "source_verdict",
                "received_verdict", "contract_sha256", "candidate_sha256", "execution_status")
        return {**{k: node[k] for k in keys if k in node},
                "findings_here": [v["code"] for v in node["findings"]],
                "notes_here": [v["code"] for v in node["notes"]],
                "decisions_here": [dict(file_id=r["file"], decision=r["decision"])
                                   for r in node["records"] if "decision" in r]}

    def scope(self, node="project", component="dossier", offset=0):
        """List direct children and node-local evidence. Never default to the last run."""
        current = self.nodes[node]
        topic = self.components[component]
        children = [self._summary(n) for n in self.nodes.values() if n["parent"] == node]
        records = []
        for r in current["records"]:
            if component != "dossier" and component not in r["roles"]:
                continue
            fid = r["file"]
            records.append(dict(file_id=fid, name=r["name"], role=r["roles"].get(component),
                                pointer=r.get("pointer"), check_id=r.get("check_id"),
                                sha256=self.review["files"][fid]["sha256"], preview=self.previews[fid]["state"]))
        # A single cursor covers every row, with a type on each row to prevent implicit joins.
        entries = []
        for kind, rows in (("child", children), ("check", current["checks"]), ("rule", current["rules"]),
                           ("finding", current["findings"]), ("note", current["notes"]), ("record", records)):
            entries.extend(dict(kind=kind, data=row) for row in rows)
        return dict(scope=self._summary(current), component=component, question=topic["question"],
                    components=list(self.components), record_count_here=len(records), limits=self.review["limits"],
                    entries=_portion(entries, offset))

    def record(self, node, file_id, sha256, pointer="", offset=0, snapshot_sha256=""):
        """Return whole text segments. A JSON token stays a string, including a JSON null."""
        if snapshot_sha256 and snapshot_sha256 != self.sha256:
            raise ValueError("wrong snapshot")
        n = self.nodes[node]
        info = self.review["files"][file_id]
        if sha256 != info["sha256"] or not any(r["file"] == file_id for r in n["records"]):
            raise ValueError("record binding")
        preview = self.previews[file_id]
        result = dict(node=node, file_id=file_id, sha256=sha256, path=info["path"], state=preview["state"])
        if preview["state"] != "preview":
            if pointer or offset:
                raise ValueError("no saved text")
            return result
        text = preview["text"]
        if pointer:
            if not info["path"].lower().endswith(".json") or not pointer.startswith("/"):
                raise ValueError("JSON pointer")
            value = field(json_values.loads(text), pointer)
            if value is NO_VALUE:
                raise ValueError("unknown field")
            result["pointer"] = pointer
            text = json_values.dumps(value, exact=True, compact=True)
        result["text"] = _portion(text, offset, CHUNK)
        return result

    def trace(self, version, pointer="", equals_json="", offset=0):
        if bool(pointer) != bool(equals_json):
            raise ValueError("supply a path and JSON value together")
        value = json_values.loads(equals_json) if pointer else NO_VALUE
        result = trace.query(self.review, version, pointer=pointer or None, equals=value)
        rows = [dict(kind=k, data=item) for k in ("declarations", "registrations", "runs", "unresolved")
                for item in result[k]]
        return dict(version=version, registrations=len(result["registrations"]), runs=len(result["runs"]),
                    unresolved=len(result["unresolved"]), entries=_portion(rows, offset, 6))
