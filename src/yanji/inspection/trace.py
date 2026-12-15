"""Reverse lookups preserve the scope of a selection, launch record, and rule operand."""
from __future__ import annotations

from collections import defaultdict

from .bindings import digest, NO_VALUE, show
from .. import json_values


def _uses(node, check):
    cid = check["check_id"]
    operands = []
    for rule in node["rules"]:
        for side in ("left", "right"):
            operand = rule[side]
            if operand.get("check_id") == cid:
                operands.append(dict(rule_id=rule["id"], side=side, path=operand["path"],
                                     binding=operand["binding"], status=rule["status"]))
    return dict(node=node["id"], task_id=node["task_id"], run_id=node.get("run_id"),
                check_id=cid, configuration=check["configuration"], command_sha256=check["command_sha256"],
                execution=check["execution"], archive=check["archive"], evidence=check["evidence"],
                originals=check["raw"], issues=[issue["code"] for issue in node["findings"]],
                dependencies=operands)


def reverse_index(nodes):
    grouped = defaultdict(list)
    unresolved = []
    for node in nodes:
        if node["kind"] not in ("task", "attempt"):
            continue
        if node["coverage"] == "unknown":
            unresolved.append(dict(node=node["id"], task_id=node["task_id"], run_id=node.get("run_id"),
                                   check_id=None, reason="scope_unknown"))
        for check in node["checks"]:
            use = _uses(node, check)
            if check["version"]:
                grouped[check["version_kind"], check["version"]].append(use)
            else:
                unresolved.append({**use, "reason": "version_unknown"})
    return dict(versions=[dict(kind=k, sha256=v, uses=uses) for (k, v), uses in sorted(grouped.items())],
                unresolved=unresolved)


def query(review, version, *, pointer=None, equals=NO_VALUE):
    """Filter on an exact adopted value only. A match identifies a review candidate, never a new verdict."""
    if review.get("schema_version") != "yanji-review/1" or not digest(version):
        raise ValueError("Expected a review index and a full lowercase SHA-256")
    if ((pointer is None) != (equals is NO_VALUE) or
            pointer is not None and (not isinstance(pointer, str) or not pointer.startswith("/facts/")
                                     or not pointer[7:] or "~" in pointer.replace("~0", "").replace("~1", ""))):
        raise ValueError("Provide a /facts/... pointer and a JSON value together")
    nodes = {n["id"]: n for n in review["nodes"]}
    if (len(nodes) != len(review["nodes"]) or show(review["reverse"]) != show(reverse_index(review["nodes"]))
            or sorted(review["selected_tasks"]) != sorted(n["task_id"] for n in nodes.values() if n["kind"] == "task")):
        raise ValueError("The reverse index and dossier entries disagree")
    matches, registrations = [], []
    for record in review["reverse"]["versions"]:
        if record["sha256"] != version:
            continue
        for use in record["uses"]:
            node = nodes[use["node"]]
            if node["kind"] == "task":
                registrations.append(use)
                continue
            deps = []
            for item in use["dependencies"]:
                rule, = [r for r in node["rules"] if r["id"] == item["rule_id"]]
                side = rule[item["side"]]
                if side["check_id"] != use["check_id"] or side["path"] != item["path"]:
                    raise ValueError("The reverse entry disagrees with the rule")
                if pointer is not None and pointer != side["path"]:
                    continue
                condition = None
                if pointer is not None:
                    condition = "unknown"
                    if side["binding"] == "linked" and side["adopted"] is not None:
                        actual = json_values.loads(side["adopted"])
                        condition = "matches" if show(actual) == show(equals) else "differs"
                deps.append({**item, "condition": condition, "statement": rule["statement"],
                             "adopted": side["adopted"], "pointer": rule["pointer"]})
            check, = [c for c in node["checks"] if c["check_id"] == use["check_id"]]
            matches.append({**use, "kind": record["kind"], "module": node["module"],
                            "evidence_rules": check.get("evidence_rules", []),
                            "verdict": node.get("source_verdict"), "contract_sha256": node.get("contract_sha256"),
                            "candidate_sha256": node.get("candidate_sha256"), "dependencies": deps,
                            "requested_path_recorded": bool(deps) if pointer is not None else None})
    notes = []
    kinds = {v["kind"] for v in review["reverse"]["versions"] if v["sha256"] == version}
    for rec in nodes["project"]["records"]:
        if rec.get("origin") != "checker_note" or not rec.get("matched"):
            continue
        note = rec["declaration"]
        if note["version_sha256"] == version and note["version_kind"] in kinds:
            notes.append({"statement": note, "original": review["files"][rec["file"]]})
    return dict(project=review["project"], generated_at=review["generated_at"], version=version,
                declarations=notes,
                tasks=review["selected_tasks"], registrations=registrations, runs=matches,
                unresolved=review["reverse"]["unresolved"], limits=review["limits"])


def trace_file(path, version, pointer=None, literal=None):
    from veritrail.jsonio import read_stable_bytes
    from ..artifacts import checked_path

    raw = read_stable_bytes(checked_path(path), label="review", max_bytes=256 << 20)
    review = json_values.loads(raw)
    if not isinstance(review, dict):
        raise ValueError("Expected a component index")
    value = json_values.loads(literal) if literal is not None else NO_VALUE
    return query(review, version, pointer=pointer, equals=value)


def describe_trace(result, lang):
    def say(zh, en):
        return zh if lang == "zh" else en

    def term(code):
        return {
            "recorded": say("有启动记录", "Launch recorded"),
            "unobserved": say("未见启动记录", "No launch record"),
            "observation_only": say("只有内置观察", "Built-in observation only"),
            "unbound": say("启动记录待核实", "Launch unverified"),
            "linked": say("证据对应", "Evidence linked"),
            "unverified": say("引用待核实", "Reference unverified"),
            "unresolved": say("未找到对应取值", "No matching value"),
            "matches": say("与查询值相同", "Value matches"),
            "differs": say("与查询值不同", "Value differs"),
            "unknown": say("取值未知", "Unknown value"),
            "version_unknown": say("版本未知", "Unknown version"),
            "scope_unknown": say("范围未知", "Unknown scope"),
        }.get(code, code)

    rows = result["runs"]
    tasks = len(result["tasks"])
    unknown = len(result["unresolved"])
    registrations = len(result["registrations"])
    count = len({(r["task_id"], r["run_id"]) for r in rows})
    lines = [say(f"选中 {tasks} 个任务。当前合同登记 {registrations} 项，本版本关联 {count} 轮、{len(rows)} 项检查。",
                 f"{tasks} selected tasks. {registrations} current registrations. "
                 f"This version links to {len(rows)} checks across {count} runs."),
             say(f"另有 {unknown} 条范围或版本待核实。版本相同不能证明同一缺陷发生过。",
                 f"{unknown} records have unknown scope or version. A shared version cannot establish a shared defect."),
             result["version"]]
    for entry in result["declarations"]:
        note = entry["statement"]
        lines.append(" · ".join((say("作者声明，未经独立核实", "Unverified authorship claim"),
                                 note["declared_by"], note["author"], entry["original"]["path"])))
    for row in result["registrations"]:
        lines.append(" · ".join((row["task_id"], row["check_id"], say("当前登记", "Current registration"))))
    for row in rows:
        lines.append(" · ".join((row["task_id"], row["run_id"], row["check_id"], term(row["execution"]),
                                 row.get("verdict") or "?")))
        for rule in row["evidence_rules"]:
            if rule["status"] != "PASS":
                lines.append("  " + " · ".join((say("证据检查", "Evidence check"), rule["rule_id"],
                                                rule["status"] or "?", rule["observed"] or "?",
                                                rule["expected"])))
        if row["requested_path_recorded"] is False:
            lines.append(say("  本次检查没有引用指定路径。", "  No reference to this path in this check."))
        for dep in row["dependencies"]:
            lines.append("  " + " · ".join(str(x) for x in
                         (dep["rule_id"], dep["path"], term(dep["binding"]), dep["status"] or "?",
                          term(dep["condition"])) if x is not None))
    for item in result["unresolved"]:
        lines.append(" · ".join((item["node"], item.get("check_id") or "?", term(item["reason"]))))
    return "\n".join(lines)
