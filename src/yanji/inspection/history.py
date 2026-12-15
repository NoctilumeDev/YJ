"""Locate saved events for a task without inferring a link from a filename or timestamp."""
from __future__ import annotations

from veritrail.canonical import sha256_json

from ..agent_review import _parts
from ..json_values import as_legacy
from .bindings import ERRORS, Originals


def event_key(task, event):
    data = event["data"]
    if event["kind"] == "VERIFIED":
        return "attempt", data.get("attempt_id")
    if event["kind"] == "AGENT_RESPONSE":
        parts = _parts(data.get("directory"))
        if parts[-3:-1] == (task, "agent-runs"):
            return "agent", parts[-1]
    if event["kind"] == "DELIVERY_FINISHED":
        return "delivery", data.get("delivery_id")
    return None


def event_order(task, names, read, children):
    """Order by a continuous event log only when it identifies every recorded action once."""
    wanted = {(r["kind"], r["run_id"]): "/".join((r["kind"], task, r["run_id"])) for r in children}
    if not wanted:
        return []
    result, seen, ids = [], set(), set()
    previous = None
    try:
        for index, name in enumerate(sorted(names), 1):
            event = as_legacy(read(name))
            key = event["id"]
            if (type(event["schema_version"]) is not int or event["schema_version"] != 1
                    or type(event["sequence"]) is not int or event["sequence"] != index
                    or name != f"events/{index:08d}-{key}.json" or key in ids
                    or event["previous_sha256"] != previous or not isinstance(event["data"], dict)):
                return None
            previous = sha256_json(event)
            ids.add(key)
            run = event_key(task, event)
            if run is None:
                continue
            if run in seen or run not in wanted:
                return None
            seen.add(run)
            result.append(dict(node=wanted[run], sequence=index, file=name))
    except ERRORS:
        return None
    return result if len(result) == len(children) else None


def indexed_order(output, task):
    """Use the same task events for the text, machine index and web reader."""
    if task.get("changed_during_indexing"):
        return None
    files = Originals(output, task)
    names = [name for name in files.refs if name.startswith("events/")]
    return event_order(task["task_id"], names, files.read, task["runs"])
