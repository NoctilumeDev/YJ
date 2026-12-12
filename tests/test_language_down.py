"""Test request matching and contract previews with local queue rules."""

from copy import deepcopy
import unittest

from veritrail.canonical import sha256_json
from yanji import exchange
from yanji_language.down import compile_draft, confirm, preview, validate_draft


def _profile():
    def term(zh, en, count=True):
        return {"label": {"zh": zh, "en": en},
                "unit": {"zh": "项" if count else "", "en": "jobs" if count else ""}}

    def operand(key):
        return {"check": "queue", "path": "/facts/" + key}

    def rule(key, kind, op, right):
        return {"id": key, "statement": key, "kind": kind, "left": operand(key),
                "operator": op, "right": right}

    base = {"schema_version": 1, "id": "job-queue", "version": 1, "goal": "Keep the queue within capacity",
            "scope": "One local queue", "assumptions": [], "exclusions": [], "controls": [], "open_questions": [],
            "artifact": {"entrypoint": "enqueue.py"},
            "checks": [{"id": "queue", "adapter": {"kind": "command", "pack": "/example",
                        "argv": ["{python}", "{pack}/check.py"], "timeout_seconds": 30}}],
            "obligations": [rule("completed", "closure", "eq", True),
                            rule("queued", "invariant", "lte", operand("capacity"))]}
    options = [{"id": "yes", "label": {"zh": "要", "en": "Yes"},
                "obligations": [rule("started", "invariant", "gte", 1)]},
               {"id": "no", "label": {"zh": "不用", "en": "No"},
                "obligations": [rule("started", "invariant", "gte", 0)]}]
    return {"schema_version": "yanji-language/1", "contract": base,
            "phrases": {"zh": ["检查队列"], "en": ["Check the queue"]},
            "scope": {"zh": "本机的一个队列", "en": "One local queue"},
            "fields": {"queue.completed": term("收到结果", "Result received", False),
                       "queue.queued": term("排队任务", "Queued jobs"),
                       "queue.capacity": term("容量", "Capacity"),
                       "queue.started": term("已开始的任务", "Jobs started")},
            "questions": [{"id": "start", "prompt": {"zh": "必须立即开始吗？", "en": "Must a job start immediately?"},
                           "options": options}],
            "scenarios": [{"label": {"zh": "没有任务开始", "en": "No jobs started"},
                           "facts": {"queue.completed": True, "queue.queued": 1,
                                     "queue.capacity": 2, "queue.started": 0}}]}


def _reseal(draft):
    draft["contract_sha256"] = sha256_json(draft["data"]["contract"])
    draft["sha256"] = sha256_json({k: v for k, v in draft.items() if k != "sha256"})
    exchange.validate(draft, event="draft")


class DraftTests(unittest.TestCase):
    def setUp(self):
        self.profile = _profile()

    def draft(self, answers, intent="检查队列", lang="zh"):
        return compile_draft(self.profile, intent, "demo", answers, lang)

    def test_match_either_language_keep_original_and_snapshot_answers(self):
        intent = "  CHECK   the Queue "
        answers = {"start": "yes"}
        draft = self.draft(answers, intent)
        answers.clear()
        self.assertEqual(len(self.profile["contract"]["obligations"]), 2)
        self.profile["contract"]["goal"] = "Unexpected change"
        validate_draft(draft)
        self.assertEqual(draft["data"]["intent"], intent)
        self.assertEqual(draft["data"]["context"]["answers"], {"start": "yes"})
        self.assertEqual(draft["data"]["contract"]["goal"], "Keep the queue within capacity")
        self.assertIn(intent, preview(draft, "en"))

    def test_unrecognized_or_extended_request_needs_clarification(self):
        for intent in ("检查队列并删除任务", "Do not check the queue", "Check the queue?"):
            with self.subTest(intent=intent):
                draft = self.draft({}, intent)
                self.assertEqual(draft["missing"], ["intent"])
                self.assertTrue(draft["data"]["contract"]["open_questions"])
                self.assertIn("What do you want to check?", preview(draft, "en"))
                self.assertNotIn("--answer", preview(draft, "zh"))
                with self.assertRaises(ValueError):
                    confirm(draft, draft["sha256"])
                with self.assertRaises(ValueError):
                    self.draft({"start": "yes"}, intent)

    def test_ask_for_missing_choice_and_reject_wrong_answers(self):
        pending = self.draft({})
        self.assertEqual(pending["missing"], ["start"])
        self.assertEqual(pending["data"]["contract"]["open_questions"], ["Must a job start immediately?"])
        self.assertIn("必须立即开始吗？", preview(pending, "zh"))
        self.assertIn("--answer start=no", preview(pending, "en"))
        self.assertNotIn("符合全部要求", preview(pending, "zh"))
        with self.assertRaises(ValueError):
            confirm(pending, pending["sha256"])
        for answers in ({"another": "yes"}, {"start": "yes "}, {"start": True}, []):
            with self.subTest(answers=answers), self.assertRaises(ValueError):
                self.draft(answers)

    def test_preview_uses_actual_rules_even_if_labels_suggest_another_result(self):
        self.profile["questions"][0]["options"][0]["label"]["en"] = "No requirement to start"
        strict = self.draft({"start": "yes"})
        relaxed = self.draft({"start": "no"})
        self.assertIn("没有任务开始 → 不符合第3项", preview(strict, "zh"))
        self.assertIn("没有任务开始 → 符合全部要求", preview(relaxed, "zh"))
        self.assertIn("Jobs started ≥ 1", preview(strict, "en"))
        self.assertIn("No jobs started → Does not meet rule 3", preview(strict, "en"))
        self.assertIn("No jobs started → Meets all requirements", preview(relaxed, "en"))
        self.assertIn("0 项，1 项", preview(strict, "zh", details=True))
        self.assertNotIn("0 项，1 项", preview(strict, "zh"))

    def test_missing_measurement_keeps_failed_rules_visible(self):
        facts = self.profile["scenarios"][0]["facts"]
        del facts["queue.started"]
        facts["queue.queued"] = 3
        facts["queue.completed"] = 1  # M distinguishes 1 from true.
        draft = self.draft({"start": "yes"})
        self.assertIn("不符合第1、2项，第3项还无法判断", preview(draft, "zh"))
        self.assertIn("Cannot assess rule 3", preview(draft, "en"))
        facts["queue.started"] = True
        self.assertIn("Cannot compare these types", preview(self.draft({"start": "no"}), "en", True))

    def test_no_extra_questions_or_execution_permission(self):
        self.profile["questions"] = []
        draft = self.draft({})
        reply = confirm(draft, draft["sha256"])
        exchange.validate(reply, parent=draft, event="confirmation")
        self.assertEqual(reply["data"], {"decision": "confirm_draft"})
        self.assertFalse(draft["missing"])
        self.assertIn("不授权执行或交付", preview(draft, "zh"))

    def test_confirmation_binds_the_whole_draft_not_just_the_contract(self):
        old = self.draft({"start": "yes"})
        new = self.draft({"start": "yes"})
        self.assertEqual(new["contract_sha256"], old["contract_sha256"])
        self.assertNotEqual(new["run_id"], old["run_id"])
        for digest in (old["sha256"], new["contract_sha256"], new["sha256"][:8], None):
            with self.subTest(digest=digest), self.assertRaises(ValueError):
                confirm(new, digest)

    def test_rehashed_rule_or_answer_changes_still_fail(self):
        draft = self.draft({"start": "yes"})
        for edit in ("rule", "type", "answer", "missing"):
            with self.subTest(edit=edit):
                changed = deepcopy(draft)
                data = changed["data"]
                if edit == "rule":
                    data["contract"]["obligations"].pop()
                elif edit == "type":
                    data["contract"]["obligations"][0]["right"] = 1
                elif edit == "answer":
                    data["context"]["answers"]["start"] = "no"
                else:
                    changed["missing"].append("start")
                _reseal(changed)
                with self.assertRaises(ValueError):
                    validate_draft(changed)
                with self.assertRaises(ValueError):
                    preview(changed, "zh")
                with self.assertRaises(ValueError):
                    confirm(changed, changed["sha256"])
