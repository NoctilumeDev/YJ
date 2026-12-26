"""Run the last-ticket example with a separate worker and a separate export decision."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
from urllib.parse import quote

from yanji import exchange
from yanji.artifacts import checked_path, paths_overlap
from yanji.dossier import build_dossier
from yanji.human import render_attempt, utf8_output
from yanji.reconcile import load_record, save_report
from yanji.reconciliation_text import render_reconciliation
from yanji.store import write_json
from yanji.workflow import Product

SAMPLE = Path(__file__).resolve().parents[1] / "examples" / "tickets"
SITE = str(Path(exchange.__file__).resolve().parents[1])
TASK = "tickets"


def stamp():
    return datetime.now(timezone.utc).isoformat()


def prepare(root, mode):
    from yanji_language import compile_draft, preview, read_profile

    root.mkdir(parents=True)
    shutil.copytree(SAMPLE / "broken", root / "workspace", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    pack = root / "checker"
    pack.mkdir()
    for source in (SAMPLE / "checker/check.py", SAMPLE / "loop_adapter.py"):
        shutil.copyfile(source, pack / source.name)
    profile = read_profile(SAMPLE / "profile.json")
    profile["contract"]["checks"][0]["adapter"].update(
        pack=str(pack), argv=["{python}", "-I", "-B", "{pack}/loop_adapter.py", "check", SITE,
                              "{candidate}", "{response}", str(root / "channels"), mode])
    draft = compile_draft(profile, "不能超卖", TASK, {"winner": "one"}, "zh")
    exchange.save(root / "draft.json", draft)
    for language in ("zh", "en"):
        (root / f"preview-{language}.txt").write_text(preview(draft, language), encoding="utf-8")
    return dict(draft_sha256=draft["sha256"], mode=mode, confirmed=False)


def approve(root, digest):
    from yanji_language import confirm

    draft = exchange.load(root / "draft.json", event="draft")
    confirmation = confirm(draft, digest)
    exchange.save(root / "confirmation.json", confirmation)
    contract = draft["data"]["contract"]
    write_json(root / "contract.json", contract)
    Product(root / "store").create(TASK, contract, root / "workspace")
    return dict(confirmed=confirmation["reply_to"], execution_started=False)


def execute(root, step):
    product = Product(root / "store")
    log = root / "channels"
    draft = exchange.load(root / "draft.json", event="draft")
    exchange.load(root / "confirmation.json", event="confirmation", parent=draft)
    with product.store.locked(TASK):
        state = product.store.load(TASK)
        if state["contract_sha256"] != draft["contract_sha256"]:
            raise ValueError("The contract changed. Review the new terms first.")
        before = state["latest_attempt"]
        if step == "check" and before is not None:
            raise ValueError("The starting file has already been checked.")
        if step == "repair" and before is None:
            raise ValueError("Check the starting file before assigning a repair.")
        write_json(root / f"{step}-permission.json", dict(
            task_id=TASK, contract_sha256=state["contract_sha256"], previous_attempt=before,
            decision="allow", action=step, scope="One local example only", issued_at=stamp()))
        if step == "check":
            result = product.verify(TASK, channels=log)
            captures = [dict(attempt_id=product.store.load(TASK)["latest_attempt"], **result["channel_capture"])]
        else:
            spec = dict(protocol=exchange.PROTOCOL, timeout_seconds=560,
                        argv=["{python}", "-I", "-B", str(SAMPLE / "loop_adapter.py"), "receive", SITE,
                              str(root / "mailbox"), "{response}"])
            write_json(root / "agent.json", spec)
            result = product.run_agent(TASK, spec, 1, channels=log)
            captures = result["channel_captures"]
        write_json(root / f"{step}-result.json", result)
        write_json(root / f"{step}-plans.json", captures)
        return dict(captures=captures, status=result.get("stop_reason") or result.get("m_verdict"),
                    attempt=product.store.load(TASK)["latest_attempt"])


def decide(root, attempt, choice):
    product = Product(root / "store")
    with product.store.locked(TASK):
        state = product.store.load(TASK)
        if not attempt or state["latest_attempt"] != attempt:
            raise ValueError("This is not the reviewed attempt. Check the latest attempt before deciding.")
        source = product.store.task_dir(TASK) / "attempts" / attempt
        request = load_record(source / "request.json")
        if (request["contract_sha256"] != state["contract_sha256"] or request["attempt_id"] != attempt
                or request["task_id"] != TASK):
            raise ValueError("The reviewed task or contract changed.")
        decision = dict(task_id=TASK, attempt_id=attempt, contract_sha256=request["contract_sha256"],
                        candidate_sha256=request["candidate_sha256"], action="local_export",
                        destination=str(root / "export"), decision=choice, recorded_at=stamp())
        write_json(root / "decision.json", decision)
        if choice == "export":
            # Product checks the actual version again. Reconciliation never grants permission.
            delivery = product.deliver(TASK, root / "export")
            write_json(root / "delivery.json", delivery)
        return decision


def guide(root, output, report, lang, index):
    """Link the operator's files and the worker's words alongside the product's own index."""
    def say(zh, en):
        return zh if lang == "zh" else en

    def link(title, path):
        if not path.is_file():
            return title + say("（缺少文件）", " (file missing)")
        path = checked_path(path)
        if not path.is_relative_to(root) and not path.is_relative_to(output):
            raise ValueError("The example can link only its own records.")
        href = Path(os.path.relpath(path, output)).as_posix()
        return f"[{title}]({quote(href)})"

    page = output / lang
    task = root / "store" / TASK
    lines = [say("# 最后一张票", "# The last ticket"), "",
             say("[English](README.en.md)", "[简体中文](README.md)"), "",
             say("本机模拟两个人订最后一张票。约定只能有一人成功。没有付款。",
                 "Two requests compete for one ticket on this computer. Exactly one must succeed. No payment is made."),
             "", link(say("完整卷宗", "Full index"), page / "README.md") + " · " +
             link(say("交接两端", "Handoffs"), page / "handoffs/README.md") + " · " +
             link(say("含指定导出目录的对账", "Review including requested export checks"), output / f"review-{lang}.txt"),
             "", say("以下是对账时需要核实的地方。", "Review these findings.") if report["findings"] else
             say("对账没发现差异。仍可核对数据库、检查器回复和裁决。",
                 "Reconciliation found no differences. You can still compare the database, reply and verdict."), ""]
    from yanji.channels import describe_changes
    for item in report["findings"]:
        lines.append("- " + item[lang] + " " + describe_changes(item, lang))
    lines += ["", link(say("合同草案", "Draft"), root / "draft.json") + " · " +
              link(say("草案确认", "Confirmation"), root / "confirmation.json") + " · " +
              link(say("实际合同", "Contract"), root / "contract.json")]
    for row in report["attempts"]:
        run = row["attempt_id"]
        folder = task / "attempts" / run
        check = folder / "checks/sale"
        lines += ["", f"## {run} · {row['source_verdict']}", "",
                  " · ".join(link(say(zh, en), path) for zh, en, path in (
                      ("本轮合同", "Contract used for this check", folder / "contract.json"),
                      ("验过的程序", "Checked file", folder / "candidate/reserve.py"),
                      ("数据库", "Database", check / "tickets.sqlite3"),
                      ("前后记录", "Before and after", check / "readback.json"),
                      ("检查器回复", "Checker reply", check / "response.json"),
                      ("原始裁决", "Verdict", folder / "acceptance/acceptance-report.json"),
                      ("基础报告", "Basic report", output / f"{run}-{lang}.txt")))]
        detail = output / f"explain-{run}-{lang}.txt"
        if detail.exists():
            lines.append(" · " + link(say("业务说明", "Explanation"), detail))
    lines += ["", say("## 执行者和委托者另存的记录", "## Separate worker and operator records"), "",
              say("只提供原件入口，无法证明记录者身份。决定和实际导出分开核对。",
                  "These links do not authenticate the writers. Check the decision and the actual export separately."), ""]
    for name, zh, en in (("check", "允许首次检查", "Initial check"), ("repair", "允许修改", "Repair permission")):
        path = root / (name + "-permission.json")
        if path.exists():
            lines.append("- " + link(say(zh, en), path))
    for row in report["agent_runs"]:
        run = row["agent_id"]
        request = task / "agent-runs" / run / "request.json"
        submission = root / "mailbox" / run / "submission.json"
        lines.append("- " + link(say("工单", "Order"), request) + " · " +
                     link(say("执行者说明", "Worker's account"), submission))
        if submission.is_file() and request.is_file():
            order = exchange.load(request, event="assignment")
            if (order["run_id"] != run or order["task_id"] != TASK or
                    load_record(submission).get("order_sha256") != order["sha256"]):
                lines.append(say("  **说明与工单对不上。**", "  **The statement does not match this order.**"))
    note = root / "decision.json"
    if note.exists():
        labels = {"export": say("允许本机导出", "Allow local export"), "hold": say("暂缓", "Hold"),
                  "decline": say("不交付", "Decline")}
        records = index["modules"][0]["tasks"][0]["sections"]["07-human-decision-authorization"]
        matched = [r for r in records if r.get("role") == "delivery_decision" and r["name"] == note.name]
        label = (matched[0]["attempt_id"] + " · " + labels[matched[0]["decision"]]
                 if len(matched) == 1 else say("决定与验收记录对不上", "Decision does not match the checked records"))
        lines.append("- " + link(say("交付决定", "Decision"), note) + " · " + label)
    else:
        lines.append(say("- 没有找到单独的交付决定。", "- No separate delivery decision found."))
    for d in report["deliveries"]:
        lines.append("- " + d["delivery_id"] + " · " + str(d["readback"]))
    if (root / "export").is_dir():
        lines.append("- " + link(say("实际文件", "Exported file"), root / "export/artifact/reserve.py") +
                     " · " + link(say("收据", "Receipt"), root / "export/receipt.json"))
    with (output / say("README.md", "README.en.md")).open("x", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def review(root, output, explain):
    store = root / "store"
    if any(paths_overlap(output, root / name) for name in
           ("store", "checker", "workspace", "channels", "mailbox", "export")):
        raise ValueError("Choose a new report folder outside the records and workspace.")
    plans = [entry for key in ("check", "repair") if (root / f"{key}-plans.json").exists()
             for entry in load_record(root / f"{key}-plans.json")]
    pins = [item["plan_sha256"] for item in plans]
    destinations = [root / "export"] if (root / "export").exists() or (root / "delivery.json").exists() else []
    args = dict(channels=root / "channels", pins=pins)
    output.mkdir(parents=True)
    report = save_report(store, TASK, output / "report", destinations, **args)
    shutil.copyfile(output / "report/reconciliation.json", output / "review.json")
    records = [(TASK, root / name) for name in ("draft.json", "confirmation.json", "check-permission.json",
                                                "repair-permission.json", "decision.json")
               if (root / name).exists()]
    indexes = {}
    for lang in ("zh", "en"):
        indexes[lang] = build_dossier(store, output / lang, {TASK: "Tickets" if lang == "en" else "订票"},
                                      lang=lang, operator_records=records, reports=[output / "review.json"],
                                      deliveries=[(TASK, path) for path in destinations], **args)
        (output / f"review-{lang}.txt").write_text(render_reconciliation(report, lang, True), encoding="utf-8")
    for row in report["attempts"]:
        run = row["attempt_id"]
        for lang in ("zh", "en"):
            text = render_attempt(store / TASK / "attempts" / run, language=lang, details=True)
            (output / f"{run}-{lang}.txt").write_text(text, encoding="utf-8")
    if explain:
        from yanji_language import render_both
        draft = exchange.load(root / "draft.json", event="draft")
        approval = exchange.load(root / "confirmation.json", event="confirmation", parent=draft)
        for row in report["attempts"]:
            run = row["attempt_id"]
            texts = render_both(store, TASK, run, draft, approval, destinations, details=True, **args)
            for lang, text in texts.items():
                (output / f"explain-{run}-{lang}.txt").write_text(text, encoding="utf-8")
    for lang in ("zh", "en"):
        guide(root, output, report, lang, indexes[lang])
    return dict(plans=len(plans), attempts=[r["attempt_id"] for r in report["attempts"]],
                findings=[r["code"] for r in report["findings"]],
                deliveries=[r["readback"] for r in report["deliveries"]])


def main():
    utf8_output()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    commands = parser.add_subparsers(dest="step", required=True)
    commands.add_parser("prepare").add_argument("--mode", choices=["normal", "before", "changed", "silent"], default="normal")
    commands.add_parser("confirm").add_argument("--digest", required=True)
    commands.add_parser("check")
    commands.add_parser("repair")
    choice = commands.add_parser("decide")
    choice.add_argument("--attempt", required=True)
    choice.add_argument("--choice", choices=["hold", "decline", "export"], required=True)
    report = commands.add_parser("review")
    report.add_argument("--output", required=True, type=Path)
    report.add_argument("--explain", action="store_true")
    args = parser.parse_args()
    root = args.root.resolve()
    if args.step == "prepare":
        result = prepare(root, args.mode)
    elif args.step == "confirm":
        result = approve(root, args.digest)
    elif args.step in ("check", "repair"):
        result = execute(root, args.step)
    elif args.step == "decide":
        result = decide(root, args.attempt, args.choice)
    else:
        result = review(root, args.output.resolve(), args.explain)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
