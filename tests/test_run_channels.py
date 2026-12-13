"""Keep each agent verification tied to its own public checker handoffs."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from runpy import run_path
import tempfile
from unittest import TestCase
from unittest.mock import patch

from yanji.__main__ import main
from yanji.artifacts import tree_identity
from yanji.reconcile import reconcile


class RunChannels(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.channels = self.root / "channels"
        self.create = run_path(str(Path(__file__).resolve().parents[1] / "scripts/try_channels.py"))["create"]
        worker = self.root / "agent.py"
        worker.write_text("""
import json, sys
from pathlib import Path
if json.load(sys.stdin)["feedback"]["m_verdict"] == "FAIL":
    Path("answer.txt").write_bytes(b"42")
Path(sys.argv[1]).write_text(json.dumps({"action": "candidate"}), encoding="utf-8")
""", encoding="utf-8")
        self.agent = self.root / "agent.json"
        self.agent.write_text(json.dumps({"argv": ["{python}", "-I", str(worker), "{response}"],
                                          "timeout_seconds": 10}), encoding="utf-8")

    def run_cli(self, task, *options):
        out = StringIO()
        with redirect_stdout(out):
            code = main(["--store", str(self.root / "store"), "run", "--task", task,
                         "--agent", str(self.agent), "--channels", str(self.channels),
                         "--max-attempts", "2", *options])
        self.assertEqual(code, 0, out.getvalue())
        return out.getvalue()

    def test_repair_export_and_reuse_have_only_two_plans(self):
        product = self.create(self.root, "unchanged")
        result = json.loads(self.run_cli("unchanged"))
        captures = result["channel_captures"]
        self.assertEqual(len(captures), 2)
        self.assertEqual([c["attempt_id"] for c in captures], result["attempts"])
        pins = [c["plan_sha256"] for c in captures]
        self.assertNotEqual(*pins)
        for capture in captures:
            self.assertEqual(capture["missing"], [])
            self.assertEqual(capture["checks"], ["total"])
            self.assertEqual(capture["scope"], "host-ends-only")
        before = tree_identity(self.channels)
        self.assertEqual(json.loads(self.run_cli("unchanged"))["channel_captures"], [])
        self.assertNotIn("channel_captures", product.run_agent("unchanged", {}, 1))
        for lang, text in (("zh", "未补记旧轮次"), ("en", "No handoff records were added")):
            self.assertIn(text, self.run_cli("unchanged", "--human", "--lang", lang))
        self.assertEqual(tree_identity(self.channels), before)
        destination = self.root / "out"
        product.deliver("unchanged", destination)
        report = reconcile(product.root, "unchanged", [destination], channels=self.channels, pins=pins)
        self.assertEqual(report["findings"], [])
        self.assertEqual([a["source_verdict"] for a in report["attempts"]], ["FAIL", "PASS"])
        self.assertEqual(report["deliveries"][0]["attempt_id"], captures[1]["attempt_id"])
        inventory = report["channels"]["contract_inventories"]
        self.assertEqual({row["run_id"]: row["plan_sha256"] for row in inventory},
                         dict(zip(result["attempts"], pins)))

    def test_question_after_failure_keeps_only_this_runs_verification(self):
        product = self.create(self.root, "unchanged")
        replies = [{"action": "candidate"}, {"action": "ask", "questions": ["Try again?"]}]
        with patch("yanji.workflow.agents.invoke", side_effect=replies) as invoke:
            asked = product.run_agent("unchanged", {}, 2, channels=self.channels)
            self.assertEqual(asked["stop_reason"], "ASK")
            capture, = asked["channel_captures"]
            self.assertEqual([capture["attempt_id"]], asked["attempts"])
            waiting = product.run_agent("unchanged", {}, 1, channels=self.channels)
            self.assertEqual(waiting["stop_reason"], "NEEDS_INPUT")
            self.assertEqual(waiting["channel_captures"], [])
            self.assertEqual(invoke.call_count, 2)

    def test_missing_host_records_leave_the_verdict_intact(self):
        product = self.create(self.root, "silent")
        (self.root / "candidate/answer.txt").write_bytes(b"42")
        with patch("yanji.channels.record", side_effect=OSError("unavailable")):
            body = self.run_cli("silent", "--human", "--lang", "en")
        self.assertIn("Missing host records", body)
        for item in ("plan", "received/total", "sent/total"):
            self.assertIn(item, body)
        saved = product.status("silent")
        self.assertEqual(saved["m_verdict"], "PASS")
        self.assertIn(saved["request"]["attempt_id"], body)

    def test_invalid_directory_stops_before_the_agent_changes_the_workspace(self):
        product = self.create(self.root, "silent")
        with patch("yanji.workflow.agents.invoke") as invoke, self.assertRaises(ValueError):
            product.run_agent("silent", {}, 1, channels=self.root / "candidate")
        invoke.assert_not_called()
        self.assertEqual(product.status("silent")["attempts"], [])
