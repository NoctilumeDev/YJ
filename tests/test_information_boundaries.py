"""A review must preserve who recorded what and what the contract actually says."""
import itertools
import json
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from yanji import channels as ch
from yanji.artifacts import tree_identity
from yanji.dossier import build_dossier
from yanji.examples import sample
from yanji.human import render_report
from yanji.reconcile import reconcile
from yanji.reconciliation_text import render_reconciliation
from yanji.workflow import Product


KEY = dict(check_id="amount", case_id="one", call_id="first")
REQUIRED = dict(KEY, args=[7], expected=7, report_mode="value_only")
BASE = dict(KEY, args=[7], value=7)


class SourceAttribution(TestCase):
    def test_only_the_missing_operands_are_named_once(self):
        for names in itertools.product((True, False), repeat=6):
            with self.subTest(keep=names):
                question = dict(REQUIRED)
                left, right = dict(BASE), dict(BASE)
                expected = []
                for i, (source, row, field) in enumerate([
                    ("required", question, "args"), ("required", question, "expected"),
                    ("observed", left, "args"), ("observed", left, "value"),
                    ("reported", right, "args"), ("reported", right, "value"),
                ]):
                    if not names[i]:
                        del row[field]
                        expected.append(dict(code="MISSING_FIELD", case_id="one", field=source + "." + field))
                self.assertCountEqual(ch.compare_cases([question], [left], [right]), expected)

    def test_presence_type_and_source_are_separate(self):
        for value in [None, False, 0, "", [], {}]:
            with self.subTest(value=value):
                left = dict(BASE, value=value)
                self.assertFalse(ch.compare_cases([REQUIRED], [left], [left]))
                issues = ch.compare_cases([REQUIRED], [left], [BASE])
                self.assertEqual([i["code"] for i in issues], ["CHANGED_OUTPUT"])
        left = dict(BASE, request_sha256="f" * 64)
        for a, b, who in [(BASE, left, "observed"), (left, BASE, "reported")]:
            self.assertEqual(ch.compare_cases([REQUIRED], [a], [b]),
                             [dict(code="MISSING_FIELD", field=who + ".request_sha256", case_id="one")])

    def test_independent_obligations_and_conflicting_claims(self):
        full = dict(REQUIRED)
        full.pop("report_mode")
        only_args = dict(KEY, args=[7])
        gaps = ch.compare_cases([full], [only_args], [only_args])
        self.assertCountEqual([i["field"] for i in gaps], ["observed.value", "reported.value",
                                                           "reported.compared", "reported.passed"])
        gaps = ch.compare_cases([full], [only_args], [dict(BASE, compared=8, passed=True)])
        self.assertCountEqual([i["code"] for i in gaps], ["MISSING_FIELD", "CHANGED_COMPARISON", "WRONG_COMPARISON"])
        for left, right, who in [([only_args], [], "observed"), ([], [only_args], "reported")]:
            gaps = ch.compare_cases([REQUIRED], left, right)
            self.assertCountEqual([i["code"] for i in gaps], ["MISSING", "MISSING_FIELD"])
            self.assertIn(who + ".value", [i["field"] for i in gaps])
        for missing in ([], [only_args, only_args]):
            issues = ch.compare_cases([REQUIRED], missing, [BASE])
            self.assertNotIn("MISSING_FIELD", [i["code"] for i in issues])

    def test_different_cases_and_same_value_do_not_share_a_gap(self):
        questions = [dict(REQUIRED, case_id=i, call_id=i) for i in ("a", "b")]
        left = [dict(BASE, case_id=i, call_id=i) for i in ("a", "b")]
        right = deepcopy(left)
        del left[0]["value"], right[1]["value"]
        issues = ch.compare_cases(questions, list(reversed(left)), right)
        self.assertCountEqual([(r["case_id"], r["field"]) for r in issues],
                              [("a", "observed.value"), ("b", "reported.value")])

    def test_endpoints_reconciliation_and_dossier_retain_the_same_references(self):
        # Add independent comparison records to a real, retained local run.
        # Their injection exercises review only, never the inputs to M.
        with TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            sample_files = sample("ledger", root / "example")
            product = Product(root / "store")
            contract = json.loads(Path(sample_files["contract"]).read_bytes())
            product.create("demo", contract, Path(sample_files["workspace"]))
            result = product.verify("demo")
            self.assertEqual(result["m_verdict"], "FAIL")
            run, = (product.root / "demo" / "attempts").iterdir()
            request = json.loads((run / "request.json").read_bytes())
            scope = dict(task_id="demo", object_id=contract["id"], run_id=run.name,
                         version=request["candidate_sha256"], contract_sha256=request["contract_sha256"])
            work = root / "handoffs"
            slots = [ch.transfer("raw", "business_evidence", **KEY),
                     ch.transfer("claim", "checker_findings", **KEY)]
            rule = dict(observation_id="raw", report_id="claim", args=[7], expected=7, report_mode="value_only")
            plan = ch.plan(**scope, transfers=slots, comparisons=[rule])
            ch.record(work, plan)
            pins = [plan["sha256"]]
            files = {}
            for slot in slots:
                for side in ("sent", "received"):
                    msg = ch.endpoint(side, **scope, route=slot, plan_sha256=pins[0], payload={"args": [7]})
                    path = ch.record(work, msg)
                    if side == "sent":
                        files[slot["transfer_id"]] = path.relative_to(work).as_posix()
            before = tree_identity(work), tree_identity(product.root)
            review = ch.review_channels(work, pins=pins)
            report = reconcile(product.root, "demo", channels=work, pins=pins)
            self.assertEqual(report["attempts"][0]["source_verdict"], "FAIL")
            self.assertFalse(report["deliveries"])
            expected = [("observed.value", "raw", "sent", "provider", files["raw"]),
                        ("reported.value", "claim", "sent", "checker", files["claim"])]

            def locations(rows, code):
                return [(r["field"], r["transfer_id"], r.get("side"), r.get("source"), r["file"])
                        for r in rows if r["code"] == code]

            self.assertCountEqual(locations(review["findings"], "MISSING_FIELD"), expected)
            self.assertCountEqual(locations(report["findings"], "CHANNEL_MISSING_FIELD"), expected)
            for lang in ("en", "zh"):
                out = root / lang
                index = build_dossier(product.root, out, {"demo": "test"}, channels=work, pins=pins, lang=lang)
                self.assertCountEqual(locations(index["findings"], "MISSING_FIELD"), expected)
                task, = index["modules"][0]["tasks"]
                attempt, = task["runs"]
                for folder in ("", task["directory"], attempt["directory"], "handoffs"):
                    text = (out / folder / "README.md").read_text(encoding="utf8")
                    for field, _, _, _, filename in expected:
                        self.assertIn(field, text)
                        self.assertIn(filename, text)
                for text in (ch.render_channels(review, lang), render_reconciliation(report, lang)):
                    for field, transfer, _, _, _ in expected:
                        self.assertIn(field, text)
                        self.assertIn(transfer, text)
            self.assertEqual(before, (tree_identity(work), tree_identity(product.root)))


class UnboundFacts(TestCase):
    def test_technical_names_do_not_supply_domain_claims(self):
        for key, value, forbidden in [
            ("balance", [7], ("账户余额", "account balance")),
            ("ordered", True, ("从小到大", "ascending order")),
            ("amount", 3, ("金额",)),
            ("replays", 2, ("请求送达总次数", "total request deliveries")),
        ]:
            path = "/facts/" + key
            rec = {"m_verdict": "FAIL", "facts": {key: value}, "ledger": [
                {"id": "r1", "status": "FAIL", "statement": "Original requirement",
                 "rule_result": {"operator": "eq", "left": {"path": path, "value": value},
                                 "right": {"kind": "LITERAL", "value": None}}}]}
            before = deepcopy(rec)
            for lang in ("en", "zh"):
                for details in (False, True):
                    with self.subTest(key=key, lang=lang, details=details):
                        body = render_report(rec, language=lang, details=details)
                        for word in forbidden:
                            self.assertNotIn(word, body)
                        self.assertIn(path, body)
                        self.assertIn("Original requirement", body)
                        self.assertIn("FAIL", body)
                        if key == "balance":
                            self.assertIn("[7]", body)
            self.assertEqual(before, rec)
