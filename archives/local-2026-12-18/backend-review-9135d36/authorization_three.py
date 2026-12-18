"""Three local authorization controls from tests/test_channels.py:170; no product edits."""
from collections import Counter
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import sys

from yanji import channels, exchange


def require(condition, detail):
    if not condition:
        raise AssertionError(detail)


def save(path, value):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def main():
    root = Path(sys.argv[1]).resolve()
    root.mkdir(parents=True, exist_ok=False)
    scope = dict(task_id="task", object_id="object", version="1" * 64,
                 contract_sha256="2" * 64, run_id="run")
    permit = channels.transfer("permit", "delivery_permission", delivery_id="D")
    actual = channels.transfer("actual", "delivery", delivery_id="D")
    seen = channels.transfer("seen", "readback", delivery_id="D")
    plan = channels.plan(
        **scope, transfers=[permit, actual, seen],
        actions=[dict(permission_id="permit", action_id="actual")],
        links=[dict(from_id="actual", from_field="digest", to_id="seen", to_field="digest")])
    target = dict(authorization_id="g", action="export", target="test")
    baseline = {
        "permit": dict(target, decision="allow", valid_from="2026-01-01T10:00:00Z",
                       revoked_at=None, expires_at="2026-01-01T11:00:00Z"),
        "actual": dict(target, acted_at="2026-01-01T10:03:00Z", digest="a"),
        "seen": {"digest": "a"},
    }
    result = {
        "scope": "local-record-comparison-only",
        "fixture": "tests/test_channels.py:test_permission_at_action_time_and_separate_readback",
        "python": sys.executable,
        "channels_file": channels.__file__,
        "channels_sha256": sha256(Path(channels.__file__).read_bytes()).hexdigest(),
        "script_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
        "plan_sha256": plan["sha256"],
        "cases": [],
    }
    for case in ("valid_permission", "revoked_permission", "missing_permission_source"):
        directory = root / case
        directory.mkdir()
        journal = directory / "journal"
        payloads = deepcopy(baseline)
        if case == "revoked_permission":
            payloads["permit"]["revoked_at"] = "2026-01-01T10:02:00Z"
        require(payloads["actual"] == baseline["actual"] and payloads["seen"] == baseline["seen"],
                "Action and readback changed")
        delta = [key for key in baseline["permit"]
                 if payloads["permit"][key] != baseline["permit"][key]]
        require(delta == (["revoked_at"] if case == "revoked_permission" else []), delta)
        channels.record(journal, plan)
        endpoints = []
        for slot in (permit, actual, seen):
            recipient_side = "available" if exchange.ROUTES[slot["channel"]][1] == "operator" else "received"
            for side in ("sent", recipient_side):
                if case == "missing_permission_source" and slot == permit and side == "sent":
                    continue
                message = channels.endpoint(side, **scope, route=slot, plan_sha256=plan["sha256"],
                                            payload=deepcopy(payloads[slot["transfer_id"]]))
                channels.record(journal, message)
                endpoints.append([slot["transfer_id"], side])
        before = {str(p.relative_to(journal)): sha256(p.read_bytes()).hexdigest()
                  for p in journal.rglob("*") if p.is_file()}
        report = channels.review_channels(journal, pins=[plan["sha256"]])
        after = {str(p.relative_to(journal)): sha256(p.read_bytes()).hexdigest()
                 for p in journal.rglob("*") if p.is_file()}
        require(before == after, "Review changed source records")
        require(report["expected_transfers"] == 3, "The denominator changed")
        require("delivery_eligible" not in report, "Review gained delivery authority")
        codes = Counter(item["code"] for item in report["findings"])
        expected = ({ } if case == "valid_permission" else {"AUTHORIZATION": 1}
                    if case == "revoked_permission" else {"MISSING": 1, "AUTHORIZATION": 1})
        require(codes == Counter(expected), (case, report["findings"]))
        if case == "revoked_permission":
            issue, = report["findings"]
            require(issue["transfer_id"] == "actual" and issue["permission_id"] == "permit",
                    issue)
            require("revoked" in issue["en"], issue)
        if case == "missing_permission_source":
            missing, = [i for i in report["findings"] if i["code"] == "MISSING"]
            require((missing["transfer_id"], missing["side"], missing["source"])
                    == ("permit", "sent", "operator"), missing)
            issue, = [i for i in report["findings"] if i["code"] == "AUTHORIZATION"]
            require("incomplete" in issue["en"], issue)
        save(directory / "inputs.json", {"payloads": payloads, "endpoints": endpoints,
                                         "changed_permission_fields": delta})
        save(directory / "review.json", report)
        row = dict(case=case, codes=dict(codes), endpoint_count=len(endpoints),
                   readback_digest=payloads["seen"]["digest"], unchanged_sources=True,
                   verdict_authority=False)
        result["cases"].append(row)
        print(json.dumps(row, ensure_ascii=False), flush=True)
    save(root / "result.json", result)
    print(json.dumps({"completed": len(result["cases"]), "output": str(root),
                      "channels_file": result["channels_file"],
                      "channels_sha256": result["channels_sha256"]}), flush=True)


if __name__ == "__main__":
    main()
