"""Read the same pinned snapshots again, preserving JSON token types."""
import sys,json,hashlib
from pathlib import Path
from yanji.inspection.snapshot import Snapshot
r=Path(sys.argv[1])
def h(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def canon(x):return json.dumps(x,ensure_ascii=False,sort_keys=True,allow_nan=False)
rows=[]
for cell in sorted((r/'s-final2').iterdir()):
    result=cell/'chain-check.json'
    if not result.exists():continue
    pin=json.loads(result.read_bytes());page=cell/'guide/index.html'
    assert h(page)==pin['snapshot']
    snap=Snapshot(page,pin['snapshot']);count=0;seen=set()
    for nid,node in snap.nodes.items():
        for rec in node['records']:
            fid=rec['file']
            if fid in seen:continue
            seen.add(fid);info=snap.review['files'][fid]
            if not info['path'].endswith('.json') or snap.previews[fid]['state']!='preview':continue
            raw=page.parent/info['path']
            assert h(raw)==info['sha256'],raw
            offset=0;data=''
            while True:
                got=snap.record(nid,fid,info['sha256'],offset=offset)
                data+=got['text']['items']
                offset=got['text']['next_offset']
                if offset is None:break
            assert canon(json.loads(data))==canon(json.loads(raw.read_bytes())),(cell.name,fid)
            count+=1
    rows.append(dict(case=cell.name,typed_json_records=count,snapshot=pin['snapshot']))
assert len(rows)==13
(r/'typed-readback.json').write_text(json.dumps(rows,indent=2),encoding='utf8')
print(json.dumps(dict(cases=len(rows),typed_json_records=sum(x['typed_json_records'] for x in rows),same_pins=True)))

