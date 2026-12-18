"""Package the candidate, repeatable probes and selected retained receipts."""
import hashlib,json,sys,tarfile,zipfile
from pathlib import Path
from yanji.artifacts import staging_path
r=Path(sys.argv[1]).resolve()
out=r.parent/'yanji-backend-9135d36-review.zip'
required=['验收进度.md','组件覆盖核对.md','验收清单.json','package-readback.json','后端交付.md',
 'backend-handoff.md','audit_manifest.py','package_readback.py','whole.py','walk.py',
 'signals.py','signals_chain.py','anomaly_review.py','authorization_three.py','execution_record_pair.py',
 'installed_paths3.py','linux-product-final.sh','linux-suite-final.sh','typed_saved_readback.py','typed-readback.json','typed-readback.log',
 'base-tests.log','base-linux.log','base-check.py-check.log','base-decimal-ingress-run.log',
 'base-integer-handoff-check.log','base-component-review-handoffs.log','base-component-review-read_handoffs.log',
 'demo-base116.log','demo-base140.log','smoke-baseline-window-longer.log','final-paths2.log',
 'runtime.log','runtime2.log','runtime3.log','final-paths3.log',
 'final-windows-tests.log','final2-windows-tests.log','final-linux-tests.log',
 'w-final.log','walk-final.log','final-concurrent.log','signals-final2.log',
 'authorization-final.log','execution-record-pair.log','package-readback.log',
 'wheels/final2/veritrail_testlab-0.5.1-py3-none-any.whl',
 'base/docs/zh-CN/handoff.md','base/casebook/cases/component-review/handoffs.json',
 'base/casebook/cases/component-review/plan.json']
folders=['w-final','final-concurrent','s-final2','authorization-final','execution-record-pair','linux-final']
manifest={}
def put(z,name,raw):
    assert name not in manifest,name
    manifest[name]=hashlib.sha256(raw).hexdigest()
    z.writestr(name,raw)
with zipfile.ZipFile(out,'x',zipfile.ZIP_DEFLATED,compresslevel=6) as z:
    with tarfile.open(r/'final2.tar') as t:
        for member in t:
            if member.isfile():put(z,'source/'+member.name,t.extractfile(member).read())
    for name in required:put(z,name,(r/name).read_bytes())
    for folder in folders:
        native=staging_path(r/folder)
        for file in sorted(native.rglob('*')):
            if file.is_file():put(z,folder+'/'+file.relative_to(native).as_posix(),file.read_bytes())
    z.writestr('SHA256SUMS.json',json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
with zipfile.ZipFile(out) as z:
    for name,expected in manifest.items():assert hashlib.sha256(z.read(name)).hexdigest()==expected,name
checksum=hashlib.sha256(out.read_bytes()).hexdigest()
out.with_suffix('.sha256').write_text(checksum+'  '+out.name+'\n',encoding='utf8')
print(json.dumps(dict(path=str(out),sha256=checksum,files=len(manifest),bytes=out.stat().st_size),ensure_ascii=False))

