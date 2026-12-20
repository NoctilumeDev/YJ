"""Remaining frozen scenarios: mutations of real records, not new business rules."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import test_closeout_channels as fixtures
from yanji import channels, exchange, handoffs, permissions, revision
from yanji.artifacts import tree_identity
from yanji.dossier import build_dossier
from yanji.inspection import page
from yanji.inspection.snapshot import Snapshot
from yanji.reconcile import reconcile, save_report
from yanji.store import read_json
from yanji.record_io import write_record as write_json


class Failures(unittest.TestCase):
    def setUp(self):
        self.setup = fixtures.Channels()
        self.setup.evidence_label = self.id()
        self.setup.setUp()
        self.addCleanup(self.setup.doCleanups)
        self.f = self.setup.f

    def grant(self, operation="verify", **kw):
        path = self.f.root / (operation + str(len(list(self.f.root.glob('*.json')))) + '.json')
        permissions.issue(self.f.product.store, 'task', operation, key_path=self.f.revision_key, output=path, **kw)
        return path

    def test_T05_real_endpoint_wrong_coordinates_replay_duplicate_and_extra(self):
        self.setup.create()
        actual = self.setup.verify()
        journal = handoffs.Journal.open(actual['handoffs']['expected'])
        source = next(exchange.load(p) for p in (journal.root/'wire').glob('*/*/record.json')
                      if exchange.load(p)['event'] == 'channel_received'
                      and exchange.load(p)['data'].get('channel') == 'checker_findings')
        # Retain the good original and add separately identifiable wrong records.
        for field, wrong in [('task_id','other'), ('object_id','other-object'), ('run_id','old-round'),
                              ('contract_sha256','b'*64), ('version','c'*64)]:
            value = deepcopy(source)
            value[field] = wrong
            value['sha256'] = exchange._digest({k:v for k,v in value.items() if k!='sha256'})
            channels.record(journal.root/'wire', value)
        channels.record(journal.root/'wire', source)
        extra = deepcopy(source)
        extra['data']['transfer_id'] = 'unplanned'
        extra['sha256'] = exchange._digest({k:v for k,v in extra.items() if k!='sha256'})
        channels.record(journal.root/'wire', extra)
        report = handoffs.review(journal.expected)
        codes = {f['code'] for f in report['findings']}
        self.assertIn('DUPLICATE_RECEIVED', codes)
        self.assertIn('UNEXPECTED', codes)
        self.assertIn('WRONG_TARGET', codes)
        self.assertEqual(read_json(self.f.attempt()/'result.json')['m_verdict'], 'PASS')
        write_json(self.f.root/'T05-review.json', report)

    def test_T06_T14_timeout_sent_read_but_no_reply_then_optional_truncation(self):
        self.setup.create('timeout')
        actual = self.setup.verify()
        self.assertNotEqual(actual['m_verdict'], 'PASS')
        journal = handoffs.Journal.open(actual['handoffs']['expected'])
        rows = {r['channel']:r for r in handoffs.review(journal.expected)['stages']}
        self.assertEqual(rows['check_request']['sent'], 'RECORDED')
        self.assertEqual(rows['check_request']['read'], 'RECORDED')
        self.assertEqual(rows['checker_findings']['received'], 'MISSING')
        self.assertEqual(rows['checker_findings']['adopted'], 'UNKNOWN')
        original = next((journal.root/'wire').glob('*/*/record.json'))
        original.write_bytes(b'{')
        report = handoffs.review(journal.expected)
        self.assertTrue(report['findings'])
        self.assertEqual(read_json(self.f.attempt()/'result.json')['m_verdict'], actual['m_verdict'])
        write_json(self.f.root/'T06-review.json', report)

    def test_T14_required_raw_evidence_missing_never_becomes_PASS(self):
        self.setup.create('missing-evidence')
        actual = self.setup.verify()
        self.assertNotEqual(actual['m_verdict'], 'PASS')
        rows = {r['channel']:r for r in handoffs.review(actual['handoffs']['expected'])['stages']}
        self.assertEqual(rows['checker_findings']['read'], 'RECORDED')
        self.assertEqual(rows['checker_findings']['adopted'], 'UNKNOWN')
        self.assertFalse(actual['delivery_eligible'])

    def test_T08_T20_wrong_task_contract_reverse_permission_and_tool_revision(self):
        self.setup.create()
        f = self.f
        old = self.grant()
        altered = deepcopy(f.contract)
        altered['version'] += 1
        (f.pack/'observe.py').write_text((f.pack/'observe.py').read_text(encoding='utf-8')+'\n# selected revision\n',encoding='utf-8')
        proposal = f.product.propose_revision('task', altered)
        decisions = [dict(change_id=c['change_id'], action=c['required_action'], reason='Explicit local test operator revision')
                     for c in proposal['changes']]
        authorization = revision.authorize(proposal, f.revision_key, decisions)
        f.product.revise('task', proposal['proposal_id'], authorization, f.revision_key)
        with self.assertRaises(permissions.PermissionError):
            f.product.verify('task', permission=old, operator_key=f.revision_key)
        fresh = self.grant()
        for field, value in [('task_id','other'), ('contract_sha256','c'*64)]:
            body = read_json(fresh)
            body.pop('signature'); body.pop('signer_fingerprint')
            body[field] = value
            wrong = f.root/(field+'.json')
            # Valid operator signature, but explicitly for another scope.
            write_json(wrong, permissions._signed(body,f.revision_key))
            with self.assertRaises(permissions.PermissionError):
                f.product.verify('task', permission=wrong, operator_key=f.revision_key)
        self.assertEqual(f.product.store.load('task')['attempts'], [])
        result = f.product.verify('task', permission=fresh, operator_key=f.revision_key)
        self.assertEqual(result['m_verdict'], 'PASS')
        target = f.root/'delivery'
        grant = self.grant('deliver',destination=target)
        with self.assertRaises(permissions.PermissionError):
            f.product.verify('task', permission=grant, operator_key=f.revision_key)
        f.repair(broken=True)
        with self.assertRaises(permissions.PermissionError):
            f.product.deliver('task', target, permission=grant, operator_key=f.revision_key)
        self.assertFalse(target.exists())

    def test_T10_new_obligation_does_not_remove_failed_old_obligation(self):
        self.setup.create()
        f = self.f
        old = self.setup.verify()
        changed = deepcopy(f.contract)
        changed['version'] += 1
        changed['obligations'].append({**changed['obligations'][0], 'id':'new-completed'})
        proposal = f.product.propose_revision('task',changed)
        auth = revision.authorize(proposal, f.revision_key,
            [dict(change_id=c['change_id'], action=c['required_action'],reason='Add new obligation without retiring old ones')
             for c in proposal['changes']])
        f.product.revise('task',proposal['proposal_id'],auth,f.revision_key)
        f.repair(broken=True)
        value = f.product.verify('task',permission=self.grant(),operator_key=f.revision_key)
        self.assertEqual(value['m_verdict'],'FAIL')
        verdict = exchange.load(f.attempt()/'messages/verdict.json')
        self.assertEqual({r['id'] for r in value['ledger']},{o['id'] for o in changed['obligations']})
        self.assertTrue(any(r['status']=='FAIL' for r in verdict['data']['rule_results']))
        self.assertEqual(read_json(f.product.store.task_dir('task')/'attempts'/old['request']['attempt_id']/'result.json')['m_verdict'],'PASS')

    def test_T13_T15_report_function_compiler_and_dossier_unavailable(self):
        self.setup.create()
        f = self.f
        with patch('yanji.reconcile.reconcile', side_effect=RuntimeError('optional report unavailable')), \
             patch.dict(sys.modules, {'yanji_language':None,'yanji.dossier':None}):
            value = self.setup.verify()
            target = f.root/'without-readers'
            grant = self.grant('deliver', destination=target)
            result = f.product.deliver('task',target,permission=grant,operator_key=f.revision_key)
        self.assertEqual(value['m_verdict'],'PASS')
        self.assertTrue(Path(result['destination']).is_dir())
        before = tree_identity(f.product.root)
        with patch.dict(sys.modules, {'yanji_language':None,'yanji.dossier':None}):
            report = save_report(f.product.root,'task',f.root/'base-report',[target])
        self.assertEqual(report['deliveries'][0]['readback'],'MATCH')
        self.assertEqual(handoffs.review(f.root/'base-report/expected.json')['findings'],[])
        self.assertEqual(tree_identity(f.product.root),before)
        self.assertEqual(read_json(f.attempt()/'acceptance/acceptance-report.json')['verdict'],'PASS')

    def test_T18_V01_V03_real_dossier_index_cannot_hide_source_disagreement(self):
        self.setup.create('changed')
        outcome = self.setup.verify()
        f = self.f
        before = tree_identity(f.product.root)
        out = f.root/'dossier'
        build_dossier(f.product.root,out,{'task':'local'},web=True,portable=True)
        self.assertEqual(tree_identity(f.product.root),before)
        entry = out/'index.html'
        saved = Snapshot(entry,sha256(entry.read_bytes()).hexdigest())
        node = saved.nodes['attempt/task/'+outcome['request']['attempt_id']]
        self.assertEqual(node['source_verdict'],'PASS')
        self.assertTrue(any(r['code'].startswith('HANDOFF_') for n in saved.review['nodes'] for r in n['findings']))
        review, previews = deepcopy(saved.review),deepcopy(saved.previews)
        selected = next(n for n in review['nodes'] if n['id']==node['id'])
        selected['source_verdict']='FAIL'
        path = f.root/'repinned.html'
        raw = page.render_snapshot(review,previews,'zh')
        path.write_bytes(raw)
        with self.assertRaises(ValueError):
            Snapshot(path,sha256(raw).hexdigest())


if __name__ == '__main__':
    unittest.main()
