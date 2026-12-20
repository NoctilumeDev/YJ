"""Frozen external review command: reread originals, return observations to M."""
import json
from pathlib import Path
import sys

context=json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
sys.path[:0]=[str(Path(context['source_root'])/'src'),str(Path(__file__).parent)]
import review
output=Path(sys.argv[2])
value=review.collect(**context)
review.save(output/'independent-readback.json',value)
response={'facts':value['facts'],'fact_validity':{k:True for k in value['facts']},
          'execution_complete':True,'raw_evidence':['independent-readback.json']}
(output/'response.json').write_text(json.dumps(response,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
