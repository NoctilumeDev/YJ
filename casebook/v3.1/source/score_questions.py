"""Standalone grader. It imports neither the reader nor the generator.
On external answers: no fields other than id, input_digest, output are accepted.
"""
from collections import Counter
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys

D=Path(__file__).resolve().parent
QUESTION="bbcf4cd131acb8cf21a540bd20bfa8525c91dc5d74bf4196a170fc5295a306e4"
KEY="bb1a29abf5d92e097eb6e214ad74e76997a20401a5ca44001fc946e691431309"


def check(test,where):
    if not test:
        raise ValueError(where)


def value(x):
    return json.dumps(x,allow_nan=False,sort_keys=True,ensure_ascii=True,separators=(",",":")).encode()


def sha(x):
    return hashlib.sha256(x).hexdigest()


def parse(x):
    def unique(rows):
        d=dict(rows)
        check(len(d)==len(rows),"duplicate key")
        return d
    parsed=json.loads(x,object_pairs_hook=unique)
    value(parsed)
    return parsed


def baseline(name,h):
    raw=(D/name).read_bytes()
    check(h==sha(raw),name)
    return parse(raw)


q=baseline("semantic-questions.json",QUESTION)
key=baseline("semantic-key.json",KEY)
tasks={a["id"]:a for a in q}
check(len(q)==len(tasks)==82 and key.keys()==tasks.keys(),"question inventory")
for a in q:
    check(sha(value(a["input"]))==a["input_digest"],a["id"])


def judge(entries):
    check(isinstance(entries,list),"expected list")
    counts=Counter()
    by_role=Counter()
    bad=[]
    by_key={}
    for index,r in enumerate(entries):
        if type(r)!=dict or set(r)!={"id","input_digest","output"} or type(r["id"])!=str:
            bad.append({"index":index,"error":"malformed"})
            continue
        t=r["id"]
        if t not in tasks:
            bad.append({"id":t,"error":"unregistered"})
        elif t in by_key:
            by_key[t]=None
            bad.append({"id":t,"error":"duplicate"})
        else:
            by_key[t]=r
    for ident,row in key.items():
        given=by_key.get(ident)
        topic=tasks[ident]["task"]
        role=row["role"]
        title=row["label"]
        if not given:
            if ident not in by_key:
                bad.append(dict(case=title,error="unanswered"))
            continue
        if given["input_digest"]!=tasks[ident]["input_digest"]:
            bad.append(dict(case=title,error="different input"))
            continue
        expected=row["expected"]
        got=given["output"]
        if value(got)!=value(expected):
            error="wrong answer"
            if topic=="predicate" and type(got)==list and got and got[0]==expected[0]:
                error="wrong reason"
            bad.append(dict(case=title,error=error,expected=expected,got=got))
            continue
        counts[topic]+=1
        by_role[role]+=1
    return dict(expected=len(key),answered=len(entries),credited=sum(counts.values()),by_task=counts,
                by_role=by_role,issues=bad,qualified=not bad and sum(counts.values())==len(key))


def probes():
    exact=[dict(id=t,input_digest=tasks[t]["input_digest"],output=r["expected"]) for t,r in key.items()]
    results={}
    def add(name,sample,expect,minimum=1):
        outcome=judge(sample)
        errors=Counter(err["error"] for err in outcome["issues"])
        check((not outcome["qualified"] and errors[expect]>=minimum) if expect else
              (outcome["qualified"] and not errors),(name,errors))
        results[name]={"credited":outcome["credited"],"errors":errors,"qualified":outcome["qualified"]}
    add("permuted",list(reversed(exact)),None)
    add("omitted",exact[1:],"unanswered")
    add("duplicate",exact[:-1]+[exact[0]],"duplicate")
    add("extra",exact+[{**exact[0],"id":"absent-slot"}],"unregistered")
    add("cross_input",[{**exact[0],"input_digest":exact[1]["input_digest"]}]+exact[1:],"different input")
    for title,replacement in [("always_pass",["consistent","matched"]),("always_fail",["inconsistent","rejected"]),
                              ("only_digest",["consistent","digest_valid"]),("wrong_reason",None)]:
        rows=deepcopy(exact)
        for t in rows:
            if tasks[t["id"]]["task"]=="predicate":
                t["output"]=replacement or [t["output"][0],"wrong_cause"]
        add(title,rows,"wrong answer" if replacement else "wrong reason",1 if replacement else 54)
    return results


if __name__=="__main__":
    if sys.argv[1:]==["--controls"]:
        print(json.dumps(probes(),indent=2))
    elif len(sys.argv)==2:
        report=judge(parse(Path(sys.argv[1]).read_bytes()))
        print(json.dumps(report,ensure_ascii=False,indent=2))
        if not report["qualified"]:
            raise SystemExit(2)
    else:
        raise SystemExit("score_questions.py FILE or --controls")
