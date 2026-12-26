"""Turn a recognized request and explicit answers into a reviewable draft."""

from __future__ import annotations

from copy import deepcopy
import json
import re
from uuid import uuid4

from veritrail.acceptance_evaluation import _apply_operator
from veritrail.canonical import sha256_json
from yanji import exchange
from yanji import recording as handoffs
from yanji.contract import contract_digest, is_operand

from .profile import validate


_SYMBOLS = {"eq": "=", "ne": "≠", "lt": "<", "lte": "≤", "gt": ">", "gte": "≥"}


def _normalize(text):
    return " ".join(text.split()).casefold()


def _check_language(language):
    if language not in ("en", "zh"):
        raise ValueError("Choose zh or en")


def _build(profile, intent, task_id, answers, language):
    _check_language(language)
    validate(profile)
    if not isinstance(task_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", task_id):
        raise ValueError("Invalid task ID")
    if not isinstance(intent, str) or not intent.strip() or "\0" in intent:
        raise ValueError("Provide the original request")
    if not isinstance(answers, dict) or not all(isinstance(v, str) for v in answers.values()):
        raise ValueError("Each answer needs one option ID")
    questions = profile["questions"]
    if answers.keys() - {q["id"] for q in questions}:
        raise ValueError("Unknown question ID")

    contract = deepcopy(profile["contract"])
    missing = []
    known = {_normalize(p) for phrases in profile["phrases"].values() for p in phrases}
    if _normalize(intent) not in known:
        if answers:
            raise ValueError("Clarify the request before answering questions")
        missing.append("intent")
        contract["open_questions"].append("What do you want to check? These rules do not cover your request.")
    else:
        for question in questions:
            key = question["id"]
            if key not in answers:
                missing.append(key)
                contract["open_questions"].append(question["prompt"]["en"])
                continue
            options = {o["id"]: o for o in question["options"]}
            if answers[key] not in options:
                raise ValueError("Invalid option for " + key)
            contract["obligations"].extend(deepcopy(options[answers[key]]["obligations"]))

    return {"intent": intent, "contract": contract,
            "context": {"profile": profile, "answers": answers, "language": language}}, missing


def compile_draft(profile: dict, intent: str, task_id: str, answers: dict[str, str], language: str, *, journal=None) -> dict:
    """Keep the original words and choices even when matching a normalized phrase."""
    received = {"intent": intent, "answers": answers, "language": language, "profile": profile}
    if journal:
        journal.emit("received", "intent", received)
        journal.emit("read", "intent", received)
    data, missing = _build(profile, intent, task_id, answers, language)
    contract = data["contract"]
    result = exchange.make("draft", task_id=task_id, object_id=contract["id"], version=None,
                         contract_sha256=contract_digest(contract), run_id="draft-" + uuid4().hex,
                         data=data, missing=missing)
    if journal:
        journal.emit("adopted", "intent", {"draft": result})
    return result


def draft_to_file(profile, intent, task_id, answers, language, output, *, details=False):
    """Explicit local input entry. Keep the submitted words before compiling them."""
    from pathlib import Path
    from yanji.store import write_json
    output = Path(output).absolute()
    if output.exists():
        raise FileExistsError(str(output))
    root = output.with_name(output.name + ".records")
    source = {"intent": intent, "answers": answers, "language": language, "profile": profile}
    write_json(root / "intent.json", source)
    identity = handoffs.scope(task_id, profile["contract"], "input-" + uuid4().hex)
    identity["contract_sha256"] = None
    intent_journal = handoffs.Journal.begin(root / "intent-handoffs", root / "intent.expected.json", identity,
        [("intent", None)], basis={"operation": "local-user-input", "source": handoffs.reference(root / "intent.json"),
                                  "identity": "LOCAL_CLI_NOT_PERSON_IDENTITY"})
    intent_journal.emit("sent", "intent", source, originals=[root / "intent.json"])
    draft = compile_draft(profile, intent, task_id, answers, language, journal=intent_journal)
    exchange.save(output, draft)
    preview_journal = handoffs.Journal.begin(root / "preview-handoffs", root / "preview.expected.json",
        handoffs.scope(task_id, draft["data"]["contract"], draft["run_id"]), [("draft_preview", None)],
        basis={"draft": handoffs.reference(output), "operation": "preview"})
    text = preview(draft, language, details)
    (root / "preview.txt").write_text(text, encoding="utf-8")
    preview_journal.available("draft_preview", {"draft": draft, "language": language, "text": text},
                              originals=[output, root / "preview.txt"])
    return draft, text


def validate_draft(message: dict) -> None:
    """Rebuild the rules from the saved request. The digest alone cannot catch a bad translation."""
    exchange.validate(message, event="draft")
    data = message["data"]
    context = data["context"]
    if (set(context) != {"profile", "answers", "language"} or message["version"] is not None
            or message["evidence"] or not re.fullmatch(r"draft-[0-9a-f]{32}", message["run_id"])):
        raise ValueError("Unexpected draft fields")
    expected, missing = _build(context["profile"], data["intent"], message["task_id"],
                               context["answers"], context["language"])
    if message["missing"] != missing or sha256_json(expected) != sha256_json(data):
        raise ValueError("The rules or questions do not match the saved request and answers")


def confirm(message: dict, digest: str) -> dict:
    """Acknowledge just the draft the user reviewed. This grants no permission to act."""
    validate_draft(message)
    if not isinstance(digest, str) or digest != message["sha256"]:
        raise ValueError("The draft changed. Read it again before confirming")
    if message["missing"] or message["data"]["contract"]["open_questions"]:
        raise ValueError("Answer the open questions before confirming")
    return exchange.reply(message, "confirmation", {"decision": "confirm_draft"})


def _name(pointer):
    return pointer["check"] + "." + pointer["path"].removeprefix("/facts/")


def _quantity(value, unit, language):
    if type(value) is bool:
        if language == "zh":
            return "是" if value else "否"
        return "yes" if value else "no"
    if language == "en" and unit:
        return f"{value} ({unit})"
    return f"{value} {unit}".rstrip()


def _comparison(rule, fields, language):
    left = fields[_name(rule["left"])]
    right = rule["right"]
    target = (fields[_name(right)]["label"][language] if is_operand(right)
              else _quantity(right, left["unit"][language], language))
    return f'{left["label"][language]} {_SYMBOLS[rule["operator"]]} {target}'


def _scenario(rule, facts, fields, language):
    left, right = _name(rule["left"]), rule["right"]
    a = facts.get(left)
    b = facts.get(_name(right)) if is_operand(right) else right
    if a is None or b is None:
        return "unknown", ("缺少示例数据，无法判断" if language == "zh" else "Unknown. Some example values are missing")
    try:
        matches = _apply_operator(rule["operator"], a, b)
    except TypeError:
        return "unknown", ("示例数据的类型不适用" if language == "zh" else "Cannot compare these types")
    if matches:
        code = "met"
        status = "符合" if language == "zh" else "Matches"
    elif rule["kind"] == "precondition":
        code = "precondition"
        status = "前提不成立" if language == "zh" else "Precondition unmet"
    else:
        code = "failed"
        status = "不符合" if language == "zh" else "Does not match"
    unit = fields[left]["unit"][language]
    values = [_quantity(v, unit, language) for v in (a, b)]
    pair = "，".join(values) if language == "zh" else " vs ".join(values)
    return code, f"{status} ({pair})"


def _summary(rows, language):
    groups = []
    for code in ("failed", "precondition", "unknown"):
        numbers = [str(i) for i, (result, _) in enumerate(rows, 1) if result == code]
        if not numbers:
            continue
        if language == "zh":
            ref = "第" + "、".join(numbers) + "项"
            groups.append({"failed": "不符合" + ref, "precondition": ref + "前提不成立",
                           "unknown": ref + "还无法判断"}[code])
        else:
            ref = ("rule " if len(numbers) == 1 else "rules ") + ", ".join(numbers)
            groups.append({"failed": "Does not meet ", "precondition": "Precondition unmet for ",
                           "unknown": "Cannot assess "}[code] + ref)
    if not groups:
        return "符合全部要求" if language == "zh" else "Meets all requirements"
    return ("，" if language == "zh" else ". ").join(groups)


def preview(message: dict, language: str, details: bool = False) -> str:
    """Show the generated comparisons, independent of what an option label promises."""
    _check_language(language)
    validate_draft(message)
    data = message["data"]
    context, rules = data["context"], data["contract"]["obligations"]
    profile, answers = context["profile"], context["answers"]
    fields = profile["fields"]

    def text(zh, en):
        return zh if language == "zh" else en

    lines = [text("合同草案", "Draft requirements") + " · " + message["task_id"],
             text("你的原话", "Your request") + "  " + json.dumps(data["intent"], ensure_ascii=False)]
    if "intent" in message["missing"]:
        lines.extend([text("这次具体想检查什么？这套规则还不能解释你的原话。",
                           "What do you want to check? These rules do not cover your request."),
                      text("这套规则适用于", "These rules cover") + "  " + profile["scope"][language],
                      text("请先说清要求，或换一套适合的规则。", "Clarify the request or choose different rules.")])
    else:
        lines.append(text("检查范围", "Scope") + "  " + profile["scope"][language])
        for question in profile["questions"]:
            key = question["id"]
            lines.append(question["prompt"][language])
            for option in question["options"]:
                label = option["label"][language]
                if answers.get(key) == option["id"]:
                    lines.append("  " + text("已选", "Selected") + "  " + label)
                elif key not in answers:
                    lines.append(f'  {label}  (--answer {key}={option["id"]})')
        if message["missing"]:
            lines.append(text("请先回答上面的问题。还不能确认草案。", "Answer the questions above before confirming."))
        else:
            lines.append(text("按这些规则检查", "Rules to check"))
            for i, rule in enumerate(rules, 1):
                lines.append(f"{i}. " + _comparison(rule, fields, language))
            if profile["scenarios"]:
                lines.append(text("试一下这些情况", "How the rules would apply"))
            for scenario in profile["scenarios"]:
                rows = [_scenario(rule, scenario["facts"], fields, language) for rule in rules]
                lines.append(scenario["label"][language] + " → " + _summary(rows, language))
                if details:
                    lines.extend(f"  {i}. {result}" for i, (_, result) in enumerate(rows, 1))
    lines.extend([text("这里只演示规则。确认草案不授权执行或交付。",
                       "This preview shows the rules only. Confirming the draft grants no permission to run or deliver."),
                  text("草案摘要", "Draft SHA-256") + "  " + message["sha256"]])
    return "\n".join(lines)
