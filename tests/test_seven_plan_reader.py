"""A report reference never substitutes for its sealed plan, even with a new local receipt."""
import json
import unittest
from hashlib import sha256
from unittest.mock import patch

import test_product_workflow as fixture
from yanji.artifacts import tree_identity
from yanji.report_evidence import RecordMismatch, load_attempt
from yanji.store import read_json


class PlanReadTests(unittest.TestCase):
    def setUp(self):
        self.case = fixture.WorkflowTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.case.create()
        self.case.product.verify("task")
        self.path = self.case.attempt()

    def status(self):
        before = tree_identity(self.path)
        with patch("yanji.proof.evaluate_acceptance", side_effect=AssertionError), \
                patch("yanji.workflow.evaluate", side_effect=AssertionError):
            result = self.case.product.status("task")
        self.assertEqual(before, tree_identity(self.path))
        return result

    def test_status_preserves_original_and_never_rebuilds_a_missing_plan(self):
        self.assertEqual(self.status()["m_verdict"], "PASS")
        load_attempt(self.path)
        plan = self.path / "acceptance/sealed-acceptance-plan.json"
        plan.unlink()
        self.assertEqual(self.status()["m_verdict"], "UNAVAILABLE")
        self.assertFalse(plan.exists())
        with self.assertRaises(RecordMismatch):
            load_attempt(self.path)

    def test_report_and_full_copy_must_both_match_the_sealed_original(self):
        receipt = self.path / "receipt.json"
        files = read_json(receipt)
        for name, key, value in (("acceptance/acceptance-report.json", "sha256", "0" * 64),
                                 ("acceptance/acceptance-report.json", "id", "other"),
                                 ("result.json", "plan_id", "other")):
            with self.subTest(name=name, key=key):
                path = self.path / name
                raw = path.read_bytes()
                doc = read_json(path)
                doc["plan"][key] = value
                path.write_text(json.dumps(doc), encoding="utf8")
                files["files"][name] = sha256(path.read_bytes()).hexdigest()
                receipt.write_text(json.dumps(files), encoding="utf8")
                self.assertEqual(self.status()["m_verdict"], "UNAVAILABLE")
                with self.assertRaises(RecordMismatch):
                    load_attempt(self.path)
                path.write_bytes(raw)
                files["files"][name] = sha256(raw).hexdigest()
                receipt.write_text(json.dumps(files), encoding="utf8")
        self.assertEqual(self.status()["m_verdict"], "PASS")
