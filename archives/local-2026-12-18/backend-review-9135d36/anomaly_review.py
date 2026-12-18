import asyncio,hashlib,json,sys
from pathlib import Path
from mcp import Client,StdioServerParameters
from yanji.dossier import build_dossier
from yanji.inspection.snapshot import Snapshot
from yanji.reconcile import reconcile,render_reconciliation
from yanji.store import read_json,write_json

def h(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def inventory(root):return {p.relative_to(root).as_posix():h(p) for p in root.rglob('*') if p.is_file()}

async def check_saved(page,view,node,names,folder):
    params=StdioServerParameters(command=sys.executable,args=['-I','-B','-m','yanji.mcp','--page',str(page),'--sha256',h(page)])
    count=0
    async with Client(params) as client:
        async def call(tool,**args):
            out=await client.call_tool(tool,args)
            assert not out.is_error,out
            return json.loads(out.content[0].text)
        scope=await call('inspect_scope',node=node,snapshot_sha256=h(page))
        assert scope['scope']==view.scope(node)['scope'],scope
        for name in names:
            rec,=[r for r in view.nodes[node]['records'] if r['name']==name and not r.get('origin')]
            fid=rec['file']; digest=view.review['files'][fid]['sha256']
            offset=0;text=''
            while True:
                out=await call('read_record',node=node,file_id=fid,sha256=digest,offset=offset,snapshot_sha256=h(page))
                expected=view.record(node,fid,digest,offset=offset)
                for k,v in expected.items():assert out[k]==v,(name,k)
                assert out['state']=='preview',out
                text+=out['text']['items']
                count+=1
                offset=out['text']['next_offset']
                if offset is None:break
            # JSON tokens must retain their types: Python treats True == 1.
            canonical=lambda value:json.dumps(value,sort_keys=True,ensure_ascii=False,allow_nan=False)
            assert canonical(json.loads(text))==canonical(read_json(folder/name)),name
    return count

def review(root,cell,folder,key,expected_issues):
    before=inventory(root/'s')
    report=reconcile(root/'s','flow',[cell/'out'] if (cell/'out').is_dir() else [])
    write_json(cell/'reconciliation.json',report)
    issues={r['code'] for row in report['attempts'] for r in row['issues']}
    assert set(expected_issues)<=issues,(key,expected_issues,issues)
    for lang in ('zh','en'):
        text=render_reconciliation(report,language=lang,details=True)
        (cell/(lang+'.txt')).write_text(text,encoding='utf8')
        for code in expected_issues:assert code in text,(key,lang,code)
    target=cell/'guide'
    build_dossier(root/'s',target,{'flow':'Signals'},web=True,portable=True,lang='zh',deliveries=[('flow',cell/'out')] if (cell/'out').is_dir() else [])
    page=target/'index.html';view=Snapshot(page,h(page))
    node='attempt/flow/'+folder.name
    actual=view.nodes[node]
    assert actual['source_verdict']=='PASS',actual
    scope=view.scope(node)
    saved_codes=set(scope['scope']['findings_here'])|set(scope['scope']['notes_here'])
    assert set(expected_issues)<=saved_codes,(key,expected_issues,saved_codes)
    names=['contract.json','request.json','result.json','receipt.json','observations.json','acceptance/acceptance-report.json']
    names += ['messages/requirements.json','messages/verdict.json']
    if key=='finding_changed':names += [p.relative_to(folder).as_posix() for p in (folder/'messages').glob('findings-*.json')]
    if key=='missing_request':
        assert not list((folder/'messages').glob('request-*.json'))
        assert expected_issues
    calls=asyncio.run(check_saved(page,view,node,names,folder))
    assert before==inventory(root/'s'),'review modified raw records'
    return dict(case=key,issues=sorted(issues),source_verdict='PASS',mcp_chunks=calls,raw_unchanged=True,snapshot=h(page))

