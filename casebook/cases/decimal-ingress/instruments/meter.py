"""Stand-alone v1 peer. Copy the original measurement bytes without printing a float."""
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sys
import uuid

source, response, base = map(Path, sys.argv[1:])
raw = (source / "pair.json").read_bytes()
pair = raw.decode("ascii")
request = json.load(sys.stdin)
assert request["event"] == "check_request"
scope = {k:request[k] for k in ("task_id","object_id","version","contract_sha256","run_id")}
# The first two directories identify the case and the process lane.
# The checker receives the same command and reads only the corresponding host plan.
case, lane = response.resolve().relative_to(base.resolve()).parts[:2]
wire = base / case / lane / "wire"
records = (json.loads(path.read_bytes()) for path in (wire / "host").glob("*/record.json"))
plan, = (record for record in records if record.get("event") == "channel_host_plan")
assert all(plan[k] == v for k, v in scope.items())

def encoded(body, fragment=None):
    text = json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",",":"))
    if fragment is not None:
        assert text.count('"__fragment__"')==1
        text = text.replace('"__fragment__"', fragment)
    # Use the published legacy algorithm for the message digest.
    canonical = json.dumps(json.loads(text), sort_keys=True, ensure_ascii=False,
                           separators=(",",":"), allow_nan=False).encode("utf-8")
    digest = sha256(canonical).hexdigest()
    return text[:-1]+',"sha256":"'+digest+'"}'

def message(event, data, fragment=None, proof=None):
    return encoded(dict(scope,schema_version="yanji-message/1",kind="observation",source="checker",
                        event=event, recorded_at=datetime.now(timezone.utc).isoformat(),
                        reply_to=request["sha256"] if event=="observation" else None,
                        missing=[], evidence=proof or [], data=data),fragment)

def write_end(side,channel,actual):
    slot, = (s for s in plan["data"]["transfers"] if s["channel"]==channel)
    data = {k:v for k,v in slot.items() if k!="required"}
    data.update(plan_sha256=plan["sha256"],payload={"message":"__fragment__"})
    folder = wire / "checker" / uuid.uuid4().hex
    folder.mkdir(parents=True, exist_ok=False)
    (folder/"record.json").write_bytes(message("channel_"+side,data,actual).encode("utf-8"))

write_end("received", "check_request", json.dumps(request,ensure_ascii=False))
Path("readings.json").write_bytes(raw)
data = dict(check_id=request["data"]["check_id"], facts=dict(present=True,pair="__fragment__"),
            fact_validity=dict(present=True,pair=True),raw_evidence=["readings.json"],execution_complete=True)
proof=[dict(path="readings.json",sha256=sha256(raw).hexdigest())]
reply = message("observation",data,pair,proof)
write_end("sent","checker_findings",reply)
response.write_bytes(reply.encode("utf-8"))
