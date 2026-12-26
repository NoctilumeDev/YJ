"""Opt-in helpers run inside the actual public-protocol Agent or checker.

Supply the bytes really read from stdin and the response really written. The
host cannot use these helpers as evidence that an uncooperative peer read data.
"""
from pathlib import Path
from . import exchange, json_values
from . import recording as handoffs


def read_request(raw, *, expected=None):
    value = json_values.loads(raw, legacy=True)
    exchange.validate(value)
    if value["event"] not in {"assignment", "check_request"}:
        raise ValueError("Expected assignment or check request")
    journal = handoffs.optional_open(expected) if expected else None
    if journal:
        channel = "assignment" if value["event"] == "assignment" else "check_request"
        key = None if channel == "assignment" else value["data"]["check_id"]
        journal.emit("received", channel, value, key=key)
        journal.emit("read", channel, value, key=key)
    return value


def write_reply(path, request, data, *, expected=None, evidence=(), missing=()):
    event = "agent_reply" if request["event"] == "assignment" else "observation"
    response = exchange.reply(request, event, data, evidence=evidence, missing=missing)
    exchange.save(Path(path), response)
    journal = handoffs.optional_open(expected) if expected else None
    if journal:
        channel = "claim" if event == "agent_reply" else "checker_findings"
        key = None if channel == "claim" else request["data"]["check_id"]
        journal.emit("sent", channel, response, key=key)
        if event == "agent_reply":
            journal.emit("sent", "agent_report", response, originals=[path])
    return response
