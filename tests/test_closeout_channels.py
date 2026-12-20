"""Real local writers and independently retained expected handoffs."""
import json
import os
from pathlib import Path
import shutil
import sys
import unittest
from unittest.mock import patch

from yanji import exchange, handoffs, permissions
from yanji.store import read_json, write_json
import test_product_workflow as fixtures


class Channels(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.WorkflowTests()
        self.f.setUp()
        if os.environ.get("YJ_RETAIN_TEST_EVIDENCE"):
            self.f.temp._finalizer.detach()
            print("\nEVIDENCE " + getattr(self, "evidence_label", self.id()) + " " + str(self.f.root), flush=True)
        else:
            self.addCleanup(self.f.doCleanups)

    def create(self, mode="normal", *, use_draft=False):
        f = self.f
        package = str(Path(__file__).resolve().parents[1] / "src")
        code = f'''import json, subprocess, sys
from pathlib import Path
sys.path.insert(0, {package!r})
from yanji import exchange, peer
candidate, output, expected = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
raw = sys.stdin.buffer.read()
mode = {mode!r}
request = (json.loads(raw) if mode == "silent" else peer.read_request(raw, expected=expected))
if mode == "timeout":
    import time
    time.sleep(10)
p = subprocess.run([sys.executable, "-B", str(candidate/"main.py")], capture_output=True, text=True, timeout=5)
(output/"actual.txt").write_text(p.stdout+p.stderr, encoding="utf-8")
data = dict(check_id="native", facts=dict(executed=p.returncode==0, value=int(p.stdout.strip())),
            fact_validity=dict(executed=True,value=True), execution_complete=True, raw_evidence=["actual.txt"])
if mode == "silent":
    exchange.save(output/"response.json", exchange.reply(request, "observation", data))
else:
    sent = {{**data,"facts":{{**data["facts"],"value":41}}}} if mode == "changed" else data
    peer.write_reply(output/"response.json", request, sent, expected=expected)
    if mode == "changed":
        (output/"response.json").write_text(json.dumps(exchange.reply(request,"observation",data)), encoding="utf-8")
    if mode == "missing-evidence":
        (output/"actual.txt").unlink()
'''
        (f.pack / "observe.py").write_text(code, encoding="utf-8")
        f.contract["checks"][0]["adapter"]["protocol"] = exchange.PROTOCOL
        f.contract["checks"][0]["adapter"]["argv"].append("{handoff_plan}")
        if mode == "timeout":
            f.contract["checks"][0]["adapter"]["timeout_seconds"] = 1
        source, confirmation = f.root / "contract.json", f.root / "confirmation.json"
        write_json(source, f.contract)
        if use_draft:
            from yanji_language import down
            profile = {"schema_version": "yanji-language/1", "contract": f.contract,
                "phrases": {"zh": ["核对20加22"], "en": ["Check 20 plus 22"]},
                "scope": {"zh": "一次本地运算", "en": "One local calculation"},
                "fields": {"native.executed": {"label": {"zh": "执行完成", "en": "Execution complete"},
                                                "unit": {"zh": "", "en": ""}},
                           "native.value": {"label": {"zh": "运算结果", "en": "Result"},
                                            "unit": {"zh": "", "en": ""}}},
                "questions": [], "scenarios": []}
            source = f.root / "draft.json"
            f.draft, _ = down.draft_to_file(profile, "核对20加22", "task", {}, "zh", source)
            f.public_confirmation = down.confirm(f.draft, f.draft["sha256"])
        permissions.confirm(source, task_id="task", store=f.product.root, workspace=f.workspace,
                            key_path=f.revision_key, output=confirmation)
        f.product.create("task", f.contract, f.workspace, confirmation=confirmation, operator_key=f.revision_key)

    def verify(self):
        f = self.f
        permit = f.root / "check-permission.json"
        permissions.issue(f.product.store, "task", "verify", key_path=f.revision_key, output=permit)
        return f.product.verify("task", permission=permit, operator_key=f.revision_key)

    def test_C06_C16_C17_C21_C22_actual_check_and_M_adoption(self):
        self.create()
        outcome = self.verify()
        self.assertEqual(outcome["m_verdict"], "PASS", outcome)
        report = handoffs.review(outcome["handoffs"]["expected"])
        self.assertEqual(report["findings"], [], report)
        rows = {r["channel"]: r for r in report["stages"]}
        self.assertEqual(rows["requirements"]["adopted"], "RECORDED")
        self.assertEqual(rows["check_request"]["read"], "RECORDED")
        self.assertEqual(rows["checker_findings"]["adopted"], "RECORDED")
        self.assertEqual(rows["verdict_report"]["read"], "UNKNOWN")

    def test_T02_source41_received42_adopted42(self):
        self.create("changed")
        outcome = self.verify()
        self.assertEqual(outcome["m_verdict"], "PASS", outcome)
        report = handoffs.review(outcome["handoffs"]["expected"])
        self.assertTrue(report["findings"], report)
        row = next(r for r in report["stages"] if r["channel"] == "checker_findings")
        self.assertEqual(row["adopted_records"][0]["payload"]["observation"]["facts"]["value"], 42)
        values = [exchange.load(Path(p))["data"]["payload"]["value"]["data"]["facts"]["value"] for p in row["records"]]
        self.assertEqual(sorted(values), [41, 42])

    def test_T03_silent_peer_does_not_block_M(self):
        self.create("silent")
        outcome = self.verify()
        self.assertEqual(outcome["m_verdict"], "PASS", outcome)
        report = handoffs.review(outcome["handoffs"]["expected"])
        rows = {r["channel"]: r for r in report["stages"]}
        self.assertEqual(rows["check_request"]["received"], "MISSING")
        self.assertEqual(rows["checker_findings"]["sent"], "MISSING")
        self.assertEqual(rows["checker_findings"]["adopted"], "RECORDED")

    def test_T04_both_endpoints_and_wire_plan_missing(self):
        self.create()
        outcome = self.verify()
        expected = Path(outcome["handoffs"]["expected"])
        journal = handoffs.Journal.open(expected)
        # Remove only this temporary fixture's journal, retaining the separate original plan.
        journal_root = journal.root.resolve()
        self.assertTrue(journal_root.is_relative_to(self.f.root.resolve()))
        shutil.rmtree(journal_root)
        report = handoffs.review(expected)
        self.assertEqual(report["scope"], "PLANNED")
        self.assertTrue(all(r["sent"] == "MISSING" for r in report["stages"]))
        expected.unlink()
        self.assertEqual(handoffs.review(expected)["scope"], "UNKNOWN")
        from yanji.reconcile import reconcile
        task_report = reconcile(self.f.product.root, 'task')
        self.assertIn('HANDOFF_UNKNOWN_SCOPE', {i['code'] for i in task_report['findings']})

    def test_T14_optional_journal_write_failure_keeps_actual_verdict(self):
        self.create()
        with patch("yanji.channels.record", side_effect=OSError("journal unavailable")):
            outcome = self.verify()
        self.assertEqual(outcome["m_verdict"], "PASS", outcome)
        self.assertTrue(outcome["delivery_eligible"])
        self.assertTrue(outcome["handoffs"]["missing"])


if __name__ == "__main__":
    unittest.main()
