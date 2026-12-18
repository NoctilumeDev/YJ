from anomaly_review import review
import json,hashlib,sys
from pathlib import Path
from yanji.examples import sample
from yanji.workflow import Product
from yanji.attempt_review import review_attempt
from yanji.store import read_json,write_json
from yanji.artifacts import tree_identity
from veritrail.canonical import sha256_json
from yanji.delivery import DeliveryError
from shutil import copyfile
root=Path(sys.argv[1])
root.mkdir()
ex=sample('ledger',root/'x')
c=read_json(Path(ex['contract']))
p=Product(root/'s')
copyfile(ex['repair'],Path(ex['workspace'])/c['artifact']['entrypoint'])
p.create('flow',c,Path(ex['workspace']))
good=p.verify('flow')
assert good['delivery_eligible'],good
folder=root/'s/flow/attempts'/good['request']['attempt_id']
# Each fixture starts from the same saved PASS. Keep copies of altered records outside the task store.
prior={name: (folder/name).read_bytes() for name in ['receipt.json','contract.json','request.json','messages/requirements.json','messages/verdict.json','result.json','selection.json','observations.json']}
observations=read_json(folder/'observations.json')
q=next(iter(observations))
prior.update({name:(folder/name).read_bytes() for name in ['messages/request-'+q+'.json','messages/findings-'+q+'.json']})
for key in ['contract_type','request_run','message_task','missing_request','finding_changed','wire_result_type','ledger_type','coverage_type','plan_changed','receipt_contract','receipt_tools','receipt_request','untouched']:
    cell=root/key;cell.mkdir()
    def mutate(name,fn):
        f=read_json(folder/name)
        fn(f)
        if name.startswith('messages/'):
            f['sha256']=sha256_json({k:v for k,v in f.items() if k!='sha256'})
        write_json(folder/name,f,replace=True)
        write_json(cell/Path(name).name,f,replace=True)
    def change(rows):
        value=next(a[s] for a in rows for s in ('left','right') if type(a[s].get('value')) is bool)
        value['value']=int(value['value'])
    if key=='contract_type':mutate('contract.json',lambda f:f.update(schema_version=True))
    if key=='request_run':mutate('request.json',lambda f:f.update(attempt_id='attempt-0001-aaaaaaaa'))
    if key=='message_task':mutate('messages/requirements.json',lambda f:f.update(task_id='moved'))
    if key=='missing_request':(folder/('messages/request-'+q+'.json')).unlink()
    if key=='finding_changed':mutate('messages/findings-'+q+'.json',lambda f:f['data']['observation']['facts'].update(extra=123))
    if key=='wire_result_type':mutate('messages/verdict.json',lambda f:change(f['data']['rule_results']))
    if key=='ledger_type':mutate('result.json',lambda f:change([x['rule_result'] for x in f['ledger']]))
    if key=='coverage_type':mutate('result.json',lambda f:f['coverage'].update(complete=1))
    if key=='plan_changed':mutate('result.json',lambda f:f['plan'].update(id='changed'))
    if key=='receipt_contract':mutate('receipt.json',lambda f:f.update(contract_sha256='e'*64))
    if key=='receipt_tools':mutate('receipt.json',lambda f:f.update(tools_sha256='e'*64))
    if key=='receipt_request':mutate('receipt.json',lambda f:f['request'].update(attempt_id='misbound'))
    # Isolate semantic replay from byte-inventory verification
    record=read_json(folder/'receipt.json')
    files=tree_identity(folder)['files']
    files.pop('receipt.json')
    record.update(files=files)
    write_json(folder/'receipt.json',record,replace=True)
    status=p.status('flow')
    issues=[i['code'] for i in review_attempt(folder,'flow')['issues']]
    try:
        exported=p.deliver('flow',cell/'out')
        outcome=True
    except DeliveryError:
        outcome=False
    dest=(cell/'out').exists()
    summary=dict(eligible=status['delivery_eligible'],verdict=status['m_verdict'],reasons=status['reasons'],issues=issues,exported=outcome,destination=dest)
    write_json(cell/'result-summary.json',summary)
    print(key,summary['eligible'],summary['verdict'],issues,summary['reasons'][0][:85] if summary['reasons'] else '-',dest,flush=True)
    try:
        checked=review(root,cell,folder,key,issues)
        write_json(cell/'chain-check.json',checked)
        print('CHAIN_OK',key,checked['mcp_chunks'],flush=True)
    except Exception as exc:
        import traceback
        traceback.print_exc()
        write_json(cell/'chain-check.json',dict(case=key,error=repr(exc)))
    for name,original in prior.items():
        site=folder/name
        if not site.is_file() or site.read_bytes()!=original:site.write_bytes(original)

