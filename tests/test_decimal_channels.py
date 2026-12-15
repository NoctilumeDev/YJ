"""Read and compare decimal handoffs, then check the messages and the files readers get."""
from contextlib import redirect_stdout
from decimal import Decimal, localcontext
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from veritrail.canonical import sha256_json as v1_digest
from yanji import channels as ch, exchange, json_values, message_io
from yanji.__main__ import main
from yanji.artifacts import tree_identity
from yanji.contract import ContractError, validate_contract
from yanji.dossier import build_dossier
from yanji.examples import sample
from yanji.reconcile import load_record, reconcile, render_reconciliation
from yanji.workflow import Product

EXACT = exchange.DECIMAL_PROTOCOL
A = Decimal("1.0")
B = Decimal("1.0000000000000001")
SCOPE = dict(task_id="demo", object_id="quantity", contract_sha256="a"*64, version="b"*64, run_id="r1")
ROUTE = ch.transfer("value", "business_evidence")


def cli(*args, code=0):
    stream = StringIO()
    with redirect_stdout(stream):
        actual = main(list(map(str, args)))
    if actual != code:
        raise AssertionError(stream.getvalue())
    return stream.getvalue()


def read(text):
    return json.loads(text, parse_float=Decimal)


class DecimalChannels(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.wire = self.root / "wire"

    def handoff(self, left, right, *, scope=SCOPE, profile=EXACT, receive=None):
        plan = ch.plan(**scope, transfers=[ROUTE], protocol=profile)
        ch.record(self.wire, plan)
        for side, value, protocol in [("sent", left, profile), ("received", right, receive or profile)]:
            msg = ch.endpoint(side, **scope, plan_sha256=plan["sha256"], route=ROUTE,
                              payload={"测/~": {"value": value}}, protocol=protocol)
            path = ch.record(self.wire, msg)
            self.assertEqual(exchange.load(path), msg)
        return plan["sha256"], path

    def test_number_profile_is_bound_to_the_plan_and_each_endpoint(self):
        for i, profiles in enumerate(((EXACT, exchange.PROTOCOL), (exchange.PROTOCOL, EXACT))):
            self.wire = self.root / str(i)
            pin, _ = self.handoff(7, 7, profile=profiles[0], receive=profiles[1])
            issues = ch.review_channels(self.wire, pins=[pin])["findings"]
            self.assertCountEqual([row["code"] for row in issues], ["WRONG_PROFILE", "MISSING"])
            self.assertTrue(all(row["side"] == "received" for row in issues))

    def test_lost_v1_precision_points_to_a_file_not_a_trusted_claim(self):
        pin, path = self.handoff(1.0, 1.0, profile=exchange.PROTOCOL)
        orig = path.read_text(encoding="utf8")
        path.write_text(orig.replace('"value": 1.0', '"value": '+str(B)), encoding="utf8")
        before = tree_identity(self.wire)
        report = ch.review_channels(self.wire, pins=[pin])
        self.assertCountEqual([r["code"] for r in report["findings"]], ["PRECISION_LOSS", "MISSING"])
        gap, = (r for r in report["findings"] if r["code"] == "PRECISION_LOSS")
        self.assertEqual(gap["file"], path.relative_to(self.wire).as_posix())
        self.assertIsNone(gap["task_id"])
        self.assertEqual(gap["file_sha256"], sha256(path.read_bytes()).hexdigest())
        self.assertEqual(gap["field"], "/data/payload/测~1~0/value")
        self.assertEqual(load_record(path)["data"]["payload"]["测/~"]["value"], B)
        self.assertEqual(before, tree_identity(self.wire))

    def test_canonical_bytes_are_reproducible_without_the_product(self):
        values = [Decimal("1.00"), B, Decimal("-0.00"), Decimal("1e-400"), Decimal("1E+16")]
        kwargs = dict(channel="business_evidence", transfer_id="id", check_id=None, case_id=None,
                      call_id=None, delivery_id=None, plan_sha256="f"*64)
        msg = exchange.make("channel_sent", **SCOPE, protocol=EXACT, recorded_at="2026-01-01T00:00:00Z",
                            data=dict(kwargs, payload={"值": values, "keep": "1e-400"}))
        # Build the independent byte string with only the numbers supplied as JSON tokens.
        body = {key: v for key, v in msg.items() if key != "sha256"}
        body["data"] = dict(kwargs, payload={"值": [], "keep": "1e-400"})
        raw = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        raw = raw.replace('"值":[]', '"值":[1.0,1.0000000000000001,-0.0,1e-400,1e+16]')
        self.assertEqual(sha256(raw.encode()).hexdigest(), msg["sha256"])
        path = self.root / "saved.json"
        with localcontext() as c:
            c.prec = 2
            exchange.save(path, msg)
            original = path.read_text(encoding="utf8")
            self.assertEqual(read(original), msg)
            path.write_text(original.replace(str(B), str(B)+"00"), encoding="utf8")
            self.assertEqual(exchange.load(path), msg)
            path.write_text(original.replace(str(B), "1.0"), encoding="utf8")
            with self.assertRaisesRegex(ValueError, "digest"):
                exchange.load(path)

    def test_the_profile_cannot_issue_a_verdict_or_change_the_contract(self):
        schema = exchange.schema(EXACT)
        self.assertEqual(schema["properties"]["schema_version"]["const"], EXACT)
        self.assertEqual({r["properties"]["event"]["const"] for r in schema["oneOf"]},
                         {"channel_plan", "channel_received", "channel_sent", "channel_available", "reconciliation"})
        self.assertEqual(exchange.schema()["title"], "yanji-message/1")
        with self.assertRaises(ValueError):
            exchange.make("verdict", **SCOPE, protocol=EXACT,
                          data=dict(verdict="PASS", execution_status="COMPLETED", rule_results=[]))
        cfg = sample("ledger", self.root / "files")
        for number in (1.0, A, B):
            contract = json.loads(Path(cfg["contract"]).read_bytes())
            contract["obligations"][0]["right"] = number
            with self.assertRaises(ContractError):
                validate_contract(contract)
        with self.assertRaises(ValueError):
            ch.endpoint("sent", **SCOPE, route=ROUTE, plan_sha256="e"*64, protocol=EXACT,
                        payload={"bad": [float(B)]})
        with self.assertRaises(json_values.PrecisionLoss):
            ch.endpoint("sent", **SCOPE, route=ROUTE, plan_sha256="e"*64, payload={"bad": B})

    def test_equivalent_spellings_types_and_absence(self):
        cases = [(A, Decimal("1.000"), False), (A, 1, True), (A, True, True), (A, "1.0", True),
                 (A, None, True), (A, B, True), (B, Decimal("10000000000000001e-16"), False),
                 (Decimal("0.0"), Decimal("1e-400"), True), (Decimal("-0"), Decimal("0"), True)]
        for i, (sent, received, different) in enumerate(cases):
            with self.subTest(sent=sent, received=received):
                self.wire = self.root / str(i)
                pin, _ = self.handoff(sent, received)
                gaps = ch.review_channels(self.wire, pins=[pin])["findings"]
                self.assertEqual([r["code"] for r in gaps], ["DIFFERENT"] if different else [])
                if different:
                    self.assertEqual(gaps[0]["changes"][0]["field"], "/测~1~0/value")

    def test_contract_inputs_outputs_links_and_comparisons(self):
        key = dict(check_id="q", case_id="one", call_id="call")
        slots = [ch.transfer("o", "business_evidence", **key, required={"value": A}),
                 ch.transfer("r", "checker_findings", **key)]
        rule = dict(observation_id="o", report_id="r", args=[A], expected=B)
        link = dict(from_id="o", from_field="value", to_id="r", to_field="value")
        plan = ch.plan(**SCOPE, protocol=EXACT, transfers=slots, links=[link], comparisons=[rule])
        ch.record(self.wire, plan)
        payloads = [dict(args=[B], value=B), dict(args=[B], value=A, compared=B, passed=False)]
        for slot, payload in zip(slots, payloads):
            for side in ("sent", "received"):
                msg = ch.endpoint(side, **SCOPE, protocol=EXACT, route=slot,
                                  plan_sha256=plan["sha256"], payload=payload)
                ch.record(self.wire, msg)
        report = ch.review_channels(self.wire, pins=[plan["sha256"]])
        self.assertCountEqual([r["code"] for r in report["findings"]],
                              ["WRONG_CONTENT", "WRONG_CONTENT", "LINK", "WRONG_INPUT",
                               "CHANGED_OUTPUT", "CHANGED_COMPARISON", "WRONG_COMPARISON"])

    def test_decimal_difference_survives_cli_reconciliation_message_and_dossier(self):
        spec = sample("ledger", self.root / "demo")
        product = Product(self.root / "store")
        contract = json.loads(Path(spec["contract"]).read_bytes())
        product.create("demo", contract, Path(spec["workspace"]))
        self.assertEqual(product.verify("demo")["m_verdict"], "FAIL")
        run, = (product.root / "demo/attempts").iterdir()
        request = load_record(run / "request.json")
        scope = dict(task_id="demo", object_id=contract["id"], run_id=run.name,
                     version=request["candidate_sha256"], contract_sha256=request["contract_sha256"])
        pin, path = self.handoff(A, B, scope=scope)
        before = tree_identity(product.root), tree_identity(self.wire)
        report = reconcile(product.root, "demo", channels=self.wire, pins=[pin])
        self.assertEqual(report["attempts"][0]["source_verdict"], "FAIL")
        self.assertFalse(report["deliveries"])
        self.assertEqual([r["code"] for r in report["findings"]], ["CHANNEL_DIFFERENT"])
        exchange.validate(message_io.wrap_review(report))
        channel = ["channels", "--input", self.wire, "--pin", pin]
        cmd = ["--store", product.root, "reconcile", "--task", "demo", "--channels", self.wire, "--pin", pin]
        message = cli(*cmd, "--message")
        saved = self.root / "review.json"
        saved.write_text(message, encoding="utf8")
        self.assertEqual(exchange.load(saved)["schema_version"], EXACT)
        self.assertEqual(read(cli("message", "--input", path))["data"]["payload"]["测/~"]["value"], B)
        public = read(message)["data"]["report"]
        records = [read(cli(*channel)), read(cli(*cmd)), public]
        for lang in ("zh", "en"):
            out = self.root / lang
            build_dossier(product.root, out, {"demo": "test"}, channels=self.wire, pins=[pin], lang=lang)
            records.append(read((out / "index.json").read_text(encoding="utf8")))
            for text in (cli(*channel, "--lang", lang, "--human"), render_reconciliation(report, lang),
                         cli("message", "--input", saved, "--human", "--lang", lang),
                         (out / "README.md").read_text(encoding="utf8")):
                self.assertIn(str(B), text)
        for item in records:
            change, = item["findings"][0]["changes"]
            self.assertIs(type(change["sent"]), Decimal)
            self.assertEqual((change["sent"], change["received"]), (A, B))
        self.assertEqual(before, (tree_identity(product.root), tree_identity(self.wire)))

    def test_unverified_record_is_reachable_without_being_admitted(self):
        spec = sample("ledger", self.root / "demo")
        product = Product(self.root / "store")
        product.create("demo", json.loads(Path(spec["contract"]).read_bytes()), Path(spec["workspace"]))
        pin, path = self.handoff(1.0, 1.0, profile=exchange.PROTOCOL)
        raw = path.read_bytes().replace(b'"value": 1.0', b'"value": 1.0000000000000001')
        path.write_bytes(raw)
        for lang in ("zh", "en"):
            out = self.root / lang
            build_dossier(product.root, out, {"demo": "test"}, channels=self.wire, pins=[pin], lang=lang,
                          review=True)
            data = json.loads((out / "index.json").read_bytes())
            unverified, = data["channels"]["unverified"]
            review = json.loads((out / "review.json").read_bytes())
            entry, = [r for r in review["nodes"][0]["records"] if r["name"] == unverified["name"]]
            self.assertEqual(entry["roles"], {"channels": "unverified"})
            self.assertEqual(entry["field"], unverified["field"])
            self.assertNotIn("task_id", entry)
            self.assertEqual(review["files"][entry["file"]]["sha256"], sha256(raw).hexdigest())
            self.assertEqual((out / unverified["path"]).resolve(), path)
            self.assertEqual(unverified["sha256"], sha256(raw).hexdigest())
            self.assertNotIn("task_id", unverified)
            self.assertNotIn("matched_run", unverified)
            self.assertNotIn(unverified["name"], {ref["name"] for ref in data["channels"]["records"]})
            self.assertIn(unverified["field"], (out / "handoffs/README.md").read_text(encoding="utf8"))
        self.assertEqual(path.read_bytes(), raw)

    def test_two_fact_comparison_cannot_pass_on_a_rounded_command_reply(self):
        # No decimal literal in the contract, and no message or channel adapter.
        pack = self.root / "reader"
        candidate = self.root / "candidate"
        pack.mkdir()
        candidate.mkdir()
        (candidate / "pair.json").write_bytes(b'{"a":1.0,"b":1.0000000000000001}')
        (pack / "read.py").write_text(
            "from pathlib import Path\nimport sys\n"
            "pair = (Path(sys.argv[1]) / 'pair.json').read_bytes()\n"
            "Path(sys.argv[2]).write_bytes(b'{\"facts\":{\"present\":true,\"pair\":' + pair + "
            "b'},\"fact_validity\":{\"present\":true,\"pair\":true},\"raw_evidence\":[],\"execution_complete\":true}')\n",
            encoding="utf8")
        adapter = dict(kind="command", pack=str(pack), timeout_seconds=20,
                       argv=["{python}", "-I", "-B", "{pack}/read.py", "{candidate}", "{response}"])

        def fact(key):
            return dict(check="meter", path="/facts/" + key)

        contract = dict(schema_version=1, id="measure", version=1, goal="Compare the pair.",
                        scope="Both readings must agree exactly.", assumptions=[], exclusions=[],
                        controls=[], open_questions=[], artifact={"entrypoint": "pair.json"},
                        checks=[dict(id="meter", adapter=adapter)],
                        obligations=[dict(id="read", kind="closure", statement="The pair was read.",
                                          left=fact("present"), operator="eq", right=True),
                                     dict(id="same", kind="invariant", statement="Both readings are equal.",
                                          left=fact("pair/a"), operator="eq", right=fact("pair/b"))])
        product = Product(self.root / "store")
        product.create("measure", contract, candidate)
        result = product.verify("measure")
        self.assertEqual(result["m_verdict"], "PENDING")
        self.assertFalse(result["delivery_eligible"])
        run, = (product.root / "measure/attempts").iterdir()
        raw = run / "checks/meter/response.json"
        self.assertEqual(read(raw.read_bytes())["facts"]["pair"]["b"], B)
        before = tree_identity(product.root)
        review = reconcile(product.root, "measure")
        gap, = review["findings"]
        self.assertEqual(gap["code"], "ATTEMPT_PRECISION_LOSS")
        self.assertEqual(gap["field"], "/facts/pair/b")
        self.assertEqual(product.root / "measure" / gap["file"], raw)
        self.assertEqual(before, tree_identity(product.root))

    def test_frozen_v1_no_decimal_does_not_use_the_new_profile(self):
        example = Path(__file__).resolve().parents[1] / "examples/messages/observation.json"
        observation = exchange.load(example)
        self.assertEqual(observation["sha256"],
                         v1_digest({k: v for k, v in observation.items() if k != "sha256"}))
        self.assertEqual(observation["schema_version"], exchange.PROTOCOL)
        self.assertEqual(json_values.dumps(observation, indent=2),
                         json.dumps(observation, ensure_ascii=False, indent=2, allow_nan=False))
