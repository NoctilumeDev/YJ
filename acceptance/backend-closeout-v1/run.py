"""Run the frozen closeout scenarios in a new directory and retain every original.

python acceptance/backend-closeout-v1/run.py --output D:/yj-closeout-new
This records test observations, not the final acceptance decision. review.py
separately rereads the files and creates the obligation ledger and M bundle.
"""
import argparse
from contextlib import redirect_stdout, redirect_stderr
from datetime import datetime, timezone
import hashlib
import inspect
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[2]
PLAN = ROOT / 'acceptance/backend-closeout-v1/frozen-plan.json'
PLAN_SHA = '09bceb0b8972381a45547fbc9eb9abf254b8ca55f4c7707c51027c9589bf505c'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n',encoding='utf-8')


def snapshot(output):
    baseline=json.loads(PLAN.read_text(encoding='utf-8'))['baseline_commit']
    try:
        git_root=Path(subprocess.check_output(['git','rev-parse','--show-toplevel'],cwd=ROOT,stderr=subprocess.DEVNULL,text=True).strip()).resolve()
    except (OSError,subprocess.CalledProcessError):
        git_root=None
    if git_root==ROOT:
        paths=subprocess.check_output(['git','ls-files','-c','-o','--exclude-standard','-z'],cwd=ROOT).decode('utf-8').split('\0')
        head=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
        patch=subprocess.check_output(['git','diff','--binary','HEAD'],cwd=ROOT)
    else:
        # A source.zip restored into a fresh folder has no Git administrative state.
        paths=[p.relative_to(ROOT).as_posix() for p in ROOT.rglob('*')
               if p.is_file() and not any(part in {'.git','__pycache__'} for part in p.relative_to(ROOT).parts)]
        head=None
        patch=b'No Git metadata in restored source snapshot. See source-manifest.json.\n'
    files = {p:sha(ROOT/p) for p in sorted(set(paths)) if p and (ROOT/p).is_file()}
    with zipfile.ZipFile(output/'source.zip','x',zipfile.ZIP_DEFLATED) as archive:
        for p in files:
            archive.write(ROOT/p,p)
    value={'baseline_commit':baseline,'head':head,
           'files':files,'archive':{'path':'source.zip','sha256':sha(output/'source.zip')}}
    save(output/'source-manifest.json',value)
    (output/'changes.patch').write_bytes(patch)
    return value


class Results(unittest.TextTestResult):
    def __init__(self,*a,**k):
        super().__init__(*a,**k)
        self.records=[]
        self.outcomes={}
    def startTest(self,test):
        self.started=time.monotonic()
        super().startTest(test)
    def addSuccess(self,test):
        self.outcomes[test.id()]='PASSED'
        super().addSuccess(test)
    def addFailure(self,test,err):
        self.outcomes[test.id()]='FAILED'
        super().addFailure(test,err)
    def addError(self,test,err):
        self.outcomes[test.id()]='ERROR'
        super().addError(test,err)
    def addSkip(self,test,reason):
        self.outcomes[test.id()]='SKIPPED'
        super().addSkip(test,reason)
    def addSubTest(self,test,subtest,err):
        if err:
            self.outcomes[test.id()]='FAILED'
        super().addSubTest(test,subtest,err)
    def stopTest(self,test):
        method=getattr(test,test._testMethodName)
        self.records.append({'test':test.id(),'status':self.outcomes.get(test.id(),'UNKNOWN'),
                             'duration_seconds':time.monotonic()-self.started,
                             'injection_and_assertions':{'file':str(Path(inspect.getsourcefile(method)).relative_to(ROOT)),
                                                        'line':inspect.getsourcelines(method)[1]}})
        super().stopTest(test)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    output=args.output.resolve()
    if output==ROOT or ROOT in output.parents:
        raise SystemExit('Evidence output must be outside the source snapshot')
    output.mkdir(parents=True,exist_ok=False)
    if sha(PLAN)!=PLAN_SHA:
        raise SystemExit('Frozen plan changed')
    plan=json.loads(PLAN.read_text(encoding='utf-8'))
    changed=[p for p,digest in plan['baseline_files'].items() if sha(ROOT/p)!=digest]
    if changed:
        raise SystemExit('Frozen baseline files changed: '+repr(changed))
    original=snapshot(output)
    os.environ['YJ_RETAIN_TEST_EVIDENCE']='1'
    os.environ['PYTHONDONTWRITEBYTECODE']='1'
    os.environ['PYTHONIOENCODING']='utf-8'
    sys.dont_write_bytecode=True
    (output/'fixtures').mkdir()
    tempfile.tempdir=str(output/'fixtures')
    sys.path[:0]=[str(ROOT/'src'),str(ROOT/'tests')]
    suite=unittest.defaultTestLoader.discover(str(ROOT/'tests'),pattern='test_closeout_*.py')
    command=[sys.executable,*sys.argv]
    started=datetime.now(timezone.utc).isoformat()
    with (output/'scenarios.log').open('w',encoding='utf-8') as log, redirect_stdout(log), redirect_stderr(log):
        result=unittest.TextTestRunner(stream=log,verbosity=2,resultclass=Results).run(suite)
    text=(output/'scenarios.log').read_text(encoding='utf-8')
    roots={m.group(1):m.group(2).strip() for m in re.finditer(r'^EVIDENCE (\S+) (.+)$',text,re.M)}
    for row in result.records:
        row['originals']=roots.get(row['test'])
    originals={p.relative_to(output).as_posix():sha(p) for p in sorted((output/'fixtures').rglob('*')) if p.is_file()}
    save(output/'originals-manifest.json',{'files':originals})
    changed=[p for p,digest in original['files'].items() if sha(ROOT/p)!=digest]
    total=sum(p.stat().st_size for p in output.rglob('*') if p.is_file())
    record={'command':command,'started_at':started,'finished_at':datetime.now(timezone.utc).isoformat(),
            'python':sys.version,'platform':platform.platform(),'source_manifest_sha256':sha(output/'source-manifest.json'),
            'frozen_plan_sha256':PLAN_SHA,'tests':result.records,'run_success':result.wasSuccessful(),
            'exit_code':0 if result.wasSuccessful() else 1,'candidate_changed_during_run':changed,
            'evidence_bytes':total,'evidence_budget_bytes':plan['resource_budget']['max_evidence_bytes'],
            'scenarios_log':{'path':'scenarios.log','sha256':sha(output/'scenarios.log')},
            'originals_manifest':{'path':'originals-manifest.json','sha256':sha(output/'originals-manifest.json')},
            'meaning':'test observations only; not final acceptance or human authorization'}
    save(output/'run.json',record)
    print(json.dumps({k:record[k] for k in ['run_success','candidate_changed_during_run','evidence_bytes']},indent=2))
    print(str(output/'run.json'))
    return int(not result.wasSuccessful() or bool(changed) or total>record['evidence_budget_bytes'])


if __name__=='__main__':
    raise SystemExit(main())
