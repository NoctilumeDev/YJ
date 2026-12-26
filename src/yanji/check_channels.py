"""Optional host and checker journals for actual public-message requests and replies."""
from __future__ import annotations

from pathlib import Path

from . import channels, exchange
from .artifacts import checked_path
from .record_io import load_record
from .recording import checker_record  # compatibility import for existing checker programs



def _checker_record(root, request, *, reply=None):
    """A checker addresses its actual input or output to one matching plan."""
    from .handoffs import Journal, SCOPE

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
        if all(plan[key] == request[key] for key in SCOPE):
            plans.append(plan)
    if len(plans) != 1:
        raise ValueError("Expected one handoff plan for this check")
    journal = Journal(root, None, plans[0], wire=root)
    if reply is None:
        return journal.emit("received", "check_request", request, key=check, read_input=True)
    return journal.emit("sent", "checker_findings", reply, key=check)


def run_route(task, run):
    """Read the chosen address as an identity. Never open a directory from a stored string."""
    try:
        record = load_record(task / "expected" / (run + ".json"))
        plan = record["manifest"]
        exchange.validate(plan, event="channel_host_plan")
        if (record["schema_version"] != "yanji-expected-handoffs/1"
                or plan["task_id"] != task.name or plan["run_id"] != run):
            return None
        chosen = record.get("selected_wire")
        if chosen is not None and (not isinstance(chosen, str) or not Path(chosen).is_absolute()):
            return None
        return (Path(chosen) if chosen else task / "communication" / run / "wire", plan)
    except channels.RECORD_ERRORS:
        return None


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
    # An explicit cross-check concerns this address. The task review reads
    # the plans for the other runs from their own locations.
    selected = set()
    for run in runs:
        route = run_route(task, run)
        if route and route[0] != Path(root).absolute():
            # An archived plan for the same run at another address is not the
            # active plan. Its own originals still undergo endpoint comparison.
            if not any(r.get("run_id") == run and r.get("plan_sha256") == route[1]["sha256"]
                       for r in rows):
                continue
        selected.add(run)
    inventories, gaps = check_inventories(task, task_id, selected, rows)
    for item in review["findings"] + gaps + match_check_files(task, task_id, runs, rows):
        if item.get("task_id") in (None, task_id):
            findings.append({**item, "code": "CHANNEL_" + item["code"]})
    report["channels"] = {"generated_at": review["generated_at"], "last_read_at": review["last_read_at"],
                          "limits": review["limits"], "pins": list(pins), "records": rows,
                          "contract_inventories": inventories}


def check_inventories(task, task_id, run_ids, records, *, unselected=None):
    """Start with the revision at each run's start, never the sender's list.

    This adapter covers public command checks. Each has one request and one
    reply, independent of how many rules use its results.
    """
    from veritrail.canonical import sha256_json
    from .contract import validate_contract
    from .store import inspect_history

    starts = inspect_history(task).started
    inventories, gaps = [], []
    for run in sorted(run_ids):
        state = starts.get(run, {})
        revision = state.get("revision")
        original = "contracts"
        plans = [row for row in records if row["task_id"] == task_id and row["run_id"] == run
                 and row["side"] == "plan" and row["source"] == "host"]

        def gap(code, zh, en, **more):
            gaps.append(dict(task_id=task_id, run_id=run, code=code, file=original,
                             zh=zh, en=en, **more))

        outside = (unselected or {}).get(run)
        try:
            if outside:
                request = load_record(task / "attempts" / run / "request.json")
                if (request["task_id"] != task_id or request["attempt_id"] != run
                        or request["candidate_sha256"] != outside["version"]
                        or request["contract_sha256"] != outside["contract_sha256"]):
                    raise ValueError
            if type(revision) is not int or revision < 1:
                raise ValueError
            original = f"contracts/{revision:04d}.json"
            contract = validate_contract(load_record(task / original, legacy=True))
            digest = sha256_json(contract)
            if digest != state.get("contract_sha256"):
                raise ValueError
        except channels.RECORD_ERRORS:
            gap("UNKNOWN_SCOPE", "找不到这轮开始时匹配的原合同，应查总数未知。",
                "Could not verify the contract for this run. The required count is unknown.")
            inventories.append(dict(task_id=task_id, run_id=run, contract_file=original,
                                    required_checks=None, plan_sha256=None))
            continue
        native = (any(p.get("wire_protocol") == exchange.HANDOFF_PROTOCOL for p in plans)
                  or not plans and (outside is not None or (task / "expected" / (run + ".json")).is_file()))
        keys = [check["id"] for check in contract["checks"] if check["adapter"]["kind"] == "command"
                and (native or check["adapter"].get("protocol") == exchange.PROTOCOL)]
        if not keys and not plans and not native:
            continue
        item = dict(task_id=task_id, run_id=run, contract_file=original, contract_sha256=digest,
                    required_checks=keys, plan_sha256=None, by_channel={})
        inventories.append(item)
        if (not plans and outside and outside["contract_sha256"] == digest
                and outside["object_id"] == contract["id"]):
            # The requested directory is outside the selection. This is a plan
            # reference only, never a claim that either endpoint was recorded.
            item.update(plan_sha256=outside["sha256"], wire_status="NOT_SELECTED")
            gap("WIRE_NOT_SELECTED", "这轮使用另选的信道目录。这里只列出原计划，未查阅该目录。",
                "This run used another directory. Only the saved plan is listed. Its endpoints were not inspected.")
            continue
        if (len(plans) != 1 or plans[0]["contract_sha256"] != digest
                or plans[0]["object_id"] != contract["id"]):
            gap("UNCONFIRMED_PLAN", f"合同有 {len(keys)} 项外部检查，找不到唯一匹配的交接清单，无法确认是否齐全。",
                f"The contract lists {len(keys)} external checks. No unique matching plan. Coverage is unknown.")
            continue
        plan = plans[0]
        item["plan_sha256"] = plan["plan_sha256"]
        ends = [r for r in records if r["side"] != "plan" and r["plan_sha256"] == plan["plan_sha256"]
                and all(r[k] == plan[k] for k in ("task_id", "run_id", "object_id", "version", "contract_sha256"))]
        for route, label, en_label in (("check_request", "请求", "requests"),
                                       ("checker_findings", "回复", "replies")):
            def ids(rows):
                return [r["check_id"] for r in rows if r["channel"] == route and r["check_id"]]

            planned = ids(plan["transfers"])
            count = channels.compare_inventory(keys, planned, ids(r for r in ends if r["side"] == "sent"),
                                               ids(r for r in ends if r["side"] == "received"))
            item["by_channel"][route] = count
            missing = count["missing"]["planned"]
            extra = count["extra"]["planned"]
            repeated = count["duplicates"]["planned"]
            if missing or extra or repeated:
                zh = f"合同要求 {len(keys)} 项，清单列了 {len(planned)} 条{label}。"
                en = f"The contract requires {len(keys)} checks. The plan lists {len(planned)} {en_label}."
                for names, a, b in ((missing, "漏列", "Missing"), (extra, "多列", "Extra"),
                                    (repeated, "重复", "Repeated")):
                    if names:
                        zh += a + " " + "、".join(names) + "。"
                        en += " " + b + " " + ", ".join(names) + "."
                gap("PLAN_SCOPE", zh, en, channel=route, missing=missing, extra=extra, repeated=repeated)
    return inventories, gaps



def match_check_files(task, task_id, run_ids, records):
    """Compare the journals with the saved attempt, even if both journals agree."""
    from veritrail.canonical import sha256_json
    from .contract import validate_contract

    findings = []
    for row in records:
        if row["source"] != "host" or row["side"] != "plan" or row["task_id"] != task_id:
            continue
        run = row["run_id"]
        digest = row["plan_sha256"]
        if (row.get("wire_protocol") == exchange.HANDOFF_PROTOCOL and not run.startswith("attempt-")
                and not any(t["channel"] in {"check_request", "checker_findings"} for t in row["transfers"])):
            # Native grants, Agent assignments and exports have their own
            # action coordinates. They do not claim to be verifier attempts.
            continue

        def issue(code, zh, en, **extra):
            findings.append(dict(task_id=task_id, run_id=run, code=code, file=row["path"],
                                 zh=zh, en=en, **extra))

        if run not in run_ids:
            issue("UNKNOWN_RUN", "该清单没有对应的验收轮次。", "No matching check for this host plan.")
            continue
        try:
            # Paths come from the selected store and its validated contract.
            attempt = checked_path(task / "attempts" / run)
            contract = validate_contract(load_record(attempt / "contract.json", legacy=True))
            req = load_record(attempt / "request.json", legacy=True)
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
            if check["adapter"]["kind"] != "command":
                continue
            key = check["id"]
            public = check["adapter"].get("protocol") == exchange.PROTOCOL
            request_file = f"messages/request-{key}.json" if public else "request.json"
            for route, side, filename in (("check_request", "sent", request_file),
                                          ("checker_findings", "received", f"checks/{key}/response.json")):
                if not any(t["channel"] == route and t["check_id"] == key for t in row["transfers"]):
                    continue  # The comparison with the original contract identifies missing plan entries.
                ends = [r for r in records if r["plan_sha256"] == digest and r["channel"] == route
                        and r["check_id"] == key and r["side"] == side]
                try:
                    actual = sha256_json(load_record(attempt / filename, legacy=True))
                    if len(ends) == 1 and ends[0].get("public_message_sha256") == actual:
                        continue
                except channels.RECORD_ERRORS:
                    pass
                issue("ATTEMPT_COPY", "交接记录和验收保存的消息不同或缺失，请核对原件。",
                      "The journal and verification copy differ or are incomplete. Check the originals.",
                      transfer_id=route + "/" + key, attempt_file="attempts/" + run + "/" + filename)
    return findings
