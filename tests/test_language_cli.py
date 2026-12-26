"""Run the public entry points, including with only the original packages available."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / "examples/tickets/profile.json"


class LanguageCLI(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def cli(self, module, *args, expected=0):
        # Simulate the redirected Windows terminal used by the build runner.
        env = dict(os.environ, PYTHONIOENCODING="cp1252", PYTHONPATH=str(ROOT / "src"))
        result = subprocess.run([sys.executable, "-B", "-m", module, *map(str, args)],
                                cwd=self.root, env=env, capture_output=True, timeout=60)
        self.assertEqual(result.returncode, expected, result.stdout[-500:] + result.stderr[-500:])
        return result.stdout.decode("utf-8")

    def test_ask_preview_and_confirm_never_run_a_checker(self):
        cli = "yanji_language"
        open_file, draft = self.root / "open.json", self.root / "chosen.json"
        text = self.cli(cli, "draft", "--profile", PROFILE, "--intent", "不能超卖", "--task", "book",
                        "--output", open_file, expected=2)
        self.assertIn("两个人都没订到", text)
        text = self.cli(cli, "answer", "--draft", open_file, "--answer", "winner=one", "--output", draft)
        self.assertIn("两个人都没订到 → 不符合", text)
        original = draft.read_bytes()
        value = json.loads(original)
        self.assertIn("Neither person", self.cli(cli, "show", "--draft", draft, "--lang", "en"))
        command = ["confirm", "--draft", draft, "--output", "agreed", "--digest"]
        self.cli(cli, *command, "0"*64, expected=1)
        self.assertFalse((self.root / "agreed").exists())
        self.cli(cli, *command, value["sha256"])
        self.assertEqual(draft.read_bytes(), original)
        self.assertEqual(set(p.name for p in self.root.iterdir()), {"agreed", "open.json", "chosen.json"})
        self.assertEqual(json.loads((self.root / "agreed/contract.json").read_bytes()), value["data"]["contract"])
        text = self.cli("yanji", "--store", "host", "init", "--human", "--task", "book",
                        "--workspace", PROFILE.parent / "broken", "--contract", "agreed/contract.json")
        self.assertIn("任务已登记", text)
        self.assertNotIn("无法确认", text)
        data = json.loads(self.cli("yanji", "--store", "host", "status", "--task", "book"))
        self.assertEqual(data["attempts"], [])
        self.assertIsNone(data["delivery_eligible"])
        self.assertEqual(data["eligibility"], "NOT_RECHECKED")
        self.assertIs(json.loads(self.cli("yanji", "--store", "host", "recheck", "--task", "book", expected=2))["delivery_eligible"], False)

    def test_core_runs_when_the_compiler_is_absent(self):
        for name in ("veritrail", "testlab", "yanji"):
            shutil.copytree(ROOT / "src" / name, self.root / name,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        code = """
import importlib.util, json, sys
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
assert importlib.util.find_spec("yanji_language") is None
from yanji.examples import demo
from yanji.reconcile import reconcile
from yanji import exchange
from yanji.__main__ import main
out = Path.cwd() / 'local'
demo(out)
report = reconcile(out/'host', 'demo', [out/'delivery'])
assert not report['findings'], report
assert [a['source_verdict'] for a in report['attempts']] == ['FAIL', 'PASS']
assert report['deliveries'][0]['readback'] == 'MATCH'
for row in report['attempts']:
    path = out/'host/demo/attempts'/row['attempt_id']
    assert exchange.load(path/'messages/verdict.json')['data']['verdict'] == row['source_verdict']
    assert main(['explain', '--attempt', str(path)]) == 0
assert main(['--store', str(out/'host'), 'reconcile', '--task', 'demo', '--human', '--lang', 'en']) == 0
"""
        result = subprocess.run([sys.executable, "-I", "-S", "-B", "-X", "utf8", "-c", code],
                                cwd=self.root, capture_output=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr[-1200:])
        self.assertIn("验收", result.stdout.decode("utf-8"))
        self.assertIn(b"Yanji", result.stdout)
