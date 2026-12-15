"""A scripted local worker, with no model or external services."""
import json
from pathlib import Path
import sys


request = json.load(sys.stdin)
path = Path("policy.json")
if request["feedback"]["m_verdict"] == "FAIL":
    policy = json.loads(path.read_bytes())
    policy["deduplicate_message"] = True
    path.write_text(json.dumps(policy), encoding="utf-8")
Path(sys.argv[1]).write_text(json.dumps({"action": "candidate"}), encoding="utf-8")
