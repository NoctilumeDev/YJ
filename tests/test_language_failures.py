"""Upward explanation fallback; original frozen language tests stay unchanged."""
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
from yanji.artifacts import tree_identity
from yanji_language.up import ReportError, render
import test_language_up as original

class LanguageFailureBoundaries(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        original.LanguageReportTests.setUpClass.__func__(cls)

    def test_failed_reconciliation_keeps_original_verdict_and_marks_review_unavailable(self):
        from yanji_language.up import render_both, save_reports
        before = tree_identity(self.store)
        with patch("yanji_language.up.reconcile", side_effect=OSError("review storage unavailable")):
            texts = render_both(self.store, "demo", self.attempt, self.draft, self.confirmation)
            for lang, counts, missing in (("zh", "1 项通过，1 项未通过", "整项任务的对账未完成"),
                                          ("en", "1 passed, 1 failed", "Whole-task reconciliation is unavailable")):
                self.assertIn(counts, texts[lang])
                self.assertIn(missing, texts[lang])
                self.assertIn("review storage unavailable", texts[lang])
                self.assertIn("5701", texts[lang])
            with tempfile.TemporaryDirectory() as temp:
                output = Path(temp) / "reports"
                published = save_reports(self.store, "demo", self.attempt, self.draft, self.confirmation, output)
                self.assertIn("1 passed, 1 failed", published["en"])
                self.assertEqual((output / "en.md").read_text(encoding="utf-8"), published["en"])
                self.assertFalse((output / "reconciliation.json").exists())
                endpoints = [json.loads(p.read_text(encoding="utf-8")) for p in (output / "handoffs").rglob("record.json")]
                self.assertFalse(any(r.get("event") == "channel_available" and r.get("data", {}).get("channel") == "differences"
                                     for r in endpoints))
            with self.assertRaises(ReportError):
                render(self.store, "demo", "../demo", self.draft, self.confirmation, "en")
        self.assertEqual(tree_identity(self.store), before)

    def test_failed_reconciliation_does_not_hide_broken_attempt_records(self):
        with tempfile.TemporaryDirectory() as temp:
            root = shutil.copytree(self.store, Path(temp) / "host")
            (root / "demo/attempts" / self.attempt / "messages/findings-sensor.json").unlink()
            with patch("yanji_language.up.reconcile", side_effect=OSError("review storage unavailable")):
                text = render(root, "demo", self.attempt, self.draft, self.confirmation, "en")
            self.assertIn("MESSAGE_MISMATCH", text)
            self.assertIn("records are missing or inconsistent", text)
            self.assertNotIn("Water added", text)

    def test_review_publication_failure_does_not_remove_verdict_explanation(self):
        from yanji_language.up import save_reports
        with tempfile.TemporaryDirectory() as temp:
            with patch("yanji.reconcile.publish_base", side_effect=OSError("publication denied")):
                texts = save_reports(self.store, "demo", self.attempt, self.draft, self.confirmation,
                                     Path(temp) / "reports")
            self.assertIn("1 passed, 1 failed", texts["en"])
            self.assertIn("Reconciliation publication failed", texts["en"])
            self.assertIn("对账报告发布失败", texts["zh"])
            self.assertIn("publication denied", texts["zh"])

    def test_formatter_failure_preserves_existing_findings(self):
        from yanji_language.up import render_both
        from yanji.reconcile import reconcile
        report = reconcile(self.store, "demo")
        report["findings"].append(dict(code="CHANNEL_MISSING", file="journal", zh="发送记录缺失", en="Sender record missing"))
        with patch("yanji_language.up.reconcile", return_value=report):
            with patch("yanji.reconciliation_text.render_reconciliation", side_effect=OSError("formatter failed")):
                texts = render_both(self.store, "demo", self.attempt, self.draft, self.confirmation)
        for text in texts.values():
            self.assertIn("CHANNEL_MISSING", text)
            self.assertIn("Sender record missing", text)
            self.assertIn("发送记录缺失", text)
            self.assertIn("formatter failed", text)
