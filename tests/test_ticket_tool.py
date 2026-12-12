"""Read the independent tool's reply and the underlying records of both workers."""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from veritrail.canonical import sha256_json
from yanji import command_adapter, exchange
from yanji.artifacts import tree_identity


EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "tickets"


class TicketToolTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.frozen = command_adapter.freeze({
            "kind": "command", "protocol": exchange.PROTOCOL, "pack": str(EXAMPLE / "checker"),
            "argv": ["{python}", "-I", "-B", "{pack}/check.py", "{candidate}", "{response}"],
            "timeout_seconds": 20,
        }, self.root / "checker")

    def check(self, candidate):
        output = self.root / candidate.name / "remaining"
        request = dict(task_id="demo", attempt_id=candidate.name, candidate_sha256=tree_identity(candidate)["sha256"],
                       contract_sha256=sha256_json("one ticket"), tools_sha256=self.frozen["sha256"],
                       created_at="2026-12-01T12:34:56Z")
        parent = exchange.make(
            "check_request", task_id=request["task_id"], object_id="ticket-holds", version=request["candidate_sha256"],
            contract_sha256=request["contract_sha256"], run_id=request["attempt_id"],
            data=dict(check_id="remaining", tools_sha256=request["tools_sha256"], created_at=request["created_at"]))
        result = command_adapter.observe(self.frozen, candidate, request, output, message=parent)
        self.assertEqual(result["process"]["status"], "COMPLETED", result)
        self.assertNotIn("error", result)
        self.assertEqual(exchange.load(output / "request.json"), parent)
        reply = exchange.load(output / "response.json", parent=parent, event="observation")
        for key in ("facts", "fact_validity", "execution_complete"):
            self.assertEqual(result[key], reply["data"][key])
        self.assertEqual(reply["data"]["check_id"], "remaining")
        files = ["readback.json", "tickets.sqlite3"]
        self.assertEqual(reply["data"]["raw_evidence"], files)
        self.assertEqual(reply["evidence"], [
            {"path": name, "sha256": hashlib.sha256((output / name).read_bytes()).hexdigest()} for name in files])
        return output, reply

    def test_same_last_ticket_two_live_processes(self):
        for label, held in (("broken", 2), ("fixed", 1)):
            with self.subTest(label=label):
                output, reply = self.check(EXAMPLE / label)
                data = reply["data"]
                self.assertTrue(data["execution_complete"])
                self.assertEqual(reply["missing"], [])
                self.assertEqual(data["facts"], dict(available_before=1, requests=2, completed=True,
                                                     reserved=held, successful_orders=held))
                self.assertTrue(all(data["fact_validity"].values()))
                log = json.loads((output / "readback.json").read_text(encoding="utf-8"))
                self.assertEqual(len(set(log["workers"].values())), 2)
                self.assertEqual(log["exit_codes"], {"A": 0, "B": 0})
                self.assertEqual(log["before_release"], {
                    "inventory": [[1, 1]], "requests": [["A", 1, "ready"], ["B", 1, "ready"]], "holds": []})
                with closing(sqlite3.connect((output / "tickets.sqlite3").as_uri() + "?mode=ro", uri=True)) as db:
                    self.assertEqual(db.execute("SELECT available FROM inventory").fetchall(), [(1 - held,)])
                    self.assertEqual(db.execute("SELECT sum(quantity) FROM holds").fetchone(), (held,))
                    orders = db.execute("SELECT order_id FROM requests WHERE result = 'held' ORDER BY order_id")
                    self.assertEqual(orders.fetchall(), db.execute("SELECT order_id FROM holds ORDER BY order_id").fetchall())

    def test_absent_or_incomplete_program_does_not_prove_zero_holds(self):
        for name, text in (("missing", None), ("incomplete", "print('done')")):
            with self.subTest(name=name):
                candidate = self.root / "source" / name
                candidate.mkdir(parents=True)
                if text is not None:
                    (candidate / "reserve.py").write_text(text, encoding="utf-8")
                output, reply = self.check(candidate)
                data = reply["data"]
                self.assertFalse(data["execution_complete"])
                self.assertEqual(data["facts"]["available_before"], 1)
                self.assertTrue(data["fact_validity"]["available_before"])
                for key in ("requests", "completed", "reserved", "successful_orders"):
                    self.assertIsNone(data["facts"][key])
                    self.assertFalse(data["fact_validity"][key])
                    self.assertIn("facts." + key, reply["missing"])
                self.assertIn("error", json.loads((output / "readback.json").read_text(encoding="utf-8")))

    def test_rejects_bad_input_before_running_candidate(self):
        message = exchange.load(EXAMPLE.parent / "messages" / "request.json")
        message["data"]["check_id"] = "wrong"
        for data in (b"", b"{}", json.dumps(message).encode()):
            run = subprocess.run([sys.executable, "-I", "-B", str(EXAMPLE / "checker/check.py"),
                                  str(EXAMPLE / "fixed"), "response.json"],
                                 cwd=self.root, input=data, capture_output=True, timeout=10)
            self.assertNotEqual(run.returncode, 0)
            self.assertFalse((self.root / "response.json").exists())
            self.assertFalse((self.root / "tickets.sqlite3").exists())
