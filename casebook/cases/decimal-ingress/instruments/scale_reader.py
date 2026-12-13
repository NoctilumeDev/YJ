"""Instrument for a fixed-unit experiment. It reports readings, never the answer."""
from decimal import Decimal
import json
from pathlib import Path
import sys


def unique(fields):
    obj=dict(fields)
    if len(fields)!=len(obj):
        raise ValueError('duplicate field')
    return obj


if __name__=='__main__':
    src,out,scale=sys.argv[1:]
    scale=int(scale)
    if scale!=16:
        raise ValueError('this instrument reads units of 10^-16')
    raw=(Path(src)/'pair.json').read_bytes()
    Path('readings.json').write_bytes(raw)
    pair=json.loads(raw.decode('utf-8'),parse_float=Decimal,parse_int=Decimal,object_pairs_hook=unique)
    if set(pair)!=set(('a','b')) or any(type(x)!=Decimal or not x.is_finite() for x in pair.values()):
        raise ValueError('expected two finite numeric readings')
    units={}
    outside=[]
    for key,value in pair.items():
        n,d=value.as_integer_ratio()
        scaled,remainder=divmod(n*10**scale,d)
        if remainder:
            outside.append(key)
        else:
            units[key]=scaled
    Path('conversion.json').write_text(json.dumps(dict(scale=scale,outside=outside),indent=2),encoding='utf-8')
    answer=dict(facts=dict(present=True,pair={} if outside else units),
                fact_validity=dict(present=True,pair=not outside), execution_complete=not outside,
                raw_evidence=['readings.json','conversion.json'])
    with Path(out).open('x', encoding='utf-8',newline='\n') as f:
        print(json.dumps(answer,indent=2),file=f)
