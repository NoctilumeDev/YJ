import sys, json, sqlite3, hashlib, runpy
from pathlib import Path
from contextlib import closing
from yanji import exchange
from yanji.inspection.snapshot import Snapshot
from yanji.dossier import build_dossier
from yanji_language.up import render_both
root=Path(sys.argv[1]).absolute()
script=runpy.run_path(str(Path(sys.argv[2])/'scripts/try_dossier.py'))
product=script["prepare"](root)
def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()
def data(p):
    return json.loads(p.read_bytes())
def hashes():
    return {x.relative_to(root).as_posix():digest(x) for x in root.rglob('*') if x.is_file() and x.relative_to(root).parts[0] in ('订单演示','operator','handoffs','checker','work')}
pins=[]
ops=[]
ids={}
report={}
for task, key in [('none',None),('partial','notifications'),('counted','orders')]:
    def profile(*a, **kw):
        row=script['profile'](*a,**kw)
        if key:
            row['contract']['checks'][0]['adapter']['raw_bindings']=[dict(fact=key,file='readback.json',pointer='/'+key,compare='array_length')]
        return row
    script['register'].__globals__['profile']=profile
    d=script['register'](product,root,task,'orders','source')
    ops.extend((task,p) for p in d.glob('*.json'))
    res=product.verify(task,channels=root/'handoffs')
    pins.append(res['channel_capture']['plan_sha256'])
    attempt=ids[task]=product.store.load(task)['latest_attempt']
    h=product.store.task_dir(task)/'attempts'/attempt
    with closing(sqlite3.connect((h/'checks/retry/orders.sqlite3').as_uri()+'?mode=ro',uri=True)) as db:
        count=db.execute('select count(*) from orders').fetchone()[0]
    reply=data(h/'checks/retry/response.json')['data']['facts']['orders']
    m=data(h/'acceptance/acceptance-report.json')
    rul=next(r for r in m['rule_results'] if r.get('left',{}).get('path')=='/facts/orders')
    report[task]=dict(checker=digest(root/'checker/check.py'),candidate=data(h/'request.json')['candidate_sha256'],raw=count,reply=reply,host=data(h/'observations.json')['retry']['raw_checks'] if key else [],adopted=rul['left'].get('value') if rul['left']['resolved'] else None,verdict=m['verdict'],eligibility=res['delivery_eligible'])
    assert m['verdict']==('PENDING' if key=='orders' else 'PASS') and count==2 and reply==1
    print(task,report[task],flush=True)
before=hashes()
for task,attempt in ids.items():
    d=root/'operator'/task
    text=render_both(product.root,task,attempt,data(d/'draft.json'),data(d/'confirmation.json'),channels=root/'handoffs',pins=pins)
    for lang,t in text.items():
        (root/f'{task}-{lang}.txt').write_text(t,encoding='utf-8')
        print(lang,t.splitlines()[:9],flush=True)
build_dossier(product.root, root/'guide', {k:'测试' for k in ids}, channels=root/'handoffs',pins=pins,operator_records=ops,review=True,web=True,portable=True,lang='zh')
p=root/'guide/index.html'
snap=Snapshot(p,digest(p))
for task,aid in ids.items():
    node='attempt/'+task+'/'+aid
    result=snap.scope(node=node,rule_id='one-orders')['attempts']['items'][0]
    report[task]['scope']=result
    print(task,result['left'].get('original'),flush=True)
    assert result['status']==('NOT_EVALUATED' if task=='counted' else 'PASS')
assert before==hashes(), 'readers changed originals'
assert len({i['checker'] for i in report.values()})==len({i['candidate'] for i in report.values()})==1
(root/'audit.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
print('intact',len(before),flush=True)

