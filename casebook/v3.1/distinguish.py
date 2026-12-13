"""Find pairs that a named view cannot separate. Pure standard library.
The caller supplies the contract, groups, independently qualified answers and fields.
No score for completeness of the supplied world list, independence or truth is implied.
"""
from collections import Counter, defaultdict
import argparse
import json
from decimal import Decimal, InvalidOperation
from pathlib import Path


def check(ok, details):
    if not ok:
        raise ValueError(details)


def exact_decimal(token):
    try:
        result=Decimal(token)
    except InvalidOperation as exc:
        raise ValueError("decimal outside the supported range") from exc
    check(result.is_finite(),"non-finite number")
    return result


def canonical(v):
    """A typed key. Decimal equality uses exact value, independent of scale."""
    if isinstance(v,dict):
        return "object",tuple((k,canonical(x)) for k,x in sorted(v.items()))
    if isinstance(v,list):
        return "array",tuple(map(canonical,v))
    if isinstance(v,(Decimal,float)):
        # An in-memory float may already have lost information upstream.
        return "decimal",exact_decimal(str(v))
    check(type(v) in (int,bool,str,type(None)),"not a JSON value")
    return type(v).__name__,v


def report_json(v,level=0):
    """Keep the decimal tokens in witnesses instead of converting them to floats."""
    if isinstance(v,(dict,list)):
        obj=isinstance(v,dict)
        left,right=("{","}") if obj else ("[","]")
        if not v:
            return left+right
        items=([json.dumps(k,ensure_ascii=False)+": "+report_json(x,level+1) for k,x in v.items()]
               if obj else [report_json(x,level+1) for x in v])
        indent="  "*level
        return left+"\n"+indent+"  "+(",\n"+indent+"  ").join(items)+"\n"+indent+right
    if isinstance(v,Decimal):
        check(v.is_finite(),"non-finite witness")
        value=str(v)
        return value if "." in value or "E" in value else value+".0"
    return json.dumps(v,ensure_ascii=False,allow_nan=False)


def decode(raw):
    def distinct(items):
        v=dict(items)
        check(len(v)==len(items),"duplicate member")
        return v
    out=json.loads(raw,object_pairs_hook=distinct,parse_float=exact_decimal,parse_constant=exact_decimal)
    canonical(out)
    return out


def text(s):
    return isinstance(s,str) and s.strip()!=""


def unique(seq,name,allow_empty=False):
    check(isinstance(seq,list) and (allow_empty or seq) and all(map(text,seq)) and len(seq)==len(set(seq)),name)
    return set(seq)


def validate(task):
    check(set(task)=={"format","topic","questions","fields","views","worlds"},"task members")
    check(task["format"]=="casebook-3/view/1" and text(task["topic"]),"format")
    fields=unique(task["fields"],"field names")
    questions=unique(task["questions"],"question names")
    check(isinstance(task["views"],dict) and task["views"] and all(map(text,task["views"])),"view names")
    for key,selection in task["views"].items():
        check(unique(selection,"view "+key,True)<=fields,"undeclared field in view")
    seen=set()
    base={"id","group","source","observed","answers"}
    check(isinstance(task["worlds"],list) and task["worlds"],"no worlds")
    for world in task["worlds"]:
        check(base<=world.keys()<=base|{"claims"} and all(text(world[k]) for k in ("id","group","source")),
              "world members")
        i=world["id"]
        check(i not in seen,"repeated world")
        seen.add(i)
        check(isinstance(world["observed"],dict) and world["observed"].keys()<=fields,"undeclared observation")
        check(isinstance(world["answers"],dict) and set(world["answers"])==questions,"answer coverage")
        check(isinstance(world.get("claims",{}),dict),"claims")
        for key,statements in world.get("claims",{}).items():
            check(key in task["views"] and isinstance(statements,dict) and statements.keys()<=questions,
                  "statement scope")
    return task


def different(counter):
    # Sum all unordered pairs of states whose answer differs.
    return (sum(counter.values())**2-sum(n*n for n in counter.values()))//2


def analyze(task):
    validate(task)
    worlds=task["worlds"]
    results={}
    for question in task["questions"]:
        truth={w["id"]:canonical(w["answers"][question]) for w in worlds}
        blocks=defaultdict(Counter)
        for w in worlds:
            blocks[w["group"]][truth[w["id"]]]+=1
        den=sum(different(group) for group in blocks.values())
        views={}
        for name,fields in task["views"].items():
            equiv=defaultdict(list)
            for w in worlds:
                projection={k:w["observed"][k] for k in fields if k in w["observed"]}
                equiv[(w["group"],canonical(projection))].append(w)
            collisions=0
            ambiguous_rows=0
            first=None
            conflict_groups=set()
            claims=Counter()
            for (scope,obs),same in equiv.items():
                counts=Counter(truth[w["id"]] for w in same)
                if len(counts)>1:
                    conflict_groups.add(scope)
                    collisions+=different(counts)
                    ambiguous_rows+=len(same)
                    if first is None:
                        one=same[0]
                        two=next(w for w in same if truth[w["id"]]!=truth[one["id"]])
                        visible={k:one["observed"][k] for k in fields if k in one["observed"]}
                        first=dict(group=scope,visible=visible,
                                   pair=[{"id":w["id"],"answer":w["answers"][question],"source":w["source"]}
                                         for w in (one,two)])
                for w in same:
                    answers=w.get("claims",{}).get(name,{})
                    if question not in answers:
                        continue
                    label=("contradicted" if canonical(answers[question])!=truth[w["id"]]
                           else "also_compatible_with_a_different_answer" if len(counts)>1
                           else "consistent_in_this_set")
                    claims[label]+=1
            outcome=("NO_CONTRAST" if not den else "COLLISION" if collisions else "NO_COLLISION_OBSERVED")
            views[name]=dict(status=outcome,unresolved_pairs=collisions,ambiguous_worlds=ambiguous_rows,
                             groups_with_collision=len(conflict_groups),witness=first,claims=dict(claims))
        for a,x in task["views"].items():
            for b,y in task["views"].items():
                if set(x)<=set(y):
                    check(views[b]["unresolved_pairs"]<=views[a]["unresolved_pairs"],"refinement consistency")
        results[question]=dict(contrast_pairs=den,groups_with_contrast=sum(len(v)>1 for v in blocks.values()),
                               views=views)
    return dict(topic=task["topic"],worlds=len(worlds),groups=len({w["group"] for w in worlds}),questions=results)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question",type=Path)
    parser.add_argument("--require-separation",action="store_true",
                        help="return 2 on a collision, a constant exercise or a contradicted statement")
    args=parser.parse_args()
    result=analyze(decode(args.question.read_bytes()))
    print(report_json(result))
    if args.require_separation and any(v["status"]!="NO_COLLISION_OBSERVED" or v["claims"].get("contradicted")
                                      for q in result["questions"].values() for v in q["views"].values()):
        raise SystemExit(2)
