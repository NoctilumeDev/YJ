"""Read one explicitly pinned --web snapshot. Paths in its records are never opened."""
from __future__ import annotations

from hashlib import sha256
from pathlib import Path

from veritrail.jsonio import read_stable_bytes

from .. import json_values
from ..artifacts import checked_path
from . import page, trace
from .bindings import NO_VALUE, digest, field, show
from .catalog import catalogue, route_catalogue
from .snapshot_links import check_links

START = b'<script id="payload" type="application/json">'
MAX_PAGE = 32 << 20
PAGE_SIZE = 20
CHUNK = 4096

# e310d45 used the v1 capture-time explanation. Pin all 18 entries, including
# both languages, independently of their display order. Never rewrite the page.
_CATALOGUE_04 = "dc6e664480cb320e2d974fb2626b5b940720a63b5c1eace832b06b792605dcfc"
_REVIEW_KEYS_04 = {
    "schema_version", "project", "generated_at", "selected_tasks", "components", "routes",
    "files", "nodes", "sections", "reverse", "channels_selected", "pins", "limits",
}


def _portion(items, offset, size=PAGE_SIZE):
    if type(offset) is not int or not 0 <= offset <= len(items):
        raise ValueError("offset")
    end = min(offset + size, len(items))
    return dict(total=len(items), offset=offset, next_offset=end if end < len(items) else None,
                items=items[offset:end])


def _matches_04(review, entries):
    return (
        review.keys() == _REVIEW_KEYS_04
        and all(set(f) == {"path", "sha256"} for f in review["files"].values())
        and all("event_order" not in n for n in review["nodes"])
        and sha256("\n".join(entries).encode("utf-8")).hexdigest() == _CATALOGUE_04
    )


def _check_tree(review, *, legacy_envelope):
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
    entries = sorted(map(show, review["components"]))
    if entries != sorted(map(show, catalogue())) and not (legacy_envelope and _matches_04(review, entries)):
        raise ValueError("component inventory")
    if "handoff_details" in review and review["handoff_details"] != "yanji-handoff-details/1":
        raise ValueError("handoff details")
    if "routes" in review or "handoff_details" in review or any(n["handoffs"] for n in nodes.values()):
        if sorted(map(show, review.get("routes", ()))) != sorted(map(show, route_catalogue(nodes.values()))):
            raise ValueError("route inventory")
    if sorted(review["selected_tasks"]) != sorted(n["task_id"] for n in nodes.values() if n["kind"] == "task"):
        raise ValueError("task inventory")
    if show(trace.reverse_index(review["nodes"])) != show(review["reverse"]):
        raise ValueError("checker index")
    for node in nodes.values():
        checks = {c["check_id"] for c in node["checks"]}
        if len(checks) != len(node["checks"]) or any(
            op["check_id"] not in checks for rule in node["rules"]
            for op in (rule["left"], rule["right"]) if "check_id" in op
        ):
            raise ValueError("checker reference")
        for ref in node["records"]:
            if ref["file"] not in review["files"] or not set(ref["roles"]).issubset(components):
                raise ValueError("record ID")
    if "store_paths" in review:
        _check_owners(nodes, review["store_paths"])
    elif review.get("store_keys") == "yanji-store-keys/1":
        # The first candidate stored the location in each file descriptor.
        _check_owners(nodes, {fid: f["store_key"] for fid, f in review["files"].items() if "store_key" in f})
    return nodes


def _check_owners(nodes, keys):
    """Check task-relative addresses retained before portable copies were numbered. Never open them."""
    if not isinstance(keys, dict):
        raise ValueError("Store index")
    folders = {"attempt": "attempts", "agent": "agent-runs", "delivery": "deliveries"}
    seen = {}
    for node in nodes.values():
        kind = node["kind"]
        if kind not in (*folders, "task"):
            continue
        task = node["task_id"]
        root = task + "/"
        if kind in folders:
            root += folders[kind] + "/" + node["run_id"] + "/"
        for ref in node["records"]:
            if ref.get("origin") or ref.get("generated") or ref.get("report_status"):
                continue
            fid, name = ref["file"], ref["name"]
            key = keys.get(fid)
            # Channel inventories also cite the task's original version of the contract.
            if (kind == "attempt" and name.startswith("contracts/") and key == task + "/" + name
                    and any(r["file"] == fid and r["name"] == name and not r.get("origin")
                            for r in nodes[node["parent"]]["records"])):
                continue
            # Optional handoffs live beside attempts and have their exact run ID
            # in the retained task-relative address. Never accept another run.
            adjacent = (kind in folders and (name == "expected/" + node["run_id"] + ".json"
                        or name.startswith("communication/" + node["run_id"] + "/")
                        or name.startswith("checker-reviews/" + node["run_id"] + "/")))
            expected = task + "/" + name if adjacent else root + name
            if key != expected or key in seen:
                raise ValueError("Store record owner")
            seen[key] = fid
    if set(seen.values()) != keys.keys():
        raise ValueError("Store record inventory")


def _previews(review, saved):
    """Derive display values from the pinned text. Never trust HTML, URLs, or computed fields in it."""
    if saved.keys() != review["files"].keys():
        raise ValueError("preview inventory")
    pointers = page._fields(review)
    result = {}
    remaining = available = page.MAX_TOTAL
    basis = set(page.basis_files(review))
    for fid, info in review["files"].items():
        item = saved[fid]
        state = item["state"]
        if "source_mode" in info:
            mode = info["source_mode"]
            if not isinstance(mode, str) or len(mode) != 4 or any(c not in "01234567" for c in mode):
                raise ValueError("source mode")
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
        if "basis" in item:
            raw = item["basis"].encode("utf-8")
            if (state not in ("large", "link") or fid not in basis or len(raw) > available
                    or sha256(raw).hexdigest() != info["sha256"]):
                raise ValueError("Validation source digest")
            current["basis"] = item["basis"]
            available -= len(raw)
        # Older HTML had no diagnostics. Only return what the saved text itself supports.
        for key in ("absent", "long_fields"):
            if key in item and item[key] != current.get(key):
                raise ValueError("preview location")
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
        from ..dossier_format import _json
        self.review_sha256 = sha256(_json(self.review)).hexdigest()
        if data.get("review_sha256", self.review_sha256) != self.review_sha256:
            raise ValueError("review digest")
        if not all(isinstance(self.review[k], str) for k in ("project", "generated_at")):
            raise ValueError("project")
        self.nodes = _check_tree(self.review, legacy_envelope=data.keys() == {"review", "previews"})
        self.previews = _previews(self.review, data["previews"])
        sources = {fid: (dict(item, text=item["basis"]) if "basis" in item else item)
                   for fid, item in self.previews.items()}
        required = set(page.basis_files(self.review))
        self.unverified = {key: sorted({r["file"] for r in node["records"]
                                        if r["file"] in required and "text" not in sources[r["file"]]})
                           for key, node in self.nodes.items()}
        self.attachments = check_links(self.nodes, sources, self.review["files"], self.review.get("pins", ()),
                                       legacy="handoff_details" not in self.review)
        self.components = {c["id"]: c for c in self.review["components"]}
        self.children = {key: [] for key in self.nodes}
        for node in self.nodes.values():
            if node["parent"] is not None:
                self.children[node["parent"]].append(node)
        self.events = {}
        for node in self.nodes.values():
            if node["kind"] == "task" and node.get("event_order"):
                ordered = node["event_order"]
                self.children[node["id"]] = [self.nodes[event["node"]] for event in ordered]
                local = {r["name"]: r for r in node["records"] if not r.get("origin")}
                for event in ordered:
                    ref = local[event["file"]]
                    self.events[event["node"]] = dict(sequence=event["sequence"], node=node["id"], file_id=ref["file"],
                                                       sha256=self.review["files"][ref["file"]]["sha256"])

    def _summary(self, node):
        keys = ("id", "parent", "label", "kind", "task_id", "run_id", "goal", "source_verdict",
                "received_verdict", "contract_sha256", "candidate_sha256", "execution_status",
                "attempt_id", "published", "reviewed_candidate_sha256", "status", "readback",
                "observations", "observation_sha256", "observed_at",
                    "actual_sha256", "receipt_sha256", "actual_receipt_sha256",
                "coverage", "object_id", "module", "revision", "latest_attempt", "history", "reconciliation", "reports")
        return {**{k: node[k] for k in keys if k in node},
                **({"task_event": self.events[node["id"]]} if node["id"] in self.events else {}),
                **({"unverified_sources": self.unverified[node["id"]]} if self.unverified[node["id"]] else {}),
                "findings_here": [v["code"] for v in node["findings"]],
                "notes_here": [v["code"] for v in node["notes"]],
                "decisions_here": [dict(file_id=r["file"], decision=r["decision"], attempt_id=r["attempt_id"],
                                        preview=self.previews[r["file"]]["state"])
                                   for r in node["records"] if "decision" in r]}

    def _record_summary(self, r, component):
        fid = r["file"]
        preview = self.previews[fid]
        row = dict(file_id=fid, name=r["name"], role=r["roles"].get(component),
                   pointer=r.get("pointer") or r.get("field"), check_id=r.get("check_id"),
                   sha256=self.review["files"][fid]["sha256"], preview=preview["state"])
        if "source_mode" in self.review["files"][fid]:
            row["source_mode"] = self.review["files"][fid]["source_mode"]
        for key in ("origin", "matched", "attempt_id", "channel", "source", "sender", "recipient", "side", "transfer_id", "report_status",
                    "plan_sha256", "case_id", "call_id", "delivery_id"):
            if r.get(key) is not None:
                row[key] = r[key]
        for key in ("absent", "long_fields", "arrays", "more_arrays"):
            if key in preview:
                row[key] = preview[key]
        if "fields" in preview:
            row["field_pointers"] = list(preview["fields"])
        if r.get("attachments"):
            row["attachments"] = [
                dict(name=a["name"], file_id=a["file"], sha256=self.review["files"][a["file"]]["sha256"],
                     preview=self.previews[a["file"]]["state"], linked=(fid, a["file"]) in self.attachments)
                for a in r["attachments"]]
        return row

    def _rule_view(self, attempt, rule_id):
        """Keep check, original, reply and adopted value in one attempt-scoped handoff."""
        entry = dict(node=attempt["id"], verdict=attempt.get("source_verdict"),
                     contract_sha256=attempt.get("contract_sha256"), candidate_sha256=attempt.get("candidate_sha256"))
        matches = [r for r in attempt["rules"] if r["id"] == rule_id]
        if len(matches) != 1:
            return dict(entry, state="absent" if not matches else "ambiguous")
        rule = matches[0]
        local = {r["name"]: r["file"] for r in attempt["records"] if not r.get("origin")}

        def link(name, pointer):
            fid = local.get(name)
            if not fid:
                return None
            return dict(file_id=fid, sha256=self.review["files"][fid]["sha256"],
                        state=self.previews[fid]["state"], pointer=pointer)

        def side(op):
            if "check_id" not in op:
                return op
            cid, path = op["check_id"], op["path"]
            check, = (c for c in attempt["checks"] if c["check_id"] == cid)
            prefix = {"linked": "/data", "local_only": ""}.get(check["reply"])
            item = dict(op, version=check["version"], reply=link(f"checks/{cid}/response.json", prefix + path)
                        if prefix is not None else None, observation=link("observations.json", "/" + cid + path),
                        proof=link(check["evidence"], path), original=None)
            fact = path.split("/")[2].replace("~1", "/").replace("~0", "~")
            for row in check.get("raw_checks", ()):
                if row["fact"] != fact:
                    continue
                ref = link(row["file"], row["pointer"])
                value = None
                if ref and row["pointer"] is not None:
                    value = self.previews[ref["file_id"]].get("fields", {}).get(row["pointer"])
                item["original"] = dict(row, record=ref, fact_json=value,
                                        host=link("observations.json", row["host_pointer"]))
            return item

        return dict(entry, state="listed", rule_id=rule_id, statement=rule["statement"],
                    operator=rule["operator"], status=rule["status"],
                    report=link("acceptance/acceptance-report.json", rule["pointer"]),
                    left=side(rule["left"]), right=side(rule["right"]))

    def _check_citation(self, snapshot_sha256, review_sha256):
        if ((snapshot_sha256 and snapshot_sha256 != self.sha256)
                or (review_sha256 and review_sha256 != self.review_sha256)):
            raise ValueError("wrong snapshot")

    def scope(self, node="project", component="dossier", offset=0, rule_id="", snapshot_sha256="", review_sha256=""):
        """List direct children and node-local evidence. Never default to the last run."""
        self._check_citation(snapshot_sha256, review_sha256)
        current = self.nodes[node]
        topic = self.components[component]
        children = self.children[node]
        if rule_id:
            if current["kind"] not in {"task", "attempt"} or component != "dossier":
                raise ValueError("Select a task or attempt in the dossier")
            attempts = [current] if current["kind"] == "attempt" else [n for n in children if n["kind"] == "attempt"]
            window = _portion(attempts, offset, 4)
            window["items"] = [self._rule_view(n, rule_id) for n in window["items"]]
            return dict(scope=self._summary(current), rule_id=rule_id, attempts=window, limits=self.review["limits"])
        records = [r for r in current["records"] if component == "dossier" or component in r["roles"]]
        # Keep one cursor. Only materialize summaries on the requested page.
        groups = (("child", children), ("check", current["checks"]), ("rule", current["rules"]),
                  ("finding", current["findings"]), ("note", current["notes"]), ("record", records))
        total = sum(len(rows) for _, rows in groups)
        window = _portion(range(total), offset)
        page_rows = []
        start = 0
        for kind, rows in groups:
            lo = max(offset - start, 0)
            hi = min(len(rows), offset + PAGE_SIZE - start)
            start += len(rows)
            if lo >= hi:
                continue
            for row in rows[lo:hi]:
                if kind == "child":
                    row = self._summary(row)
                elif kind == "record":
                    row = self._record_summary(row, component)
                page_rows.append(dict(kind=kind, data=row))
        window["items"] = page_rows
        return dict(scope=self._summary(current), component=component, question=topic["question"],
                    components=list(self.components), record_count_here=len(records), limits=self.review["limits"],
                    entries=window)

    def record(self, node, file_id, sha256, pointer="", offset=0, snapshot_sha256="", review_sha256=""):
        """Return whole text segments. A JSON token stays a string, including a JSON null."""
        self._check_citation(snapshot_sha256, review_sha256)
        n = self.nodes[node]
        info = self.review["files"][file_id]
        parents = [r["file"] for r in n["records"] if (r["file"], file_id) in self.attachments
                   and any(a["file"] == file_id for a in r.get("attachments", ()))]
        if sha256 != info["sha256"] or not (parents or any(r["file"] == file_id for r in n["records"])):
            raise ValueError("record binding")
        preview = self.previews[file_id]
        result = dict(node=node, file_id=file_id, sha256=sha256, path=info["path"], state=preview["state"])
        if parents:
            result["attachment_of"] = parents
        if "source_mode" in info:
            result["source_mode"] = info["source_mode"]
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
