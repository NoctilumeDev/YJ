"""Exercise the serialized view boundary, using integer ratios as the independent key."""
from collections import Counter
from fractions import Fraction
from hashlib import sha256
from itertools import combinations
from pathlib import Path
import json
import re
import runpy

D=Path(__file__).resolve().parent
PIN="e9284cd8382f2697584087c1765aae15f04832a3b7a32747d504a3551a0ed9b3"
FIRST="8bd897d6a9229611b6ea5ad6d250f576ef63777df360a7e9a8dab3ae583015ef"
NUMBER="1.0000000000000001"


def need(ok,why):
    if not ok:
        raise ValueError(why)


def ratio(s):
    sign,whole,part,exponent=re.fullmatch(r"(-?)([0-9]+)(?:\.([0-9]+))?(?:[eE]([+-]?[0-9]+))?",s).groups()
    digits=part or ""
    exp=int(exponent or "0")-len(digits)
    need(abs(exp)<=5000,"outside this experiment")
    return Fraction(int(sign+whole+digits),10**max(0,-exp))*10**max(0,exp)


def key(x):
    if isinstance(x,dict):
        return ("object",frozenset((k,key(v)) for k,v in x.items()))
    if isinstance(x,list):
        return ("array",tuple(key(v) for v in x))
    return type(x).__name__,x


def answer(raw):
    worlds=json.loads(raw,parse_float=ratio)["worlds"]
    need([r["id"] for r in worlds]==["0","1","2"] and len({r["group"] for r in worlds})==1,"worlds")
    pairs=unresolved=0
    visible=set()
    for a,b in combinations(worlds,2):
        if key(a["answers"])!=key(b["answers"]):
            pairs+=1
            if key(a["observed"])==key(b["observed"]):
                unresolved+=1
                visible.update([a["id"],b["id"]])
    claims=Counter()
    for r in worlds:
        if key(r["claims"]["report"])!=key(r["answers"]):
            claims["contradicted"]+=1
        elif r["id"] in visible:
            claims["also_compatible_with_a_different_answer"]+=1
        else:
            claims["consistent_in_this_set"]+=1
    return dict(pairs=pairs,unresolved=unresolved,ambiguous=len(visible),claims=dict(claims))


def read(report):
    question=report["questions"]["Q"]
    row=question["views"]["report"]
    return dict(pairs=question["contrast_pairs"],unresolved=row["unresolved_pairs"],
                ambiguous=row["ambiguous_worlds"],claims=row["claims"])


def validate_witness(raw,printed):
    data=json.loads(printed,parse_float=ratio)
    rows={w["id"]:w for w in json.loads(raw,parse_float=ratio)["worlds"]}
    item=data["questions"]["Q"]["views"]["report"]
    witness=item["witness"]
    if read(data)["unresolved"]:
        need(witness and item["status"]=="COLLISION","missing pair")
        a,b=witness["pair"]
        need(key(a["answer"])!=key(b["answer"]),"same answer")
        for r in (a,b):
            row=rows[r["id"]]
            need(row["source"]==r["source"] and key(row["answers"]["Q"])==key(r["answer"]) and
                 key(row["observed"])==key(witness["visible"]),"lost precision in printed pair")
    else:
        need(witness is None and item["status"]=="NO_COLLISION_OBSERVED","unexpected pair")
    return read(data)


def main():
    plan=(D/"precision-plan.json").read_bytes()
    first=(D/"precision-first.json").read_bytes()
    need(sha256(plan).hexdigest()==PIN and sha256(first).hexdigest()==FIRST,"anchors")
    old=D/"prior"/"precision-original-distinguish.py"
    need(sha256(old.read_bytes()).hexdigest()==json.loads(plan)["old_reader"],"old reader")
    before,after=(runpy.run_path(str(p)) for p in (old,D/"distinguish.py"))
    samples=json.loads(first)
    results={}
    for field,row in samples.items():
        raw=row["serialized"]
        need(raw.count(NUMBER)==1,"change only one token")
        old_result=before["analyze"](before["decode"](raw))
        need(old_result==row["outcome"] and read(old_result)!=answer(raw),"first result")
        cases={}
        for name,token in [("original","1.0"),("changed",NUMBER),("restored_with_scale","1000e-3"),
                           ("in_range","1.125"),("exact_exponent","10000000000000001e-16"),
                           ("tiny","1e-600"),("large","1e+600"),("string",json.dumps(NUMBER)),
                           ("boolean","true"),("typed_integer","1"),("integer","9007199254740993")]:
            case=raw.replace(NUMBER,token)
            expected=answer(case)
            report=after["analyze"](after["decode"](case.encode()))
            checks=validate_witness(case,after["report_json"](report))
            need(read(report)==expected==checks,(field,name))
            cases[name]=checks
        need(cases["original"]==cases["restored_with_scale"] and cases["changed"]==cases["exact_exponent"],
             "scale and exponent")
        results[field]=dict(original_reader=read(old_result),new_reader=cases)
    # Format and relation controls independent of the magnitude question.
    controls=[]
    for raw in ['{"x":1.0,"x":1.0}','NaN','Infinity','-Infinity','[1.0e]']:
        try:
            after["decode"](raw)
        except ValueError:
            controls.append(raw)
        else:
            raise ValueError("invalid JSON or duplicate accepted")
    contrasts=[]
    for a,b,same in [('{"x":0,"y":1}','{"y":1,"x":0}',True),('{}','{"x":null}',False),
                     ("9007199254740992","9007199254740993",False),("1.0","1",False),
                     ("1e0","1.00",True),("0","false",False),("0.1","0.10000000000000001",False),
                     ('{"nested":[1.0]}','{"nested":[1.0000000000000001]}',False)]:
        need((key(json.loads(a,parse_float=ratio))==key(json.loads(b,parse_float=ratio)))==same,"reference")
        ll,rr=[after["canonical"](after["decode"](s)) for s in (a,b)]
        need((ll==rr)==same,(a,b))
        contrasts.append([a,b,same])
    return dict(plan=PIN,changes=results,legal_cases=sum(len(x["new_reader"]) for x in results.values()),
                format_rejections=controls,typed_contrasts=contrasts)


if __name__=="__main__":
    print(json.dumps(main(),indent=2,ensure_ascii=True))
