"""A small external checker supplies known readings, including an invalid number."""
from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from yanji.artifacts import tree_identity
from yanji.workflow import Product
from yanji_language.down import compile_draft, confirm
from yanji_language.up import ReportError, _summary, render


def _profile(pack):
    def operand(key):
        return {"check": "sensor", "path": "/facts/" + key}

    def rule(name, kind, operator, right):
        return {"id": name, "kind": kind, "statement": name, "left": operand(name),
                "operator": operator, "right": right}

    def field(zh, en, number=True):
        return {"label": {"zh": zh, "en": en}, "unit": {"zh": "升" if number else "", "en": "L" if number else ""}}

    contract = {"schema_version": 1, "id": "flow", "version": 1, "goal": "Check flow", "scope": "One sample",
                "assumptions": [], "exclusions": [], "controls": [], "open_questions": [],
                "artifact": {"entrypoint": "sample.txt"},
                "checks": [{"id": "sensor", "adapter": {"kind": "command", "pack": str(pack),
                            "argv": ["{python}", "-I", "-B", "{pack}/check.py", "{response}"],
                            "timeout_seconds": 20}}],
                "obligations": [rule("closed", "closure", "eq", False),
                                rule("volume", "invariant", "lte", operand("limit")),
                                rule("leak", "invariant", "eq", 0)]}
    return {"schema_version": "yanji-language/1", "contract": contract,
            "phrases": {"zh": ["检查流量"], "en": ["Check flow"]},
            "scope": {"zh": "一次模拟读数", "en": "One simulated reading"},
            "fields": {"sensor.limit": field("容量", "Capacity"), "sensor.volume": field("注水量", "Water added"),
                       "sensor.leak": field("漏水量", "Water lost"), "sensor.closed": field("阀门已关", "Valve closed", False)},
            "questions": [], "scenarios": []}


class LanguageReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        pack, workspace = root / "tool", root / "sample"
        pack.mkdir()
        workspace.mkdir()
        (workspace / "sample.txt").write_text("test", encoding="utf-8")
        payload = {"facts": {"volume": 5701, "limit": 4753, "closed": False, "leak": 998187712},
                   "fact_validity": {"volume": True, "limit": True, "closed": True, "leak": False},
                   "execution_complete": False, "raw_evidence": []}
        (pack / "check.py").write_text(
            "from pathlib import Path\nimport sys\n"
            f"Path(sys.argv[1]).write_text({json.dumps(payload)!r}, encoding='utf-8')\n", encoding="utf-8")
        cls.profile = _profile(pack)
        cls.draft = compile_draft(cls.profile, "Check flow", "demo", {}, "en")
        cls.confirmation = confirm(cls.draft, cls.draft["sha256"])
        cls.store = root / "host"
        product = Product(cls.store)
        product.create("demo", cls.draft["data"]["contract"], workspace)
        result = product.verify("demo")
        cls.attempt = result["request"]["attempt_id"]
        cls.version = result["request"]["candidate_sha256"]

    def test_facts_counts_and_missing_readings_are_the_same_in_both_languages(self):
        before = tree_identity(self.store)
        with patch("yanji.command_adapter.observe", side_effect=AssertionError("reran a checker")):
            zh, en = [render(self.store, "demo", self.attempt, self.draft, self.confirmation, lang, details=True)
                      for lang in ("zh", "en")]
        self.assertIn("1 项通过，1 项未通过，1 项还无法判断", zh)
        self.assertIn("1 passed, 1 failed", en)
        for text in (zh, en):
            self.assertIn("5701", text)
            self.assertIn("4753", text)
            self.assertNotIn("998187712", text)
            self.assertIn(self.version, text)
            self.assertIn(f"attempts/{self.attempt}/messages/findings-sensor.json", text)
            self.assertIn("acceptance/acceptance-report.json", text)
        self.assertIn("注水量 5701 升", zh)
        self.assertIn("容量", zh)
        self.assertIn("漏水量", zh)
        self.assertIn("否", zh)
        self.assertNotIn("Water added", zh)
        self.assertIn("Water added", en)
        self.assertIn("Capacity", en)
        self.assertIn("Water lost", en)
        self.assertIn("Valve closed — no", en)
        self.assertNotIn("注水量", en)
        self.assertEqual(tree_identity(self.store), before)

    def test_mismatched_confirmation_keeps_task_review_visible(self):
        other = compile_draft(self.profile, "Check flow", "other", {}, "en")
        with self.assertRaises(ReportError) as error:
            render(self.store, "demo", self.attempt, self.draft, confirm(other, other["sha256"]), "en")
        self.assertIn("FAIL", str(error.exception))
        self.assertNotIn("Water added", str(error.exception))

    def test_focus_keeps_other_failures_unknowns_and_scope_visible(self):
        for lang, highlight, failed, unknown, outside in (
            ("zh", "你关注的检查", "注水量", "漏水量", "不在这份合同"),
            ("en", "Your selection", "Water added", "Water lost", "does not list"),
        ):
            shown = render(self.store, "demo", self.attempt, self.draft, self.confirmation, lang,
                           focus=["closed", "unlisted"])
            for phrase in (highlight, failed, unknown, outside, "[closed]", "unlisted", "5701", "4753"):
                self.assertIn(phrase, shown)
            self.assertNotIn("998187712", shown)

    def test_wrong_attempt_does_not_default_to_latest(self):
        with self.assertRaises(ReportError):
            render(self.store, "demo", "../demo", self.draft, self.confirmation, "zh")

    def test_valid_confirmation_for_a_different_contract_does_not_apply(self):
        profile = deepcopy(self.profile)
        profile["contract"]["obligations"][1]["operator"] = "gte"
        changed = compile_draft(profile, "Check flow", "demo", {}, "en")
        with self.assertRaises(ReportError) as error:
            render(self.store, "demo", self.attempt, changed, confirm(changed, changed["sha256"]), "en")
        self.assertIn("different contract", str(error.exception))
        self.assertNotIn("Water added", str(error.exception))

    def test_replaced_program_withholds_readings(self):
        with tempfile.TemporaryDirectory() as temp:
            root = shutil.copytree(self.store, Path(temp) / "host")
            (root / "demo/attempts" / self.attempt / "candidate/sample.txt").write_bytes(b"changed")
            text = render(root, "demo", self.attempt, self.draft, self.confirmation, "zh", details=True)
        self.assertIn("ATTEMPT_CANDIDATE_MISMATCH", text)
        self.assertNotIn("注水量", text)

    def test_removed_message_withholds_values_but_keeps_the_failure(self):
        with tempfile.TemporaryDirectory() as temp:
            root = shutil.copytree(self.store, Path(temp) / "host")
            (root / "demo/attempts" / self.attempt / "messages/findings-sensor.json").unlink()
            text = render(root, "demo", self.attempt, self.draft, self.confirmation, "en", details=True)
        self.assertIn("ATTEMPT_MESSAGE_MISMATCH", text)
        self.assertIn("FAIL", text)
        self.assertNotIn("Water added", text)

    def test_unchecked_items_remain_in_the_denominator(self):
        counts = {"expected": 39, "passed": 31, "failed": 0, "unknown": 8}
        self.assertIn("39 项，31 项通过，0 项未通过，8 项还无法判断", _summary(counts, 39, "zh"))
        with self.assertRaises(ValueError):
            _summary({**counts, "expected": 31, "unknown": 0}, 39, "en")
