import sys,json,zipfile,hashlib,tarfile
from pathlib import Path
r=Path(sys.argv[1])
def h(b):return hashlib.sha256(b).hexdigest()
old=next((r/'wheels/base').glob('*.whl'));new=next((r/'wheels/final2').glob('*.whl'))
with zipfile.ZipFile(old) as a,zipfile.ZipFile(new) as b:
    assert set(a.namelist())==set(b.namelist())
    changed=[n for n in b.namelist() if a.read(n)!=b.read(n)]
    assert set(changed)=={'yanji/artifacts.py','yanji/proof.py','yanji/store.py','veritrail_testlab-0.5.1.dist-info/RECORD'},changed
deliveries=[]
with tarfile.open(r/'linux-final/raw.tar') as t:
    members={m.name:m for m in t.getmembers() if m.isfile()}
    for name in members:
        if not name.startswith('product/') or not name.endswith('/delivery/receipt.json'):continue
        record=json.loads(t.extractfile(name).read()); prefix=name.removesuffix('receipt.json')+'artifact/'
        actual={n[len(prefix):]:h(t.extractfile(n).read()) for n in members if n.startswith(prefix)}
        assert actual==record['candidate']['files'],name
        deliveries.append(dict(path=name,attempt=record['attempt_id'],files=actual,readback='MATCH'))
assert len(deliveries)==3,deliveries
out=dict(wheel_sha256=h(new.read_bytes()),changed_wheel_files=changed,linux_deliveries=deliveries)
(r/'package-readback.json').write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding='utf8')
print(json.dumps(out,ensure_ascii=False,indent=2))

