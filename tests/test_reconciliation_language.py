"""Read saved and live reviews without turning a translation into evidence."""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from yanji import exchange, message_io
from yanji.examples import sample
from yanji.proof import _id
from yanji.reconcile import render_reconciliation
from yanji_language import down, up


def _review():
    issue = {"code": "DELIVERY_VERDICT_MISMATCH", "file": "received.json",
             "zh": "验迹给出 FAIL，交付系统收到的却是 PASS。",
             "en": "Yanji reported FAIL, but the delivery system received PASS."}
    return {"schema_version": "yanji-reconciliation/1", "task_id": "task",
            "generated_at": "2026-12-12T12:34:56Z", "progress": {}, "attempts": [], "agent_runs": [],
            "deliveries": [{"delivery_id": "delivery-1", "source_verdict": "FAIL", "received_verdict": "PASS",
                            "published": True, "status": "DELIVERED", "readback": "MATCH",
                            "issues": [issue], "destination": "用户指定目录"}],
            "findings": [{**issue, "delivery_id": "delivery-1", "file": "deliveries/delivery-1/received.json"}]}


class TechnicalReviewTests(unittest.TestCase):
    def test_only_system_descriptions_change(self):
        original = _review()
        for group in ("attempts", "agent_runs"):
            original[group].append({"issues": [deepcopy(original["findings"][0])],
                                    "other": {"zh": "保留原文", "en": "supplied text"}})
        saved = deepcopy(original)
        public = message_io.wrap_review(original)
        result = exchange.validate(public, event="reconciliation")["data"]["report"]
        self.assertEqual(original, saved)
        self.assertEqual(result, message_io.technical_review(original))
        self.assertEqual(result["findings"][0], {k: v for k, v in saved["findings"][0].items() if k != "zh"})
        for group in ("attempts", "agent_runs", "deliveries"):
            item = result[group][0]["issues"][0]
            self.assertNotIn("zh", item)
            self.assertEqual(item["en"], saved[group][0]["issues"][0]["en"])
        self.assertEqual(result["agent_runs"][0]["other"], saved["agent_runs"][0]["other"])
        self.assertEqual(result["deliveries"][0]["destination"], "用户指定目录")
        self.assertEqual(message_io.technical_review(result), result)

    def test_saved_public_message_preserves_the_actual_discrepancy(self):
        with TemporaryDirectory() as tmp:
            file = Path(tmp) / "review.json"
            exchange.save(file, message_io.wrap_review(_review()))
            before = file.read_bytes()
            self.assertNotIn('"zh"', before.decode("utf-8"))
            message = exchange.load(file)
            zh, en = (message_io.render(message, lang) for lang in ("zh", "en"))
            self.assertIn("验迹给出 FAIL，交付系统收到的却是 PASS。", zh)
            self.assertIn("程序已经导出", zh)
            self.assertIn("保存的对账报告", zh)
            self.assertNotIn("Yanji reported", zh)
            self.assertIn("Yanji reported FAIL, but the delivery system received PASS.", en)
            self.assertNotIn("验迹给出", en)
            self.assertIn("DELIVERY_VERDICT_MISMATCH", message_io.render(message, "zh", details=True))
            self.assertEqual(file.read_bytes(), before)

    def test_saved_native_text_is_preserved_and_new_wording_is_never_guessed(self):
        native = _review()
        native["findings"][0].update(zh="原来写下的说明。", en="A new kind of discrepancy.")
        self.assertIn("原来写下的说明。", render_reconciliation(native, "zh", saved=True))
        public = message_io.technical_review(native)
        self.assertIn("A new kind of discrepancy.", render_reconciliation(public, "zh", saved=True))
        self.assertIn("A new kind of discrepancy.", render_reconciliation(public, "en", saved=True))
        del native["findings"][0]["en"]
        with self.assertRaises(ValueError):
            message_io.wrap_review(native)

    def test_rehashed_public_report_cannot_drop_a_finding(self):
        native = _review()
        changed = message_io.wrap_review({**native, "findings": []})
        with patch.object(up, "reconcile", return_value=native), patch.object(
                message_io, "wrap_review", return_value=changed), self.assertRaises(up.ReportError) as error:
            up.render(Path("."), "task", "not-read", {}, {}, "zh")
        self.assertIn(native["findings"][0]["zh"], str(error.exception))

    def test_two_languages_share_one_review_and_one_set_of_readings(self):
        # Use a simulated result to count every read, including a one-shot failure.
        with TemporaryDirectory() as tmp:
            store = Path(tmp)
            attempt = "attempt-0001-1234abcd"
            (store / "task/attempts" / attempt).mkdir(parents=True)
            contract = json.loads(Path(sample("ledger", store / "example")["contract"]).read_bytes())
            labels, facts, rules = {}, {}, []
            for item in contract["obligations"]:
                key = item["left"]["path"].split("/")[-1]
                labels["domain." + key] = {"label": {"zh": "检查 " + item["id"], "en": "Check " + item["id"]},
                                          "unit": {"zh": "", "en": ""}}
                facts[key] = True
                rules.append({"id": _id("obligation-", item["id"]), "status": "PASS",
                              "left": {"resolved": True, "value": True}, "right": {"resolved": True, "value": True}})
            profile = {"schema_version": "yanji-language/1", "contract": contract, "fields": labels,
                       "phrases": {"zh": ["检查"], "en": ["Check"]}, "scope": {"zh": "模拟", "en": "Simulated"},
                       "questions": [], "scenarios": []}
            draft = down.compile_draft(profile, "检查", "task", {}, "zh")
            confirmation = down.confirm(draft, draft["sha256"])
            # An extra reading in the response does not add a new contract rule.
            observations = {"domain": {"facts": {**facts, "remaining_stock": 0},
                                       "fact_validity": {**facts, "remaining_stock": True},
                                       "execution_complete": True}}
            verdict = {"recorded_at": "2026-12-11T11:22:33Z", "version": "a" * 64, "data": {"rule_results": rules}}
            request = {"task_id": "task", "attempt_id": attempt, "candidate_sha256": verdict["version"],
                       "contract_sha256": draft["contract_sha256"]}
            native = _review()
            native["deliveries"].append(dict(native["deliveries"][0], delivery_id="delivery-2"))
            native["findings"].append(dict(native["findings"][0], delivery_id="delivery-2",
                                           file="deliveries/delivery-2/received.json"))
            native["state"] = {"latest_attempt": attempt}
            native["attempts"] = [{"attempt_id": attempt, "source_verdict": "PASS", "received_verdict": "PASS",
                                   "counts": {"expected": len(rules), "passed": len(rules), "failed": 0, "unknown": 0},
                                   "request": request, "issues": []}]
            with patch.object(up, "reconcile", return_value=native) as review, patch.object(
                    up, "_read_attempt", return_value=(observations, verdict)) as reads:
                both = up.render_both(store, "task", attempt, draft, confirmation, details=True)
            self.assertEqual(review.call_count, 1)
            self.assertEqual(reads.call_count, 1)
            for lang in ("zh", "en"):
                for piece in (native["generated_at"], attempt, verdict["recorded_at"], verdict["version"],
                              native["findings"][0][lang], "DELIVERY_VERDICT_MISMATCH"):
                    self.assertIn(piece, both[lang])
            self.assertIn(f"{len(rules)} 项通过", both["zh"])
            self.assertIn(f"{len(rules)} passed", both["en"])
            for report in both.values():
                self.assertNotIn("remaining_stock", report)
                for check in contract["obligations"]:
                    self.assertEqual(report.count(f"[{check['id']}]"), 1)
            for lang, end, first, second in (("zh", "检查范围", "第 1 次交付", "第 2 次交付"),
                                             ("en", "Scope ·", "Delivery 1", "Delivery 2")):
                headline = both[lang].split(end)[0]
                self.assertIn(first, headline)
                self.assertIn(second, headline)
                self.assertEqual(headline.count(native["findings"][0][lang]), 2)

            with patch.object(up, "reconcile", return_value=native), patch.object(
                    up, "_read_attempt", side_effect=[OSError("missing record"), (observations, verdict)]) as reads:
                failed = up.render_both(store, "task", attempt, draft, confirmation)
            self.assertEqual(reads.call_count, 1)
            self.assertIn("暂时不能确认具体读数", failed["zh"])
            self.assertIn("can't confirm the readings", failed["en"])
            for lang in ("zh", "en"):
                self.assertIn(native["findings"][0][lang], failed[lang])
                self.assertNotIn(verdict["version"], failed[lang])
