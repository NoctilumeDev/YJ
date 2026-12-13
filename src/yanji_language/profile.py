"""Check the small set of rules supported by the optional language tools."""
from __future__ import annotations

import json
from pathlib import Path
import re

from yanji.contract import ID_PATTERN, is_operand, validate_contract
from yanji.reconcile import load_record


def _require(condition, field):
    if not condition:
        raise ValueError("Invalid profile field: " + field)


def _keys(item, fields):
    _require(type(item) is dict and set(item) == set(fields.split()), fields)


def _text(item, field, *, empty=False):
    _require(isinstance(item, str) and (empty or item.strip()) and
             not re.search(r"[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]", item), field)


def _label(item, *, empty=False):
    _keys(item, "zh en")
    for lang, value in item.items():
        _text(value, lang, empty=empty)


def _identifier(row, used, field):
    value = row["id"]
    _require(isinstance(value, str) and ID_PATTERN.fullmatch(value) and value not in used, field)
    used.add(value)


def validate(profile):
    """Keep terms separate from the rules and reject unsupported comparisons."""
    _keys(profile, "schema_version contract phrases scope fields questions scenarios")
    _require(profile["schema_version"] == "yanji-language/1", "schema_version")
    base = validate_contract(profile["contract"])
    _require(base["schema_version"] == 1 and not base["open_questions"], "contract")
    _label(profile["scope"])
    _keys(profile["phrases"], "zh en")
    for lang, phrases in profile["phrases"].items():
        _require(isinstance(phrases, list) and phrases, "phrases." + lang)
        for phrase in phrases:
            _text(phrase, "phrases." + lang)
    checks = {check["id"] for check in base["checks"]}
    fields = profile["fields"]
    _require(isinstance(fields, dict) and fields, "fields")
    for name, term in fields.items():
        check, _, key = name.rpartition(".")
        _require(check in checks and re.fullmatch(r"[A-Za-z_][a-zA-Z_0-9-]*", key), name)
        _keys(term, "label unit")
        _label(term["label"])
        _label(term["unit"], empty=True)
    for lang in ("zh", "en"):
        names = [term["label"][lang].strip().casefold() for term in fields.values()]
        _require(len(set(names)) == len(names), "duplicate label " + lang)

    def operand(pointer):
        _require(is_operand(pointer), "check and path")
        name = pointer["check"] + "." + pointer["path"].removeprefix("/facts/")
        _require(name in fields, name)
        return fields[name]["unit"]

    def comparisons(obligations):
        for rule in obligations:
            _require(rule["operator"] in {"eq", "ne", "lt", "lte", "gt", "gte"}, "operator")
            unit = operand(rule["left"])
            right = rule["right"]
            if is_operand(right):
                _require(operand(right) == unit, "comparison units")
            else:
                _require(type(right) is int or (type(right) is bool and rule["operator"] in {"eq", "ne"}), "right")

    comparisons(base["obligations"])
    _require(isinstance(profile["questions"], list), "questions")
    questions, used = {"intent"}, {row["id"] for row in base["obligations"]}
    for question in profile["questions"]:
        _keys(question, "id prompt options")
        _identifier(question, questions, "question")
        _label(question["prompt"])
        options = question["options"]
        _require(isinstance(options, list) and len(options) >= 2, "options")
        ids, additions = set(), set()
        for option in options:
            _keys(option, "id label obligations")
            _identifier(option, ids, "option")
            _label(option["label"])
            rules = option["obligations"]
            _require(isinstance(rules, list), "obligations")
            validate_contract({**base, "obligations": base["obligations"] + rules})
            comparisons(rules)
            for rule in rules:
                _require(rule["id"] not in used, "duplicate rule")
                additions.add(rule["id"])
        used.update(additions)

    _require(isinstance(profile["scenarios"], list), "scenarios")
    for scenario in profile["scenarios"]:
        _keys(scenario, "label facts")
        _label(scenario["label"])
        facts = scenario["facts"]
        _require(isinstance(facts, dict) and set(facts) <= set(fields)
                 and all(type(v) in (bool, int) for v in facts.values()), "scenario facts")
    json.dumps(profile, ensure_ascii=False, allow_nan=False)


def read(path: Path):
    """Resolve a tool folder relative to the operator's profile, without running it."""
    profile = load_record(path, legacy=True)
    for check in profile["contract"]["checks"]:
        adapter = check["adapter"]
        if adapter.get("kind") == "command":
            folder = Path(adapter["pack"])
            if not folder.is_absolute():
                adapter["pack"] = str((path.absolute().parent / folder).absolute())
    validate(profile)
    return profile
