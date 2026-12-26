"""Copy a candidate for frozen-contract validation with the exact original design.

The working checkout is not modified. The sole normalized file is the design
HTML, whose bytes must match the original frozen plan. Every copy is inventoried.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

p=argparse.ArgumentParser()
p.add_argument('--source',type=Path,required=True)
p.add_argument('--architecture',type=Path,required=True)
p.add_argument('--output',type=Path,required=True)
a=p.parse_args()
source,output=a.source.resolve(),a.output.resolve()
if output.exists() or source==output or output.is_relative_to(source):
    raise SystemExit('Choose a new validation directory outside the checkout')
plan=json.loads((source/'acceptance/backend-closeout-v1/frozen-plan.json').read_text(encoding='utf8'))
architecture=a.architecture.read_bytes()
digest=lambda b:hashlib.sha256(b).hexdigest()
if digest(architecture)!=plan['architecture_sha256']:
    raise SystemExit('The supplied HTML is not the original frozen architecture')
names=subprocess.check_output(['git','ls-files','-c','-o','--exclude-standard','-z'],cwd=source).decode('utf8').split('\0')
output.mkdir(parents=True)
originals={}; copied={}
design='docs/architecture/yanji-architecture.html'
for name in sorted(set(filter(None,names))):
    path=source/name
    if not path.is_file(): continue
    raw=path.read_bytes(); originals[name]=digest(raw)
    target=output/name; target.parent.mkdir(parents=True,exist_ok=True)
    target.write_bytes(architecture if name==design else raw)
    copied[name]=digest(target.read_bytes())
differences=[name for name in copied if originals[name]!=copied[name]]
if differences not in ([],[design]):
    raise SystemExit('Unexpected source differences')
for name, expected in plan['baseline_files'].items():
    if digest((output/name).read_bytes())!=expected:
        raise SystemExit('Frozen source or test changed: '+name)
record=dict(source=str(source),validation_copy=str(output),original_architecture=str(a.architecture.resolve()),
    original_architecture_sha256=digest(architecture),normalized_files=differences,
    checkout_files=originals,validation_files=copied,
    meaning='Production code and tests copied byte for byte; original design supplied separately; no checkout file changed.')
receipt=output.with_name(output.name+'-preparation.json')
receipt.write_text(json.dumps(record,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
print(receipt)
