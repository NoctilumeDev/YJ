"""Summarize completed receipts without changing their evidence."""
import hashlib,json,re,sys,zipfile
from pathlib import Path
r=Path(sys.argv[1]).resolve()
src=r/'final2'
wheel=next((r/'wheels/final2').glob('*.whl'))
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def read(p):return json.loads(p.read_bytes())
def log(name):return (r/name).read_text(encoding='utf-8-sig',errors='replace')
result=dict(source_base='3614e3a9ad88bfa146931e5895d8439ddd7ab973',wheel=wheel.name,wheel_sha256=digest(wheel),source_archive_sha256=digest(r/'final2.tar'))
expected=['src/yanji/artifacts.py','src/yanji/proof.py','src/yanji/store.py','tests/test_runtime_boundaries.py']
result['changed_files']={n:digest(src/n) for n in expected}
with zipfile.ZipFile(wheel) as z:
    for n in expected[:3]:
        assert hashlib.sha256(z.read(n.removeprefix('src/'))).hexdigest()==result['changed_files'][n],n
    frozen=read(src/'UPSTREAM.json')['files']
    count=0
    for item in frozen:
        path=item['destination']
        assert digest(src/path)==item['sha256'],path
        if path.startswith('src/'):
            assert hashlib.sha256(z.read(path[4:])).hexdigest()==item['sha256'],path
            count+=1
    result['frozen_upstream_files']=len(frozen)
    result['frozen_wheel_sources']=count
rows=[]
for folder in sorted((r/'s-final2').iterdir()):
    p=folder/'chain-check.json'
    if not p.exists():continue
    cell=read(p)
    assert not cell.get('error'),cell
    assert cell['raw_unchanged'] and cell['source_verdict']=='PASS',cell
    rows.append(cell)
assert len(rows)==13,len(rows)
result['anomaly_controls']=rows
result['anomaly_mcp_chunks']=sum(row['mcp_chunks'] for row in rows)
result['typed_saved_readback']=read(r/'typed-readback.json')
assert {v['snapshot'] for v in result['typed_saved_readback']}=={v['snapshot'] for v in rows}
result['source_commit']='9135d361fc90cff092aecb8ab44e8e3acdf2bd73'
result['paths']=[json.loads(s) for s in log('final-paths3.log').splitlines() if s.startswith('{')]
assert [row['root_length'] for row in result['paths']]==[115,116,140,160]
assert 'readback' in log('w-final.log') and "'deliveries': ['MATCH']" in log('w-final.log')
match=re.search(r'^verified (.+)$',log('walk-final.log'),re.M)
assert match
result['whole_chain']=json.loads(match[1])
assert 'MCP_reference' in result['whole_chain']['kinds']
result['concurrent']=json.loads(log('final-concurrent.log'))
assert 'Traceback' not in log('final-concurrent.log')
result['test_logs']={name:dict(sha256=digest(r/name),tail=log(name).splitlines()[-6:]) for name in ['base-tests.log','base-linux.log','final2-windows-tests.log','linux-final/all-tests.log','runtime3.log','linux-final/targeted.log','authorization-final.log']}
for name in ['final2-windows-tests.log','linux-final/all-tests.log','runtime3.log','linux-final/targeted.log']:
    assert re.search(r'^OK(?: \(skipped=\d+\))?$',log(name),re.M),name
def cases(name):
    found={}
    for method,owner,status in re.findall(r'^(test_\S+) \(([^)]+)\) \.\.\. (ok|skipped[^\n]*)$',log(name),re.M):
        found[owner.removesuffix('.'+method)+'.'+method]=status
    return found
windows=cases('final2-windows-tests.log');linux=cases('linux-final/all-tests.log')
assert len(windows)==len(linux)==448,(len(windows),len(linux))
assert windows.keys()==linux.keys()
assert all(windows[k]=='ok' or linux[k]=='ok' for k in windows)
result['platform_coverage']={platform:dict(passed=sum(v=='ok' for v in rows.values()),skipped=sum(v!='ok' for v in rows.values())) for platform,rows in [('windows',windows),('linux',linux)]}
result['platform_coverage']['all_448_executed_on_at_least_one_platform']=True
(r/'验收清单.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
print(json.dumps({k:result[k] for k in ['wheel_sha256','frozen_upstream_files','frozen_wheel_sources','anomaly_mcp_chunks']},indent=2))

