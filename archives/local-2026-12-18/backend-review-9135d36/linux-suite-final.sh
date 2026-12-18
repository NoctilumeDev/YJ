set -eu
recv=/mnt/c/Users/lenovo/.codex/worktrees/yanji-3l/receipts
root=$(cat "$recv/where-product-final")
cd "$root"
python3 -B scripts/test_all.py > "$recv/linux-final/all-tests.log" 2>&1
tail -7 "$recv/linux-final/all-tests.log"

