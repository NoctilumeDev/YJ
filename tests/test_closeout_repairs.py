"""Regressions for the five independently reproduced closeout defects."""
from pathlib import Path
import unittest
from unittest.mock import patch

import test_closeout_channels as fixtures
from yanji import exchange, handoffs, permissions, record_io, workflow
from yanji.artifacts import tree_identity
from yanji.reconcile import reconcile, save_report
from yanji.store import read_json, write_json


class Repairs(unittest.TestCase):
    def setUp(self):
        self.setup = fixtures.Channels()
        self.setup.evidence_label = self.id()
        self.setup.setUp()
        self.addCleanup(self.setup.doCleanups)
        self.setup.create()
        self.f = self.setup.f

    def test_F01_initial_plan_omission_is_found_from_contract(self):
        real = handoffs.Journal.begin
        def omit(cls, root, expected, identity, routes, **kwargs):
            routes = [(name, key) for name, key in routes
                      if name not in {'check_request', 'checker_findings'}]
            return real(root, expected, identity, routes, **kwargs)
        with patch.object(handoffs.Journal, 'begin', classmethod(omit)):
            result = self.setup.verify()
        self.assertEqual(result['m_verdict'], 'PASS')
        report = handoffs.review(result['handoffs']['expected'])
        self.assertIn('PLAN_OMISSION', {f['code'] for f in report['findings']})
        self.assertIn('HANDOFF_PLAN_OMISSION', {f['code'] for f in reconcile(self.f.product.root, 'task')['findings']})
        coverage = {r['id']: r for r in report['coverage']}
        self.assertEqual(coverage['C16']['applicability'], 'APPLICABLE')
        self.assertEqual(coverage['C17']['applicability'], 'APPLICABLE')

    def test_F02_adopted_payload_is_compared_to_real_M_operands(self):
        result = self.setup.verify()
        expected = result['handoffs']['expected']
        self.assertEqual(handoffs.review(expected)['findings'], [])
        before = tree_identity(self.f.attempt())
        journal = handoffs.Journal.open(expected)
        for path in (journal.root / 'uses').glob('*.json'):
            value = read_json(path)
            if value['stage'] == 'adopted' and value['transfer_id'] == 'checker_findings/native':
                value['payload']['observation']['facts']['value'] = 999
                write_json(path, value, replace=True)
                break
        else:
            self.fail('Missing actual adoption')
        self.assertEqual(tree_identity(self.f.attempt()), before)
        self.assertIn('ADOPTION_MISMATCH', {f['code'] for f in handoffs.review(expected)['findings']})
        self.assertIn('HANDOFF_ADOPTION_MISMATCH', {f['code'] for f in reconcile(self.f.product.root, 'task')['findings']})

    def test_F01_missing_independent_basis_is_unknown_not_clean(self):
        result = self.setup.verify()
        (self.f.attempt()/'selection.json').unlink()
        report = handoffs.review(result['handoffs']['expected'])
        self.assertEqual(report['scope'], 'UNKNOWN')
        self.assertIn('UNKNOWN_SCOPE', {f['code'] for f in report['findings']})

    def agent(self, marker, *, edit=False):
        f = self.f
        worker = f.root / 'reader-agent.py'
        package = str(Path(__file__).resolve().parents[1] / 'src')
        worker.write_text('import sys\nfrom pathlib import Path\n' + f'sys.path.insert(0,{package!r})\n' +
            'from yanji import peer\nrequest=peer.read_request(sys.stdin.buffer.read(),expected=sys.argv[3])\n' +
            "Path(sys.argv[2]).write_text((Path.cwd()/'main.py').read_text(),encoding='utf-8')\n" +
            ("(Path.cwd()/'arithmetic.py').write_text('def add(a,b): return a + b\\n',encoding='utf-8')\n" if edit else '') +
            "peer.write_reply(sys.argv[1],request," + ("{'action':'candidate'}" if edit else "{'action':'blocked','reason':'probe finished'}") +
            ',expected=sys.argv[3])\n', encoding='utf-8')
        return dict(protocol=exchange.PROTOCOL, argv=['{python}', '-I', '-B', str(worker), '{response}', str(marker), '{handoff_plan}'], timeout_seconds=10)

    def grant(self, operation):
        f = self.f
        permit = f.root / (operation + str(len(list(f.root.glob('*.json')))) + '.json')
        permissions.issue(f.product.store, 'task', operation, key_path=f.revision_key, output=permit)
        return permit

    def test_F03_changed_after_authorization_never_reaches_agent(self):
        f = self.f
        marker = f.root / 'read.txt'
        spec, permit = self.agent(marker), self.grant('agent_work')
        real = permissions.require
        def mutate(store, state, operation, **kwargs):
            value = real(store, state, operation, **kwargs)
            if operation == 'agent_work':
                (f.workspace / 'main.py').write_text('print(999)\n', encoding='utf-8')
            return value
        with patch('yanji.permissions.require', side_effect=mutate):
            with self.assertRaisesRegex(ValueError, 'Candidate changed'):
                f.product.run_agent('task', spec, 1, work_permission=permit, operator_key=f.revision_key)
        self.assertFalse(marker.exists())
        self.assertFalse(list((f.product.store.task_dir('task')/'agent-runs').glob('*/process/process.json')))

    def test_F03_normal_exact_agent_repairs_then_verifies_and_delivers(self):
        f = self.f
        f.repair(broken=True)
        check = f.root / 'check.json'
        permissions.issue(f.product.store, 'task', 'verify', key_path=f.revision_key,
                          output=check, version_scope='task_workspace')
        result = f.product.run_agent('task', self.agent(f.root/'read.txt', edit=True), 1,
            work_permission=self.grant('agent_work'), check_permission=check, operator_key=f.revision_key)
        self.assertEqual(result['stop_reason'], 'VERIFIED', result)
        target = f.root / 'export'
        permit = f.root / 'deliver.json'
        permissions.issue(f.product.store, 'task', 'deliver', key_path=f.revision_key, output=permit, destination=target)
        f.product.deliver('task', target, permission=permit, operator_key=f.revision_key)
        self.assertEqual((target/'artifact/arithmetic.py').read_text(), 'def add(a,b): return a + b\n')
        self.assertEqual(reconcile(f.product.root, 'task', [target])['findings'], [])

    def test_F03_later_source_edit_is_not_the_started_Agent_input(self):
        from yanji import processes
        f = self.f
        marker = f.root/'read.txt'
        spec, permit = self.agent(marker), self.grant('agent_work')
        original = (f.workspace/'main.py').read_text()
        real = processes.run
        def mutate(*args, **kwargs):
            (f.workspace/'main.py').write_text('print(999)\n',encoding='utf-8')
            return real(*args, **kwargs)
        with patch('yanji.agents.processes.run', side_effect=mutate):
            with self.assertRaisesRegex(ValueError, 'Candidate changed outside'):
                f.product.run_agent('task',spec,1,work_permission=permit,operator_key=f.revision_key)
        self.assertEqual(marker.read_text(), original)
        self.assertEqual((f.workspace/'main.py').read_text(), 'print(999)\n')
        self.assertEqual(f.product.store.load('task')['attempts'], [])

    def test_F03_publication_failure_restores_original_workspace(self):
        f = self.f
        f.repair(broken=True)
        initial = tree_identity(f.workspace)
        permit = self.grant('agent_work')
        with patch('yanji.agents.publish_staged_directory', side_effect=OSError('publication failed')):
            with self.assertRaises(OSError):
                f.product.run_agent('task',self.agent(f.root/'read.txt',edit=True),1,
                                   work_permission=permit,operator_key=f.revision_key)
        self.assertEqual(tree_identity(f.workspace), initial)
        receipt, = (f.product.store.task_dir('task')/'agent-runs').glob('*/workspace-publication.json')
        record = read_json(receipt)
        self.assertEqual(record['status'], 'NOT_APPLIED')
        self.assertTrue(Path(record['staging']).is_dir())

    def test_F04_failed_formal_publication_is_not_available(self):
        self.setup.verify()
        # Match save_report's canonical path, including Windows short-name aliases.
        output = (self.f.root / 'failed-report').resolve()
        real = record_io.write_record
        def fail(path, value):
            if Path(path) == output/'reconciliation.json':
                raise OSError('report write unavailable')
            return real(path, value)
        with patch('yanji.record_io.write_record', side_effect=fail):
            with self.assertRaises(OSError):
                save_report(self.f.product.root, 'task', output)
        self.assertFalse((output/'reconciliation.json').exists())
        report = handoffs.review(output/'expected.json')
        row = next(r for r in report['stages'] if r['channel']=='differences')
        self.assertEqual(row['available'], 'MISSING')
        self.assertIn('MISSING_AVAILABLE', {f['code'] for f in report['findings']})
        self.assertTrue((output/'publication-error.json').is_file())

    def test_F04_successful_report_links_actual_published_files(self):
        self.setup.verify()
        output = self.f.root/'published-report'
        save_report(self.f.product.root, 'task', output)
        report = handoffs.review(output/'expected.json')
        self.assertEqual(report['findings'], [])
        originals = [Path(o['path']).name for ref in report['references'] for o in ref['originals']]
        self.assertIn('reconciliation.json', originals)
        (output/'reconciliation.json').unlink()
        self.assertTrue(handoffs.review(output/'expected.json')['findings'])

    def test_F04_partial_translation_does_not_claim_complete_publication(self):
        self.setup.verify()
        output = (self.f.root/'partial-report').resolve()
        real = Path.write_text
        def fail(path, *args, **kwargs):
            if path == output/'en.md':
                raise OSError('English report write unavailable')
            return real(path,*args,**kwargs)
        with patch.object(Path, 'write_text', fail):
            with self.assertRaises(OSError):
                save_report(self.f.product.root,'task',output)
        self.assertTrue((output/'reconciliation.json').is_file())
        self.assertTrue((output/'zh.md').is_file())
        report = handoffs.review(output/'expected.json')
        self.assertEqual(report['stages'][0]['available'], 'MISSING')

    def test_F05_optional_reference_failure_keeps_M_and_delivery(self):
        f = self.f
        real = handoffs.reference
        def fail(path):
            if 'attempts' in Path(path).parts and Path(path).name == 'contract.json':
                raise OSError('optional reference unavailable')
            return real(path)
        with patch('yanji.handoffs.reference', side_effect=fail):
            result = self.setup.verify()
        self.assertEqual(result['m_verdict'], 'PASS')
        self.assertTrue(result['delivery_eligible'])
        self.assertTrue(result['handoffs']['missing'])
        self.assertTrue(reconcile(f.product.root,'task')['findings'])
        target = f.root/'export'
        permit = f.root/'deliver.json'
        permissions.issue(f.product.store,'task','deliver',key_path=f.revision_key,output=permit,destination=target)
        f.product.deliver('task',target,permission=permit,operator_key=f.revision_key)
        self.assertTrue((target/'artifact/main.py').is_file())


if __name__ == '__main__':
    unittest.main()
