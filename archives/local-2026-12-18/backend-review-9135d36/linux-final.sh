set -eu
recv=/mnt/c/Users/lenovo/.codex/worktrees/yanji-3l/receipts
root=$(mktemp -d "$HOME/yanji-final.XXXXXXXX")
echo "$root" > "$recv/where-final"
tar -xf "$recv/final.tar" -C "$root"
cd "$root"
python3 -B scripts/test_all.py > "$recv/final-linux-tests.log" 2>&1
tail -8 "$recv/final-linux-tests.log"

