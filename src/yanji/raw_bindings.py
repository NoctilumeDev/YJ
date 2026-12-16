"""Check declared source fields before admitting observations from message checkers."""
from __future__ import annotations

from collections import Counter
from hashlib import sha256
from pathlib import Path
import re

from veritrail.errors import VeriTrailError
from veritrail.jsonio import read_stable_bytes

from . import json_values
from .artifacts import _name, checked_path

ABSENT = object()


def valid_pointer(pointer):
    return (isinstance(pointer, str) and (not pointer or pointer.startswith("/"))
            and not re.search(r"~(?:[^01]|$)", pointer))


def field(value, pointer):
    """Resolve a JSON pointer, keeping absence separate from a JSON null."""
    if not valid_pointer(pointer):
        return ABSENT
    if not pointer:
        return value
    for token in pointer[1:].split("/"):
        key = token.replace("~1", "/").replace("~0", "~")
        if isinstance(value, dict) and key in value:
            value = value[key]
        elif (isinstance(value, list) and re.fullmatch(r"0|[1-9][0-9]*", key)
              and len(key) <= len(str(len(value))) and int(key) < len(value)):
            value = value[int(key)]
        else:
            return ABSENT
    return value


def validate(bindings):
    if not isinstance(bindings, list) or not bindings:
        raise ValueError("raw_bindings must be a nonempty list")
    facts = set()
    for item in bindings:
        keys = {"fact", "file", "pointer", "compare"}
        if not isinstance(item, dict) or set(item) not in (keys, keys | {"row_key"}):
            raise ValueError("A raw binding requires fact, file, pointer and compare, with optional row_key")
        name = item["fact"]
        if not isinstance(name, str) or not name.strip() or name in facts or "\0" in name:
            raise ValueError("Each raw binding needs a distinct fact name")
        facts.add(name)
        if not isinstance(item["file"], str) or not item["file"].lower().endswith(".json"):
            raise ValueError("Select a retained JSON attachment")
        for part in item["file"].split("/"):
            _name(part)
        if not valid_pointer(item["pointer"]) or "\0" in item["pointer"]:
            raise ValueError("Expected a JSON pointer into the original")
        if "row_key" in item and (not item["row_key"] or not valid_pointer(item["row_key"])
                                  or "\0" in item["row_key"]):
            raise ValueError("row_key must point to an ID in each array item")
        if item["compare"] not in ("exact", "multiset", "array_length"):
            raise ValueError("Use exact, multiset or array_length for a raw binding")


def describe(path, bindings, results=None, *, prefix=""):
    """Describe one operand. None means planning, an empty result list means no observation."""
    parts = path.split("/", 3)
    fact = parts[2].replace("~1", "/").replace("~0", "~")
    view = dict(fact=fact, scope="parent_fact" if len(parts) == 4 else "fact", status="unverified")
    if bindings is None:  # Older snapshots need not carry the declarations.
        return view
    specs = [item for item in bindings if item["fact"] == fact]
    if not specs:
        return dict(view, status="unbound")
    if len(specs) != 1:
        return view
    spec, = specs
    view.update(spec)
    if results is None:
        return dict(view, status="declared")
    rows = [row for row in results if row["fact"] == fact]
    if len(rows) != 1:
        return view
    row, = rows
    if row["file"] != prefix + spec["file"] or row["compare"] != spec["compare"]:
        return view
    # Keep the contract pointer even if the host could not resolve a keyed row.
    actual = row.get("pointer")
    if actual is not None and "row_key" not in spec and actual != spec["pointer"]:
        return view
    view.update(status=row["status"], resolved_pointer=actual)
    if "source_length" in row:
        view["source_length"] = row["source_length"]
    return view


def _token(value):
    return json_values.dumps(value, compact=True, sort_keys=True, exact=True)


def compare(item, source, fact):
    """Only a declared multiset may ignore outer array order. Retain types and multiplicity."""
    pointer = item["pointer"]
    if "row_key" in item:
        if not isinstance(source, list):
            return "invalid_rows", None
        matches = [i for i, row in enumerate(source) if field(row, item["row_key"]) == item["fact"]]
        if len(matches) != 1:
            return ("duplicate_row" if matches else "missing_row"), None
        pointer = "/" + str(matches[0]) + pointer
    value = field(source, pointer)
    if value is ABSENT:
        return "missing_field", pointer
    if fact is ABSENT:
        return "missing_fact", pointer
    if item["compare"] == "array_length":
        # The contract selects the array. Count every entry, including repeats and nulls.
        if not isinstance(value, list):
            return "expected_array", pointer
        if type(fact) is not int or fact < 0:
            return "expected_count", pointer
        equal = len(value) == fact
    elif item["compare"] == "multiset":
        if not isinstance(value, list) or not isinstance(fact, list):
            return "expected_arrays", pointer
        equal = Counter(map(_token, value)) == Counter(map(_token, fact))
    else:
        equal = _token(value) == _token(fact)
    return ("match" if equal else "different"), pointer


def _attachment(directory, name, digest):
    path = checked_path(directory / name)
    if not path.is_relative_to(directory) or path.stat().st_nlink != 1:
        raise ValueError("Invalid original")
    raw = read_stable_bytes(path, label="bound original", max_bytes=32 << 20)
    if sha256(raw).hexdigest() != digest:
        raise ValueError("Different original")
    return json_values.loads(raw)


def assess(directory: Path, bindings, evidence, reply):
    """The host may withdraw support for a fact. It may never promote an invalid fact."""
    validate(bindings)
    files = {r["path"]: r["sha256"] for r in evidence}
    validity = dict(reply["fact_validity"])
    results = []
    sources = {}
    for item in bindings:
        name, fact = item["file"], item["fact"]
        status, pointer = "missing_file", None
        if name in files:
            try:
                if name not in sources:
                    sources[name] = _attachment(directory, name, files[name])
                status, pointer = compare(item, sources[name], reply["facts"].get(fact, ABSENT))
            except (OSError, ValueError, TypeError, RecursionError, VeriTrailError):
                status = "unreadable"
        record = dict(fact=fact, file=name, pointer=pointer, compare=item["compare"],
                      sha256=files.get(name), status=status)
        if item["compare"] == "array_length" and pointer is not None:
            rows = field(sources[name], pointer)
            if isinstance(rows, list):
                record["source_length"] = len(rows)
        results.append(record)
        if status != "match" and fact in validity:
            validity[fact] = False
    complete = reply["execution_complete"] and all(r["status"] == "match" for r in results)
    return dict(raw_checks=results, fact_validity=validity, execution_complete=complete)
