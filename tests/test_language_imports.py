"""Fresh-process checks of the downward/upward compiler dependency boundary."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / "examples/tickets/profile.json"
BOOTSTRAP = """
import importlib.abc
from pathlib import Path
import sys
sys.path.insert(0, str(Path(sys.argv[1]) / "src"))

class UnavailableReconciliation(importlib.abc.MetaPathFinder):
    def __init__(self):
        self.attempts = []

    def find_spec(self, fullname, path=None, target=None):
        if fullname == "yanji.reconcile":
            self.attempts.append(fullname)
            raise ModuleNotFoundError("reconciliation is unavailable", name=fullname)

blocker = UnavailableReconciliation()
"""


class LanguageImportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def process(self, code, *args, blocked=True, expected=0):
        setup = BOOTSTRAP + ("sys.meta_path.insert(0, blocker)\n" if blocked else "")
        result = subprocess.run(
            [sys.executable, "-I", "-S", "-B", "-X", "utf8", "-c", setup + code,
             str(ROOT), *map(str, args)], cwd=self.root, capture_output=True,
            text=True, encoding="utf-8", timeout=120)
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return result

    def cli(self, *args, expected=0):
        return self.process("""
import runpy
sys.argv = ["yanji-language", *sys.argv[2:]]
try:
    runpy.run_module("yanji_language", run_name="__main__")
finally:
    assert not blocker.attempts, blocker.attempts
    assert "yanji_language.up" not in sys.modules
""", *args, expected=expected)

    def test_downward_public_api_does_not_load_reconciliation(self):
        self.process("""
from yanji_language import compile_draft, confirm, preview, read_profile, validate_draft
terms = read_profile(Path(sys.argv[2]))
draft = compile_draft(terms, "不能超卖", "book", {"winner": "one"}, "zh")
validate_draft(draft)
assert "Neither person" in preview(draft, "en")
confirmation = confirm(draft, draft["sha256"])
assert confirmation["data"]["decision"] == "confirm_draft"
try:
    confirm(draft, "0" * 64)
except ValueError as exc:
    assert str(exc).startswith("The draft changed"), exc
else:
    raise AssertionError("a wrong digest was accepted")
assert not blocker.attempts, blocker.attempts
assert "yanji_language.up" not in sys.modules
""", PROFILE)

    def test_cli_draft_answers_and_validation_in_both_languages(self):
        for lang, missing, invalid in (
                ("zh", "还有问题没回答", "摘要和这份草案对不上"),
                ("en", "Answer the open questions", "The digest does not match")):
            with self.subTest(language=lang):
                self.assertIn("report", self.cli("--lang", lang, "--help").stdout)
                open_file = self.root / (lang + "-open.json")
                draft = self.root / (lang + "-chosen.json")
                agreed = self.root / (lang + "-agreed")
                self.cli("draft", "--lang", lang, "--profile", PROFILE,
                         "--intent", "不能超卖", "--task", "book", "--record-handoffs",
                         "--output", open_file, expected=2)
                pending = json.loads(open_file.read_bytes())
                result = self.cli("confirm", "--lang", lang, "--draft", open_file,
                                  "--digest", pending["sha256"], "--output", agreed, expected=1)
                self.assertIn(missing, result.stderr)
                self.assertFalse(agreed.exists())
                self.cli("answer", "--lang", lang, "--draft", open_file,
                         "--answer", "winner=one", "--record-handoffs", "--output", draft)
                original = draft.read_bytes()
                value = json.loads(original)
                self.cli("show", "--lang", lang, "--draft", draft)
                result = self.cli("confirm", "--lang", lang, "--draft", draft,
                                  "--digest", "0" * 64, "--output", agreed, expected=1)
                self.assertIn(invalid, result.stderr)
                self.assertFalse(agreed.exists())
                self.cli("confirm", "--lang", lang, "--draft", draft,
                         "--digest", value["sha256"], "--output", agreed)
                self.assertEqual(draft.read_bytes(), original)
                self.assertEqual(json.loads((agreed / "contract.json").read_bytes()),
                                 value["data"]["contract"])

    def test_signed_draft_confirmation_and_controlled_flow_in_fresh_processes(self):
        # Prepare the source before starting independent signing and receiving processes.
        import test_product_workflow as fixtures
        from yanji import exchange
        from yanji_language.down import compile_draft

        fixture = fixtures.WorkflowTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        terms = {"schema_version": "yanji-language/1", "contract": fixture.contract,
                 "phrases": {"zh": ["核对加法"], "en": ["Check addition"]},
                 "scope": {"zh": "一次本地运算", "en": "One local calculation"},
                 "fields": {"native." + key: {"label": {"zh": zh, "en": en},
                                             "unit": {"zh": "", "en": ""}}
                            for key, zh, en in [("executed", "执行完成", "Execution complete"),
                                                ("value", "运算结果", "Result")]},
                 "questions": [], "scenarios": []}
        draft = compile_draft(terms, "Check addition", "task", {}, "en")
        exchange.save(fixture.root / "draft.json", draft)
        setup = """
from yanji import permissions
from yanji.record_io import load_record
from yanji.workflow import Product
root = Path(sys.argv[2]).resolve()
product = Product(root / "host")
workspace = root / "workspace"
key = root / "revision-operator.key"
confirmation = root / "confirmation.json"
"""
        self.process(setup + """
permissions.confirm(root / "draft.json", task_id="task", store=product.root,
                    workspace=workspace, key_path=key, output=confirmation)
assert not blocker.attempts, blocker.attempts
""", fixture.root)
        self.process(setup + """
draft = load_record(root / "draft.json", legacy=True)
product.create("task", draft["data"]["contract"], workspace,
               confirmation=confirmation, operator_key=key)
assert product.store.load("task")["control_authority"]
try:
    product.verify("task", operator_key=key)
except permissions.PermissionError:
    pass
else:
    raise AssertionError("draft confirmation granted execution permission")
permit = root / "verify.json"
permissions.issue(product.store, "task", "verify", key_path=key, output=permit)
assert product.verify("task", permission=permit, operator_key=key)["m_verdict"] == "PASS"
destination = root / "delivered"
permit = root / "deliver.json"
permissions.issue(product.store, "task", "deliver", key_path=key,
                  output=permit, destination=destination)
product.deliver("task", destination, permission=permit, operator_key=key)
assert (destination / "artifact/main.py").read_bytes() == (workspace / "main.py").read_bytes()
assert not blocker.attempts, blocker.attempts
assert "yanji_language.up" not in sys.modules
""", fixture.root)

    def test_upward_public_exports_keep_identity_and_report_error_handling(self):
        self.process("""
import contextlib
import io
import pickle
import yanji_language as language
assert "yanji_language.up" not in sys.modules
assert set(language.__all__) <= set(dir(language))
from yanji_language import ReportError, render, render_both
from yanji_language import up
assert render is up.render and render_both is up.render_both
assert ReportError is up.ReportError
assert isinstance(pickle.loads(pickle.dumps(ReportError("example"))), ReportError)

# Exercise the report command's real ReportError path, with an absent task store.
from yanji_language.__main__ import main, _publish
draft = language.compile_draft(language.read_profile(Path(sys.argv[2])),
                               "不能超卖", "book", {"winner": "one"}, "zh")
agreed = Path.cwd() / "agreed"
_publish(agreed, draft, language.confirm(draft, draft["sha256"]))
for lang in ("zh", "en"):
    try:
        render(Path.cwd() / "absent", "book", "attempt-0001", draft,
               language.confirm(draft, draft["sha256"]), lang)
    except ReportError as exc:
        expected = str(exc)
    else:
        raise AssertionError("missing records must raise ReportError")
    stderr = io.StringIO()
    with contextlib.redirect_stderr(stderr):
        result = main(["report", "--lang", lang, "--agreement", str(agreed),
                       "--store", str(Path.cwd() / "absent"), "--task", "book",
                       "--attempt", "attempt-0001"])
    assert result == 1
    assert stderr.getvalue() == expected + "\\n", stderr.getvalue()
""", PROFILE, blocked=False)


if __name__ == "__main__":
    unittest.main()
