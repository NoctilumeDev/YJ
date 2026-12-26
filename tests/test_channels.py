"""Handoffs can disagree even if all outputs and all verdicts look plausible."""
from contextlib import redirect_stdout
from copy import deepcopy
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch

from yanji import channels as ch, exchange
from yanji.__main__ import main
from yanji.artifacts import tree_identity
from yanji.dossier import build_dossier
from yanji.workflow import Product


SCOPE = dict(task_id="task", object_id="object", version="1"*64,
             contract_sha256="2"*64, run_id="run")


def command(*args, code=0):
    stream = StringIO()
    with redirect_stdout(stream):
        result = main(list(map(str, args)))
    if result != code:
        raise AssertionError(stream.getvalue())
    return stream.getvalue()


class Handoffs(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "channels"

    def begin(self, transfers, **options):
        self.plan = ch.plan(**SCOPE, transfers=transfers, **options)
        self.pin = self.plan["sha256"]
        self.path = ch.record(self.root, self.plan)

    def save(self, slot, side, payload, *, scope=SCOPE, attachments=None, **kw):
        files = [{"path": k, "sha256": sha256(v).hexdigest()} for k, v in (attachments or {}).items()]
        msg = ch.endpoint(side, **scope, route=slot, plan_sha256=self.pin,
                          payload=payload, evidence=files, **kw)
        return ch.record(self.root, msg, attachments=attachments)

    def both(self, slot, payload):
        self.save(slot, "sent", payload)
        side = "available" if exchange.ROUTES[slot["channel"]][1] == "operator" else "received"
        return self.save(slot, side, deepcopy(payload))

    def review(self):
        return ch.review_channels(self.root, pins=[self.pin])

    def codes(self):
        return {issue["code"] for issue in self.review()["findings"]}

    def test_routes_do_not_create_votes_or_approvals(self):
        slots = [ch.transfer(k, k, call_id="call-"+k, delivery_id="d") for k in exchange.ROUTES]
        self.begin(slots)
        for slot in reversed(slots):
            self.both(slot, {"sample": slot["channel"]})
        before = tree_identity(self.root)
        report = self.review()
        self.assertEqual(report["findings"], [])
        self.assertEqual(len(report["records"]), 2 * len(slots) + 1)
        self.assertNotIn("delivery_eligible", report)
        for row in report["records"]:
            if row["side"] != "plan" and exchange.ROUTES[row["channel"]][1] == "operator":
                self.assertNotEqual(row["side"], "received")
        with self.assertRaises(ValueError):
            self.save(ch.transfer("bad", "agent_report"), "received", {"read": True})
        self.assertEqual(before, tree_identity(self.root))

    def test_input_flip_even_when_ends_and_display_values_agree(self):
        key = dict(check_id="size", case_id="round", call_id="once")
        observed = ch.transfer("o", "execution", **key)
        reported = ch.transfer("r", "checker_findings", **key)
        comparison = dict(observation_id="o", report_id="r", args=[1048575, True], expected="1.0 MiB")
        self.begin([observed, reported], comparisons=[comparison])
        value = {"args": [1048576, True], "value": "1.0 MiB"}
        self.both(observed, value)
        self.both(reported, dict(value, compared="1.0 MiB", passed=True))
        self.assertEqual(self.codes(), {"WRONG_INPUT"})
        before = tree_identity(self.root)
        for language, note in (("zh", "输入与要求不同"), ("en", "input changed")):
            text = command("channels", "--input", self.root, "--pin", self.pin, "--human", "--lang", language)
            for piece in (note, "1048575", "1048576"):
                self.assertIn(piece, text)
            raw = json.loads(command("channels", "--input", self.root, "--lang", language))
            self.assertNotIn("zh", raw["findings"][0])
            self.assertIn("no-independent-plan-digest", raw["limits"])
        self.assertEqual(before, tree_identity(self.root))

    def test_only_the_original_plan_can_require_just_a_value(self):
        key = dict(check_id="total", case_id="sum", call_id="once")
        source = ch.transfer("o", "execution", **key)
        checker = ch.transfer("r", "checker_findings", **key)
        value = dict(args=[20, 22], value=41)
        claim = dict(value, compared=41)
        question = dict(observation_id="o", report_id="r", args=value["args"], expected=42)
        with self.assertRaises(ValueError):
            ch.plan(**SCOPE, transfers=[source, checker], comparisons=[dict(question, report_mode="unknown")])
        self.begin([source, checker], comparisons=[dict(question, report_mode="value_only")])
        self.both(source, value)
        self.both(checker, value)
        report = self.review()
        self.assertEqual(report["findings"], [])
        self.assertNotIn("passed", report["comparisons"][0]["reported"][0])
        self.assertNotIn("compared", report["comparisons"][0]["reported"][0])
        required = dict(key, **question)
        actual = [dict(key, **value)]
        self.assertEqual(ch.compare_cases([required], actual, [dict(key, **claim, report_mode="value_only")]),
                         [dict(code="MISSING_FIELD", case_id="sum", field="reported.passed")])
        required["report_mode"] = "value_only"
        self.assertFalse(ch.compare_cases([required], actual, [dict(key, **value)]))
        self.assertEqual(ch.compare_cases([required], actual, [dict(key, **value, passed=True)]),
                         [dict(code="WRONG_COMPARISON", case_id="sum", field="reported.passed")])
        # Still check a judgment if supplied, and always check the value against the observation.
        self.assertEqual(ch.compare_cases([required], actual, [dict(key, **claim, passed=True)]),
                         [dict(code="WRONG_COMPARISON", case_id="sum", field="reported.passed")])
        self.assertEqual(ch.compare_cases([required], actual, [dict(key, args=value["args"], value=42, compared=42)]),
                         [dict(code="CHANGED_OUTPUT", case_id="sum", field="reported.value")])

    def test_embedded_identity_cannot_override_planned_run(self):
        slot = ch.transfer("result", "business_evidence")
        self.begin([slot])
        self.both(slot, {"value": 100, "run_id": "a different run"})
        self.assertEqual(self.codes(), {"WRONG_TARGET"})

    def test_nested_question_from_other_run(self):
        question = exchange.make("check_request", **SCOPE, data={
            "check_id": "a", "tools_sha256": "8"*64, "created_at": "2020-01-01T00:00:00Z"})
        t = ch.transfer("req", "check_request", check_id="a", required={"message": question})
        with self.assertRaises(ValueError):
            ch.plan(**{**SCOPE, "run_id": "second"}, transfers=[t])
        with self.assertRaises(ValueError):
            self.begin([t, dict(t, transfer_id="another")])

    def test_missing_extra_duplicate_changed_and_unreadable(self):
        a = ch.transfer("a", "verdict", delivery_id="D")
        b = ch.transfer("b", "agent_report")
        self.begin([a, b])
        self.save(a, "sent", {"verdict": "FAIL"})
        self.save(a, "received", {"verdict": "PASS"})
        self.assertEqual(self.codes(), {"DIFFERENT", "MISSING"})
        p = self.both(b, {"answer": "ok"})
        self.save(b, "sent", {"answer": "ok"})
        self.save(ch.transfer("extra", "agent_report"), "sent", {"answer": "ok"})
        self.save(a, "received", {"verdict": "FAIL"}, scope={**SCOPE, "version": "3"*64})
        self.assertEqual(self.codes(), {"DIFFERENT", "DUPLICATE", "UNEXPECTED", "WRONG_TARGET"})
        p.write_text(p.read_text().replace("ok", "no"))
        self.assertIn("INVALID_RECORD", self.codes())
        self.path.unlink()
        self.assertTrue({"MISSING_PLAN", "UNKNOWN_PLAN", "NO_PLAN"} <= self.codes())

    def test_attachments_have_separate_byte_checks(self):
        slot = ch.transfer("case", "original")
        self.begin([slot])
        self.save(slot, "sent", {}, attachments={"proof.bin": b"ok "})
        receiver = self.save(slot, "available", {}, attachments={"proof.bin": b"ok "})
        self.assertEqual(self.codes(), set())
        receiver.with_name("proof.bin").write_bytes(b"ok")
        self.assertEqual(self.codes(), {"ATTACHMENT"})
        with self.assertRaises(ValueError):
            self.save(slot, "sent", {}, attachments={"../outside": b"new"})

    def test_permission_at_action_time_and_separate_readback(self):
        a = ch.transfer("permit", "delivery_permission", delivery_id="D")
        b = ch.transfer("actual", "delivery", delivery_id="D")
        c = ch.transfer("seen", "readback", delivery_id="D")
        self.begin([a,b,c], actions=[dict(permission_id="permit", action_id="actual")],
                   links=[dict(from_id="actual", from_field="digest", to_id="seen", to_field="digest")])
        target = dict(authorization_id="g", action="export", target="test")
        self.both(a, dict(target, decision="allow", valid_from="2026-01-01T10:00:00Z",
                          revoked_at="2026-01-01T10:02:00Z", expires_at="2026-01-01T11:00:00Z"))
        self.both(b, dict(target, acted_at="2026-01-01T10:03:00Z", digest="a"))
        self.both(c, {"digest": "b"})
        self.assertEqual(self.codes(), {"AUTHORIZATION", "LINK"})

    def test_reference_and_output_are_separate(self):
        required = [dict(case_id=k, call_id=k, args=k, expected=100) for k in "ab"]
        seen = [dict(case_id=k, call_id=k, args=k, value=100) for k in "ab"]
        reported = [dict(s, compared=100, passed=True) for s in seen]
        self.assertFalse(ch.compare_cases(required, list(reversed(seen)), reported))
        reported[1]["call_id"] = "a"
        self.assertEqual({e["code"] for e in ch.compare_cases(required, seen, reported)},
                         {"WRONG_SOURCE", "REUSED_CALL"})
        self.assertEqual({e["code"] for e in ch.compare_cases(required, [], reported)},
                         {"CLAIM_DIFFERS", "MISSING", "REUSED_CALL"})
        self.assertTrue(ch.compare_cases([], [], []))

    def test_only_exact_values_are_interchangeable(self):
        wanted = [dict(case_id="a", args=False, expected="ok")]
        actual = [dict(case_id="a", call_id="c", args=0, value="ok ")]
        claim = [dict(actual[0], compared="ok", passed=1)]
        issues = ch.compare_cases(wanted, actual, claim)
        self.assertEqual({e["code"] for e in issues}, {"WRONG_INPUT", "CHANGED_COMPARISON", "WRONG_COMPARISON"})
        self.assertEqual({e["code"] for e in ch.compare_cases(wanted, actual, [])}, {"WRONG_INPUT","MISSING"})

    def test_inventory_is_independent_and_counts_repeated_ids(self):
        ids = [f"c{n:02}" for n in range(1, 11)]
        for route in exchange.ROUTES:
            original = [route + "/" + k for k in ids]
            eight = original[:8]
            row = ch.compare_inventory(original, eight, eight, list(reversed(eight)))
            for side in ("planned", "sent", "received"):
                self.assertEqual(row["missing"][side], original[8:])
            equal_size = original[:-1] + original[:1]
            row = ch.compare_inventory(original, equal_size, equal_size, equal_size)
            self.assertEqual(row["missing"]["planned"], [original[-1]])
            self.assertEqual(row["duplicates"]["sent"], [original[0]])
            self.assertFalse(ch.compare_inventory([], [], [], [])["unknown"])
            self.assertEqual(ch.compare_inventory(None, [], [], [])["unknown"], ["required"])
            self.assertEqual(ch.compare_inventory(ids, None, [], [])["unknown"], ["planned"])
            self.assertEqual(ch.compare_inventory(equal_size, [], [], [])["unknown"], ["required"])

    def test_plan_is_fixed_before_any_reports(self):
        slot = ch.transfer("same", "tool_request", call_id="id")
        with self.assertRaises(ValueError):
            self.begin([slot, slot])
        with self.assertRaises(ValueError):
            self.begin([ch.transfer("missing", "delivery")])
        self.begin([slot])
        self.assertEqual(len(self.review()["findings"]), 2)
        self.both(slot, {"value": True})
        self.assertFalse(self.codes())
        self.assertEqual({i["code"] for i in ch.review_channels(self.root, pins=["b"*64])["findings"]},
                         {"MISSING_PLAN", "OTHER_PLAN"})


class LiveHandoffs(TestCase):
    def test_real_process_separate_records_and_silent_peer(self):
        from runpy import run_path
        from yanji.reconcile import reconcile
        example = run_path(str(Path(__file__).resolve().parents[1] / "scripts/try_channels.py"))
        for mode, verdict, codes in (("replaced", "PASS", ["DIFFERENT"]), ("silent", "FAIL", ["MISSING"]*2),
                                     ("unchanged", "FAIL", [])):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp).resolve()
                product = example["create"](root, mode)
                directory = root / "channels"
                result = product.verify(mode, channels=directory)
                self.assertEqual(result["m_verdict"], verdict)
                pin = result["channel_capture"]["plan_sha256"]
                before = tree_identity(root)
                review = ch.review_channels(directory, pins=[pin])
                self.assertEqual(sorted(i["code"] for i in review["findings"]), codes)
                plan, = (r for r in review["records"] if r["side"] == "plan")
                slots = {x["channel"]: x["transfer_id"] for x in plan["transfers"]}
                self.assertEqual(len(slots), len(plan["transfers"]))
                for channel in ("requirements", "check_request", "checker_findings",
                                "verdict_report", "original"):
                    transfer = slots[channel]
                    self.assertEqual(sum(x["transfer_id"] == transfer for x in plan["transfers"]), 1)
                    rows = [r for r in review["records"] if r.get("transfer_id") == transfer and r["side"] != "plan"]
                    sides = ["sent", "available" if transfer in ("original", "verdict_report") else "received"]
                    if mode == "silent" and channel in ("check_request", "checker_findings"):
                        sides.remove("received" if transfer.startswith("check_request") else "sent")
                    self.assertCountEqual([r["side"] for r in rows], sides)
                    for r in rows:
                        self.assertEqual(r["run_id"], result["request"]["attempt_id"])
                        self.assertEqual(r["plan_sha256"], pin)
                self.assertEqual(len(review["records"]), 1 + sum(
                    1 if mode == "silent" and c in ("check_request", "checker_findings") else 2
                    for c in slots))
                self.assertNotIn("delivery_eligible", review)
                default = reconcile(product.root, mode)
                self.assertEqual(default["attempts"][0]["source_verdict"], verdict)
                def assert_routes(reviewed):
                    findings = reviewed["findings"]
                    actual = [(v["code"], v.get("transfer_id")) for v in findings
                              if v["code"].startswith("HANDOFF_")]
                    checks = slots["check_request"], slots["checker_findings"]
                    expected = []
                    if mode == "silent":
                        expected = [("HANDOFF_MISSING", k) for k in checks]
                        expected += [("HANDOFF_MISSING_RECEIVED", checks[0]),
                                     ("HANDOFF_MISSING_READ", checks[0]),
                                     ("HANDOFF_MISSING_SENT", checks[1])]
                    if mode == "replaced":
                        expected = [("HANDOFF_DIFFERENT", checks[1]),
                                    ("HANDOFF_ENDPOINT_MISMATCH", checks[1])]
                    self.assertCountEqual(actual, expected)
                    self.assertEqual(len(reviewed["findings"]) - len(actual),
                                     len(codes) if reviewed is report else 0)

                report = reconcile(product.root, mode, channels=directory, pins=[pin])
                assert_routes(default)
                assert_routes(report)
                self.assertEqual([i["code"] for i in report["findings"] if i["code"].startswith("CHANNEL_")],
                                 ["CHANNEL_" + c for c in codes])
                self.assertEqual(report["attempts"][0]["source_verdict"], verdict)
                self.assertEqual(report["deliveries"], [])
                coverage, = report["channels"]["contract_inventories"]
                self.assertEqual(coverage["required_checks"], ["total"])
                self.assertEqual(coverage["contract_file"], "contracts/0001.json")
                self.assertEqual(coverage["plan_sha256"], pin)
                if mode == "replaced":
                    for lang, text in (("zh", "发出 41，收到 42"), ("en", "Sent 41, received 42")):
                        body = command("--store", product.root, "reconcile", "--task", mode,
                                       "--channels", directory, "--pin", pin, "--human", "--lang", lang)
                        self.assertIn(text, body)
                        self.assertIn("PASS", body)
                    self.assertIn("CHANNEL_UNAVAILABLE", [i["code"] for i in
                                  reconcile(product.root, mode, channels=root / "absent")["findings"]])
                self.assertEqual(before, tree_identity(root))
                idx = build_dossier(product.root, root / "index", {mode: "sum"}, channels=directory, pins=[pin])
                self.assertEqual(len(idx["findings"]), len(codes))
                self.assertTrue(all("matched_run" in v for v in idx["channels"]["records"]))
                if mode == "unchanged":
                    from yanji.check_channels import check_inventories
                    task = product.root / mode
                    runs = {coverage["run_id"]}
                    inventory, gaps = check_inventories(task, mode, runs, [])
                    self.assertEqual(gaps[0]["code"], "UNCONFIRMED_PLAN")
                    self.assertEqual(inventory[0]["required_checks"], ["total"])
                    shortened = deepcopy(review["records"])
                    plan = next(row for row in shortened if row["side"] == "plan")
                    plan["transfers"] = [row for row in plan["transfers"] if row["channel"] != "checker_findings"]
                    _, gaps = check_inventories(task, mode, runs, shortened)
                    self.assertEqual([(f["code"], f["channel"], f["missing"]) for f in gaps],
                                     [("PLAN_SCOPE", "checker_findings", ["total"])])
                    (task / "contracts/0001.json").unlink()
                    inventory, gaps = check_inventories(task, mode, runs, review["records"])
                    self.assertEqual(gaps[0]["code"], "UNKNOWN_SCOPE")
                    self.assertIsNone(inventory[0]["required_checks"])
                if mode == "replaced":
                    for directory in (".", "M001/T001", "M001/T001/R001"):
                        page = (root / "index" / directory / "README.md").read_text(encoding="utf-8")
                        self.assertIn("Sent 41, received 42", page)
                    # Make the receiver journal agree with the checker. The
                    # independently retained verification copy still says 42.
                    pair = {r["side"]: directory_path for r in review["records"]
                            if r["channel"] == "checker_findings"
                            for directory_path in [root / "channels" / r["path"]]}
                    receiver = exchange.load(pair["received"])
                    receiver["data"]["payload"] = exchange.load(pair["sent"])["data"]["payload"]
                    from veritrail.canonical import sha256_json
                    del receiver["sha256"]
                    receiver["sha256"] = sha256_json(receiver)
                    pair["received"].write_text(json.dumps(receiver), encoding="utf-8")
                    self.assertFalse(ch.review_channels(root / "channels", pins=[pin])["findings"])
                    actual = reconcile(product.root, mode, channels=root / "channels", pins=[pin])
                    self.assertIn("CHANNEL_ATTEMPT_COPY", {i["code"] for i in actual["findings"]})
                    self.assertEqual(actual["attempts"][0]["source_verdict"], "PASS")

    def test_recording_failure_does_not_change_the_result(self):
        from runpy import run_path
        example = run_path(str(Path(__file__).resolve().parents[1] / "scripts/try_channels.py"))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            product = example["create"](root, "silent")
            with patch("yanji.channels.record", side_effect=OSError("unavailable")):
                result = product.verify("silent", channels=root / "channels")
            self.assertEqual(result["m_verdict"], "FAIL")
            self.assertIn("plan", result["channel_capture"]["missing"])
            with self.assertRaises(ValueError):
                product.verify("silent", channels=root / "candidate")
