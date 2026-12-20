"""Install the retained snapshot in a new local venv and exercise real CLI actions.

No network or runtime dependencies are installed. Existing setuptools/wheel are
used only for the local build. The user/global installation is never replaced.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--run',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    output=args.output.resolve(); output.mkdir(parents=True,exist_ok=False)
    source=output/'source'; source.mkdir()
    manifest=json.loads((args.run/'source-manifest.json').read_text(encoding='utf-8'))
    archive=args.run/'source.zip'
    assert hashlib.sha256(archive.read_bytes()).hexdigest()==manifest['archive']['sha256']
    with zipfile.ZipFile(archive) as z:
        z.extractall(source)
    env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1',PYTHONIOENCODING='utf-8',PIP_DISABLE_PIP_VERSION_CHECK='1')
    env.pop('PYTHONPATH',None)
    steps=[]
    def run(label,argv,success=True):
        start=datetime.now(timezone.utc).isoformat()
        process=subprocess.run([str(a) for a in argv],cwd=output,env=env,capture_output=True)
        (output/(label+'.stdout')).write_bytes(process.stdout)
        (output/(label+'.stderr')).write_bytes(process.stderr)
        steps.append(dict(label=label,command=[str(a) for a in argv],exit_code=process.returncode,
                          started_at=start,finished_at=datetime.now(timezone.utc).isoformat()))
        (output/'commands.json').write_text(json.dumps(steps,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        assert (process.returncode==0)==success,(label,process.returncode,process.stderr.decode('utf-8',errors='replace')[-1500:])
        return process.stdout
    run('venv',[sys.executable,'-m','venv','--without-pip','--system-site-packages',output/'venv'])
    py=output/'venv'/('Scripts/python.exe' if os.name=='nt' else 'bin/python')
    run('install',[py,'-I','-m','pip','install','--no-deps','--no-build-isolation','--no-index','--ignore-installed',source])
    location=json.loads(run('location',[py,'-I','-c',
        "import json,yanji; import importlib.metadata as m; print(json.dumps({'path':yanji.__file__,'dependencies':m.requires('veritrail-testlab')}))"]))
    assert (output/'venv') in Path(location['path']).parents,location
    assert all('extra ==' in v for v in (location['dependencies'] or [])),location
    def cli(label,*arguments,success=True):
        return run(label,[py,'-I','-B','-m','yanji',*arguments],success)
    example=json.loads(cli('sample','sample','--domain','ledger','--output',output/'example'))
    shutil.copyfile(example['repair'],Path(example['workspace'])/'candidate.py')
    store=output/'host'; key=output/'operator.key'; confirmation=output/'confirmation.json'
    cli('key','operator-keygen','--output',key)
    cli('confirm','--store',store,'confirm-task','--task','installed','--source',example['contract'],
        '--workspace',example['workspace'],'--key',key,'--output',confirmation)
    cli('initialize','--store',store,'controlled-init','--task','installed','--contract',example['contract'],
        '--workspace',example['workspace'],'--confirmation',confirmation,'--operator-key',key)
    cli('unauthorized','--store',store,'verify','--task','installed',success=False)
    assert not list((store/'installed/attempts').glob('*'))
    permit=output/'verify-permission.json'
    cli('permit-check','--store',store,'authorize-action','--task','installed','--operation','verify','--key',key,'--output',permit)
    result=json.loads(cli('verify','--store',store,'verify','--task','installed','--permission',permit,'--operator-key',key))
    assert result['m_verdict']=='PASS',result
    grant=output/'deliver-permission.json'; target=output/'delivery'
    cli('permit-delivery','--store',store,'authorize-action','--task','installed','--operation','deliver',
        '--destination',target,'--key',key,'--output',grant)
    cli('deliver','--store',store,'deliver','--task','installed','--output',target,'--permission',grant,'--operator-key',key)
    assert (target/'artifact/candidate.py').read_bytes()==Path(example['repair']).read_bytes()
    cli('readback','--store',store,'reconcile','--task','installed','--delivery',target,'--output',output/'base-report')
    assert (output/'base-report/reconciliation.json').is_file()
    cli('dossier','--store',store,'dossier','--task','installed','--portable','--web','--output',output/'dossier')
    run('snapshot-read',[py,'-I','-B','-c',
        "from pathlib import Path; import hashlib; from yanji.inspection.snapshot import Snapshot; "
        "p=Path('dossier/index.html'); s=Snapshot(p,hashlib.sha256(p.read_bytes()).hexdigest()); print('READ_ONLY_SNAPSHOT_LOADED')"])
    summary=dict(status='PASSED',package=location,source_archive_sha256=manifest['archive']['sha256'],
                 original_M=result['m_verdict'],export_matches_candidate=True,commands='commands.json',
                 scope='Installed local controlled CLI, real SQLite checker, export, readback and read-only dossier',
                 external_integration='NOT_INTEGRATED')
    (output/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(str(output/'summary.json'))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
