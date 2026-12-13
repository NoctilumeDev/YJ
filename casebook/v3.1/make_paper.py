"""Rerender an existing paper with new opaque question and event labels.
Equivalent labels within each question stay equivalent. This changes no historical event.
The output is for open-book practice, with a separate question-only artifact.
"""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED
import argparse
import json
import re

HERE=Path(__file__).resolve().parent
DATA=HERE/"source"
PINS={
    "semantic-questions.json":"bbcf4cd131acb8cf21a540bd20bfa8525c91dc5d74bf4196a170fc5295a306e4",
    "semantic-key.json":"bb1a29abf5d92e097eb6e214ad74e76997a20401a5ca44001fc946e691431309",
    "score_questions.py":"46d1b13e6ee6c8265c49abd3400e4e5c611575344e598bd094205ceea72c770a",
}


def require(ok,why):
    if not ok:
        raise ValueError(why)


def readable(value):
    return (json.dumps(value,indent=2,ensure_ascii=False,allow_nan=False)+"\n").encode("utf8")


def key(value):
    raw=json.dumps(value,sort_keys=True,allow_nan=False,separators=(",",":")).encode()
    return sha256(raw).hexdigest()


def create(dest,seed):
    require(re.fullmatch("[A-Za-z0-9_-]{1,64}",seed),"use 1-64 letters, digits, underscores or dashes")
    content={p:(DATA/p).read_bytes() for p in PINS}
    require({p:sha256(c).hexdigest() for p,c in content.items()}==PINS,"source inventory")
    initial=json.loads(content["semantic-questions.json"])
    keybook=json.loads(content["semantic-key.json"])
    require(len(initial)==len(keybook)==82 and {x["id"] for x in initial}==keybook.keys(),"coverage")
    paper=[]
    lookup={}
    translation={}
    for first in initial:
        x=deepcopy(first)
        old=x["id"]
        require(key(x["input"])==x["input_digest"],"original input")
        new=key(["exercise",seed,old])[:20]
        x["id"]=new
        if x["task"] in ("m6","m7","m8"):
            names={}
            for row in x["input"]:
                name=row["run"]
                if isinstance(name,str) and name.strip():
                    names[name]="event-"+key(["event",seed,old,name])[:24]
                    row["run"]=names[name]
            require(len(names)==len(set(names.values())),"alias collision")
        x["input_digest"]=key(x["input"])
        paper.append(x)
        lookup[new]=keybook[old]
        translation[new]=old
    paper.sort(key=lambda x:x["id"])
    require(len(translation)==len(paper)==len({x["input_digest"] for x in paper}),"new inventory")
    # Both bindings are updated. Scoring logic and individual expected answers remain fixed.
    files={"semantic-questions.json":readable(paper),"semantic-key.json":readable({k:lookup[k] for k in sorted(lookup)})}
    script=content["score_questions.py"]
    for name,data in files.items():
        require(script.count(PINS[name].encode())==1,name)
        script=script.replace(PINS[name].encode(),sha256(data).hexdigest().encode())
    files["score_questions.py"]=script
    files["mapping.json"]=readable(dict(seed=seed,original_id=translation))
    dest.mkdir(exist_ok=False,parents=True)
    grade=dest/"grader"
    grade.mkdir()
    for name,b in files.items():
        (grade/name).write_bytes(b)
    sheet={"semantic-questions.json":files["semantic-questions.json"],
           "registration.json":(DATA/"registration.json").read_bytes(),
           "README.zh-CN.md":(DATA/"rules.zh-CN.md").read_bytes()}
    with ZipFile(dest/"paper.zip","x") as z:
        for name,b in sheet.items():
            info=ZipInfo(name,(2026,12,13,0,0,0))
            info.create_system=3
            info.external_attr=0o100644<<16
            z.writestr(info,b,compress_type=ZIP_DEFLATED,compresslevel=6)
    return {"questions":len(paper),"paper_sha256":sha256((dest/"paper.zip").read_bytes()).hexdigest(),
            "inputs_sha256":sha256(sheet["semantic-questions.json"]).hexdigest()}


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("directory",type=Path)
    p.add_argument("seed",help="fresh label for each edition")
    ns=p.parse_args()
    print(json.dumps(create(ns.directory,ns.seed),indent=2))
