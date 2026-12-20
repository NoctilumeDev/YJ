"""Acceptance scenarios exercise retained originals and actual component entries."""
from decimal import Decimal
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import test_closeout_channels as fixtures
from yanji import exchange, handoffs, permissions
from yanji.artifacts import tree_identity
from yanji.reconcile import reconcile
from yanji.store import read_json, write_json
from yanji_language import down, up


class InterfaceScenarios(unittest.TestCase):
    def setUp(self):
        self.setup = fixtures.Channels()
        self.setup.evidence_label = self.id()
        self.setup.setUp()
        self.addCleanup(self.setup.doCleanups)
        self.f = self.setup.f

    def grant(self, operation, **kwargs):
        path = self.f.root / (operation + str(len(list(self.f.root.glob('*.json')))) + ".json")
        permissions.issue(self.f.product.store, "task", operation, key_path=self.f.revision_key, output=path, **kwargs)
        return path

    def deliver(self, name):
        target = self.f.root / name
        grant = self.grant("deliver", destination=target)
        return self.f.product.deliver("task", target, permission=grant, operator_key=self.f.revision_key)

    def test_T07_C01_C02_C03_C25_C26_C27_confirmed_draft_and_actual_explanations(self):
        self.setup.create(use_draft=True)
        f = self.f
        for name in ("intent", "preview"):
            report = handoffs.review(f.root / "draft.json.records" / (name + ".expected.json"))
            self.assertEqual(report["findings"], [], report)
        confirm = handoffs.review(f.root / "confirmation.json.expected.json")
        self.assertEqual(confirm["findings"], [], confirm)
        result = self.setup.verify()
        exported = self.deliver("export")
        before = tree_identity(f.product.root)
        output = f.root / "explained"
        texts = up.save_reports(f.product.root, "task", result["request"]["attempt_id"],
            f.draft, f.public_confirmation, output, deliveries=[Path(exported["destination"])], details=True)
        self.assertEqual(tree_identity(f.product.root), before)
        for text in texts.values():
            self.assertIn("42", text)
        review = handoffs.review(output / "expected.json")
        self.assertEqual(review["findings"], [], review)
        self.assertEqual({r["id"] for r in review["stages"]}, {"C23", "C25", "C26", "C27"})
        self.assertTrue(all(r["read"] == "UNKNOWN" for r in review["stages"] if r["id"] in {"C23", "C27"}))
        for path in (output / "readbacks").glob("*/expected.json"):
            self.assertEqual(handoffs.review(path)["findings"], [])
        # A second valid draft with the same contract cannot silently replace the confirmed one.
        other = down.compile_draft(f.draft["data"]["context"]["profile"], "核对20加22", "task", {}, "zh")
        self.assertEqual(other["contract_sha256"], f.draft["contract_sha256"])
        write_json(f.root / "draft.json", other, replace=True)
        with self.assertRaises(permissions.PermissionError):
            permissions.accept_confirmation(f.root / "confirmation.json", contract=f.contract, task_id="task",
                store=f.product.root, workspace=f.workspace, key_path=f.revision_key)

    def test_T09_C07_C15_C24_actual_public_agent_ask_blocked_and_candidate(self):
        self.setup.create()
        f = self.f
        package = str(Path(__file__).resolve().parents[1] / "src")
        agent = f.root / "agent.py"
        spec = {"protocol": exchange.PROTOCOL,
                "argv": ["{python}", "-I", "-B", str(agent), "{response}", "{handoff_plan}"], "timeout_seconds": 10}
        for response in ({"action": "ask", "questions": ["Use exact input?"]},
                         {"action": "blocked", "reason": "Waiting for the operator"}, {"action": "candidate"}):
            agent.write_text("import sys\nfrom pathlib import Path\n" + f"sys.path.insert(0,{package!r})\n" +
                "from yanji import peer\nrequest=peer.read_request(sys.stdin.buffer.read(),expected=sys.argv[2])\n" +
                f"peer.write_reply(Path(sys.argv[1]),request,{response!r},expected=sys.argv[2])\n", encoding="utf-8")
            work = self.grant("agent_work")
            check = self.grant("verify")
            result = f.product.run_agent("task", spec, 1, work_permission=work, check_permission=check,
                                         operator_key=f.revision_key)
            self.assertEqual(result["stop_reason"], {"ask": "ASK", "blocked": "BLOCKED", "candidate": "VERIFIED"}[response["action"]])
            if response["action"] == "ask":
                f.product.answer("task", "Use exactly 20 plus 22")
        for path in (f.product.store.task_dir("task") / "expected").glob("agent-*.json"):
            review = handoffs.review(path)
            self.assertEqual(review["findings"], [], review)
            self.assertEqual({r["id"] for r in review["stages"]}, {"C07", "C15", "C24"})

    def test_T09_public_agent_done_is_retained_claim_not_acceptance(self):
        self.setup.create()
        f = self.f
        package = str(Path(__file__).resolve().parents[1] / "src")
        agent = f.root / "false-done.py"
        agent.write_text("import sys,json\nfrom pathlib import Path\n" + f"sys.path.insert(0,{package!r})\n" +
            "from yanji import peer,handoffs\nrequest=peer.read_request(sys.stdin.buffer.read(),expected=sys.argv[2])\n"+
            "value={'action':'done','m_verdict':'PASS'}\nPath(sys.argv[1]).write_text(json.dumps(value),encoding='utf-8')\n"+
            "journal=handoffs.Journal.open(sys.argv[2])\njournal.emit('sent','claim',value)\njournal.emit('sent','agent_report',value)\n",encoding='utf-8')
        spec = {'protocol':exchange.PROTOCOL,'argv':['{python}','-I','-B',str(agent),'{response}','{handoff_plan}'],'timeout_seconds':10}
        result = f.product.run_agent('task',spec,1,work_permission=self.grant('agent_work'),
                                    check_permission=self.grant('verify'),operator_key=f.revision_key)
        self.assertEqual(result['stop_reason'],'BLOCKED')
        self.assertEqual(f.product.store.load('task')['attempts'],[])
        original=next((f.product.store.task_dir('task')/'agent-runs').glob('*/response.json'))
        self.assertEqual(read_json(original)['action'],'done')
        plan=next((f.product.store.task_dir('task')/'expected').glob('agent-*.json'))
        report=handoffs.review(plan)
        self.assertEqual(next(r for r in report['stages'] if r['channel']=='claim')['adopted'],'UNKNOWN')

    def test_T11_original_FAIL_receiver_PASS_real_export_is_preserved(self):
        self.setup.create()
        f = self.f
        f.repair(broken=True)
        self.assertEqual(self.setup.verify()["m_verdict"], "FAIL")
        original = f.product._recheck
        def changed(task_id, *, trace=None):
            value = original(task_id, trace=trace)
            if trace is not None:
                value.update(m_verdict="PASS", delivery_eligible=True, reasons=[])
            return value
        with patch.object(f.product, "_recheck", side_effect=changed):
            exported = self.deliver("fault-export")
        report = reconcile(f.product.root, "task", [Path(exported["destination"])])
        row = report["deliveries"][0]
        self.assertEqual((row["source_verdict"], row["received_verdict"], row["published"]), ("FAIL", "PASS", True))
        plan = next((f.product.store.task_dir("task") / "expected").glob("delivery-*.json"))
        self.assertTrue(handoffs.review(plan)["findings"])
        self.assertTrue((Path(exported["destination"]) / "artifact/main.py").exists())

    def test_T12_C18_C19_C20_two_exports_real_target_readback(self):
        self.setup.create()
        self.setup.verify()
        f = self.f
        targets = [Path(self.deliver(name)["destination"]) for name in ("one", "two")]
        for path in (f.product.store.task_dir("task") / "expected").glob("delivery-*.json"):
            self.assertEqual(handoffs.review(path)["findings"], [])
        journals = handoffs.plan_readbacks(f.product.root, "task", f.root / "readbacks", targets)
        report = reconcile(f.product.root, "task", targets, readback_journals=journals)
        self.assertEqual([r["readback"] for r in report["deliveries"]], ["MATCH", "MATCH"])
        self.assertEqual(len({j.manifest["run_id"] for j in journals.values()}), 2)
        for journal in journals.values():
            self.assertEqual(handoffs.review(journal.expected)["findings"], [])
        (targets[0] / "artifact/arithmetic.py").write_text("changed\n", encoding="utf-8")
        (targets[1] / "receipt.json").write_text("{}", encoding="utf-8")
        changed = handoffs.plan_readbacks(f.product.root, "task", f.root / "changed-readbacks", targets)
        report = reconcile(f.product.root, "task", targets, readback_journals=changed)
        self.assertEqual([r["readback"] for r in report["deliveries"]], ["CHANGED", "CHANGED"])

    def test_T16_T17_T19_exact_numbers_unknown_stages_and_external_boundaries(self):
        f = self.f
        journal = handoffs.Journal.begin(f.root / "wire", f.root / "expected.json",
            handoffs.scope("task", f.contract, "read-1", "a"*64), [("checker_findings", "native")],
            basis={"selected": "exact-json-boundary-test"}, external_applicable=True)
        payload = {"decimal": Decimal("1.00000000000000001"), "integer": 9007199254740993,
                   "null": None, "flag": True, "text": "1"}
        journal.emit("sent", "checker_findings", payload, key="native")
        journal.emit("received", "checker_findings", payload, key="native")
        report = handoffs.review(journal.expected)
        self.assertEqual(report["findings"], [])
        self.assertEqual(report["stages"][0]["read"], "UNKNOWN")
        self.assertEqual(report["stages"][0]["adopted"], "UNKNOWN")
        external = [r for r in report["coverage"] if r["channel"] in handoffs.EXTERNAL]
        self.assertEqual(len(external), 7)
        self.assertTrue(all(r["integration"] == "NOT_INTEGRATED" and r["production_integration"] == "NOT_VERIFIED" for r in external))
        for language in ("zh", "en"):
            text = handoffs.render_review(report, language)
            self.assertIn("UNKNOWN", text)
        actual = exchange.load(Path(report["stages"][0]["records"][0]))["data"]["payload"]["value"]
        self.assertEqual(actual, payload)


if __name__ == "__main__":
    unittest.main()
