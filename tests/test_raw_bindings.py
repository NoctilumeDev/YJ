"""Controls for the host's independent comparison with a declared JSON attachment."""
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from yanji import exchange, raw_bindings
from yanji.contract import ContractError, validate_command_shape


class SourceChecks(unittest.TestCase):
    binding = dict(fact="answer", file="rows.json", pointer="/results", compare="multiset", row_key="/key")

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name).resolve()

    def assess(self, text, value, *, valid=True, binding=None, digest=None, retained=True):
        data = text.encode()
        (self.directory / "rows.json").write_bytes(data)
        reply = dict(facts={"answer": value, "other": 5}, fact_validity={"answer": valid, "other": True},
                     execution_complete=valid)
        files = [dict(path="rows.json", sha256=digest or sha256(data).hexdigest())] if retained else []
        result = raw_bindings.assess(self.directory, [binding or self.binding], files, reply)
        self.assertTrue(result["fact_validity"]["other"])
        self.assertEqual(reply["fact_validity"]["answer"], valid)
        return result

    def test_order_authority_types_null_absence_and_precision(self):
        text = '[{"key":"other","results":[1]},{"results":[1,1,true,null],"key":"answer"}]'
        values = [True, None, 1, 1]
        result = self.assess(text, values)
        self.assertTrue(result["execution_complete"])
        self.assertEqual(result["raw_checks"][0]["pointer"], "/1/results")
        self.assertFalse(self.assess(text, values, valid=False)["fact_validity"]["answer"])
        self.assertFalse(self.assess(text, values, binding=dict(self.binding, compare="exact"))["execution_complete"])
        for wrong in ([1, 1, True], [1, 1, 1, None], [1, True, True, None], [1, 1, "true", None]):
            self.assertEqual(self.assess(text, wrong)["raw_checks"][0]["status"], "different")
        scalar = dict(fact="answer", file="rows.json", pointer="/a~1b/~0", compare="exact")
        for token, claim, outcome in (("1.0000000000000001", 1, "different"), ("1.0", 1, "different"),
                                      ("null", None, "match"), ("false", 0, "different"),
                                      ("10000000000000001", 10000000000000000, "different"),
                                      ('{"a":1,"b":0}', {"b": 0, "a": 1}, "match")):
            result = self.assess('{"a/b":{"~":' + token + '}}', claim, binding=scalar)
            self.assertEqual(result["raw_checks"][0]["status"], outcome)

    def test_array_length_requires_an_explicit_count_and_preserves_repeats(self):
        binding = dict(fact="answer", file="rows.json", pointer="/rows", compare="array_length")
        for rows, count, status in (
            ('["x","x"]', 1, "different"), ('["x","x"]', 2, "match"), ("[null]", 1, "match"),
            ("[]", 0, "match"), ("null", 0, "expected_array"), ("{}", 0, "expected_array"),
            ('"x"', 1, "expected_array"), ("[0]", True, "expected_count"),
            ("[]", False, "expected_count"), ("[0]", "1", "expected_count"),
            ("[0]", 1.0, "expected_count"), ("[]", -1, "expected_count"),
        ):
            with self.subTest(rows=rows, count=count):
                result = self.assess('{"rows":' + rows + '}', count, binding=binding)
                self.assertEqual(result["raw_checks"][0]["status"], status)
                parsed = json.loads(rows)
                if isinstance(parsed, list):
                    self.assertEqual(result["raw_checks"][0]["source_length"], len(parsed))
                else:
                    self.assertNotIn("source_length", result["raw_checks"][0])
                self.assertEqual(result["fact_validity"]["answer"], status == "match")
                self.assertEqual(result["execution_complete"], status == "match")
        self.assertEqual(self.assess("{}", 0, binding=binding)["raw_checks"][0]["status"], "missing_field")

    def test_invalid_ambiguous_and_missing_are_not_empty(self):
        row = '{"key":"answer","results":[]}'
        self.assertTrue(self.assess("[" + row + "]", [])["execution_complete"])
        for source, status in (("[]", "missing_row"), ("{}", "invalid_rows"),
                               ("[" + row + "," + row + "]", "duplicate_row"),
                               ('[{"key":"answer"}]', "missing_field"),
                               ('[{"key":"answer","results":null}]', "expected_arrays"),
                               ('{"x":0,"x":1}', "unreadable"), ("broken", "unreadable")):
            result = self.assess(source, [])
            self.assertEqual(result["raw_checks"][0]["status"], status)
            self.assertFalse(result["execution_complete"] or result["fact_validity"]["answer"])
        for kw, status in [({"retained": False}, "missing_file"), ({"digest": "a" * 64}, "unreadable")]:
            self.assertEqual(self.assess("[" + row + "]", [], **kw)["raw_checks"][0]["status"], status)

    def test_only_declared_message_checks_can_select_sources(self):
        spec = dict(kind="command", argv=[], pack="/pack", timeout_seconds=10, raw_bindings=[self.binding])
        with self.assertRaises(ContractError):
            validate_command_shape(spec)
        spec["protocol"] = exchange.PROTOCOL
        validate_command_shape(spec)
        for invalid in ([], None, [self.binding] * 2, [dict(self.binding, file="../x.json")],
                        [dict(self.binding, file="c:/x.json")], [dict(self.binding, pointer="~2")],
                        [dict(self.binding, compare="unchecked")], [dict(self.binding, row_key="")],
                        [dict(self.binding, extra=True)]):
            with self.assertRaises(ContractError):
                validate_command_shape(dict(spec, raw_bindings=invalid))
