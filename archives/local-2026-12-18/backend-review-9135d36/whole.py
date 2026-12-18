import sys, json, subprocess as sp, time, shutil, hashlib, traceback
from pathlib import Path
from yanji.dossier import build_dossier
from yanji.inspection.snapshot import Snapshot
from yanji.reconcile import reconcile
source, root = [Path(s).resolve() for s in sys.argv[1:3]]
trial = source / "scripts/try_ticket_loop.py"
cmd=[sys.executable, "-I", "-B", "-X", "utf8", str(trial), str(root)]
def run(*args):
    p=sp.run(cmd+list(args),capture_output=True)
    if p.returncode: raise ValueError(p.stderr.decode('utf-8','replace'))
    result=json.loads(p.stdout)
    print(args[0],json.dumps(result)[:310],flush=True)
    return result
def read(p):return json.loads(p.read_bytes())
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def pin(folder):
    return {str(p.relative_to(root)):digest(p) for p in folder.rglob('*') if p.is_file()}
r=run("prepare")
run("confirm","--digest",r["draft_sha256"])
first=run("check")
assert first["status"]=="FAIL",first
task=root/"store/tickets"
before=pin(task/"attempts"/first["attempt"])
with sp.Popen(cmd+["repair"],stdout=sp.PIPE,stderr=sp.PIPE) as worker:
    try:
        for i in range(600):
            files=list((root/"mailbox").glob("*/order.json"))
            if files and files[0].stat().st_size: break
            if worker.poll() is not None: raise RuntimeError(worker.stderr.read())
            time.sleep(.1)
        order,=files
        orig=read(order)
        candidate = root/"workspace/reserve.py"
        shutil.copyfile(source/"examples/tickets/fixed/reserve.py",candidate)
        submission=dict(order_sha256=orig["sha256"],file_sha256=digest(candidate), report="Sample repair")
        (order.parent/"submission.json").write_text(json.dumps(submission),encoding="utf8")
        (order.parent/"ready").touch()
        out,err=worker.communicate(timeout=90)
        if worker.returncode: raise RuntimeError(err)
    finally:
        if worker.poll() is None:worker.kill()
fixed=json.loads(out)
print("repair",fixed["status"],fixed["attempt"],flush=True)
assert fixed["status"]=="VERIFIED"
run("decide","--attempt",fixed["attempt"],"--choice","export")
assert before==pin(task/"attempts"/first["attempt"])
origfiles=pin(root)
result=run("review","--output",str(root/"review"),"--explain")
pins=[v["plan_sha256"] for d in (first,fixed) for v in d['captures']]
args=dict(channels=root/"channels",pins=pins)
op=[("tickets",root/file) for file in ("draft.json","confirmation.json","check-permission.json","repair-permission.json","decision.json")]
build_dossier(root/"store",root/"guide",{"tickets":"Tickets"},web=True,portable=True,operator_records=op,deliveries=[("tickets",root/"export")],**args)
page=root/"guide/index.html"
view=Snapshot(page,digest(page))
rules=[row["id"] for row in read(root/"contract.json")["obligations"]]
for rule in rules:
    items=view.scope("task/tickets",rule_id=rule)["attempts"]["items"]
    assert [row["verdict"] for row in items]==["FAIL","PASS"],rule
assert all(digest(root/p)==v for p,v in origfiles.items())
print("readback",len(rules),len(origfiles),result,flush=True)

