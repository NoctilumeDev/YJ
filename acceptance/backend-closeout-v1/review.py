"""Independent closeout reader: inspect retained originals, then use unchanged M.

It cannot approve architecture, a human identity, or external production integration.
Those review objects remain explicit in the ledger. No task/delivery is modified.
"""
import argparse
from copy import deepcopy
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT=Path(__file__).resolve().parents[2]
MANUAL={'I01','I03','I04','I09','P01','A02','A06','V04'}
HOOKS={
 'C01':'yanji_language/down.py::draft_to_file,compile_draft',
 'C02':'yanji_language/down.py::draft_to_file',
 'C03':'yanji/permissions.py::confirm,accept_confirmation,bind_confirmation',
 'C04':'yanji/permissions.py::issue,consume; yanji/workflow.py::verify,run_agent',
 'C05':'yanji/permissions.py::issue,consume; yanji/delivery.py::export',
 'C06':'yanji/workflow.py::verify; yanji/proof.py::evaluate',
 'C07':'yanji/agents.py::invoke; yanji/peer.py::read_request',
 'C15':'yanji/peer.py::write_reply; yanji/agents.py::invoke',
 'C16':'yanji/command_adapter.py::observe; yanji/processes.py::_started; yanji/peer.py::read_request',
 'C17':'yanji/peer.py::write_reply; yanji/command_adapter.py::observe; yanji/proof.py::evaluate',
 'C18':'yanji/proof.py::evaluate; yanji/trace.py::DeliveryTrace',
 'C19':'yanji/trace.py::DeliveryTrace.finish',
 'C20':'yanji/delivery_review.py::_readback,review_delivery',
 'C21':'yanji/workflow.py::verify', 'C22':'yanji/workflow.py::verify',
 'C23':'yanji/reconcile.py::reconcile,save_report', 'C24':'yanji/peer.py::write_reply; yanji/agents.py::invoke',
 'C25':'yanji/attempt_messages.py::send_verdict; yanji_language/up.py::_read_attempt',
 'C26':'yanji/reconcile.py::reconcile; yanji_language/up.py::_reports',
 'C27':'yanji_language/up.py::save_reports'}
for i in range(8,15):
    HOOKS[f'C{i:02d}']='yanji/exchange.py::ROUTES,validate; yanji/channels.py::validate_plan,review_channels'


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'),parse_float=Decimal)


def ref(path):
    path=Path(path)
    return dict(path=str(path),sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def save(path,value):
    from yanji.json_values import dumps
    Path(path).write_text(dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')


def collect(run_dir, source_root, regression):
    """Re-read physical endpoints/M originals. Test status alone cannot fill a gap."""
    from yanji import exchange
    from yanji.record_io import load_record
    from yanji.json_values import sha256_json
    from yanji.inspection import page
    from yanji.inspection.snapshot import Snapshot
    run_dir, source_root, regression=map(Path,(run_dir,source_root,regression))
    run=read(run_dir/'run.json')
    manifest=read(run_dir/'source-manifest.json')
    originals=read(run_dir/'originals-manifest.json')
    plan=read(source_root/'acceptance/backend-closeout-v1/frozen-plan.json')
    tests=run['tests']
    roots=[(r,Path(r['originals'])) for r in tests if r.get('originals')]
    channels={}
    plans=[]
    # Select complete real LOCAL evidence, never manufacture an absent endpoint.
    for test,root in roots:
        for expected in root.rglob('*.json'):
            if expected.name!='expected.json' and not expected.name.endswith('.expected.json') and expected.parent.name!='expected':
                continue
            try:
                doc=read(expected)
                if doc.get('schema_version')!='yanji-expected-handoffs/1':
                    continue
                original=doc['manifest']
                exchange.validate(original,event='channel_host_plan')
                wire=Path(doc['wire_root'])/'wire'
                records=[]
                for p in wire.glob('*/*/record.json'):
                    try:
                        value=load_record(p)
                        exchange.validate(value)
                        if value['event'] not in {'channel_plan','channel_host_plan'}:
                            records.append((p,value))
                    except Exception:
                        pass
                for slot in original['data']['transfers']:
                    route=next(r for r in plan['routes'] if r['channel']==slot['channel'])
                    identifier=route['obligation_id']
                    if route['target_scope']=='BOUNDARY' or identifier in channels:
                        continue
                    matched=[(p,v) for p,v in records if v['data']['plan_sha256']==original['sha256']
                        and all(v[k]==original[k] for k in ('task_id','object_id','version','contract_sha256','run_id'))
                        and all(v['data'][k]==slot[k] for k in ('transfer_id','channel','check_id','case_id','call_id','delivery_id'))]
                    side='available' if route['recipient']=='operator' else 'received'
                    sent=[(p,v) for p,v in matched if v['event']=='channel_sent' and v['source']==route['sender']]
                    got=[(p,v) for p,v in matched if v['event']=='channel_'+side and v['source']==route['recipient']]
                    if len(sent)!=1 or len(got)!=1 or sha256_json(sent[0][1]['data']['payload'],exact=True)!=sha256_json(got[0][1]['data']['payload'],exact=True):
                        continue
                    uses=[]
                    for p in (wire.parent/'uses').glob('*.json'):
                        v=read(p)
                        if v.get('plan_sha256')==original['sha256'] and v.get('transfer_id')==slot['transfer_id']:
                            uses.append((p,v))
                    needed='adopted' if identifier in {'C03','C04','C05','C06','C15','C17','C18'} else 'read'
                    if side!='available' and not any(v.get('stage')==needed for _,v in uses):
                        continue
                    channels[identifier]={'sender_record':ref(sent[0][0]),'recipient_record':ref(got[0][0]) if side=='received' else None,
                        'available_record':ref(got[0][0]) if side=='available' else None,'plan_ref':ref(expected),
                        'use_records':[ref(p) for p,_ in uses],'test':test['test'],'review_ref':ref(run_dir/'scenarios.log'),
                        'evidence_status':'REPLAYED_LOCAL_ORIGINALS','gaps':[]}
                plans.append(ref(expected))
            except (OSError,ValueError,TypeError,KeyError):
                continue
    boundary=next((p/'boundary-results.json' for t,p in roots if 'all_seven_external' in t['test']),None)
    external_ok=False
    if boundary and boundary.exists():
        items=read(boundary)
        external_ok=len(items)==8 and all(v['test_origin']=='SIMULATED_BOUNDARY' and v['integration']=='NOT_INTEGRATED'
            and not v['normal']['findings'] and any(f['code']=='MISSING' for f in v['missing']['findings'])
            and any(f['code']=='WRONG_TARGET' for f in v['wrong_scope']['findings']) for v in items)
    coverage=[]
    for route in plan['routes']:
        identifier=route['obligation_id']
        value=channels.get(identifier,{})
        external=route['target_scope']=='BOUNDARY'
        coverage.append({**route,'hook':HOOKS[identifier], 'applicability':'APPLICABLE_TO_CONTRACT',
            'integration_status':'NOT_INTEGRATED' if external else 'LOCAL',
            'external_recipient':'NOT_INTEGRATED' if identifier=='C04' else None,
            'boundary_acceptance':'QUALIFIED_SIMULATION' if (external or identifier=='C04') and external_ok else None,
            'evidence_status':value.get('evidence_status','BOUNDARY_ONLY' if external and external_ok else 'MISSING'),
            'sender_record':None,'recipient_record':None,'available_record':None,'plan_ref':None,
            'review_ref':ref(boundary) if external and boundary else None,'acceptance_ref':None,
            'gaps':['External provider not connected; no production endpoint originals.'] if external else [],**value})

    def relevant(*parts):
        return [(t,p) for t,p in roots if any(part in t['test'] for part in parts)]
    def passed(*parts):
        found=relevant(*parts)
        return bool(found) and all(t['status']=='PASSED' and p.is_dir() for t,p in found)
    def verdicts(part):
        return [read(p)['m_verdict'] for _,root in relevant(part) for p in (root/'host/task/attempts').glob('*/result.json')]
    checks={}
    evidence={}
    def put(name,value,*parts):
        checks[name]=bool(value and passed(*parts))
        evidence[name]=[{'test':t['test'],'root':str(p),'log':ref(run_dir/'scenarios.log'),
                        'injection_and_assertions':t['injection_and_assertions'],
                        'originals_manifest':ref(run_dir/'originals-manifest.json')} for t,p in relevant(*parts)]
    put('T01',verdicts('actual_check_and_M_adoption')==['PASS'],'actual_check_and_M_adoption')
    different=[]
    for _,root in relevant('source41_received42'):
        reports=list((root/'host/task/communication').rglob('record.json'))
        for p in reports:
            v=read(p)
            if v.get('data',{}).get('channel')=='checker_findings':
                different.append(v['data']['payload']['value']['data']['facts']['value'])
    adopted=[r['left'].get('value') for _,p in relevant('source41_received42')
             for a in (p/'host/task/attempts').glob('*/acceptance/acceptance-report.json')
             for r in read(a)['rule_results'] if r['id']=='obligation-sum']
    put('T02',sorted(different)==[41,42] and adopted==[42] and verdicts('source41_received42')==['PASS'],'source41_received42')
    put('T03',verdicts('silent_peer')==['PASS'],'silent_peer')
    put('T04',all(not list((p/'host/task/expected').glob('attempt-*.json'))
        and any(read(e).get('kind')=='HANDOFFS_PLANNED' for e in (p/'host/task/events').glob('*.json'))
        for _,p in relevant('both_endpoints')),'both_endpoints')
    put('T05',any({'WRONG_TARGET','DUPLICATE_RECEIVED','UNEXPECTED'} <= {f['code'] for f in read(p/'T05-review.json')['findings']}
                 for _,p in relevant('real_endpoint_wrong')),'real_endpoint_wrong')
    put('T06',all(v!='PASS' for v in verdicts('timeout_sent')),'timeout_sent','send_receive_read','launch_failure')
    confirmed=[]
    for _,p in relevant('confirmed_draft'):
        original=read(p/'host/task/control/confirmation-received.json')
        confirmed.append(ref(p/'host/task/control/confirmed-source.json')['sha256']==original['source']['sha256']
                         and ref(p/'draft.json')['sha256']!=original['source']['sha256'])
    put('T07',bool(confirmed) and all(confirmed),'confirmed_draft')
    denied=[read(e) for _,p in relevant('deny_expired','bounded_preauthorization','wrong_task_contract')
            for e in (p/'host/task/events').glob('*.json') if read(e).get('kind')=='PERMISSION_REJECTED']
    put('T08',len(denied)>=9 and all(e['data']['action_started'] is False for e in denied),
        'authorization_is_not','deny_expired','bounded_preauthorization','wrong_task_contract')
    put('T09',all(not list((p/'host/task/attempts').iterdir()) for _,p in relevant('public_agent_done')),
        'actual_public_agent','public_agent_done')
    put('T10',verdicts('new_obligation')==['PASS','FAIL'],'new_obligation')
    mismatch=False
    for _,root in relevant('original_FAIL_receiver_PASS'):
        for p in (root/'host/task/deliveries').iterdir():
            a,b,c=read(p/'source/acceptance-report.json'),read(p/'received.json'),read(p/'outcome.json')
            mismatch |= a['verdict']=='FAIL' and b['m_verdict']=='PASS' and c['published'] is True and Path(c['destination']).is_dir()
    put('T11',mismatch,'original_FAIL_receiver_PASS')
    changed_targets=[]
    for _,p in relevant('two_exports_real_target'):
        deliveries=list((p/'host/task/deliveries').iterdir())
        changed_targets.append(len(deliveries)==2 and (p/'one/artifact/arithmetic.py').read_text()=='changed\n'
            and read(p/'two/receipt.json')=={} and all(read(d/'source/acceptance-report.json')['verdict']=='PASS' for d in deliveries)
            and len({read(d/'request.json')['delivery_id'] for d in deliveries})==2)
    put('T12',bool(changed_targets) and all(changed_targets),'two_exports_real_target')
    put('T13',all(v=='PASS' for v in verdicts('reconciliation_module_absent')+verdicts('report_function_compiler')),
        'reconciliation_module_absent','report_function_compiler')
    put('T14',all(v!='PASS' for v in verdicts('required_raw_evidence_missing')) and verdicts('optional_journal_write_failure')==['PASS'],
        'required_raw_evidence_missing','optional_journal_write_failure','timeout_sent')
    put('T15',all((p/'base-report/reconciliation.json').is_file() for _,p in relevant('report_function_compiler')),'report_function_compiler')
    precise=False
    for _,root in relevant('send_receive_read'):
        v=read(root/'stages.json')['stages'][0]['values'][0]['value']
        precise=v['decimal']==Decimal('1.00000000000000001') and v['large']==9007199254740993 and v['null'] is None and v['text']=='1' and v['flag'] is True and 'absent' not in v
    put('T16',precise,'send_receive_read','exact_numbers_unknown')
    put('T17',external_ok,'all_seven_external')
    rejected=False
    for _,root in relevant('real_dossier_index'):
        original=root/'dossier/index.html'
        Snapshot(original,ref(original)['sha256'])
        wrong=root/'repinned.html'
        try:
            Snapshot(wrong,ref(wrong)['sha256'])
        except ValueError:
            rejected=True
    put('T18',rejected,'real_dossier_index')
    put('T19',all(not any(read(p).get('source')=='operator' for p in root.rglob('uses/*.json'))
                  for _,root in relevant('send_receive_read')),'send_receive_read')
    put('T20',all(len(list((p/'host/task/contracts').glob('*.json')))==2 and not (p/'delivery').exists()
        for _,p in relevant('wrong_task_contract')),'wrong_task_contract','bounded_preauthorization')
    for row in coverage:
        checks[row['obligation_id']]=row['evidence_status'] in {'REPLAYED_LOCAL_ORIGINALS','BOUNDARY_ONLY'}
    dependencies={'I02':['T10','T14'],'I05':['T11','T12'],'I06':['T05','T20'],'I07':['T13','T14','T15'],'I08':['T15','T18'],
        'P02':['T01','T04'],'P03':['T03','T04','T17'],'P04':['T09','T10','T12'],'P05':['T02','T04','T05'],
        'P06':['T05','T18'],'P07':['T01','T06','T16'],'P08':['T03','T06','T14'],'P09':[r['obligation_id'] for r in coverage],
        'A01':['T07','T10'],'A03':['T08','T20'],'A04':['T08','T11'],'A05':['T07','T08','T19'],
        'D01':['T13'],'D02':['T13','T11'],'D03':['T15'],'D04':['T06','T14'],
        'V01':['T05','T18'],'V02':['T04','T18'],'V03':['T15','T18','T19']}
    for identifier,items in dependencies.items():
        checks[identifier]=all(checks.get(k,False) for k in items)
        evidence[identifier]={'depends_on':items}
    fixed=all(ref(source_root/p)['sha256']==digest for p,digest in plan['baseline_files'].items())
    same=all(ref(source_root/p)['sha256']==digest for p,digest in manifest['files'].items())
    windows=read(regression/'windows-result.json')
    wsl=read(regression/'wsl-full-result.json')['exit_code']
    # Exact scope, unchanged source and fresh full regression apply to every machine obligation.
    regression_complete=all(re.search(r'Ran \d+ tests', (regression/name).read_text(encoding='utf-8'))
                            for name in ('windows.log','wsl-full.log'))
    roles_match=exchange.ROUTES=={r['channel']:(r['sender'],r['recipient']) for r in plan['routes']}
    evidence_intact=(ref(run_dir/'source-manifest.json')['sha256']==run['source_manifest_sha256']
        and ref(run_dir/'source.zip')['sha256']==manifest['archive']['sha256']
        and ref(run_dir/'scenarios.log')['sha256']==run['scenarios_log']['sha256']
        and ref(source_root/'acceptance/backend-closeout-v1/frozen-plan.json')['sha256']==run['frozen_plan_sha256']
        and ref(run_dir/'originals-manifest.json')['sha256']==run['originals_manifest']['sha256']
        and all(ref(run_dir/p)['sha256']==digest for p,digest in originals['files'].items()))
    common=fixed and same and roles_match and evidence_intact and not run['candidate_changed_during_run'] and run['run_success'] and windows['exit_code']==0 and wsl==0 and regression_complete
    machine={o['id']:bool(common and checks.get(o['id'],False)) for o in plan['obligations'] if o['id'] not in MANUAL}
    return {'facts':machine,'coverage':coverage,'scenario_evidence':evidence,'common':common,
            'manual_review':sorted(MANUAL),'source_manifest':ref(run_dir/'source-manifest.json'),
            'run':ref(run_dir/'run.json'),'regression':[ref(regression/'windows.log'),ref(regression/'wsl-full.log')],
            'originals_manifest':ref(run_dir/'originals-manifest.json'),
            'limits':['local observations only','not an external independent human review','no production provider integration']}


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--run',type=Path,required=True)
    parser.add_argument('--regression',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    sys.path.insert(0,str(ROOT/'src'))
    from yanji import permissions, revision
    from yanji.workflow import Product
    output=args.output.resolve()
    output.mkdir(parents=True,exist_ok=False)
    work=output/'candidate'; work.mkdir()
    context=dict(run_dir=str(args.run.resolve()),source_root=str(ROOT),regression=str(args.regression.resolve()))
    save(work/'input.json',context)
    checks=collect(**context)
    save(output/'independent-readback.json',checks)
    contract={'schema_version':1,'id':'backend-closeout','version':1,'goal':'Qualify frozen backend closeout machine obligations',
        'scope':'The fixed contract and retained local originals; manual architecture/identity review excluded from machine verdict',
        'assumptions':['Same local account','Frozen test injections are visible in retained source'],
        'exclusions':['Human acceptance','Production integration','Universal checker correctness'],
        'controls':['Frozen 79-obligation plan','Unchanged M and old tests','Fresh readback and regression'],
        'open_questions':[],'artifact':{'entrypoint':'input.json'},
        'checks':[{'id':'readback','adapter':{'kind':'command','pack':str(Path(__file__).parent),
            'argv':['{python}','-I','-B','{pack}/check.py','{candidate}/input.json','{output}'],'timeout_seconds':180}}],
        'obligations':[{'id':k.lower(),'kind':'closure' if k=='T01' else 'invariant','statement':next(o['requirement'] for o in read(ROOT/'acceptance/backend-closeout-v1/frozen-plan.json')['obligations'] if o['id']==k),
            'left':{'check':'readback','path':'/facts/'+k},'operator':'eq','right':True} for k in checks['facts']]}
    save(output/'contract.json',contract)
    key=output/'local-review-operator.key'; revision.create_operator_key(key)
    product=Product(output/'host')
    permissions.confirm(output/'contract.json',task_id='closeout',store=product.root,workspace=work,key_path=key,output=output/'confirmation.json')
    product.create('closeout',contract,work,confirmation=output/'confirmation.json',operator_key=key)
    permissions.issue(product.store,'closeout','verify',key_path=key,output=output/'permission.json')
    result=product.verify('closeout',permission=output/'permission.json',operator_key=key)
    save(output/'verification.json',result)
    attempt=product.store.task_dir('closeout')/'attempts'/result['request']['attempt_id']
    acceptance=ref(attempt/'acceptance/acceptance-report.json')
    ledger=[]
    for obligation in read(ROOT/'acceptance/backend-closeout-v1/frozen-plan.json')['obligations']:
        identifier=obligation['id']
        row=next((r for r in result['ledger'] if r['id']==identifier.lower()),None)
        ledger.append({**obligation,'automated_verdict':row['status'] if row else None,
            'review_status':'USER_REVIEW_REQUIRED' if identifier in MANUAL else row['status'] if row else 'PENDING',
            'evidence':checks['scenario_evidence'].get(identifier, next((c for c in checks['coverage'] if c['obligation_id']==identifier),None)),
            'acceptance_ref':acceptance if row else None,
            'check_command':['python','acceptance/backend-closeout-v1/review.py','--run',str(args.run),'--regression',str(args.regression),'--output','<fresh-review-directory>'],
            'checker_source':ref(ROOT/'acceptance/backend-closeout-v1/check.py'),
            'reader_source':ref(ROOT/'acceptance/backend-closeout-v1/review.py'),
            'verification_ref':ref(output/'verification.json'),
            'review_object':{'source':ref(ROOT/'docs/backend-control.zh-CN.md'),'implementation':ref(args.run/'source-manifest.json'),
                             'full_evidence':ref(output/'independent-readback.json')} if identifier in MANUAL else None})
    for row in checks['coverage']:
        row['acceptance_ref']=acceptance
    save(output/'obligations.json',ledger)
    save(output/'channels.json',checks['coverage'])
    save(output/'summary.json',{'machine_verdict':result['m_verdict'],'machine_obligations':len(checks['facts']),
        'user_review_required':sorted(MANUAL),'total_obligations':len(ledger),
        'candidate_status':'AWAITING_USER_REVIEW' if result['m_verdict']=='PASS' else 'NOT_QUALIFIED',
        'acceptance_ref':acceptance,'external_integration':'NOT_INTEGRATED','published':False})
    print(result['m_verdict'],str(output/'summary.json'))
    return 0 if result['m_verdict']=='PASS' else 1


if __name__=='__main__':
    raise SystemExit(main())
