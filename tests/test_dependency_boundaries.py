"""Exercise optional failures in fresh interpreters and retained source copies."""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
BOOTSTRAP = """
import importlib.abc, json, sys
from pathlib import Path
source, blocked, root = Path(sys.argv[1]), json.loads(sys.argv[2]), Path(sys.argv[3])
import tempfile
tempfile.tempdir = str(root)
sys.path[:0] = [str(source / 'src'), str(source / 'tests')]
class Block(importlib.abc.MetaPathFinder):
    attempts = []
    def find_spec(self, fullname, path=None, target=None):
        if fullname in blocked:
            self.attempts.append(fullname)
            raise ModuleNotFoundError('unavailable ' + fullname, name=fullname)
blocker = Block()
sys.meta_path.insert(0, blocker)
"""


class DependencyBoundaries(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        if os.environ.get('YJ_RETAIN_TEST_EVIDENCE'):
            temporary._finalizer.detach()
        else:
            self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()

    def process(self, code, blocked=(), source=ROOT):
        result = subprocess.run([sys.executable, "-I", "-S", "-B", "-X", "utf8", "-c", BOOTSTRAP + code,
                                 str(source), json.dumps(blocked), str(self.root)],
                                capture_output=True, text=True, encoding="utf-8", timeout=180)
        if os.environ.get('YJ_RETAIN_TEST_EVIDENCE'):
            from uuid import uuid4
            (self.root/('probe-'+uuid4().hex+'.json')).write_text(json.dumps(dict(
                blocked=list(blocked), source=str(source), script=BOOTSTRAP+code,
                exit_code=result.returncode, stdout=result.stdout, stderr=result.stderr),ensure_ascii=False,indent=2),encoding='utf8')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_machine_cli_does_not_import_renderers(self):
        self.process("""
from contextlib import redirect_stdout
from io import StringIO
from yanji.__main__ import main
import test_product_workflow
f = test_product_workflow.WorkflowTests()
f.setUp()
try:
    f.create()
    for language in ('zh', 'en'):
        for option in ('--version', '--help'):
            with redirect_stdout(StringIO()):
                try:
                    main(['--lang', language, option])
                except SystemExit as exc:
                    assert exc.code == 0, exc
        with redirect_stdout(StringIO()) as out:
            code = main(['--store', str(f.product.root), 'status', '--task', 'task', '--lang', language])
        assert code == 0, out.getvalue()
        assert json.loads(out.getvalue())['task_id'] == 'task'
    assert blocker.attempts == [], blocker.attempts
finally:
    f.doCleanups()
""", ("yanji.human", "yanji.sample_text", "yanji.report_summary", "yanji.report_evidence", "yanji.reconciliation_text"))

    def test_saved_dossier_read_render_and_inbox_do_not_import_builder(self):
        import test_dossier_snapshot
        fixture = test_dossier_snapshot.SavedDossier()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        page = self.root / "editions" / ("a" * 32) / "index.html"
        page.parent.mkdir(parents=True)
        page.write_bytes(fixture.html)
        digest = sha256(fixture.html).hexdigest()
        (self.root / "current.json").write_text(json.dumps(dict(schema_version="yanji-inbox/1",
            store_key="b" * 64, edition="a" * 32, sha256=digest)), encoding="utf-8")
        self.process("""
from yanji.inspection.inbox import current
from yanji.inspection.page import render_snapshot
saved = current(root)
record = saved.record(node='attempt/t/r', file_id='f', sha256=saved.review['files']['f']['sha256'], pointer='/a~1b~0/1')
assert record['text']['items'] == '10000000000000001'
assert b'<html' in render_snapshot(saved.review, saved.previews, 'en', embedded=True)
assert blocker.attempts == [], blocker.attempts
""", ("yanji.reconcile", "yanji.dossier", "yanji.reconciliation_text", "yanji.channels"))
        self.assertEqual(page.read_bytes(), fixture.html)

    def test_original_verdict_is_readable_without_reconciliation_import(self):
        self.process("""
import test_language_up
from yanji_language.up import render_both
f = test_language_up.LanguageReportTests
f.setUpClass()
try:
    result = render_both(f.store, 'demo', f.attempt, f.draft, f.confirmation)
    assert '1 passed, 1 failed' in result['en'], result
    assert 'Whole-task reconciliation is unavailable' in result['en'], result
    assert '整项任务的对账未完成' in result['zh'], result
    assert 'ModuleNotFoundError' in result['en'], result
    assert blocker.attempts == ['yanji.reconcile'], blocker.attempts
finally:
    f.doClassCleanups()
""", ("yanji.reconcile",))

    def test_original_verdict_and_raw_review_survive_missing_formatter(self):
        self.process("""
import test_language_up
from yanji_language.up import render_both
f = test_language_up.LanguageReportTests
f.setUpClass()
try:
    texts = render_both(f.store, 'demo', f.attempt, f.draft, f.confirmation)
    assert '1 passed, 1 failed' in texts['en'], texts
    assert 'Full review record follows' in texts['en'], texts
    assert '完整对账记录如下' in texts['zh'], texts
    assert 'yanji-reconciliation/1' in texts['en'], texts
    assert 'Whole-task reconciliation is unavailable' not in texts['en'], texts
finally:
    f.doClassCleanups()
""", ("yanji.reconciliation_text",))

    def test_version_scope_preserves_core_and_frozen_checker_protection(self):
        isolated = self.root / "isolated"
        shutil.copytree(ROOT / "src", isolated / "src", ignore=shutil.ignore_patterns("__pycache__"))
        (isolated / "tests").mkdir()
        shutil.copyfile(ROOT / "tests/test_product_workflow.py", isolated / "tests/test_product_workflow.py")
        self.process("""
import test_product_workflow
from yanji import workflow
from yanji.store import read_json, write_json
from veritrail.canonical import sha256_json
f = test_product_workflow.WorkflowTests()
f.setUp()
try:
    f.create()
    result = f.product.verify('task')
    assert result['m_verdict'] == 'PASS', result
    selection_file = f.product._authority_file('task', 1)
    selection = read_json(selection_file)
    assert selection['identity']['schema_version'] == 2
    original = (f.attempt() / 'acceptance/acceptance-report.json').read_bytes()
    for name in ('dossier', 'reconcile', 'reconciliation_text', 'mcp', 'sample_text', 'human', 'report_summary', 'channels', 'handoffs'):
        path = source / 'src/yanji' / (name + '.py')
        before = path.read_bytes()
        try:
            path.write_bytes(before + b'\\n# read-side update\\n')
            f.product._selected('task')
            if name == 'dossier':
                f.product.deliver('task', f.root / 'export')
                assert (f.root / 'export/artifact/main.py').exists()
        finally:
            path.write_bytes(before)
    for name in ('proof', 'permissions', 'peer', 'raw_bindings', 'contract', 'workflow'):
        path = source / 'src/yanji' / (name + '.py')
        before = path.read_bytes()
        try:
            path.write_bytes(before + b'\\n# decisive update\\n')
            try:
                f.product._selected('task')
            except ValueError:
                pass
            else:
                raise AssertionError(name + ' was not protected')
        finally:
            path.write_bytes(before)
    path = Path(selection['authorities']['native']['pack']['root']) / 'observe.py'
    before = path.read_bytes()
    try:
        path.write_bytes(before + b'\\n# checker update\\n')
        assert f.product.status("task")["delivery_eligible"] is None
        assert f.product.recheck("task")["delivery_eligible"] is False
    finally:
        path.write_bytes(before)
    # Existing unversioned records retain their full-scope identity contract.
    legacy = workflow.identity(f.contract, selection['authorities'], schema_version=None)
    write_json(selection_file, dict(authorities=selection['authorities'], identity=legacy,
                                   sha256=sha256_json(legacy)), replace=True)
    f.product._selected('task')
    path = source / 'src/yanji/dossier.py'
    before = path.read_bytes()
    try:
        path.write_bytes(before + b'\\n# legacy scope remains frozen\\n')
        try:
            f.product._selected('task')
        except ValueError:
            pass
        else:
            raise AssertionError('legacy approval was silently narrowed')
    finally:
        path.write_bytes(before)
    assert (f.attempt() / 'acceptance/acceptance-report.json').read_bytes() == original
finally:
    f.doCleanups()
""", source=isolated)

    def test_receiver_journal_failures_do_not_remove_business_evidence(self):
        from runpy import run_path
        from yanji.reconcile import reconcile
        create = run_path(str(ROOT / "scripts/try_channels.py"))["create"]
        product = create(self.root, "unchanged")
        (self.root / "candidate/answer.txt").write_bytes(b"42")
        with patch("yanji.channels.record", side_effect=OSError("journal unavailable")):
            result = product.verify("unchanged", channels=self.root / "channels")
        self.assertEqual(result["m_verdict"], "PASS", result)
        self.assertIn("plan", result["channel_capture"]["missing"])
        report = reconcile(product.root, "unchanged", channels=self.root / "channels",
                           pins=[result["channel_capture"]["plan_sha256"]])
        self.assertTrue(report["findings"])
        from yanji.check_channels import checker_record
        from yanji import exchange
        attempt = product.root / "unchanged/attempts" / result["request"]["attempt_id"]
        request = exchange.load(attempt / "messages/request-total.json")
        for failure in (OSError("denied"), ValueError("damaged journal")):
            with patch("yanji.check_channels._checker_record", side_effect=failure):
                self.assertIsNone(checker_record(self.root, request))
        with self.assertRaises(ValueError):
            checker_record(self.root, {**request, "sha256": "0" * 64})

    def test_sample_checker_entries_do_not_depend_on_optional_modules(self):
        self.process("""
import io, os, runpy, shutil
from types import SimpleNamespace
from yanji import exchange
demo=runpy.run_path(str(source/'scripts/try_channels.py'))
product=demo['create'](root/'sum','unchanged')
(root/'sum/candidate/answer.txt').write_bytes(b'42')
result=product.verify('unchanged')
question=exchange.load(product.root/'unchanged/attempts'/result['request']['attempt_id']/'messages/request-total.json')
sys.stdin=SimpleNamespace(buffer=io.BytesIO(json.dumps(question).encode()))
demo['checker'](root/'sum/journal',root/'sum/candidate',root/'sum/reply.json','unchanged')
assert exchange.load(root/'sum/reply.json')['data']['facts']['answer']==42
pack=root/'ticket-pack'; shutil.copytree(source/'examples/tickets/checker',pack)
shutil.copyfile(source/'examples/tickets/loop_adapter.py',pack/'adapter.py')
work=root/'ticket-work'; work.mkdir(); os.chdir(work)
sys.argv=['adapter.py','check',str(source/'src')]
adapter=runpy.run_path(str(pack/'adapter.py'))
sys.stdin=SimpleNamespace(buffer=io.BytesIO(json.dumps(question).encode()))
adapter['check'](source/'examples/tickets/fixed',work/'reply.json',work/'journal','unchanged')
facts=exchange.load(work/'reply.json')['data']['facts']
assert facts['successful_orders']==1 and facts['completed'] is True, facts
assert 'yanji.check_channels' in blocker.attempts
assert 'yanji.dossier' not in blocker.attempts
assert 'yanji.reconcile' not in blocker.attempts
""", ('yanji.check_channels','yanji.dossier','yanji.reconcile'))
