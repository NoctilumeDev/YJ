import sys, os, traceback, json
from pathlib import Path
from yanji import proof, examples, reconcile
func = proof.create_acceptance_bundle_from_imported
def ex(**kwargs):
    kwargs['output'] = Path('\\\\?\\'+str(kwargs['output'].resolve()))
    return func(**kwargs)
proof.create_acceptance_bundle_from_imported=ex
for size in (116,140,160):
    root=Path((sys.argv[1]+str(size)).ljust(size,'z'))
    try:
        print("root",len(str(root)),flush=True)
        print(examples.demo(root),flush=True)
        print('review',reconcile.reconcile(root / "host", "demo", [root/"delivery"])["findings"],flush=True)
    except Exception:
        traceback.print_exc()

