"""Observe two overlapping requests for one ticket in a fresh local SQLite database."""
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import time


DATABASE = Path("tickets.sqlite3")
READBACK = Path("readback.json")
ORDERS = ("A", "B")
IDENTITY = ("task_id", "object_id", "version", "contract_sha256", "run_id")


def digest(message):
    raw = json.dumps(message, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("Repeated JSON key")
    return dict(pairs)


def read_request():
    """Read the public message directly, without using the host's Python package."""
    request = json.loads(sys.stdin.buffer.read(), object_pairs_hook=unique)
    header = dict(schema_version="yanji-message/1", event="check_request", kind="action",
                  source="host", reply_to=None, missing=[])
    if (not isinstance(request, dict)
            or set(request) != set(header) | set(IDENTITY) | {"data", "recorded_at", "sha256", "evidence"}
            or any(request[k] != v for k, v in header.items())
            or request["sha256"] != digest({k: v for k, v in request.items() if k != "sha256"})):
        raise ValueError("Expected an intact yanji-message/1 check request")
    data = request["data"]
    if not isinstance(data, dict) or set(data) != {"check_id", "tools_sha256", "created_at"}:
        raise ValueError("Incomplete check request")
    for value in (request["task_id"], request["object_id"], request["run_id"], data["check_id"]):
        if not isinstance(value, str) or not value.strip() or "\x00" in value:
            raise ValueError("Invalid identifier")
    for stamp in (request["recorded_at"], data["created_at"]):
        if not isinstance(stamp, str) or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|\+00:00)", stamp):
            raise ValueError("Expected a UTC timestamp")
        datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    # The host may attach the original request. These paths are labels only.
    evidence = request["evidence"]
    if (not isinstance(evidence, list) or len(evidence) > 1 or evidence and (
            not isinstance(evidence[0], dict) or set(evidence[0]) != {"path", "sha256"}
            or evidence[0]["path"] != "request.json")):
        raise ValueError("Unexpected request attachment")
    for value in (request["version"], request["contract_sha256"], data["tools_sha256"],
                  *(item["sha256"] for item in evidence)):
        if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{64}", value):
            raise ValueError("Invalid SHA-256 digest")
    return request


def snapshot(db):
    return {
        "inventory": db.execute("SELECT show_id, available FROM inventory").fetchall(),
        "requests": db.execute("SELECT order_id, seen, result FROM requests ORDER BY order_id").fetchall(),
        "holds": db.execute("SELECT order_id, show_id, quantity FROM holds ORDER BY order_id").fetchall(),
    }


def race(program, db, log):
    children = {}
    try:
        for order in ORDERS:
            children[order] = subprocess.Popen(
                [sys.executable, "-I", "-B", str(program), str(DATABASE), order],
                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL)
        log["workers"] = {key: child.pid for key, child in children.items()}
        deadline = time.monotonic() + 8
        while db.execute("SELECT COUNT(*) FROM requests").fetchone()[0] < len(ORDERS):
            if any(child.poll() is not None for child in children.values()) or time.monotonic() >= deadline:
                raise ValueError("Both requests did not reach the starting point")
            time.sleep(0.01)
        ready = log["before_release"] = snapshot(db)
        if (ready["requests"] != [(order, 1, "ready") for order in ORDERS]
                or ready["inventory"] != [(1, 1)] or ready["holds"]
                or any(child.poll() is not None for child in children.values())):
            raise ValueError("The two requests did not see the same last ticket")
        log["released"] = True
        for child in children.values():
            child.stdin.write(b"reserve\n")
            child.stdin.close()
        for child in children.values():
            if child.wait(timeout=max(0, deadline - time.monotonic())):
                raise ValueError("A request failed")
    finally:
        for child in children.values():
            if child.poll() is None:
                child.kill()
            child.wait()
            if not child.stdin.closed:
                child.stdin.close()
        log["exit_codes"] = {key: child.returncode for key, child in children.items()}


def observe(candidate):
    facts = dict(available_before=None, requests=None, completed=None, reserved=None, successful_orders=None)
    log = {"released": False}
    DATABASE.touch(exist_ok=False)
    with closing(sqlite3.connect(DATABASE, timeout=2)) as db:
        db.executescript("""
            CREATE TABLE inventory(show_id INTEGER PRIMARY KEY, available INTEGER NOT NULL);
            INSERT INTO inventory VALUES (1, 1);
            CREATE TABLE requests(order_id TEXT PRIMARY KEY, seen INTEGER NOT NULL, result TEXT NOT NULL);
            CREATE TABLE holds(order_id TEXT PRIMARY KEY, show_id INTEGER NOT NULL, quantity INTEGER NOT NULL);
        """)
        log["before"] = snapshot(db)
        facts["available_before"] = log["before"]["inventory"][0][1]
        try:
            program = candidate / "reserve.py"
            if not program.is_file():
                raise ValueError("Missing reserve.py")
            race(program, db, log)
            facts["requests"] = len(log["before_release"]["requests"])
            after = log["after"] = snapshot(db)
            rows = after["requests"]
            if ([(order, seen) for order, seen, _ in rows] != [(order, 1) for order in ORDERS]
                    or any(status not in ("held", "sold_out") for _, _, status in rows)
                    or any(order not in ORDERS or show != 1 or type(count) is not int or count < 1
                           for order, show, count in after["holds"])):
                raise ValueError("Incomplete or unexpected reservation records")
            facts["completed"] = True
            facts["reserved"] = sum(count for _, _, count in after["holds"])
            facts["successful_orders"] = sum(status == "held" for _, _, status in rows)
        except (OSError, ValueError, subprocess.TimeoutExpired, sqlite3.Error) as exc:
            log["error"] = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
    READBACK.write_text(json.dumps(log, indent=2) + "\n", encoding="utf-8")
    return facts


def main(candidate, response):
    question = read_request()
    facts = observe(candidate)
    valid = {key: value is not None for key, value in facts.items()}
    files = [READBACK, DATABASE]
    reply = {key: question[key] for key in IDENTITY}
    reply.update(
        schema_version=question["schema_version"], kind="observation", event="observation", source="checker",
        recorded_at=datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"), reply_to=question["sha256"],
        missing=["facts." + key for key in facts if not valid[key]],
        evidence=[{"path": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()} for path in files],
        data=dict(check_id=question["data"]["check_id"], facts=facts, fact_validity=valid,
                  execution_complete=all(valid.values()), raw_evidence=[path.name for path in files]))
    reply["sha256"] = digest(reply)
    with response.open("x", encoding="utf-8") as stream:
        json.dump(reply, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
