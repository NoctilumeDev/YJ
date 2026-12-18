import asyncio,sys,json,hashlib
from pathlib import Path
from collections import Counter
from mcp import Client,StdioServerParameters
root=Path(sys.argv[1]).resolve()
def read(p):return json.loads(p.read_bytes())
def h(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def canon(x): return json.dumps(x,ensure_ascii=False,allow_nan=False,sort_keys=True,separators=(',',':')).encode()
def digest(x):return hashlib.sha256(canon(x)).hexdigest()
totals=Counter()
def eq(k,x,y):
    if canon(x)!=canon(y):raise AssertionError((k,str(x)[:250],str(y)[:250]))
    totals[k]+=1
def msg(path,event,identity={},parent=None,folder=None):
    obj=read(path)
    eq("event",obj["event"],event)
    eq("wire_sha256",obj["sha256"],digest({k:v for k,v in obj.items() if k!="sha256"}))
    for key,value in identity.items():eq("coordinate",obj[key],value)
    if parent: eq("reply_to",obj["reply_to"],parent["sha256"])
    if folder:
        for e in obj["evidence"]: eq("wire_attachment",h(folder/e["path"]),e["sha256"])
    return obj
def pin():return {str(p.relative_to(root)):h(p) for p in root.rglob('*') if p.is_file()}
begin=pin()
task=root/'store/tickets';a,b=sorted((task/'attempts').iterdir());d,=(task/'deliveries').iterdir();c=read(root/'contract.json')
info=dict(contract_sha256=digest(c),object_id=c["id"],task_id=task.name)
draft=msg(root/"draft.json","draft",info)
auth=msg(root/"confirmation.json","confirmation",info,draft)
eq("confirmed",auth["data"]["decision"],"confirm_draft")
eq("contract",draft["data"]["contract"],c);eq("contract",read(task/"contracts/0001.json"),c)
agent,=(task/'agent-runs').iterdir()
assignment=msg(agent/'request.json',"assignment",dict(info,run_id=agent.name))
for p in [agent/'process/stdin.json',root/'mailbox'/agent.name/'order.json']:eq("assignment",read(p),assignment)
order=assignment['data']['order']
eq("contract",order['contract'],c)
eq("feedback",order['feedback']['request'],read(a/'request.json'))
eq("feedback",order['feedback']['ledger'],read(a/'result.json')['ledger'])
eq("feedback",order['feedback']['feedback'],read(a/'result.json')['feedback'])
eq("agent",msg(agent/'response.json','agent_reply',dict(info,run_id=agent.name),assignment)['data']['action'],'candidate')
sent=read(root/'mailbox'/agent.name/'submission.json')
eq("agent",sent['order_sha256'],assignment['sha256'])
eq("agent",sent['file_sha256'],h(b/'candidate/reserve.py'))
channels=[read(p) for p in (root/'channels').rglob('record.json')]
report=read(root/'review/review.json')
page=root/'guide/index.html'
bound=h(page)
steps=[]
for i,attempt in enumerate([a,b]):
    req=read(attempt/'request.json')
    ids=dict(info,run_id=attempt.name,version=req['candidate_sha256'])
    file=read(attempt/'receipt.json')
    eq("request",req,file["request"]);eq("request",req['attempt_id'],attempt.name)
    eq("contract",read(attempt/'contract.json'),c)
    eq("contract",msg(attempt/'messages/requirements.json','requirements',ids,folder=attempt)["data"]["contract"],c)
    for path,sha in file["files"].items():eq("inventory",h(attempt/path),sha)
    raw=read(attempt/'observations.json')
    for check in c["checks"]:
        cid=check["id"]
        op=attempt/'checks'/cid
        q=msg(attempt/'messages'/('request-'+cid+'.json'),'check_request',ids,folder=attempt)
        for path in [op/'request.json',op/'process/stdin.json']:eq("request",read(path),q)
        ans=msg(op/'response.json','observation',ids,q,op)
        f=msg(attempt/'messages'/('findings-'+cid+'.json'),'findings',ids,q,attempt)
        eq("findings",f["data"]["observation"],raw[cid])
        for k in ('facts','fact_validity','execution_complete'):
            eq("observation",ans["data"][k],raw[cid][k])
        links=[v for v in channels if v["run_id"]==attempt.name]
        plan,=[v for v in links if v["event"]=="channel_host_plan"]
        for route,packet in [('check_request',q),('checker_findings',ans)]:
            for event in ('channel_sent','channel_received'):
                v,=[v for v in links if v['event']==event and v['data']['channel']==route]
                eq("journal_pin",v["data"]["plan_sha256"],plan["sha256"])
                eq("endpoint",v["data"]["payload"]["message"],packet)
    m=read(attempt/'acceptance/acceptance-report.json')
    r=read(attempt/'result.json')
    v=msg(attempt/'messages/verdict.json','verdict',ids,folder=attempt)
    for k in v["data"]:eq("verdict",v["data"][k],m[k])
    for token in [m["verdict"],r["m_verdict"],file["m_verdict"],report["attempts"][i]["source_verdict"],report["attempts"][i]["received_verdict"]]:eq("verdict",token,["FAIL","PASS"][i])
    eq("subject",m["subject"]["version"],req["candidate_sha256"])
    evidence={h(p):read(p) for p in (attempt/'acceptance/evidence').glob('*.json')}
    for ob in c['obligations']:
        ledger,=[row for row in r['ledger'] if row['id']==ob['id']]
        source,=[item for item in m['rule_results'] if item['id']==ledger['rule_result']['id']]
        eq("result",ledger['rule_result'],source)
        eq("operator",ob['operator'],source['operator'])
        for side in ['left','right']:
            val,decl=source[side],ob[side]
            if val['kind']=='LITERAL':eq("literal",val["value"],decl);continue
            eq("path",val['path'],decl["path"])
            field=decl["path"].split("/")[2]
            eq("evidence",evidence[val["evidence_sha256"]]["facts"][field],raw[decl['check']]["facts"][field])
            eq("adopted",val["value"],raw[decl['check']]["facts"][field])
        for lang,words in [('zh',{'PASS':'通过','FAIL':'未通过'}),('en',{'PASS':'Passed','FAIL':'Failed'})]:
            text=(root/'review'/('explain-'+attempt.name+'-'+lang+'.txt')).read_text(encoding='utf8')
            line,=[s for s in text.splitlines() if s.endswith('['+ob['id']+']')]
            eq("language_"+lang,line.split(" · ")[0],words[source["status"]])
        steps.append((attempt,req,ob,source))
actual=read(root/'export/receipt.json')
eq("receipt",actual,read(d/'receipt.json'))
eq("receipt",h(root/'export/receipt.json'),read(d/'outcome.json')['receipt_sha256'])
req=read(b/'request.json')
for name in ['decision.json','export/receipt.json']:
    j=read(root/name)
    eq("last_attempt",j["attempt_id"],b.name)
    eq("last_contract",j["contract_sha256"],info['contract_sha256'])
eq("destination",read(root/'decision.json')['candidate_sha256'],req['candidate_sha256'])
eq("destination",actual['candidate']['sha256'],req['candidate_sha256'])
eq("destination",actual['candidate']['files'],{str(p.relative_to(root/'export/artifact').as_posix()):h(p) for p in (root/'export/artifact').rglob('*') if p.is_file()})
eq("destination",actual['candidate']['files'],read(b/'receipt.json')['candidate']['files'])
for event,rec in [('verdict','source/acceptance-report.json'),('received','received.json'),('export','outcome.json')]:
    packet=msg(d/'messages'/(event+'.json'),event,dict(info,version=req['candidate_sha256'],run_id=d.name),folder=d)
    orig=read(d/rec)
    for k in packet['data']:eq('delivery_'+event,packet['data'][k],orig[k])
eq("readback",report["deliveries"][0]["readback"],"MATCH")
eq("findings",report['findings'],[])
print("forward",dict(totals),flush=True)
async def back():
    par=StdioServerParameters(command=sys.executable,args=["-I","-B","-X","utf8","-m","yanji.mcp","--page",str(page),"--sha256",bound])
    async with Client(par) as client:
        async def call(name,**kw):
            output=await client.call_tool(name,kw)
            if output.is_error:raise RuntimeError(str(output.content[0])[:180])
            return json.loads(output.content[0].text)
        look={}
        for attempt,req,ob,source in steps:
            if ob["id"] not in look:look[ob["id"]]=await call("inspect_scope",node="task/tickets",rule_id=ob["id"],snapshot_sha256=bound)
            data=look[ob["id"]]
            eq("snapshot",data['snapshot_sha256'],bound)
            item,=[v for v in data['attempts']['items'] if v['node']=='attempt/tickets/'+attempt.name]
            eq("MCP_version",item["candidate_sha256"],req["candidate_sha256"])
            eq("MCP_status",item['status'],source['status'])
            for side in ['left','right']:
                v=item[side]
                if 'check_id' not in v:continue
                for key in ["reported","observed","evidence","adopted"]:eq("MCP_"+key,json.loads(v[key]),source[side]["value"])
                for key in ["reply","observation","proof"]:
                    ref=v[key]
                    actual=await call("read_record",node=item['node'],file_id=ref['file_id'],sha256=ref['sha256'],pointer=ref['pointer'],snapshot_sha256=bound)
                    eq('MCP_reference',json.loads(actual["text"]["items"]),source[side]["value"])
asyncio.run(back())
eq('read_only',begin,pin())
print('verified',json.dumps(dict(assertions=sum(totals.values()),kinds=totals,files=len(begin),snapshot=bound),ensure_ascii=False))

