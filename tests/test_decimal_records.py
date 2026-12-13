"""Numbers at a record boundary, independent of M's acceptance rules."""
from contextlib import redirect_stdout
from decimal import Decimal, localcontext
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from veritrail.canonical import sha256_json as legacy_digest
from yanji import channels, exchange, processes
from yanji.__main__ import main
from yanji.reconcile import load_record

SCOPE = dict(task_id="demo", object_id="amount", version="a"*64, contract_sha256="b"*64, run_id="run")
LONG = "1.0000000000000001"


class DecimalRecords(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def raw(self, token, path="test.json"):
        p = self.root / path
        p.write_bytes(token.encode("utf-8"))
        return p

    def test_first_read_and_comparison(self):
        cases = [("1.0", LONG, False), ("1.00", "1e0", True), ("1", "1.0", False),
                 ("1", "true", False), ("0", "false", False), ('"1"', "1", False),
                 ("0.0", "1e-400", False), ("-0.0", "0.0", False),
                 ("0.1", "0.10000000000000001", False), ("0.30", "3.00e-1", True),
                 ("1234567890123456789.0", "1234567890123456788.0", False)]
        with localcontext() as ctx:
            ctx.prec = 3
            for left, right, same in cases:
                with self.subTest(left=left, right=right):
                    a, b = [load_record(self.raw('{"nested":['+token+']}')) for token in (left, right)]
                    def row(value):
                        return dict(case_id="q", call_id="call", args=[], value=value)
                    plan = [dict(case_id="q", args=[], expected=a, report_mode="value_only")]
                    diffs = channels.compare_cases(plan, [row(a)], [row(b)])
                    self.assertEqual([i["code"] for i in diffs], [] if same else ["CHANGED_OUTPUT"])
                    self.assertEqual(channels.sha256_json(a) == channels.sha256_json(b), same)

    def test_read_output_still_contains_a_number(self):
        raw = '{"num":'+LONG+',"list":[1,1.0,null,true,"1.0"],"name":"水"}'
        file = self.raw(raw)
        obj = load_record(file)
        self.assertEqual(obj["num"], Decimal(LONG))
        stream = StringIO()
        with redirect_stdout(stream):
            code = main(["records", "--input", str(file)])
        self.assertEqual(code, 0)
        original = json.loads(stream.getvalue(), parse_float=Decimal)["original"]
        self.assertIs(type(original["num"]), Decimal)
        self.assertEqual(original["num"], Decimal(LONG))
        self.assertEqual([type(item) for item in original["list"]], [int, Decimal, type(None), bool, str])
        self.assertEqual(file.read_bytes(), raw.encode())

    def test_legacy_digest_cannot_justify_a_rounded_literal(self):
        route = channels.transfer("x", "business_evidence")
        msg = channels.endpoint("sent", **SCOPE, route=route, plan_sha256="f"*64, payload={"a/b~": [1.0]})
        self.assertEqual(msg["schema_version"], "yanji-message/1")
        self.assertEqual(msg["sha256"], legacy_digest({k: v for k, v in msg.items() if k != "sha256"}))
        text = json.dumps(msg)
        self.assertEqual(exchange.load(self.raw(text.replace("[1.0]", "[1e0]"))), msg)
        changed = text.replace("[1.0]", "["+LONG+"]")
        self.assertEqual(json.loads(changed), msg)  # What the old reader saw.
        file = self.raw(changed)
        with self.assertRaisesRegex(ValueError, "/data/payload/a~1b~0/0"):
            exchange.load(file)
        self.assertEqual(file.read_bytes(), changed.encode())

    def test_response_does_not_become_rounded_evidence(self):
        for value in (LONG, "1e-400", "1e999", "NaN", "Infinity", "-Infinity"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                processes.read_json_object(self.raw('{"facts":{"value":'+value+'}}'))
        self.assertEqual(processes.read_json_object(self.raw('{"facts":[1,0.1,1.00,1e0]}')),
                         {"facts": [1, 0.1, 1.0, 1.0]})

    def test_malformed_json_is_not_a_measurement(self):
        for value in ('[{"x":0,"x":1}]', '"\\ud800"', "1e999", "NaN", "Infinity", "-Infinity"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                load_record(self.raw(value))

    def test_content_not_spelling(self):
        left = self.raw('{"b":1.00000000000000010,"a":2}', 'a.json')
        right = self.raw('{ "a":2,"b":10000000000000001e-16 }', 'b.json')
        self.assertNotEqual(sha256(left.read_bytes()).digest(), sha256(right.read_bytes()).digest())
        self.assertEqual(channels.sha256_json(load_record(left)), channels.sha256_json(load_record(right)))
        expected = sha256(b'{"a":2,"b":1.0000000000000001}').hexdigest()
        self.assertEqual(channels.sha256_json(load_record(left)), expected)
