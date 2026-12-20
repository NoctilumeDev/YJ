"""External protocol qualification only: these are marked simulations, not integration."""
from copy import deepcopy
from decimal import Decimal
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from yanji import channels, exchange, handoffs, processes
from yanji.record_io import write_record as write_json


class Boundaries(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory(prefix='yj-boundary-')
        self.root = Path(self.temp.name)
        if os.environ.get('YJ_RETAIN_TEST_EVIDENCE'):
            self.temp._finalizer.detach()
            print('\nEVIDENCE '+self.id()+' '+str(self.root),flush=True)
        else:
            self.addCleanup(self.temp.cleanup)

    def test_T17_all_seven_external_and_execution_permission_boundaries(self):
        identity = dict(task_id='boundary-test',object_id='object',version='a'*64,
                        contract_sha256='b'*64,run_id='simulated-call-1')
        evidence = []
        for name in sorted(handoffs.EXTERNAL | {'execution_permission'}):
            root = self.root/name
            slot = channels.transfer(name,name,call_id='call-1',required={'test_origin':'SIMULATED_BOUNDARY'})
            plan = channels.plan(**identity,transfers=[slot],by_host=True,protocol=exchange.HANDOFF_PROTOCOL)
            channels.record(root,plan)
            payload = dict(test_origin='SIMULATED_BOUNDARY',call_id='call-1',args=['read-only'],
                           value=Decimal('1.00000000000000001'),status='observed',permission_ref='test-permission')
            sent = channels.endpoint('sent',**identity,plan_sha256=plan['sha256'],route=slot,payload=payload,
                                     protocol=exchange.HANDOFF_PROTOCOL)
            received = channels.endpoint('received',**identity,plan_sha256=plan['sha256'],route=slot,payload=payload,
                                         protocol=exchange.HANDOFF_PROTOCOL)
            channels.record(root,sent)
            missing = channels.review_channels(root,pins=[plan['sha256']])
            self.assertIn('MISSING',{r['code'] for r in missing['findings']})
            channels.record(root,received)
            good = channels.review_channels(root,pins=[plan['sha256']])
            self.assertEqual(good['findings'],[])
            for field, value in [('source','compiler'),('recorded_at','not-a-time')]:
                wrong = {**received,field:value}
                wrong['sha256']=exchange._digest({k:v for k,v in wrong.items() if k!='sha256'})
                with self.assertRaises(ValueError):
                    exchange.validate(wrong)
            wrong = deepcopy(received)
            wrong['run_id']='old-call'
            wrong['sha256']=exchange._digest({k:v for k,v in wrong.items() if k!='sha256'})
            channels.record(root,wrong)
            wrong_scope = channels.review_channels(root,pins=[plan['sha256']])
            self.assertIn('WRONG_TARGET',{r['code'] for r in wrong_scope['findings']})
            evidence.append(dict(channel=name,plan_sha256=plan['sha256'],missing=missing,normal=good,
                                 wrong_scope=wrong_scope,integration='NOT_INTEGRATED',test_origin='SIMULATED_BOUNDARY'))
        write_json(self.root/'boundary-results.json',evidence)
        catalog = handoffs.catalog(external_applicable=True)
        self.assertTrue(all(r['integration']=='NOT_INTEGRATED' for r in catalog if r['channel'] in handoffs.EXTERNAL))
        self.assertEqual(len(evidence),8)

    def test_T06_T19_send_receive_read_adopt_and_no_invented_human_receipt(self):
        identity=dict(task_id='task',object_id='obj',version='a'*64,contract_sha256='b'*64,run_id='stage-test')
        journal=handoffs.Journal.begin(self.root/'wire',self.root/'expected.json',identity,
            [('checker_findings','one'),('verdict_report',None)],basis={'test_origin':'SIMULATED_STAGES'})
        value={'decimal':Decimal('1.00000000000000001'),'large':9007199254740993,'null':None,'text':'1','flag':True}
        journal.emit('sent','checker_findings',value,key='one')
        row=handoffs.review(journal.expected)['stages'][0]
        self.assertEqual((row['received'],row['read'],row['adopted']),('MISSING','UNKNOWN','UNKNOWN'))
        journal.emit('received','checker_findings',value,key='one')
        row=handoffs.review(journal.expected)['stages'][0]
        self.assertEqual((row['received'],row['read'],row['adopted']),('RECORDED','UNKNOWN','UNKNOWN'))
        journal.emit('read','checker_findings',value,key='one')
        row=handoffs.review(journal.expected)['stages'][0]
        self.assertEqual((row['read'],row['adopted']),('RECORDED','UNKNOWN'))
        journal.available('verdict_report',{'original':'test reference'})
        self.assertFalse(journal.emit('read','verdict_report',{}))
        self.assertFalse(journal.emit('adopted','verdict_report',{}))
        report=handoffs.review(journal.expected)
        self.assertEqual(report['stages'][1]['read'],'UNKNOWN')
        for language in ('zh','en'):
            text=handoffs.render_review(report,language)
            self.assertIn('1.00000000000000001',text)
            self.assertIn('9007199254740993',text)
            self.assertIn('null',text)
            self.assertIn('"text": "1"',text)
            self.assertIn('true',text)
        self.assertNotIn('absent',report['stages'][0]['values'][0]['value'])
        write_json(self.root/'stages.json',report)

    def test_T06_launch_failure_has_input_but_no_sent_callback(self):
        calls=[]
        value=processes.run([str(self.root/'no-program.exe')],self.root,{'input':'prepared'},1,
                            self.root/'process',on_started=lambda:calls.append('sent'))
        self.assertEqual(calls,[])
        self.assertNotEqual(value['status'],'COMPLETED')
        self.assertTrue((self.root/'process/stdin.json').is_file())
        write_json(self.root/'launch.json',value)


if __name__=='__main__':
    unittest.main()
