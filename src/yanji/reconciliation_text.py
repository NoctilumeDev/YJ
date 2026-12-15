"""Explain the saved results without changing or combining their verdicts."""
from __future__ import annotations

import re

from . import __version__, json_values


# Current reports already have Chinese explanations. Saved public messages
# contain only English. Translate known descriptions exactly, never guess from
# an issue code whose meaning or details may have changed in another version.
_SAVED_ZH = {
    "This record uses a different number format from the plan.": "交接记录与清单约定的数值格式不同。",
    "The two ends recorded different content.": "两端保存的内容不同。",
    "A selected directory matches no recorded delivery and was not read.": "指定的目录与已记录的交付位置对不上，未读取该目录。",
    "A task event is missing, repeated, out of order or changed.": "任务历史有缺失、重复、顺序错误或内容变动。",
    "A temporary directory was created. It was not selected for inspection.": "曾创建临时目录。未指定该目录，无法确认是否留下文件。",
    "Cannot determine the required checks from this request and contract.": "无法按这次请求和合同确定应有的检查项。",
    "Cannot reliably compare the individual check results.": "无法可靠核对逐项检查结果。",
    "Check results are missing, duplicated or inconsistent with the contract and original report.":
        "逐项结果有遗漏、重复，或与合同及原始报告不一致。",
    "Could not check the receipt in the selected directory.": "无法核对指定目录中的收据。",
    "Could not compare the exported program to the version checked.": "无法核对交付目录中的程序和验收时的版本。",
    "Could not inspect the temporary files.": "无法核对临时目录中的文件。",
    "Could not match the saved program to the version checked.": "无法确认保存的程序就是当时检查的版本。",
    "Could not safely check the export receipt.": "无法可靠核对交付目录里的收据。",
    "Could not safely check the files in this attempt.": "无法安全核对这次检查的文件清单。",
    "Delivery events are duplicated or out of order.": "同一次交付的开始或结束记录重复，或顺序不对。",
    "Delivery failed or stopped. Check any exported or temporary files.": "交付报错或中断。请核对已导出的文件和可能留下的临时文件。",
    "Delivery messages are missing, unexpected or inconsistent with the records.": "交付消息缺失、多出，或与交付记录对不上。",
    "No saved check matches the delivery request.": "找不到与交付请求相符的验收记录。",
    "No task revision was recorded before this reply.": "找不到这次回复之前的任务版本。",
    "One export lacks a matching delivery record. The two verdicts cannot be compared.":
        "有一次导出缺少对应的逐次交付记录，无法核对两端收到的结果。",
    "Program files remain in the temporary directory.": "临时目录里还留有程序文件。",
    "Replaying the saved evidence produced a different result from the original report.": "用保存的证据复算，结果与原始报告不一致。",
    "Saved contracts, tools or revisions do not match task history.": "保存的合同、检查工具或修订记录与任务历史对不上。",
    "Saved states disagree about the exports.": "历史中的交付记录前后不符。",
    "Some messages are missing or disagree with the original records.": "本轮消息不全，或与原始记录对不上。",
    "Task history changed during this review. Run it again.": "核对期间任务历史有更新。请重新核对。",
    "Task history is missing the delivery outcome.": "任务历史中缺少这次交付的结束记录。",
    "Task history is missing the delivery request.": "任务历史中缺少这次交付的请求。",
    "The agent reply does not follow the agreed format.": "助手回复的格式不符合约定。",
    "The assignment does not match this agent call.": "任务消息和这次调用的记录对不上。",
    "The check details received by the delivery system do not match the verification records.":
        "交付系统收到的检查记录与验收时的记录对不上。",
    "The check history changed order or length.": "历史中的验收次数或顺序被改动。",
    "The check or contract does not match the task at delivery time.": "交付用的验收记录或合同与当时的任务版本不同。",
    "The checker records do not match the selected version.": "检查工具的记录与当时选定的版本对不上。",
    "The command input differs from the work request.": "命令收到的输入和任务请求不一致。",
    "The command record differs from the copy in the task history.": "任务历史和本地文件中的命令记录不一致。",
    "The command, workspace or exit records are incomplete or inconsistent.": "命令、工作目录或退出记录不完整或相互矛盾。",
    "The contract differs from the saved revision or cannot be read.": "合同与当时确认的版本不同或无法读取。",
    "The contract revision and approval records do not agree.": "合同修订和对应的授权记录对不上。",
    "The contract, workspace or authority changed inconsistently in task history.": "同一任务的合同、工具环境或权限记录前后不符。",
    "The current task record differs from the last saved state.": "当前任务记录与历史中最后一次保存的状态对不上。",
    "The delivery ID, task, check, contract version or destination does not match.": "交付编号、任务、验收轮次、合同版本或导出位置对不上。",
    "The delivery outcome is incomplete or inconsistent.": "交付结果缺少关键信息或有矛盾。",
    "The delivery record disagrees with task history.": "任务历史与交付记录不一致。",
    "The experiment or diagnosis summary differs from the individual results.": "实验或排查摘要与逐项结果不一致。",
    "The export receipt does not match the saved delivery records.": "交付目录里的收据和留存记录对不上。",
    "The export receipt is missing.": "交付目录里没有收据。",
    "The export was recorded, but the checks do not show an agreed pass.": "记录显示程序已经导出，但没有一致的验收通过记录。",
    "The export was recorded. Its files were not checked because this directory was not selected.":
        "交付记录显示已导出。未指定这个目录，尚未核对实际文件。",
    "The exported files differ from the receipt inventory.": "交付文件清单和收据对不上。",
    "The exported program differs from the version checked.": "交付目录里的程序与验收时的版本不同。",
    "The feedback in this request does not match the previous check.": "请求中的反馈与之前那轮检查对不上。",
    "The files from the pre-delivery check differ from their manifest.": "交付前保存的验收材料与清单不一致。",
    "The local agent records folder could not be read safely.": "无法安全读取本地助手记录目录。",
    "The local reply folder is missing or unsafe to read.": "本地回复目录缺失或无法安全读取。",
    "The original verification files do not match their manifest.": "验迹保存的原始材料与清单不一致。",
    "The pre-delivery report does not match this delivery or the original check.": "交付前的验收报告与这次交付或原来的验收记录对不上。",
    "The program is missing from the selected export directory.": "在指定的交付目录里找不到程序。",
    "The proposed change disagrees with task history.": "合同修改申请与任务历史不符。",
    "The record changed during review.": "核对过程中这份记录发生了变化。",
    "The record lacks a valid verdict or execution status.": "缺少有效的验收结果或执行状态。",
    "The record says nothing was exported, but the destination has this delivery's receipt.": "记录写着没有导出，但交付目录里有这次的收据。",
    "The records disagree about the execution status.": "三份记录对检查的执行状态说法不一致。",
    "The reply does not match this assignment or the originally recorded reply.": "回复和这次任务的请求或原回复记录对不上。",
    "The reply event does not identify a valid folder for this task.": "回复记录没有指向本任务的有效目录。",
    "The reply in the history disagrees with the reply file or command status.": "任务历史中的回复与回复文件或命令状态不符。",
    "The request used different requirements from those recorded for that revision.": "这次请求使用的要求和当时登记的版本对不上。",
    "The requirements do not match the request or receipt.": "这份任务要求与检查请求或收据对不上。",
    "The revision list differs from the recorded approvals.": "修订清单与历史中的授权记录不符。",
    "The saved files differ from the receipt inventory.": "本次保存的文件与收据清单不一致。",
    "The saved observations and the evidence used by Yanji disagree or are incomplete.": "原始观察与验迹使用的证据对不上或缺少记录。",
    "The saved receipt disagrees with the checked version or the delivery records.": "保存的收据与验收版本或交付记录对不上。",
    "The saved report, program version or check plan differs from the contract and request.":
        "原始报告、程序版本或保存的检查规则与合同和请求不一致。",
    "The saved result and the task history disagree about this check.": "任务历史里的验收结果与这轮记录不符。",
    "The summary does not account for the checks required by the contract and their results.":
        "汇总的检查范围或数量与合同和逐项结果不一致。",
    "The task ID, contract revision or check history is invalid.": "任务编号、合同版本或检查清单有问题。",
    "The task's delivery list and the export events disagree.": "任务中的交付清单与实际导出记录对不上。",
    "The task, attempt or request in the receipt does not match.": "任务、检查轮次或收据里的请求对不上。",
    "The verification tools do not match the saved version.": "检查工具与保存的版本对不上。",
    "The work request differs from the task, revision, workspace or answers recorded at the time.":
        "请求中的任务、版本、工作目录或问答记录与当时的任务不符。",
    "This check disagrees with the task, contract or tools recorded at its start.": "这轮验收与开始时的任务、合同或检查工具对不上。",
    "This check has no closing event or more than one.": "缺少这轮验收的结束记录，或有多条结束记录。",
    "This delivery disagrees with the export events in task history.": "这次交付与任务历史里的导出记录对不上。",
    "This message differs from the original delivery records.": "这条消息与交付时保存的原始记录对不上。",
    "This record does not match the file digest saved at the end of delivery.": "这份记录与交付结束时保存的文件摘要对不上。",
    "Unexpected file or folder in the agent records.": "发现未登记的文件或目录。",
    "Verification stopped early.": "这次验收中断了。",
}

_SAVED_PATTERNS = (
    (r"The old format loses precision at (.+)\. Check the original record\.",
     "旧格式无法保留 {} 的小数精度，请核对原件。"),
    (r"The contract changed to revision (\d+)\. Its revision file does not show a verifiable approval\.",
     "合同已改到第 {} 版。修订文件里没找到可用的授权记录。"),
    (r"Yanji reported (\w+), but the delivery system received (\w+)\.",
     "验迹给出 {}，交付系统收到的却是 {}。"),
    (r"Yanji reported ([\w?]+), the host recorded ([\w?]+), and the receipt says ([\w?]+)\.",
     "验迹给出 {}，验收程序记录为 {}，收据写的是 {}。"),
    (r"Expected one reply event, found (\d+)\.", "应有 1 条回复记录，实际找到 {} 条。"),
    (r"A (\w+) event has no valid (\w+)\.", "{} 记录没有有效的 {}。"),
    (r"(stdout|stderr)\.log does not match the command record\.", "{}.log 和命令记录对不上。"),
    (r"Could not find or safely read (.+)\.", "找不到或无法可靠读取 {}。"),
    (r"Unexpected file or directory in (.+)\.", "{} 中有无法识别的文件或目录。"),
    (r"Cannot read the (.+) directory\.", "无法读取 {} 目录。"),
    (r"Could not safely read delivery record (.+)\.", "无法可靠读取交付记录 {}。"),
    (r"Could not safely read (.+)\.", "无法可靠读取 {}。"),
    (r"Missing delivery record (.+)\.", "缺少交付记录 {}。"),
    (r"Missing file (.+)\.", "缺少文件 {}。"),
    (r"Missing ([\w./-]+)\.", "缺少 {}。"),
)


def _finding_text(finding, language):
    if language == "en" or finding.get("zh"):
        return finding[language]
    english = finding["en"]
    if english in _SAVED_ZH:
        return _SAVED_ZH[english]
    for pattern, template in _SAVED_PATTERNS:
        match = re.fullmatch(pattern, english)
        if match:
            return template.format(*match.groups())
    return "这条问题还没有中文说明。原文为 " + english


def _unfamiliar(row):
    """Keep extra data visible until we know what it means for this review."""
    keys = {"attempt_id", "source_verdict", "received_verdict", "execution_status",
            "includes_diagnosis", "request", "plan_sha256", "issues", "counts"}
    more = {k: v for k, v in row.items() if k not in keys}
    for part, known in (
        ("request", {"task_id", "attempt_id", "candidate_sha256", "contract_sha256", "tools_sha256", "created_at"}),
        ("counts", {"expected", "passed", "failed", "unknown"}),
    ):
        extra = {k: v for k, v in (row.get(part) or {}).items() if k not in known}
        if extra:
            more[part] = extra
    return more


def _matching_passes(rows, details, findings):
    """Group only consecutive, complete passes for the same version and checks."""
    affected = {item.get("attempt_id") for item in findings}

    def key(row):
        if details or row.get("issues") != [] or row.get("includes_diagnosis") is not False or _unfamiliar(row):
            return None
        if (row.get("source_verdict") != "PASS" or row.get("received_verdict") != "PASS"
                or row.get("execution_status") != "COMPLETED" or not row.get("attempt_id")
                or row["attempt_id"] in affected):
            return None
        counts, request = row["counts"], row.get("request") or {}
        n = counts.get("expected")
        if (type(n) is not int or n <= 0 or any(type(v) is not int for v in counts.values())
                or request.get("attempt_id", row["attempt_id"]) != row["attempt_id"] or counts.get("passed") != n
                or counts.get("unknown") != 0 or counts.get("failed") != 0):
            return None
        identity = tuple(request.get(k) for k in ("candidate_sha256", "contract_sha256", "tools_sha256"))
        if all(isinstance(v, str) and re.fullmatch("[0-9a-f]{64}", v) for v in identity):
            return n, identity, request.get("task_id")

    start = 0
    while start < len(rows):
        marker, end = key(rows[start]), start + 1
        while marker is not None and end < len(rows) and key(rows[end]) == marker:
            end += 1
        if end - start < 3:
            for index in range(start, end):
                yield index + 1, index + 1, rows[index]
        else:
            yield start + 1, end, rows[start]
        start = end


def attention_lines(report, language, details=False):
    """Use the same numbered exceptions in both the plain and the business report."""
    def say(zh, en):
        return en if language == "en" else zh

    lines = []
    if report["findings"]:
        lines.extend(["", say("需要核实的地方", "What to check")])
        labels = {}
        for group, field, zh, en in (("attempts", "attempt_id", "检查", "Check"),
                                     ("deliveries", "delivery_id", "交付", "Delivery")):
            for i, row in enumerate(report[group], 1):
                if row.get(field):
                    labels[field, row[field]] = say(f"第 {i} 次{zh}：", f"{en} {i} — ")
        for finding in report["findings"]:
            prefix = "".join(labels.get((field, finding.get(field)), "") for field in ("attempt_id", "delivery_id"))
            extra = ""
            if finding["code"].startswith("CHANNEL_"):
                from .channels import describe_changes
                label = finding.get("transfer_id", "")
                prefix += label + " " if label else ""
                extra = " " + describe_changes(finding, language)
            lines.append("- " + prefix + _finding_text(finding, language) + extra)
            if details:
                lines.append(f"  {finding['code']} · {finding['file']}")
        lines.append(say("这些记录无法说明原因。请核对原件，再决定怎么处理。",
                         "The records do not explain why. Check the originals before deciding what to do."))
    for i, row in enumerate(report["agent_runs"], 1):
        status = row.get("process_status")
        action = row.get("event_action")
        if status == "COMPLETED" and action == "candidate" and row.get("action") == "candidate":
            continue
        if status != "COMPLETED":
            reason = say("命令没有正常结束，或缺少结束记录。", "The command did not finish normally or its outcome is missing.")
        elif action != row.get("action"):
            reason = say("回复和任务记录对不上。", "The reply and the task record disagree.")
        elif action == "ask":
            reason = say("Agent 当时提出了问题。", "The agent asked a question at this point.")
        elif action == "blocked":
            reason = say("Agent 当时说无法继续。", "The agent reported it could not continue at this point.")
        else:
            reason = say("无法确认 Agent 当时的回复。", "Could not confirm the agent's reply.")
        lines.append(say(f"第 {i} 次调用　", f"Agent call {i} · ") + reason)
        if row.get("agent_id"):
            lines.append(f"  agent-runs/{row['agent_id']}/response.json")
    return lines


def readback_text(state, language):
    labels = {
        "MATCH": ("导出目录中的程序和收据均相符。", "The exported files and receipt match."),
        "CHANGED": ("导出目录中的程序或收据不同。", "The exported files or receipt differ."),
        "MISSING": ("找不到导出的程序或收据。", "The exported files or receipt are missing."),
        "UNREADABLE": ("无法核对导出的程序或收据。", "Could not check the exported files or receipt."),
        "NOT_REQUESTED": ("未核对这个导出目录。", "This export folder was not inspected."),
        "NOT_PUBLISHED": ("未确认有文件导出。", "No export confirmed."),
    }
    return labels.get(state, ("文件情况未知。", "File status unknown."))[int(language == "en")]


def render_reconciliation(report: dict, language: str = "zh", details: bool = False, *, saved=False) -> str:
    def say(zh, en):
        return en if language == "en" else zh

    def title():
        for row in report["deliveries"]:
            if (row["source_verdict"] == "FAIL" and row["received_verdict"] == "PASS"
                    and row["published"] is True and row["readback"] == "MATCH"):
                return say("验收没通过，但程序已经导出。", "The program failed its checks but was exported anyway.")
        if any(d["readback"] == "CHANGED" for d in report["deliveries"]):
            return say("导出目录里的文件和验收时不同。", "The files in the export differ from the files checked.")
        if report["findings"]:
            return say("有记录对不上，或有些情况还查不清。", "Some records disagree or could not be checked.")
        if not report["attempts"]:
            return say("还没找到验收记录。", "No checks were found.")
        if not report["deliveries"]:
            return say("查了验收记录，没找到交付记录。", "Reviewed the checks. No delivery records were found.")
        return say("这次核对的记录没有发现差异。", "No differences found in the records reviewed.")

    def verdict(value):
        return {"PASS": say("通过 (PASS)", "PASS"), "FAIL": say("未通过 (FAIL)", "FAIL"),
                "PENDING": say("还缺结果 (PENDING)", "PENDING"),
                "INCONCLUSIVE": say("无法判断 (INCONCLUSIVE)", "INCONCLUSIVE"),
                "UNAVAILABLE": say("没有可用结果", "unavailable")}.get(value, say("没有记录", "no record"))

    progress = report["progress"]
    seq = progress.get("last_event_sequence")
    when = progress.get("last_event_at") or "—"
    last = progress.get("last_read_at") or "—"
    lines = [title()]
    if saved:
        lines.append(say("这是保存的对账报告，本次没有重新核对文件。",
                         "This is a saved report. The files have not been checked again."))
    lines.extend([say(f"任务 {report['task_id']} · 本机记录", f"Task {report['task_id']} · Local records"),
                  say(f"报告生成于 {report['generated_at']}", f"Report generated at {report['generated_at']}"),
                  say(f"最后读取于 {last}。", f"Last read at {last}.")])
    if seq is None:
        lines.append(say("没有从第一条起连续可核对的记录。", "No continuous history could be verified from the first event."))
    else:
        lines.append(say(f"从头连续核对到第 {seq} 条，记录时间 {when}。",
                         f"Verified the history through event #{seq}, recorded at {when}."))
    agents = report["agent_runs"]
    if agents:
        completed = sum(a["process_status"] == "COMPLETED" for a in agents)
        lines.append(say(f"本机保存了 {len(agents)} 次 Agent 调用，其中 {completed} 次命令执行完毕。",
                         f"Local agent calls: {len(agents)}. Commands completed: {completed}."))
    if not report["attempts"] and report["findings"]:
        lines.append(say("没有可列出的验收记录。", "No verification attempts to show."))
    lines.extend(attention_lines(report, language, details))
    groups = list(_matching_passes(report["attempts"], details, report["findings"]))
    grouped = sum(end - start + 1 for start, end, _ in groups if start != end)
    if grouped:
        total = len(report["attempts"])
        lines.append(say(f"记录里有 {total} 次检查。合并展示 {grouped} 次，单列 {total-grouped} 次。"
                         "下方编号对应原报告的顺序，用 --details 查每次检查的目录。",
                         f"The report lists {total} runs. {grouped} appear in groups and {total-grouped} separately. "
                         "Numbers follow the original order. Use --details to find each run folder."))
    for i, last_check, row in groups:
        sent, received = verdict(row["source_verdict"]), verdict(row["received_verdict"])
        counts = row["counts"]
        if i > 1:
            previous = report["attempts"][i - 2].get("request") or {}
            current = row.get("request") or {}
            changed = [say(zh, en) for key, zh, en in (
                ("candidate_sha256", "程序版本", "program version"),
                ("contract_sha256", "合同", "contract"), ("tools_sha256", "检查工具", "check tools"))
                if previous.get(key) and current.get(key) and previous[key] != current[key]]
            if changed:
                lines.append(say(f"第 {i} 次检查和上次相比，{'、'.join(changed)}有变化。",
                                 f"Changes since the previous check at run {i} — {', '.join(changed)}."))
        if i != last_check:
            n = counts["expected"]
            lines.extend(["", say(
                f"第 {i} 至 {last_check} 次检查使用相同版本、合同和工具。每次 {n} 项全过，两端记录一致。",
                f"Checks {i}–{last_check} used the same version, contract and tools. "
                f"All {n} requirements passed each time. Both records agree.")])
            continue
        lines.extend(["", say(f"第 {i} 次检查　验迹判定{sent}，任务系统记录为{received}。",
                              f"Check {i} · Yanji reported {sent}. The task runner recorded {received}.")])
        extra = _unfamiliar(row)
        if extra:
            lines.append(say("这些额外信息还没有说明，保留原文供你核对。", "These extra fields have no explanation yet. Check the original values."))
            lines.append(json_values.dumps(extra, ensure_ascii=False, sort_keys=True))
        diagnosis = row.get("includes_diagnosis")
        if diagnosis:
            lines.append(say("这次检查包含原因排查。排查通过不代表程序已经修好。",
                             "This check includes a diagnosis. A successful diagnosis does not confirm a fix."))
        if counts.get("expected") is not None:
            n, p, f, u = (counts[k] for k in ("expected", "passed", "failed", "unknown"))
            pending = "1 remains unresolved" if u == 1 else f"{u} are unresolved"
            if diagnosis:
                lines.append(say(f"共 {n} 项，{p} 项相符，{f} 项不符，{u} 项还无法判断。",
                                 f"Of {n} comparisons, {p} matched, {f} did not match and {pending}."))
            else:
                lines.append(say(f"共 {n} 项，{p} 项通过，{f} 项未通过，{u} 项还无法判断。",
                                 f"Of {n} checks, {p} passed, {f} failed and {pending}."))
        if details:
            lines.append(f"  attempts/{row['attempt_id']}/")
    if not report["deliveries"] and (report["findings"] or not report["attempts"]):
        lines.append(say("没有找到交付记录。", "No delivery records found."))
    for i, row in enumerate(report["deliveries"], 1):
        sent, received = verdict(row["source_verdict"]), verdict(row["received_verdict"])
        read = readback_text(row["readback"], language)
        status = {"DELIVERED": say("已导出", "exported"), "ERROR": say("交付报错", "export error"),
                  "INTERRUPTED": say("交付中断", "interrupted"),
                  "BLOCKED": say("交付系统拒绝导出", "export refused")}.get(row["status"], say("结果未知", "unknown"))
        if row["published"] is True and row["status"] != "DELIVERED":
            status += say("，但记录显示文件已导出", ", but the record says files were exported")
        lines.extend(["", say(f"第 {i} 次交付　{status}。{read}", f"Delivery {i} · {status}. {read}"),
                      say(f"交付前复查　验迹判定{sent}，交付系统收到{received}。",
                          f"Before export, Yanji reported {sent}. Delivery received {received}.")])
        if details:
            lines.extend([f"  deliveries/{row['delivery_id']}/", f"  {row.get('destination') or '—'}"])
    lines.extend(["", say("只核对本机记录和你指定的导出目录。无法确认厂商内部操作、谁批准了操作，或同一账户是否改过全部记录。",
                          "This review covers local records and the export folders you selected. It cannot verify "
                          "provider activity, who approved an action, or whether one account rewrote all records."),
                  say(f"查看工具版本 {__version__} · 对账只报告差异，不批准或阻止交付。",
                      f"Viewer version {__version__} · This report cannot approve or block delivery.")])
    if not details:
        lines.append(say("加 --details 查看对应的原始文件位置。", "Use --details to locate the original records."))
    return "\n".join(lines)
