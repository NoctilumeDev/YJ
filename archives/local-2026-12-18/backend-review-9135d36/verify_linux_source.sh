set -eu
recv=/mnt/c/Users/lenovo/.codex/worktrees/yanji-3l/receipts
root=$(cat "$recv/where-product-final")
cd "$root"
sha256sum src/yanji/store.py src/yanji/artifacts.py src/yanji/proof.py tests/test_runtime_boundaries.py
python3 -c 'import sys,platform;print(sys.version);print(platform.platform())'

