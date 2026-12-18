import sys,json,hashlib
from pathlib import Path
from yanji.examples import demo
from yanji.reconcile import reconcile
from yanji.store import read_json
from yanji.artifacts import staging_path
root=Path(sys.argv[1]).resolve()
summaries=[]
for size in (115,116,140,160):
    out=Path(str(root/('finalb-'+str(size))).ljust(size,'q'))
    x=demo(out)
    r=reconcile(out/'host','demo',[out/'delivery'])
    receipt=read_json(out/'delivery/receipt.json')
    files={p.relative_to(staging_path(out/'delivery/artifact')).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in staging_path(out/'delivery/artifact').rglob('*') if p.is_file()}
    assert x['broken']['m_verdict']=='FAIL',x
    assert x['repaired']['m_verdict']=='PASS',x
    assert receipt['candidate']['files']==files,(receipt['candidate'],files)
    assert r['findings']==[],r['findings']
    row=dict(root_length=size,broken='FAIL',repaired='PASS',readback='MATCH',findings=0)
    summaries.append(row)
    print(json.dumps(row),flush=True)
(root/'final-paths.json').write_text(json.dumps(summaries,indent=2),encoding='utf8')

