"""Cross-boundary regressions. All actions use isolated, controlled local tasks."""
from hashlib import sha256
from pathlib import Path
import unittest
from unittest.mock import patch

import test_closeout_permissions as controlled
import test_closeout_channels as public
from yanji import exchange, handoffs, permissions, processes
from yanji.dossier import build_dossier
from yanji.inspection.snapshot import Snapshot
from yanji.reconcile import reconcile, save_report
from yanji.store import read_json, write_json
from yanji.workflow import Product
from yanji_language import up


class ActionBoundaries(unittest.TestCase):
    def setUp(self):
        self.case = controlled.ControlledPermissions()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.f = self.case.f
        self.task = self.f.product.store.task_dir("task")

    def test_observation_loss_survives_reopen_but_commit_loss_does_not(self):
        f, c = self.f, self.case
        with patch("yanji.workflow.host_sources", side_effect=OSError("source archive unavailable")):
            result = c.verify(permission=c.grant("verify"))
        self.assertEqual(result["m_verdict"], "PASS")
        self.assertTrue(result["recording_missing"])
        target = f.root / "out"
        grant = c.grant("deliver", destination=target)
        events = {read_json(p)["kind"]: p for p in (self.task / "events").glob("*.json")}
        events["VERIFIED"].write_bytes(b"{")
        product = Product(f.product.root)
        exported = product.deliver("task", target, permission=grant, operator_key=f.revision_key)
        self.assertEqual((target / "artifact/main.py").read_bytes(), (f.workspace / "main.py").read_bytes())
        report = reconcile(product.root, "task", [target])
        self.assertIn("EVENT_CHAIN_MISMATCH", {x["code"] for x in report["findings"]})
        self.assertEqual(report["deliveries"][0]["actual_sha256"], exported["candidate_sha256"])
        self.assertEqual(events["VERIFIED"].read_bytes(), b"{")
        events["_STATE_COMMITTED"].write_bytes(b"{")
        with self.assertRaises(ValueError):
            Product(product.root).store.load("task")

    def test_losing_consumption_file_does_not_restore_a_use(self):
        c = self.case
        grant = c.grant("verify", max_uses=2)
        c.verify(permission=grant)
        first, = (self.task / "control/uses").glob("*/*.json")
        first.rename(self.f.root / "retained-use.json")
        with self.assertRaises(permissions.PermissionError):
            c.verify(permission=grant)
        self.assertEqual(len(list((self.task / "attempts").iterdir())), 1)
        findings = reconcile(self.f.product.root, "task")["findings"]
        self.assertIn("VERIFY_PERMISSION_UNBOUND", {x["code"] for x in findings})

    def test_refusal_is_not_a_missing_m_verdict_or_a_reusable_delivery_id(self):
        f = self.f
        with self.assertRaises(permissions.PermissionError):
            f.product.deliver("task", f.root / "blocked")
        plan, = (self.task / "expected").glob("delivery-*.json")
        report = handoffs.review(plan)
        self.assertEqual(report["findings"], [])
        self.assertEqual(report["stages"][0]["activity"], "NOT_TRIGGERED")
        self.assertEqual(report["stages"][1]["available"], "RECORDED")
        with patch("yanji.trace.new_delivery_id", return_value=plan.stem), self.assertRaises(FileExistsError):
            f.product.deliver("task", f.root / "second")
        self.assertFalse((f.root / "second").exists())

    def test_operator_archive_is_checked_without_reopening_the_issuer(self):
        c, f = self.case, self.f
        grant = c.grant("verify")
        c.verify(permission=grant)
        grant.rename(f.root / "retained-grant.json")
        self.assertFalse(reconcile(f.product.root, "task")["findings"])
        copies = (self.task / "control/handoffs").glob("*/records/uses/*.json")
        archived, = [p for p in copies if read_json(p)["transfer_id"] == "execution_permission"
                     and read_json(p)["stage"] == "adopted"]
        archived.write_bytes(b"{")
        report = reconcile(f.product.root, "task")
        self.assertIn("OPERATOR_COPY_MISMATCH", {v["code"] for v in report["findings"]})
        self.assertEqual(Product(f.product.root).status("task")["m_verdict"], "PASS")

    def test_missing_observation_and_contract_do_not_hide_real_target_or_report(self):
        f, c = self.f, self.case
        c.verify(permission=c.grant("verify"))
        target = f.root / "actual"
        grant = c.grant("deliver", destination=target)
        with patch("yanji.trace.DeliveryTrace", side_effect=OSError("not recorded")):
            result = f.product.deliver("task", target, permission=grant, operator_key=f.revision_key)
        (self.task / "contracts/0001.json").rename(f.root / "retained-contract.json")
        output = f.root / "base"
        save_report(f.product.root, "task", output, destinations=[target])
        report = read_json(output / "reconciliation.json")
        row, = report["deliveries"]
        self.assertEqual(row["delivery_id"], result["delivery_id"])
        self.assertIsNone(row["published"])
        self.assertEqual(row["readback"], "MATCH")
        self.assertEqual(row["actual_receipt_sha256"], result["receipt_sha256"])
        self.assertTrue(report["findings"])
        for name in ("zh.md", "en.md"):
            self.assertTrue((output / name).read_text(encoding="utf-8").strip())

    def test_missing_trace_remains_visible_in_the_saved_dossier(self):
        f, c = self.f, self.case
        c.verify(permission=c.grant("verify"))
        target = f.root / "actual"
        grant = c.grant("deliver", destination=target)
        with patch("yanji.trace.DeliveryTrace", side_effect=OSError("not recorded")):
            f.product.deliver("task", target, permission=grant, operator_key=f.revision_key)
        report = reconcile(f.product.root, "task", [target])
        row, = report["deliveries"]
        self.assertEqual(row["readback"], "MATCH")
        bundle = f.root / "bundle"
        build_dossier(f.product.root, bundle, {"task": "service"}, web=True, portable=True)
        path = bundle / "index.html"
        snap = Snapshot(path, sha256(path.read_bytes()).hexdigest())
        self.assertTrue(any(n["kind"] == "delivery" for n in snap.review["nodes"]))
        self.assertIn(("DELIVERY_MISSING_FILE", "receipt.json"), {(i["code"], i["file"]) for i in row["issues"]})

    def test_entry_blocked_after_consumption_has_no_verdict_to_send(self):
        f, c = self.f, self.case
        c.verify(permission=c.grant("verify"))
        target = f.root / "exists"
        target.mkdir()
        grant = c.grant("deliver", destination=target)
        with self.assertRaises(FileExistsError):
            f.product.deliver("task", target, permission=grant, operator_key=f.revision_key)
        self.assertFalse((target / "artifact").exists())
        plan, = (self.task / "expected").glob("delivery-*.json")
        self.assertEqual(handoffs.review(plan)["stages"][0].get("activity"), "NOT_TRIGGERED")

    def test_optional_channel_reader_can_fail_without_suppressing_base_files(self):
        f = self.f
        self.case.verify(permission=self.case.grant("verify"))
        output = f.root / "report"
        with patch.dict("sys.modules", {"yanji.check_channels": None}):
            save_report(f.product.root, "task", output, channels=f.root / "extra")
        report = read_json(output / "reconciliation.json")
        self.assertEqual(len(report["attempts"]), 1)
        self.assertIn("CHANNEL_UNAVAILABLE", {i["code"] for i in report["findings"]})
        for lang in ("zh", "en"):
            self.assertTrue((output / (lang + ".md")).is_file())

    def test_preparation_failure_is_not_a_checker_launch(self):
        f, c = self.f, self.case
        grant = c.grant("verify")
        with patch("yanji.attempt_messages.begin", side_effect=OSError("no request message")):
            with self.assertRaises(OSError):
                c.verify(permission=grant)
        report = reconcile(f.product.root, "task")
        action, = report["control_records"]["actions"]
        self.assertEqual(action["operation"], "verify")
        self.assertEqual(action["checks"][0]["process_start"], "UNKNOWN")
        self.assertFalse(list((self.task / "attempts").glob("*/checks/*/process/process.json")))

    def test_agent_questions_survive_missing_workspace_receipt_and_config_is_checked(self):
        f, c = self.f, self.case
        script = f.root / "ask.py"
        script.write_text("import sys\nfrom pathlib import Path\n"
                          f"sys.path.insert(0,{str(Path(__file__).resolve().parents[1] / 'src')!r})\n"
                          "from yanji import peer\n"
                          "r=peer.read_request(sys.stdin.buffer.read(),expected=sys.argv[2])\n"
                          "peer.write_reply(Path(sys.argv[1]),r,{'action':'ask','questions':['Which file?']},"
                          "expected=sys.argv[2])\n", encoding="utf8")
        spec = {"protocol": exchange.PROTOCOL, "timeout_seconds": 10,
                "argv": ["{python}", "-I", "-B", str(script), "{response}", "{handoff_plan}"]}
        save = processes.write_json

        def write(path, value):
            if path.name == "workspace-publication.json":
                raise OSError("no receipt")
            save(path, value)

        with patch.object(processes, "write_json", write):
            result = f.product.run_agent("task", spec, 1, work_permission=c.grant("agent_work"),
                                         operator_key=f.revision_key)
        self.assertEqual(result["stop_reason"], "ASK")
        self.assertFalse(result["workspace_publication"]["receipt_saved"])
        self.assertEqual(Product(f.product.root).work_order("task")["questions"], ["Which file?"])
        plan, = (self.task / "expected").glob("agent-*.json")
        self.assertEqual(handoffs.review(plan)["findings"], [])
        record = read_json(plan)
        record["basis"]["agent_configuration"]["timeout_seconds"] += 3
        write_json(plan, record, replace=True)
        self.assertIn("AGENT_CONFIGURATION_MISMATCH", {r["code"] for r in handoffs.review(plan)["findings"]})


class HandoffBoundaries(unittest.TestCase):
    def setUp(self):
        self.case = public.Channels()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.case.create(use_draft=True)

    def test_native_check_and_retained_command_in_dossier(self):
        f = self.case.f
        result = self.case.verify()
        bundle = f.root / "public"
        build_dossier(f.product.root, bundle, {"task": "service"}, web=True, portable=True)
        path = bundle / "index.html"
        snap = Snapshot(path, sha256(path.read_bytes()).hexdigest())
        node = snap.nodes["attempt/task/" + result["request"]["attempt_id"]]
        with self.subTest("command"):
            self.assertEqual(node["checks"][0]["execution"], "recorded")
        with self.subTest("copies"):
            self.assertFalse([r["code"] for n in snap.review["nodes"] for r in n["findings"]
                              if "ATTEMPT_COPY" in r["code"] or "UNCONFIRMED_PLAN" in r["code"]])

    def test_native_and_explicit_plans_cover_the_same_run_separately(self):
        f = self.case.f
        target = f.root / "also-record"
        permit = f.root / "also-check.json"
        permissions.issue(f.product.store, "task", "verify", key_path=f.revision_key, output=permit)
        result = f.product.verify("task", permission=permit, operator_key=f.revision_key, channels=target)
        index = build_dossier(f.product.root, f.root / "explicit", {"task": "service"}, channels=target)
        self.assertEqual([r["code"] for r in index["channels"]["findings"]
                          if r["code"] in {"ATTEMPT_COPY", "UNCONFIRMED_PLAN", "UNKNOWN_RUN"}], [])
        inventories = index["channels"]["contract_inventories"]
        self.assertEqual(len(inventories), 1)
        inventory, = inventories
        self.assertEqual(inventory["plan_sha256"], result["handoffs"]["plan_sha256"])
        self.assertEqual(inventory["run_id"], result["request"]["attempt_id"])
        from yanji import handoffs
        wire = handoffs.Journal.open(Path(result["handoffs"]["expected"]))
        self.assertTrue(wire.wire.samefile(target), (wire.wire, target))
        self.assertFalse((wire.root / "wire").exists())
        for p in (target, None):
            review = reconcile(f.product.root, "task", channels=p, pins=[inventory["plan_sha256"]] if p else ())
            self.assertEqual(review["findings"], [])
        old = (f.product.root / "task" / "expected" / (inventory["run_id"] + ".json"))
        raw = old.read_bytes()
        try:
            old.unlink()
            self.assertTrue(any("PLAN" in i["code"] or "UNKNOWN_SCOPE" in i["code"]
                                for i in reconcile(f.product.root, "task")["findings"]))
        finally:
            old.write_bytes(raw)

    def test_inputs_and_explanations_use_distinct_originals(self):
        f = self.case.f
        result = self.case.verify()
        output = f.root / "explanations"
        up.save_reports(f.product.root, "task", result["request"]["attempt_id"],
                        f.draft, f.public_confirmation, output)
        for plan in (Path(result["handoffs"]["expected"]), output / "expected.json"):
            def codes():
                return {v["code"] for v in handoffs.review(plan)["findings"]}

            self.assertEqual(codes(), set())
            original = handoffs.Journal.open(plan).root / "uses"
            for path in sorted(original.glob("*.json")):
                use = read_json(path)
                with self.subTest(transfer=use["transfer_id"], stage=use["stage"]):
                    raw = path.read_bytes()
                    with patch.object(handoffs.Journal, "emit", side_effect=AssertionError("review must not write")):
                        write_json(path, {**use, "payload": {"wrong": 1}}, replace=True)
                        self.assertIn("READ_MISMATCH" if use["stage"] == "read" else "ADOPTION_MISMATCH", codes())
                        hidden = f.root / path.name
                        path.rename(hidden)
                        self.assertIn("MISSING_" + use["stage"].upper(), codes())
                    path.write_bytes(raw)
            self.assertEqual(codes(), set())


if __name__ == "__main__":
    unittest.main()
