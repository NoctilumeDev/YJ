import subprocess,tarfile,sys
from pathlib import Path
repo,out=map(Path,sys.argv[1:3])
out.mkdir(exist_ok=False)
with tarfile.open(out.with_suffix(".tar"),"w") as t:
 for n in subprocess.check_output(["git","ls-files","-z"],cwd=repo).decode().split("\0"):
  if n:t.add(repo/n,arcname=n,recursive=False)
with tarfile.open(out.with_suffix(".tar")) as t:t.extractall(out,filter='data')

