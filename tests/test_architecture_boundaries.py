"""Local and end-to-end failure propagation against the original architecture."""
import json
from pathlib import Path
import shutil
import unittest
from unittest.mock import patch

import test_dependency_boundaries as dependency_cases
import test_closeout_permissions as permission_cases
import test_closeout_channels as channel_cases
from yanji import exchange, handoffs, permissions
from yanji.reconcile import reconcile, save_report
from yanji.store import read_json, write_json


class ArchitectureBoundaries(unittest.TestCase):
    def controlled(self):
        case = permission_cases.ControlledPermissions()
        case.id = lambda: self.id()
        case.setUp()
        self.addCleanup(case.doCleanups)
        return case

    def channel_case(self):
        case = channel_cases.Channels()
        case.evidence_label = self.id()
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.create()
        return case

    def test_optional_components_fail_individually_authority_still_enforced(self):
        runner = dependency_cases.DependencyBoundaries()
        runner.setUp()
        self.addCleanup(runner.doCleanups)
        for module in ('yanji.handoffs', 'yanji.channels', 'yanji.check_channels',
                       'yanji.reconcile', 'yanji.dossier', 'yanji.mcp', 'yanji.trace',
                       'yanji_language', 'yanji_language.down', 'yanji_language.up',
                       'yanji.inspection', 'yanji.inspection.snapshot', 'yanji.report_summary',
                       'yanji.human', 'yanji.reconciliation_text',
                       'yanji.sample_text', 'testlab', 'testlab.ledger', 'testlab.harness', 'yanji.agents'):
            with self.subTest(module=module):
                runner.process('''
from test_closeout_permissions import ControlledPermissions
from yanji.permissions import PermissionError
c = ControlledPermissions(); c.setUp()
try:
    f = c.f
    try: c.verify()
    except PermissionError: pass
    else: raise AssertionError('missing execution permission was ignored')
    result = c.verify(permission=c.grant('verify'))
    assert result['m_verdict'] == 'PASS', result
    destination = f.root / 'export'
    try: f.product.deliver('task', destination, operator_key=f.revision_key)
    except PermissionError: pass
    else: raise AssertionError('missing delivery permission was ignored')
    grant = c.grant('deliver', destination=destination)
    delivered = f.product.deliver('task', destination, permission=grant, operator_key=f.revision_key)
    assert (destination / 'artifact/main.py').read_bytes() == (f.workspace / 'main.py').read_bytes()
    assert delivered['receipt']['m_verdict'] == 'PASS'
finally:
    c.doCleanups()
''', (module,))

    def test_recording_failures_preserve_m_and_actual_delivery(self):
        from yanji import trace, attempt_messages
        for failure in ('verdict-copy', 'source-archive', 'receipt-copy', 'outcome', 'received', 'delivery-source'):
            with self.subTest(failure=failure):
                c = self.controlled(); f = c.f
                grant = c.grant('verify')
                original_write = Path.write_bytes
                def write_bytes(path, data):
                    if failure == 'source-archive' and 'host-sources' in path.parts:
                        raise OSError('optional source archive unavailable')
                    return original_write(path, data)
                with patch.object(Path, 'write_bytes', write_bytes):
                    if failure == 'verdict-copy':
                        with patch.object(attempt_messages, 'decided', side_effect=OSError('message copy unavailable')):
                            result = c.verify(permission=grant)
                    else:
                        result = c.verify(permission=grant)
                self.assertEqual(result['m_verdict'], 'PASS', result)
                destination = f.root / 'export'
                permit = c.grant('deliver', destination=destination)
                original = trace.write_json
                def writer(path, value, **kwargs):
                    names = {'receipt-copy':'receipt.json','outcome':'outcome.json','received':'received.json'}
                    if failure in names and path.name == names[failure]:
                        raise OSError('optional delivery copy unavailable')
                    return original(path, value, **kwargs)
                import yanji.proof as proof
                original_bundle = proof.create_acceptance_bundle_from_imported
                def bundle(**kwargs):
                    if failure == 'delivery-source' and 'deliveries' in kwargs['output'].parts:
                        raise OSError('additional source report unavailable')
                    return original_bundle(**kwargs)
                with patch.object(trace, 'write_json', writer), patch.object(proof, 'create_acceptance_bundle_from_imported', bundle):
                    delivered = f.product.deliver('task', destination, permission=permit, operator_key=f.revision_key)
                self.assertEqual((destination / 'artifact/main.py').read_bytes(), (f.workspace / 'main.py').read_bytes())
                self.assertEqual(f.product.store.load('task')['status'], 'DELIVERED')
                if failure in ('receipt-copy','outcome','received','delivery-source'):
                    self.assertTrue(delivered['recording_missing'])
                report = reconcile(f.product.root, 'task', (destination,))
                self.assertTrue(report['findings'])
                if failure in ('receipt-copy', 'outcome'):
                    codes = {row['code'] for row in report['findings']}
                    self.assertIn('DELIVERY_MISSING_FILE', codes)
                    self.assertNotIn('DELIVERY_TARGET_RECEIPT_MISMATCH', codes)
                    self.assertNotIn('DELIVERY_SOURCE_MISMATCH', codes)
                    self.assertEqual(report['deliveries'][0]['readback'], 'MATCH')
                    if failure == 'outcome':
                        self.assertIsNone(report['deliveries'][0]['published'])
                    (destination / 'receipt.json').write_bytes(b'{}')
                    changed = reconcile(f.product.root, 'task', (destination,))
                    self.assertIn('DELIVERY_TARGET_RECEIPT_MISMATCH', {r['code'] for r in changed['findings']})

    def test_required_evidence_and_authority_failure_still_stop(self):
        c = self.controlled(); f = c.f
        c.verify(permission=c.grant('verify'))
        destination = f.root / 'export'
        permit = c.grant('deliver', destination=destination)
        state = f.product.store.load('task')
        (f.product.root / 'task/attempts' / state['latest_attempt'] / 'observations.json').unlink()
        with self.assertRaises(ValueError):
            f.product.deliver('task', destination, permission=permit, operator_key=f.revision_key)
        self.assertFalse(destination.exists())

    def test_reused_request_id_does_not_consume_another_grant(self):
        from uuid import UUID
        from yanji.artifacts import tree_identity
        c = self.controlled()
        f = c.f
        c.verify(permission=c.grant('verify'))
        first, target = f.root/'first', f.root/'second'
        result = f.product.deliver('task', first, permission=c.grant('deliver', destination=first),
                                   operator_key=f.revision_key)
        record = f.product.root/'task/deliveries'/result['delivery_id']
        original = tree_identity(record)
        grant = c.grant('deliver', destination=target)
        with patch('uuid.uuid4', return_value=UUID(record.name.removeprefix('delivery-'))):
            with self.assertRaises(FileExistsError):
                f.product.deliver('task', target, permission=grant, operator_key=f.revision_key)
        self.assertEqual(tree_identity(record), original)
        self.assertFalse(target.exists())
        second = f.product.deliver('task', target, permission=grant, operator_key=f.revision_key)
        self.assertNotEqual(result['delivery_id'], second['delivery_id'])
        self.assertEqual(read_json(target/'receipt.json')['delivery_id'], second['delivery_id'])
        self.assertFalse(reconcile(f.product.root, 'task', (first, target))['findings'])

    def test_unavailable_observer_directory_and_missing_export_event_are_not_gates(self):
        from yanji import trace
        for failure in ('observer-directory', 'export-event', 'verification-event'):
            with self.subTest(failure=failure):
                c = self.controlled()
                f = c.f
                append = f.product.store.append_event
                def event(task, kind, data):
                    if (failure, kind) in {('export-event', 'DELIVERY_EXPORTED'), ('verification-event', 'VERIFIED')}:
                        raise OSError('event unavailable')
                    return append(task, kind, data)
                target = f.root/'export'
                with patch.object(f.product.store, 'append_event', event):
                    verified = c.verify(permission=c.grant('verify'))
                    self.assertEqual(f.product.store.load('task')['status'], 'PASSED')
                    grant = c.grant('deliver', destination=target)
                    with patch.object(trace, 'DeliveryTrace', wraps=trace.DeliveryTrace) as recorder:
                        if failure == 'observer-directory':
                            recorder.side_effect = FileExistsError('observer directory unavailable')
                        result = f.product.deliver('task', target, permission=grant, operator_key=f.revision_key)
                self.assertEqual((target/'artifact/main.py').read_bytes(), (f.workspace/'main.py').read_bytes())
                self.assertTrue((verified if failure == 'verification-event' else result)['recording_missing'])
                self.assertEqual(result['receipt']['m_verdict'], 'PASS')
                self.assertEqual(f.product.store.load('task')['status'], 'DELIVERED')
                self.assertTrue(reconcile(f.product.root, 'task', (target,))['findings'])

    def test_published_files_and_failed_task_commit_are_both_visible(self):
        from yanji.delivery import PublishedDeliveryError
        from yanji.human import render_error
        from yanji import __main__ as cli
        from contextlib import redirect_stdout
        from io import StringIO
        from hashlib import sha256
        c = self.controlled()
        f = c.f
        c.verify(permission=c.grant('verify'))
        target = f.root/'export'
        grant = c.grant('deliver', destination=target)
        with patch.object(f.product.store, 'save', side_effect=OSError('lost state write')):
            with self.assertRaisesRegex(PublishedDeliveryError, 'lost state write') as error:
                f.product.deliver('task', target, permission=grant, operator_key=f.revision_key)
        actual = error.exception.delivery
        self.assertTrue(actual['published'])
        self.assertEqual(actual['receipt_sha256'], sha256((target/'receipt.json').read_bytes()).hexdigest())
        self.assertEqual((target/'artifact/main.py').read_bytes(), (f.workspace/'main.py').read_bytes())
        self.assertEqual(f.product.store.load('task')['status'], 'PASSED')
        outcome = read_json(f.product.root/'task/deliveries'/actual['delivery_id']/'outcome.json')
        self.assertTrue(outcome['published'])
        self.assertEqual(outcome['status'], 'ERROR')
        self.assertIn('EXPORT_HISTORY_MISMATCH', [x['code'] for x in reconcile(f.product.root, 'task', (target,))['findings']])
        with patch.object(type(f.product), 'deliver', side_effect=error.exception), redirect_stdout(StringIO()) as text:
            code = cli.main(['--store', str(f.product.root), 'deliver', '--task', 'task', '--output', str(target)])
        self.assertEqual(code, 1)
        report = json.loads(text.getvalue())
        self.assertTrue(report['published'])
        self.assertEqual(report['delivery_id'], actual['delivery_id'])
        self.assertNotIn('delivery_eligible', report)
        for lang, published, step in (('zh', '已发布', '任务状态更新'), ('en', 'were published', 'task state update')):
            rendered = render_error(report, language=lang)
            self.assertIn(published, rendered)
            self.assertIn(step, rendered)
            self.assertIn('PublishedDeliveryError', rendered)
            historical = {'published': True, 'destination': str(target), 'error': 'OSError'}
            self.assertNotIn(step, render_error(historical, language=lang))

    def test_required_permission_ledger_and_delivery_receipt_failures_stop_the_action(self):
        import yanji.delivery as delivery
        c=self.controlled(); f=c.f
        permit=c.grant('verify')
        original=permissions.write_json
        def failed_use(path,value,**kwargs):
            if 'uses' in path.parts: raise OSError('mandatory permission use cannot be saved')
            return original(path,value,**kwargs)
        before=f.product.store.load('task')['attempts']
        with patch.object(permissions,'write_json',failed_use), self.assertRaises(OSError):
            c.verify(permission=permit)
        self.assertEqual(f.product.store.load('task')['attempts'],before)
        self.assertEqual(c.verify(permission=permit)['m_verdict'],'PASS')
        destination=f.root/'export'; grant=c.grant('deliver',destination=destination)
        original=delivery.write_json
        def failed_receipt(path,value,**kwargs):
            if path.name=='receipt.json': raise OSError('actual delivery receipt cannot be saved')
            return original(path,value,**kwargs)
        with patch.object(delivery,'write_json',failed_receipt), self.assertRaises(OSError):
            f.product.deliver('task',destination,permission=grant,operator_key=f.revision_key)
        self.assertFalse(destination.exists())
        self.assertNotEqual(f.product.store.load('task')['status'],'DELIVERED')

    def test_control_identity_survives_initialization_failure(self):
        import test_product_workflow
        for point in ('tools', 'confirmation'):
            with self.subTest(point=point):
                f = test_product_workflow.WorkflowTests(); f.setUp(); self.addCleanup(f.doCleanups)
                source = f.root / 'contract.json'; confirmation = f.root / 'confirmation.json'
                write_json(source, f.contract)
                permissions.confirm(source,task_id='task',store=f.product.root,workspace=f.workspace,
                                    key_path=f.revision_key,output=confirmation)
                target = patch.object(f.product, '_freeze_authorities', side_effect=OSError('failed tools')) if point == 'tools' else patch('yanji.permissions.bind_confirmation', side_effect=OSError('failed confirmation'))
                with target, self.assertRaises(OSError):
                    f.product.create('task',f.contract,f.workspace,confirmation=confirmation,operator_key=f.revision_key)
                self.assertTrue(f.product.store.load('task')['control_required'])
                with self.assertRaises((ValueError, OSError)):
                    f.product.verify('task')
                with self.assertRaises((ValueError, OSError)):
                    f.product.deliver('task', f.root/'unauthorized')
                self.assertFalse((f.root/'unauthorized').exists())

    def test_delivery_uses_the_authorized_version_after_permission_consumption(self):
        c = self.controlled(); f = c.f
        c.verify(permission=c.grant('verify'))
        original_bytes = (f.workspace/'main.py').read_bytes()
        (f.workspace/'main.py').write_text('print(999)',encoding='utf8')
        destination=f.root/'export'
        permit=c.grant('deliver',destination=destination)
        original=permissions.require
        def require(*args,**kwargs):
            value=original(*args,**kwargs)
            (f.workspace/'main.py').write_bytes(original_bytes)
            return value
        with patch.object(permissions,'require',require), self.assertRaises(ValueError):
            f.product.deliver('task',destination,permission=permit,operator_key=f.revision_key)
        self.assertFalse(destination.exists())

    def test_independent_scope_bad_records_duplicates_and_publication(self):
        c = self.channel_case(); f=c.f
        result=c.verify()
        task=f.product.root/'task'; run=result['request']['attempt_id']
        expected=task/'expected'/ (run+'.json')
        original=read_json(expected)
        damaged=dict(original); damaged.pop('basis')
        write_json(expected,damaged,replace=True)
        self.assertTrue(reconcile(f.product.root,'task')['findings'])
        write_json(expected,original,replace=True)
        uses=task/'communication'/run/'uses'
        adopted=next(p for p in uses.glob('*.json') if read_json(p)['stage']=='adopted')
        shutil.copyfile(adopted,uses/'duplicate.json')
        self.assertTrue(any('DUPLICATE_ADOPTED' in r['code'] for r in reconcile(f.product.root,'task')['findings']))
        corrupt=task/'deliveries'/'delivery-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'/'request.json'
        corrupt.parent.mkdir(parents=True); corrupt.write_text('{bad',encoding='utf8')
        report=save_report(f.product.root,'task',f.root/'review')
        self.assertTrue(report['findings'])
        self.assertTrue((f.root/'review/reconciliation.json').exists())

    def test_lost_plan_and_reference_do_not_remove_actual_attempt(self):
        c=self.channel_case(); f=c.f
        original=handoffs.write_json
        original_event=f.product.store.append_event
        def write(path,value,**kwargs):
            if path.parent.name=='expected': raise OSError('plan unavailable')
            return original(path,value,**kwargs)
        def event(task,kind,data):
            if kind=='HANDOFFS_PLANNED': raise OSError('plan reference unavailable')
            return original_event(task,kind,data)
        with patch.object(handoffs,'write_json',write), patch.object(f.product.store,'append_event',event):
            self.assertEqual(c.verify()['m_verdict'],'PASS')
        report=reconcile(f.product.root,'task')
        self.assertTrue(any('UNKNOWN_SCOPE' in row['code'] for row in report['findings']))

    def test_actual_adoption_and_delivery_scope_are_independent_of_claimed_records(self):
        from yanji import channels
        c=self.controlled(); f=c.f
        result=c.verify(permission=c.grant('verify'))
        task=f.product.root/'task'; run=result['request']['attempt_id']
        uses=task/'communication'/run/'uses'
        use=next(p for p in uses.glob('*.json') if read_json(p)['stage']=='adopted'
                 and read_json(p)['transfer_id']=='requirements')
        value=read_json(use); value['payload']['contract']['goal']='another requirement'
        write_json(use,value,replace=True)
        self.assertTrue(any('ADOPTION_MISMATCH' in r['code'] for r in reconcile(f.product.root,'task')['findings']))
        destination=f.root/'export'
        delivered=f.product.deliver('task',destination,permission=c.grant('deliver',destination=destination),operator_key=f.revision_key)
        delivery=next((task/'deliveries').iterdir()).name
        outcome=task/'deliveries'/delivery/'outcome.json'
        old=read_json(outcome); changed={**old,'candidate_sha256':'0'*64}
        write_json(outcome,changed,replace=True)
        self.assertTrue(any(r['code']=='DELIVERY_PERMISSION_MISMATCH' for r in
            handoffs.control_records(task,f.product.store._events('task'))['findings']))
        write_json(outcome,old,replace=True)
        expected=task/'expected'/(delivery+'.json')
        plan=read_json(expected)
        identity={k:plan['manifest'][k] for k in handoffs.SCOPE}
        plan['manifest']=channels.plan(**identity,transfers=[channels.transfer('delivery','delivery',delivery_id=delivery)],by_host=True)
        plan['coverage']=handoffs.catalog(['delivery'])
        write_json(expected,plan,replace=True)
        reviewed=handoffs.review(expected)
        self.assertTrue(any(r['code']=='PLAN_OMISSION' and r['transfer_id']=='verdict' for r in reviewed['findings']))
        self.assertNotEqual(next(r for r in reviewed['coverage'] if r['id']=='C18')['applicability'],'NOT_APPLICABLE')

    def test_delivery_uses_and_authority_are_checked_even_if_an_outcome_is_missing(self):
        c = self.controlled()
        f = c.f
        c.verify(permission=c.grant('verify'))
        task, destination = f.product.root / 'task', f.root / 'export'
        delivery = f.product.deliver('task', destination, permission=c.grant('deliver', destination=destination),
                                     operator_key=f.revision_key)
        run = delivery['delivery_id']
        self.assertEqual(reconcile(f.product.root, 'task', (destination,))['findings'], [])
        for stage, code in (('read', 'READ_MISMATCH'), ('adopted', 'ADOPTION_MISMATCH')):
            uses = task / 'communication' / run / 'uses'
            path = next(p for p in uses.glob('*.json') if read_json(p)['stage'] == stage)
            record = read_json(path)
            changed = {**record, 'payload': {**record['payload'], 'm_verdict': 'FAIL'}}
            write_json(path, changed, replace=True)
            review = handoffs.review(task / 'expected' / (run + '.json'))
            self.assertIn(code, {r['code'] for r in review['findings']})
            write_json(path, record, replace=True)

        outcome = task / 'deliveries' / run / 'outcome.json'
        outcome.rename(outcome.with_name('withheld.json'))
        uses = task / 'control' / 'uses'
        path = next(p for p in uses.glob('*/*.json') if read_json(p).get('delivery_id') == run)
        write_json(path, {**read_json(path), 'candidate_sha256': '0' * 64}, replace=True)
        review = reconcile(f.product.root, 'task', (destination,))
        self.assertIn('DELIVERY_PERMISSION_MISMATCH', {r['code'] for r in review['findings']})

    def test_native_records_are_queryable_without_separate_channel_selection(self):
        from yanji.dossier import build_dossier
        from yanji.artifacts import tree_identity
        c=self.channel_case(); f=c.f
        result=c.verify()
        before=tree_identity(f.product.root)
        output=f.root/'dossier'
        index=build_dossier(f.product.root,output,{'task':'module'},review=True)
        review=read_json(output/'review.json')
        node=next(n for n in review['nodes'] if n['kind']=='attempt' and n['run_id']==result['request']['attempt_id'])
        self.assertTrue(index['channels']['records'])
        self.assertTrue(node['handoffs'])
        self.assertTrue(any(r['channel']=='requirements' and r['received'] for r in node['handoffs']))
        for row in node['handoffs']:
            for side in ('plan','sent','received','available'):
                self.assertTrue(all(file in review['files'] for file in row[side]))
        self.assertEqual(tree_identity(f.product.root),before)


if __name__ == '__main__':
    unittest.main()
