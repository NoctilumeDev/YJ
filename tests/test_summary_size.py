"""Measure report length on synthetic records, not reader time or verification throughput."""
from copy import deepcopy
import unittest

from yanji.reconciliation_text import _matching_passes, render_reconciliation


def history():
    row = {"source_verdict": "PASS", "received_verdict": "PASS", "execution_status": "COMPLETED",
           "includes_diagnosis": False, "issues": [],
           "request": {"candidate_sha256": "1"*64, "contract_sha256": "2"*64, "tools_sha256": "3"*64},
           "counts": {"expected": 39, "passed": 39, "failed": 0, "unknown": 0}}
    rows = [dict(row, attempt_id=f"attempt-{i:05}-aaaaaaaa") for i in range(1, 20001)]
    rows[101].update(source_verdict="FAIL", received_verdict="PASS",
                     counts=dict(expected=39, passed=38, failed=1, unknown=0))
    rows[10000].update(source_verdict="PENDING", received_verdict="PENDING", execution_status="ERROR",
                       counts=dict(expected=39, passed=31, failed=0, unknown=8))
    rows[17001]["request"] = {**row["request"], "candidate_sha256": "4"*64}
    return dict(task_id="synthetic", progress={}, generated_at="2026-12-12T00:00:00Z", attempts=rows,
                state={}, agent_runs=[], deliveries=[],
                findings=[dict(attempt_id=rows[101]["attempt_id"], code="ATTEMPT_VERDICT_MISMATCH",
                               file="result.json", zh="两份结果不一致。", en="The verdicts disagree.")])


class ReportSizeTests(unittest.TestCase):
    def test_a_contract_change_without_approval_in_its_file_is_visible_before_passes(self):
        report = history()
        rows = report["attempts"]
        rows[:] = [dict(rows[0], attempt_id=r["attempt_id"]) for r in rows]
        for row in rows[10000:]:
            row["request"] = {**row["request"], "contract_sha256": "5"*64}
        report["findings"] = [dict(code="REVISION_APPROVAL_UNAVAILABLE", file="revision-records/0002.json",
                                   en="The contract changed to revision 2. Its revision file does not show a verifiable approval.")]
        for lang, expected, group, false_claim in (
            ("zh", "修订文件里没找到可用的授权记录", "第 1 至 10000", "未经授权"),
            ("en", "does not show a verifiable approval", "Checks 1–10000", "unauthorized"),
        ):
            text = render_reconciliation(report, lang, saved=True)
            self.assertLess(text.index(expected), text.index(group))
            self.assertNotIn(false_claim, text)
            self.assertIn("10001", text)
            self.assertIn("20000", text)

    def test_do_not_summarize_unfamiliar_data_or_drop_agent_questions(self):
        report = history()
        report["attempts"] = report["attempts"][:9]
        report["findings"] = []
        report["agent_runs"] = [dict(agent_id=f"run-{action}", action=action, event_action=action,
                                     process_status="COMPLETED") for action in ("ask", "blocked")]
        report["attempts"][4]["new_check"] = {"changed_permissions": True}
        for lang, ask, blocked in (("zh", "提出了问题", "无法继续"), ("en", "asked a question", "could not continue")):
            text = render_reconciliation(report, lang)
            for phrase in (ask, blocked, "run-ask", "run-blocked", '"changed_permissions": true'):
                self.assertIn(phrase, text)
            self.assertIn("第 5 次检查" if lang == "zh" else "Check 5 ·", text)

    def test_all_ten_exceptions_can_be_found_among_twenty_thousand_runs(self):
        report = history()
        rows = report["attempts"]
        # Nine failed runs and one incomplete run. Include adjacent failures.
        rows[17001]["request"] = rows[0]["request"]
        exceptions = {102, 103, 800, 1001, 2500, 4000, 5200, 10001, 18000, 20000}
        for i in exceptions - {102, 10001}:
            rows[i-1].update(source_verdict="FAIL", received_verdict="FAIL",
                             counts=dict(expected=39, passed=38, failed=1, unknown=0))
        groups = list(_matching_passes(rows, False, report["findings"]))
        self.assertEqual([i for start, end, _ in groups for i in range(start, end+1)], list(range(1, 20001)))
        self.assertEqual({i for i, end, _ in groups if i == end}, exceptions)
        for lang in ("zh", "en"):
            text = render_reconciliation(report, lang)
            self.assertIn("19990", text)
            self.assertIn("20000", text)
            for i in exceptions:
                self.assertIn(f"第 {i} 次检查" if lang == "zh" else f"Check {i} ·", text)
            self.assertIn("--details", text)

    def test_summary_keeps_conflicts_missing_checks_and_version_changes(self):
        report = history()
        for lang in ("zh", "en"):
            full = render_reconciliation(report, lang, details=True)
            brief = render_reconciliation(report, lang)
            self.assertLess(len(brief), len(full) // 10)
            self.assertEqual(full.count("  attempts/"), 20000)
            for number in ("102", "10001", "17002", "20000"):
                self.assertIn(number, brief)
            self.assertIn("FAIL", brief)
            self.assertIn("PENDING", brief)
            self.assertIn("程序版本有变化" if lang == "zh" else "program version", brief)
            self.assertIn("31 项通过" if lang == "zh" else "31 passed", brief)
            self.assertIn("8 项还无法判断" if lang == "zh" else "8 are unresolved", brief)
            self.assertIn(report["findings"][0][lang], brief)
        self.assertEqual(report, history())

    def test_diagnosis_and_missing_records_do_not_collapse(self):
        report = history()
        report["attempts"] = deepcopy(report["attempts"][:9])
        report["attempts"][2]["includes_diagnosis"] = True
        report["attempts"][3]["request"] = None
        report["attempts"][4]["issues"] = [{"code": "UNREADABLE_FILE"}]
        brief = render_reconciliation(report, "en")
        self.assertIn("Check 3 ·", brief)
        self.assertIn("diagnosis", brief)
        self.assertIn("Check 4 ·", brief)
        self.assertIn("Check 5 ·", brief)
        self.assertIn("Checks 6–9", brief)
