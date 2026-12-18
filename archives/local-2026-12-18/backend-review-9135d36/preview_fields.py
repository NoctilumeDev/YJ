import sys,json,hashlib
from pathlib import Path
from yanji.dossier import build_dossier
r=Path(sys.argv[1]);p=r/'p0';out=r/'frontend-preview'
def h(f):return hashlib.sha256(f.read_bytes()).hexdigest()
def pin():return {str(f.relative_to(p)):h(f) for f in p.rglob('*') if f.is_file()}
before=pin()
pins=[json.loads(f.read_bytes())['sha256'] for f in (p/'handoffs').rglob('record.json') if json.loads(f.read_bytes()).get('event')=='channel_host_plan']
operators=[(d.name,f) for d in (p/'operator').iterdir() for f in d.glob('*.json')]
build_dossier(p/'订单演示',out,dict.fromkeys(['none','partial','counted'],'原件字段对照'),channels=p/'handoffs',pins=pins,operator_records=operators,web=True,portable=True,lang='zh')
assert before==pin()
print(json.dumps(dict(page=str(out/'index.html'),originals_unchanged=len(before),source=sys.modules['yanji.dossier'].__file__),ensure_ascii=False))

