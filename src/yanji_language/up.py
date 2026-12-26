"""Explain one confirmed set of checks alongside the independent task history."""
from __future__ import annotations

from pathlib import Path
import re

from veritrail.canonical import sha256_json
from veritrail.errors import VeriTrailError
from yanji import attempt_messages, exchange, json_values, message_io
from yanji import recording as handoffs
from yanji.artifacts import checked_path
from yanji.attempt_review import review_attempt
from yanji.contract import is_operand
from yanji.proof import _id
from yanji.record_io import load_record
from yanji.store import _task_id

from .down import validate_draft


class ReportError(ValueError):
    """The requested draft, confirmation and check could not be matched."""


_ERRORS = (ValueError, OSError, TypeError, KeyError, AttributeError, IndexError, RecursionError, VeriTrailError)
_RELATION = {
    "eq": ("应为", "Expected"), "ne": ("不能是", "Expected a value other than"),
    "lt": ("应小于", "Expected less than"), "lte": ("不能超过", "Expected at most"),
    "gt": ("应大于", "Expected more than"), "gte": ("至少应为", "Expected at least"),
}


def reconcile(*args, **kwargs):
    """Review is optional to explaining an independently retained verdict."""
    from yanji.reconcile import reconcile as review
    return review(*args, **kwargs)


def _read_attempt(path, row, contract, journal=None):
    """Read the public messages and match them to the retained files again."""
    request = row["request"]
    source = load_record(path / "acceptance/acceptance-report.json", legacy=True)
    _, observations = attempt_messages.inputs(
        path, contract, request, load_record(path / "observations.json", legacy=True), source=source)
    verdict = attempt_messages.send_verdict(path, journal=journal)
    if journal:
        journal.emit("received", "verdict_explanation", verdict)
        journal.emit("read", "verdict_explanation", verdict, originals=[path / "messages/verdict.json"])
    if (verdict["version"] != request["candidate_sha256"] or verdict["run_id"] != path.name
            or verdict["task_id"] != request["task_id"] or verdict["object_id"] != contract["id"]
            or verdict["contract_sha256"] != request["contract_sha256"]
            or verdict["data"]["verdict"] != row["source_verdict"]
            or sha256_json(verdict["data"]["rule_results"]) != sha256_json(source["rule_results"])
            or sha256_json(review_attempt(path, request["task_id"])) != sha256_json(row)):
        raise ValueError("Verification records changed during review")
    return observations, verdict


def _field(operand, fields, observations):
    key = operand["path"].removeprefix("/facts/")
    check = operand["check"]
    field = fields[check + "." + key]
    item = observations.get(check, {})
    value = item.get("facts", {}).get(key)
    if (item.get("error") or item.get("fact_validity", {}).get(key) is not True
            or type(value) not in (int, bool)):
        value = None
    return field, value


def _value(value, unit, language):
    if type(value) is bool:
        if language == "en":
            return "yes" if value else "no"
        return "是" if value else "否"
    if language == "en":
        return str(value)
    return f"{value} {unit}".rstrip()


def _comparison(item, rule, fields, observations, language):
    """Describe M's comparison without deciding the result a second time."""
    en = language == "en"
    field, actual = _field(item["left"], fields, observations)
    label = field["label"][language]
    right = item["right"]
    if is_operand(right):
        limit, expected = _field(right, fields, observations)
        other = limit["label"][language]
    else:
        limit, expected, other = field, right, ""
    status = rule["status"]
    if (status not in ("PASS", "FAIL") or actual is None or type(expected) not in (int, bool)
            or any(rule[side]["resolved"] is not True
                   or sha256_json(rule[side]["value"]) != sha256_json(value)
                   for side, value in (("left", actual), ("right", expected)))):
        subject = label + ((" / " if en else "、") + other if other else "")
        note = {"FAIL": ("未通过", "Failed"), "PASS": ("通过", "Passed")}.get(status, ("还无法判断", "Unknown"))
        return (f"{note[1]} · {subject}. Could not verify the readings." if en else
                f"{note[0]} · {subject}的读数无法核实。")
    actual_text = _value(actual, field["unit"][language], language)
    target_text = _value(expected, limit["unit"][language], language)
    zh, english = _RELATION[item["operator"]]
    if item["operator"] == "eq" and type(expected) is int:
        zh, english = "要求恰好", "Expected exactly"
    if en:
        unit = field["unit"]["en"]
        if unit and unit.casefold() not in label.casefold().split():
            label = f"{label} ({unit})"
        target = f"{target_text} ({other})" if other else target_text
        outcome = "Passed" if status == "PASS" else ("Precondition unmet" if item["kind"] == "precondition" else "Failed")
        return f"{outcome} · {label} — {actual_text} (as reported). {english} {target}."
    outcome = "通过" if status == "PASS" else ("前提不成立" if item["kind"] == "precondition" else "未通过")
    target = f"{target_text}（{other}）" if other else target_text
    if type(actual) is bool:
        return f"{outcome} · {label}？收到的回答是“{actual_text}”，{zh}“{target}”。"
    return f"{outcome} · 按收到的记录，{label} {actual_text}，{zh} {target}。"


def _summary(counts, total, language):
    passed, failed, unknown = (counts[k] for k in ("passed", "failed", "unknown"))
    if (counts["expected"] != total or passed + failed + unknown != total
            or any(type(n) is not int or n < 0 for n in (passed, failed, unknown))):
        raise ValueError("The saved counts do not match the agreed checks")
    if language == "en":
        verb = "remains" if unknown == 1 else "remain"
        return f"Of {total} checks, {passed} passed, {failed} failed and {unknown} {verb} unresolved."
    return f"约定检查 {total} 项，{passed} 项通过，{failed} 项未通过，{unknown} 项还无法判断。"


def render(store: Path, task_id: str, attempt_id: str, draft: dict, confirmation: dict,
           language: str, deliveries=(), details=False, *, focus=(), channels=None, pins=()) -> str:
    """Read a selected attempt. Never ask the agent or run a checker."""
    if language not in ("en", "zh"):
        raise ReportError("Choose zh or en")
    return _reports(store, task_id, attempt_id, draft, confirmation, (language,), deliveries, details, focus,
                    channels, pins)[language]


def render_both(store: Path, task_id: str, attempt_id: str, draft: dict, confirmation: dict,
                deliveries=(), details=False, *, focus=(), channels=None, pins=()) -> dict[str, str]:
    """Use the same review and received readings for both languages."""
    return _reports(store, task_id, attempt_id, draft, confirmation, ("zh", "en"), deliveries, details, focus,
                    channels, pins)


def _reports(store, task_id, attempt_id, draft, confirmation, languages, deliveries, details, focus, channels, pins,
             journal=None, readback_journals=None):
    def say(zh, english):
        return english if languages[0] == "en" else zh

    try:
        report = reconcile(store, task_id, deliveries, channels=channels, pins=pins,
                           **({"journal": journal, "readback_journals": readback_journals} if journal else {}))
    except (ImportError, RuntimeError, *_ERRORS) as exc:
        report = None
        histories = {lang: (("Whole-task reconciliation is unavailable. This view covers only the selected attempt."
                            if lang == "en" else "整项任务的对账未完成。此处只核对所选轮次的原件。")
                           + f"\n{type(exc).__name__}: {exc}") for lang in languages}

    if report is not None:
        try:
            from yanji.reconciliation_text import render_reconciliation
            histories = {lang: render_reconciliation(report, lang, details) for lang in languages}
        except (ImportError, RuntimeError, *_ERRORS) as exc:
            # Review succeeded: retain every finding even if its formatter fails.
            raw = json_values.dumps(report, indent=2)
            histories = {lang: (("Reconciliation text is unavailable. Full review record follows."
                                if lang == "en" else "对账文字说明不可用，完整对账记录如下。")
                               + f"\n{type(exc).__name__}: {exc}\n{raw}") for lang in languages}

    if journal and report is not None:
        journal.emit("received", "difference_explanation", report)
        journal.emit("read", "difference_explanation", report)
        try:
            from yanji.reconcile import publish_base
            publish_base(report, journal.expected.parent, journal, prefix="reconciliation.")
        except (ImportError, *_ERRORS) as exc:
            for lang in languages:
                histories[lang] += ("\nReconciliation publication failed." if lang == "en"
                                    else "\n对账报告发布失败。") + f"\n{type(exc).__name__}: {exc}"

    def with_history(text, lang=languages[0]):
        heading = "Review of the whole task" if lang == "en" else "整个任务的对账结果"
        return text + "\n\n" + heading + "\n" + histories[lang]

    def notice(zh, english):
        return {lang: with_history(english if lang == "en" else zh, lang) for lang in languages}

    # The public copy must retain all of the findings before any translation.
    # Keep the native report for both languages, including original Chinese notes.
    try:
        if report is not None:
            expected = json_values.sha256_json(message_io.technical_review(report))
            message = exchange.validate(message_io.wrap_review(report), event="reconciliation")
            if json_values.sha256_json(message["data"]["report"]) != expected:
                raise ValueError
    except _ERRORS as exc:
        raise ReportError(with_history(say("发出的消息与原始对账记录对不上，请看原记录。",
                                           "The public message differs from the original task review."))) from exc

    try:
        validate_draft(draft)
        exchange.validate(confirmation, event="confirmation", parent=draft)
        if draft["task_id"] != task_id or (report is not None and report["task_id"] != task_id):
            raise ValueError
        contract = draft["data"]["contract"]
        profile = draft["data"]["context"]["profile"]
    except _ERRORS as exc:
        raise ReportError(with_history(say("合同草案、确认记录和任务对不上。请核对原件。",
                                           "The draft, confirmation and task do not match. Check the originals."))) from exc

    if report is None:
        # Validate coordinates before any file access. Never substitute a latest
        # attempt or treat this local read as a completed whole-task review.
        try:
            if not isinstance(attempt_id, str) or not re.fullmatch(r"attempt-[0-9]{4,}-[0-9a-f]{8}", attempt_id):
                raise ValueError("Invalid attempt identifier")
            path = checked_path(Path(store) / _task_id(task_id) / "attempts" / attempt_id)
            if not path.is_dir():
                raise ValueError("Attempt not found")
            selected = [review_attempt(path, task_id)]
            for lang in languages:
                for issue in selected[0]["issues"]:
                    histories[lang] += f"\n{issue['code']}: {issue['file']}"
        except _ERRORS as exc:
            raise ReportError(with_history(say("找不到对应的检查原件。", "The selected check records could not be read."))) from exc
    else:
        selected = [row for row in report["attempts"] if row["attempt_id"] == attempt_id]
    if len(selected) != 1:
        raise ReportError(with_history(say("找不到唯一对应的检查记录。", "Could not identify a single matching check.")))
    row = selected[0]

    def unavailable():
        return notice("这轮检查的记录不全或对不上，暂时不能确认具体读数。请核对下面的记录。",
                      "Some records are missing or inconsistent. We can't confirm the readings for this check.")

    if row["issues"] or not row["request"]:
        return unavailable()
    request = row["request"]
    if (request["task_id"] != task_id or request["attempt_id"] != attempt_id
            or request["contract_sha256"] != draft["contract_sha256"]
            or draft["version"] not in (None, request["candidate_sha256"])):
        raise ReportError(with_history(say("这轮检查用的合同或程序版本与确认的草案对不上。",
                                           "This check used a different contract or program version.")))
    if row.get("includes_diagnosis"):
        return notice("这轮检查包含原因排查，不能据此认定程序已修好。",
                      "This check includes a diagnosis. It does not prove a fix.")
    if report is not None and any(issue["code"] in {"HISTORY_CHANGED", "EVENT_CHAIN_MISMATCH", "CONTRACT_MISMATCH",
                             "STATE_VERSION_MISMATCH", "SELECTION_MISMATCH"}
           for issue in report["findings"]):
        return unavailable()

    relative = f"attempts/{attempt_id}"
    try:
        # Read the exact selected directory; _read_attempt rechecks its originals.
        path = checked_path(Path(store) / task_id / relative)
        observations, verdict = _read_attempt(path, row, contract, journal)
        rules = {r["id"]: r for r in verdict["data"]["rule_results"]}
        checks = [(item, rules[_id("obligation-", item["id"])]) for item in contract["obligations"]]
        focus = {focus} if isinstance(focus, str) else set(focus)
        checks.sort(key=lambda pair: (pair[1]["status"] == "PASS", pair[0]["id"] not in focus))
        result = {}
        for lang in languages:
            text = _describe(report, row, profile, contract, checks, observations, verdict, lang, details, focus)
            result[lang] = with_history(text, lang)
        if journal:
            if report is not None:
                journal.emit("adopted", "difference_explanation", {"report": report, "languages": list(languages)})
            journal.emit("adopted", "verdict_explanation", {"verdict": verdict, "languages": list(languages)})
        return result
    except _ERRORS:
        return unavailable()


def save_reports(store, task_id, attempt_id, draft, confirmation, output, *, deliveries=(), details=False,
                 focus=(), channels=None, pins=()):
    """Explicit publication: old report queries remain read-only."""
    from uuid import uuid4
    from yanji.store import write_json
    from yanji.artifacts import paths_overlap
    output = checked_path(Path(output), exists=False)
    if paths_overlap(checked_path(Path(store)), output):
        raise ValueError("Publish explanations outside the original task store")
    output.mkdir(parents=True, exist_ok=False)
    attempt = checked_path(Path(store) / task_id / "attempts" / attempt_id)
    request = load_record(attempt / "request.json", legacy=True)
    journal = handoffs.Journal.begin(output / "handoffs", output / "expected.json",
        handoffs.scope(task_id, draft["data"]["contract"], "explanation-" + uuid4().hex, request["candidate_sha256"]),
        [("verdict_explanation", None), ("difference_explanation", None), ("differences", None), ("explanation", None)],
        basis={"operation": "explain", "attempt": handoffs.reference(attempt / "request.json"),
               "draft_sha256": draft["sha256"], "selected_destinations": [str(p) for p in deliveries]})
    readbacks = handoffs.plan_readbacks(store, task_id, output / "readbacks", deliveries, missing=journal.missing)
    try:
        result = _reports(store, task_id, attempt_id, draft, confirmation, ("zh", "en"), deliveries, details,
                          focus, channels, pins, journal, readbacks)
        for language, text in result.items():
            (output / (language + ".md")).write_text(text, encoding="utf-8")
        journal.available("explanation", result, originals=[output / "zh.md", output / "en.md"])
        return result
    except Exception as exc:
        write_json(output / "error.json", {"error": type(exc).__name__, "detail": str(exc)})
        raise


def _describe(report, row, profile, contract, checks, observations, verdict, language, details, focus):
    def say(zh, english):
        return english if language == "en" else zh

    attempt_id = row["attempt_id"]
    relative = f"attempts/{attempt_id}"
    summary = _summary(row["counts"], len(checks), language)
    title = {"PASS": ("验迹判定本轮通过", "Yanji verdict · Passed"),
             "FAIL": ("验迹判定本轮未通过", "Yanji verdict · Failed"),
             "PENDING": ("还缺检查结果", "Some results are still missing"),
             "INCONCLUSIVE": ("本轮无法判断", "No reliable verdict for this run")}[row["source_verdict"]]
    lines = [say(*title), summary]
    if report is not None:
        try:
            from yanji.reconciliation_text import attention_lines
            lines.extend(attention_lines(report, language))
        except (ImportError, *_ERRORS):
            lines.append(say("对账文字说明不可用，完整对账记录见下方。",
                             "Reconciliation text is unavailable; the full review record is below."))
    else:
        lines.append(say("整项任务的对账未完成；下方是本轮原始裁决与记录。",
                         "Whole-task reconciliation is unavailable; the original verdict and records for this attempt follow."))
    for missing in sorted(focus.difference(item["id"] for item, _ in checks)):
        lines.append(say(f"你关注的 {missing} 不在这份合同的检查清单里。",
                         f"The contract does not list your requested check {missing}."))
    if any(not observations.get(c["id"], {}).get("execution_complete") for c in contract["checks"]):
        lines.append(say("有些检查结果不完整。", "Some check results are incomplete."))
    if report is not None and report["state"]["latest_attempt"] and attempt_id != report["state"]["latest_attempt"]:
        lines.append(say("这是以前的检查结果。", "This is an earlier check."))
    lines.append(say("检查范围　", "Scope · ") + profile["scope"][language])
    # Matching a reply to its attachments does not verify what they mean.
    # The sender's copy can also differ from the result used for acceptance.
    lines.append(say("验迹按收到的检查结果核对合同。报告没有独立核实这些读数。",
                     "Yanji checked the results it received against the contract. This report did not independently verify the readings."))
    for check in contract["checks"]:
        key = check["id"]
        if key not in observations:
            lines.append(say(f"找不到 {key} 的检查记录。", f"No check record found for {key}."))
        elif not observations[key].get("raw_evidence"):
            lines.append(say(f"{key} 的检查记录没有列出原始附件。",
                             f"The check record for {key} lists no original attachments."))
    if any(item.get("raw_evidence") for item in observations.values()):
        lines.append(say("本轮留有附件。无法确认是否由另一方独立保管。",
                         "The attached files are available. The records do not establish whether a separate party kept them."))
    lines.append("")
    repeated = {}
    for item, rule in checks:
        text = _comparison(item, rule, profile["fields"], observations, language)
        # Matching words alone cannot establish that two requirements are the same.
        if item["id"] in focus:
            lines.append(say("你关注的检查　", "Your selection · ") + text + f" [{item['id']}]")
        elif details or rule["status"] != "PASS":
            lines.append(text + (f" [{item['id']}]" if details else ""))
        else:
            key = (sha256_json({k: v for k, v in item.items() if k != "id"}), text)
            repeated[key] = repeated.get(key, 0) + 1
    for (_, text), count in repeated.items():
        lines.append(text if count == 1 else text + say(f"（同样的结果共 {count} 项）", f" ({count} matching checks)"))
    lines.extend(["", say("检查记录　", "Check · ") + attempt_id,
                  say("验收消息保存于 ", "Verdict recorded at ") + verdict["recorded_at"],
                  say("程序版本　", "Program version · ") + verdict["version"],
                  say("本轮合同　", "Contract · ") + relative + "/contract.json",
                  say("收到的检查记录　", "Received results · ") + relative + "/observations.json",
                  say("原始裁决　", "Original verdict · ") + relative + "/acceptance/acceptance-report.json"])
    if details:
        lines.extend([relative + "/messages/requirements.json", relative + "/messages/verdict.json"])
        for key in observations:
            lines.append(f"{relative}/messages/findings-{key}.json")
    for key, item in observations.items():
        files = item.get("raw_evidence", [])
        if files and not details and len(files) > 2:
            lines.append(say(f"{len(files)} 份附件　", f"{len(files)} attachments · ") + f"{relative}/checks/{key}/")
        else:
            lines.extend(say("本轮附件　", "Attachment · ") + f"{relative}/checks/{key}/{raw['path']}" for raw in files)
    return "\n".join(lines)
