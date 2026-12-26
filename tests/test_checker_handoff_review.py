"""Reconcile independent checker decisions against their original inputs and uses."""
import unittest
from pathlib import Path
from unittest.mock import patch

import test_closeout_channels as fixtures
from yanji import checker_review, handoffs
from yanji.reconcile import reconcile
from yanji.store import read_json, write_json


class CheckerHandoffReview(unittest.TestCase):
    def setUp(self):
        self.case = fixtures.Channels()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.case.f.contract["checks"][0]["review"] = {
            "qualification": [dict(id="entry", path="/facts/entrypoint_present", operator="eq", right=True)],
            "output": [dict(id="answer", path="/facts/facts/value", operator="eq", right=42)]}
        self.case.create()

    def test_compare_operands_times_and_missing_plan_without_rerunning_the_checker(self):
        result = self.case.verify()
        expected = Path(result["handoffs"]["expected"])
        with patch.object(checker_review, "evaluate", side_effect=AssertionError("unexpected evaluation")):
            report = handoffs.review(expected)
            self.assertEqual(report["findings"], [])
            rows = {r["transfer_id"]: r for r in report["stages"]}
            for stage in ("m1", "m2"):
                value = rows[stage + "_input/native"]
                self.assertEqual(value["comparison"], "MATCH")
                self.assertEqual(value["adopted_records"][0]["payload"], value["read_records"][0]["payload"])
                offer = rows[stage + "_report/native"]
                self.assertEqual((offer["available"], offer["read"]), ("RECORDED", "UNKNOWN"))

            for path in (handoffs.Journal.open(expected).root / "uses").glob("*.json"):
                record = read_json(path)
                if record["transfer_id"] == "m2_input/native" and record["stage"] == "adopted":
                    record["payload"]["observations"]["native"]["facts"]["facts"]["value"] = 41
                    record["recorded_at"] = "2000-01-01T00:00:00+00:00"
                    write_json(path, record, replace=True)
            codes = {f["code"] for f in handoffs.review(expected)["findings"]}
            self.assertTrue({"ADOPTION_MISMATCH", "TIME_ORDER"} <= codes, codes)
            expected.unlink()
            missing = handoffs.review(expected)
            self.assertEqual(missing["scope"], "UNKNOWN")
            self.assertIn("m1_input/native", missing["required_transfers"])
            self.assertIn("m2_report/native", missing["required_transfers"])

    def test_unavailable_decision_cannot_prove_adoption_or_availability(self):
        evaluate = checker_review.evaluate

        def unavailable(contract, *args):
            if contract["id"] == "review-m1":
                raise OSError("decision unavailable")
            return evaluate(contract, *args)

        with patch.object(checker_review, "evaluate", side_effect=unavailable):
            result = self.case.verify()
        self.assertEqual(result["m_verdict"], "PASS")
        report = reconcile(self.case.f.product.root, "task")
        self.assertIn("HANDOFF_REVIEW_UNAVAILABLE", {f["code"] for f in report["findings"]})
        rows = {r["transfer_id"]: r for h in report["handoffs"] for r in h["stages"]}
        self.assertEqual(rows["m1_input/native"]["adopted"], "UNKNOWN")
        self.assertEqual(rows["m1_input/native"]["comparison"], "UNKNOWN")
        self.assertEqual(rows["m1_report/native"]["available"], "UNKNOWN")
        self.assertEqual(rows["m2_input/native"]["comparison"], "MATCH")
