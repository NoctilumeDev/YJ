set -eu
recv=/mnt/c/Users/lenovo/.codex/worktrees/yanji-3l/receipts
root=$(mktemp -d "$HOME/yanji-product.XXXXXXXX")
echo "$root" > "$recv/where-product-final"
tar -xf "$recv/final2.tar" -C "$root"
cd "$root"
python3 -m venv --without-pip v
v/bin/python -I -c 'import zipfile,sysconfig,sys;zipfile.ZipFile(sys.argv[1]).extractall(sysconfig.get_paths()["purelib"])' "$recv/wheels/final2/veritrail_testlab-0.5.1-py3-none-any.whl"
mkdir "$recv/linux-final"
v/bin/python -I -B scripts/run_product_domains.py --output product > "$recv/linux-final/product.log" 2>&1
v/bin/python -I -B scripts/run_domains.py --output domains > "$recv/linux-final/domains.log" 2>&1
v/bin/python -I -B scripts/run_method_controls.py --output controls > "$recv/linux-final/controls.log" 2>&1
PYTHONPATH=src:tests python3 -B -m unittest test_runtime_boundaries test_product_store test_product_proof test_delivery_trace -v > "$recv/linux-final/targeted.log" 2>&1
tar -cf "$recv/linux-final/raw.tar" product domains controls
tail -5 "$recv/linux-final/targeted.log"

