"""Measure two independent questions with one local checker pack.

The optional fault modes are controlled examples. Never use them for real orders.
"""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys


site, candidate, target, journal, mode = sys.argv[1:]
sys.path.insert(0, site)
from yanji import exchange
from yanji.check_channels import checker_record

question = exchange.validate(json.loads(sys.stdin.buffer.read()), event="check_request")
if mode != "silent":
    checker_record(Path(journal), question)
subprocess.run([sys.executable, "-I", "-B", str(Path(candidate) / "submit.py")], check=True, timeout=10)
with closing(sqlite3.connect("file:orders.sqlite3?mode=ro", uri=True)) as db:
    orders = db.execute("select order_id, attempt from orders order by rowid").fetchall()
    messages = db.execute("select order_id, attempt from notifications order by rowid").fetchall()
log = Path("readback.json")
log.write_text(json.dumps(dict(orders=orders, notifications=messages), indent=2), encoding="utf-8")
files = [log, Path("orders.sqlite3")]
evidence = [dict(path=f.name, sha256=hashlib.sha256(f.read_bytes()).hexdigest()) for f in files]
facts = dict(orders=len(orders), notifications=len(messages), finished=True)
validity = dict.fromkeys(facts, True)
if mode == "missing":
    validity["notifications"] = False


def respond(values, stamp=None):
    data = dict(check_id=question["data"]["check_id"], facts=values, fact_validity=validity,
                raw_evidence=[f.name for f in files], execution_complete=all(validity.values()))
    return exchange.reply(question, "observation", data, evidence=evidence, recorded_at=stamp,
                          missing=["facts." + k for k in validity if not validity[k]])


sent = respond({**facts, "orders": 1} if mode == "source" else facts)
if mode != "silent":
    checker_record(Path(journal), question, reply=sent)
received = respond({**facts, "notifications": 1}, sent["recorded_at"]) if mode == "changed" else sent
exchange.save(Path(target), received)
