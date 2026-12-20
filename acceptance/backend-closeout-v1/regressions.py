"""Record the actual full-suite process result on each existing platform."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import subprocess
import sys

parser=argparse.ArgumentParser()
parser.add_argument('--output',type=Path,required=True)
parser.add_argument('--platform',required=True)
args=parser.parse_args()
root=Path(__file__).resolve().parents[2]
args.output.mkdir(parents=True,exist_ok=True)
command=[sys.executable,'-B','scripts/test_all.py']
start=datetime.now(timezone.utc).isoformat()
log=args.output/(args.platform+'.log')
with log.open('x',encoding='utf-8') as stream:
    result=subprocess.run(command,cwd=root,env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1',PYTHONIOENCODING='utf-8'),
                          stdout=stream,stderr=subprocess.STDOUT)
record=dict(command=command,cwd=str(root),exit_code=result.returncode,started_at=start,
            finished_at=datetime.now(timezone.utc).isoformat(),python=sys.version,platform=platform.platform())
(args.output/(args.platform+'-result.json')).write_text(json.dumps(record,indent=2)+'\n',encoding='utf-8')
(args.output/(args.platform+'-exit.txt')).write_text(str(result.returncode)+'\n',encoding='utf-8')
print(json.dumps(record,indent=2))
raise SystemExit(result.returncode)
