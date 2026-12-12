"""Optional host and checker journals for actual public-message requests and replies."""
from __future__ import annotations

from pathlib import Path

from . import channels, exchange
from .artifacts import checked_path, paths_overlap


def _scope(request):
    return {k: request[k] for k in ("task_id", "object_id", "version", "contract_sha256", "run_id")}


def _save(root, manifest, side, check, direction, value):
    slot = channels.transfer(direction + "/" + check, direction, check_id=check)
    entry = channels.endpoint(side, **_scope(value), plan_sha256=manifest["sha256"],
                              route=slot, payload={"message": value})
    return channels.record(root, entry)


class CheckJournal:
    """Only the host's ends. A silent peer leaves visible gaps."""

    def __init__(self, root, contract, store, workspace):
        self.root = checked_path(Path(root), exists=False)
        self.checks = []
        reserved = [store, workspace]
        for check in contract["checks"]:
            adapter = check["adapter"]
            if adapter["kind"] == "command":
                reserved.append(Path(adapter["pack"]))
                if adapter.get("protocol") == exchange.PROTOCOL:
                    self.checks.append(check["id"])
        if not self.checks:
            raise ValueError("Select a public-message command checker to record handoffs")
        if any(paths_overlap(self.root, path) for path in reserved):
            raise ValueError("Keep the handoff folder separate from the workspace, store and checker")
        self.manifest = None
        self.pending = {"plan"} | {side + "/" + key for key in self.checks for side in ("sent", "received")}

    def begin(self, questions):
        first = questions[self.checks[0]]
        slots = []
        for check in self.checks:
            slots.append(channels.transfer("check_request/" + check, "check_request",
                                           check_id=check, required={"message": questions[check]}))
            slots.append(channels.transfer("checker_findings/" + check, "checker_findings", check_id=check))
        self.manifest = channels.plan(**_scope(first), transfers=slots, by_host=True)
        try:
            channels.record(self.root, self.manifest)
            self.pending.remove("plan")
        except channels.RECORD_ERRORS:
            pass  # A failed journal must not change the verification result.

    def capture(self, side, check, message):
        direction = "check_request" if side == "sent" else "checker_findings"
        try:
            _save(self.root, self.manifest, side, check, direction, message)
            self.pending.discard(side + "/" + check)
        except channels.RECORD_ERRORS:
            pass

    def summary(self):
        return {"plan_sha256": self.manifest["sha256"], "missing": sorted(self.pending),
                "scope": "host-ends-only", "checks": self.checks}


def checker_record(root, request, *, reply=None):
    """The checker calls this after reading stdin and again when handing off its response.

    Only consult the host's plans for the address. Never use a saved copy of
    the host's request or a receiver's response in place of the actual message.
    """
    exchange.validate(request, event="check_request")
    root = checked_path(Path(root))
    check = request["data"]["check_id"]
    plans = []
    for directory in checked_path(root / "host").iterdir():
        path = checked_path(directory / "record.json", exists=False)
        if not path.exists():
            continue
        try:
            plan = exchange.load(path, event="channel_host_plan")
        except ValueError:
            continue
        if _scope(plan) == _scope(request):
            plans.append(plan)
    if len(plans) != 1:
        raise ValueError("Expected one handoff plan for this check")
    if reply is None:
        return _save(root, plans[0], "received", check, "check_request", request)
    return _save(root, plans[0], "sent", check, "checker_findings", reply)


def append_findings(report, task, root, pins):
    """Add an explicitly requested cross-check. Keep the original verdicts."""
    task_id = report["task_id"]
    findings = report["findings"]

    def issue(code, zh, en, file=".", **extra):
        findings.append({"code": "CHANNEL_" + code, "file": file,
                         "zh": zh, "en": en, "task_id": task_id, **extra})

    try:
        review = channels.review_channels(root, pins=pins)
    except channels.RECORD_ERRORS:
        issue("UNAVAILABLE", "打不开指定的交接记录。", "Could not open the selected handoff records.")
        return
    rows = [row for row in review["records"] if row["task_id"] == task_id]
    if not any(row["side"] == "plan" for row in rows):
        issue("NO_TASK_PLAN", "找不到这项任务的交接清单。", "No handoff plan for this task.")
    if not pins:
        issue("UNPINNED", "没有另存的清单摘要，无法确认清单是否齐全。",
              "No independent plan digest. The list of handoffs may be incomplete.")
    runs = {item["attempt_id"] for item in report["attempts"]}
    for item in review["findings"] + match_check_files(task, task_id, runs, rows):
        if item.get("task_id") in (None, task_id):
            findings.append({**item, "code": "CHANNEL_" + item["code"]})
    report["channels"] = {"generated_at": review["generated_at"], "last_read_at": review["last_read_at"],
                          "limits": review["limits"], "pins": list(pins), "records": rows}



def match_check_files(task, task_id, run_ids, records):
    """Compare the journals with the saved attempt, even if both journals agree."""
    from veritrail.canonical import sha256_json
    from .contract import validate_contract
    from .reconcile import load_record

    findings = []
    for row in records:
        if row["source"] != "host" or row["side"] != "plan" or row["task_id"] != task_id:
            continue
        run = row["run_id"]
        digest = row["plan_sha256"]

        def issue(code, zh, en, **extra):
            findings.append(dict(task_id=task_id, run_id=run, code=code, file=row["path"],
                                 zh=zh, en=en, **extra))

        if run not in run_ids:
            issue("UNKNOWN_RUN", "该清单没有对应的验收轮次。", "No matching check for this host plan.")
            continue
        try:
            # Paths come from the selected store and its validated contract.
            attempt = checked_path(task / "attempts" / run)
            contract = validate_contract(load_record(attempt / "contract.json"))
            req = load_record(attempt / "request.json")
            if (not isinstance(req, dict) or req.get("attempt_id") != run or req.get("task_id") != task_id
                    or req.get("candidate_sha256") != row["version"] or contract["id"] != row["object_id"]
                    or req.get("contract_sha256") != row["contract_sha256"]
                    or sha256_json(contract) != row["contract_sha256"]):
                raise ValueError
        except channels.RECORD_ERRORS:
            issue("RUN", "程序列出的交接清单与验收记录对不上。",
                  "The host's plan does not match a recorded check.")
            continue
        for check in contract["checks"]:
            if check["adapter"].get("protocol") != exchange.PROTOCOL:
                continue
            key = check["id"]
            for route, side, filename in (("check_request", "sent", f"messages/request-{key}.json"),
                                          ("checker_findings", "received", f"checks/{key}/response.json")):
                ends = [r for r in records if r["plan_sha256"] == digest and r["channel"] == route
                        and r["check_id"] == key and r["side"] == side]
                try:
                    actual = sha256_json(load_record(attempt / filename))
                    if len(ends) == 1 and ends[0].get("public_message_sha256") == actual:
                        continue
                except channels.RECORD_ERRORS:
                    pass
                issue("ATTEMPT_COPY", "交接记录和验收保存的消息不同或缺失，请核对原件。",
                      "The journal and verification copy differ or are incomplete. Check the originals.",
                      transfer_id=route + "/" + key, attempt_file="attempts/" + run + "/" + filename)
    return findings
