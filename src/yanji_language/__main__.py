"""Draft, confirm and read results without running a candidate or granting permission."""
from __future__ import annotations

import argparse
from functools import partial
from pathlib import Path
import sys
import tempfile
import os

from yanji import exchange
from yanji.artifacts import checked_path
from yanji.cli_options import HumanArgumentParser, requested_language, utf8_output
from yanji.processes import write_json
from yanji.record_io import load_record
from . import down, profile


def parser(language):
    def t(zh, en):
        return en if language == "en" else zh

    root = HumanArgumentParser(prog="yanji-language", language=language,
        description=t("把约定的说法变成合同草案，或查看一次实际检查的结果。",
                      "Draft requirements from a supported request or read the results of a check."))
    lang_help = t("用中文或英文显示说明", "read in Chinese or English")
    root.add_argument("--lang", choices=["zh", "en"], default=language, help=lang_help)
    commands = root.add_subparsers(dest="command", required=True,
                                  parser_class=partial(HumanArgumentParser, language=language))
    for name, help_text in [
        ("draft", t("写下目标，看看还有什么要决定", "see which decisions your request leaves open")),
        ("answer", t("补充答案，另存新草案", "answer questions and save a new draft")),
        ("show", t("读一份草案及示例", "read the draft and try its example scenarios")),
        ("confirm", t("确认读过的草案，保存合同", "confirm the draft you reviewed and save its contract")),
        ("report", t("核对原始记录，查看检查结果", "compare the original records and read the results"))]:
        p = commands.add_parser(name, help=help_text, description=help_text)
        p.add_argument("--lang", choices=["zh", "en"], default=argparse.SUPPRESS, help=lang_help)
        if name in {"draft", "report"}:
            p.add_argument("--task", required=True, help=t("任务编号", "task ID"))
        if name == "draft":
            p.add_argument("--profile", type=Path, required=True, help=t("该业务的用词、规则和检查工具", "domain terms, rules and tool selection"))
            p.add_argument("--intent", required=True, help=t("你想做什么", "what you want to do"))
        if name in {"answer", "show", "confirm"}:
            p.add_argument("--draft", type=Path, required=True, help=t("原草案文件", "draft file"))
        if name in {"draft", "answer"}:
            p.add_argument("--record-handoffs", action="store_true", help=t("另存输入、预览和交接原件", "retain input, preview and handoff originals separately"))
            p.add_argument("--answer", action="append", default=[], required=name == "answer",
                           help=t("题号=选项，可用多次", "question=option, repeat as needed"))
            p.add_argument("--output", type=Path, required=True, help=t("新草案文件", "new draft file"))
        if name == "confirm":
            p.add_argument("--digest", required=True, help=t("读过的草案末尾那串摘要", "digest at the end of the draft you reviewed"))
            p.add_argument("--output", type=Path, required=True, help=t("保存确认记录和合同的新目录", "new directory for the confirmation and contract"))
        if name == "report":
            p.add_argument("--output", type=Path, help=t("另存双语解释及真实交接记录的新目录", "new directory for bilingual explanations and actual handoff records"))
            p.add_argument("--channels", type=Path, help=t("同时查这项任务的交接记录", "include this task's handoffs"))
            p.add_argument("--pin", action="append", default=[], help=t("另存的清单摘要，可重复指定", "separately saved plan digest, repeat for each plan"))
            p.add_argument("--agreement", type=Path, required=True, help=t("确认记录目录", "directory saved by confirm"))
            p.add_argument("--store", type=Path, required=True, help=t("任务记录目录", "task store"))
            p.add_argument("--attempt", required=True, help=t("检查轮次，例如 attempt-0001-1234abcd", "run ID such as attempt-0001-1234abcd"))
            p.add_argument("--focus", action="append", default=[], metavar="ID",
                           help=t("单列你关心的检查项，可重复指定。仍显示其他问题。",
                                  "highlight a check by ID without hiding other issues, repeat as needed"))
            p.add_argument("--delivery", type=Path, action="append", default=[], help=t("直接核对这个导出目录，可重复指定", "read back this delivery, repeat as needed"))
        if name != "confirm":
            p.add_argument("--details", action="store_true", help=t("显示详细依据", "show details"))
    return root


def _publish(path, draft, confirmation):
    """Keep the original text, the chosen rules and the separate decision together."""
    out = checked_path(path, exists=False)
    if out.exists():
        raise FileExistsError(str(out))
    with tempfile.TemporaryDirectory(dir=out.parent) as folder:
        staging = Path(folder) / "agreement"
        staging.mkdir()
        exchange.save(staging / "draft.json", draft)
        exchange.save(staging / "confirmation.json", confirmation)
        write_json(staging / "contract.json", draft["data"]["contract"])
        os.rename(staging, out)


def _run(args):
    def t(zh, en):
        return en if args.lang == "en" else zh
    if args.command == "report":
        from . import up
        from veritrail.canonical import sha256_json
        draft = exchange.load(args.agreement / "draft.json", event="draft")
        confirmation = exchange.load(args.agreement / "confirmation.json", event="confirmation", parent=draft)
        if sha256_json(load_record(args.agreement / "contract.json", legacy=True)) != draft["contract_sha256"]:
            raise ValueError("Contract differs from the confirmed draft")
        try:
            if args.output:
                result = up.save_reports(args.store, args.task, args.attempt, draft, confirmation, args.output,
                                         deliveries=args.delivery, details=args.details, focus=args.focus,
                                         channels=args.channels, pins=args.pin)
                print(result[args.lang])
            else:
                print(up.render(args.store, args.task, args.attempt, draft, confirmation,
                                args.lang, deliveries=args.delivery, details=args.details, focus=args.focus,
                                channels=args.channels, pins=args.pin))
        except up.ReportError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        return 0

    answers = {}
    if args.command == "draft":
        terms, original, task = profile.read(args.profile), args.intent, args.task
    else:
        draft = exchange.load(args.draft, event="draft")
        down.validate_draft(draft)
        if args.command == "confirm":
            confirmation = down.confirm(draft, args.digest)
            _publish(args.output, draft, confirmation)
            print(t("合同已保存。此操作不授权执行或交付。", "Contract saved. This step grants no permission to run or deliver."))
            print(args.output / "contract.json")
            return 0
        if args.command == "answer":
            context = draft["data"]["context"]
            terms, original, task = context["profile"], draft["data"]["intent"], draft["task_id"]
            answers.update(context["answers"])
    if args.command in {"draft", "answer"}:
        for answer in args.answer:
            key, sep, value = answer.partition("=")
            if not key or not sep or not value or key in answers:
                raise ValueError("Expected one new question=option per answer")
            answers[key] = value
        if args.record_handoffs:
            draft, text = down.draft_to_file(terms, original, task, answers, args.lang, args.output, details=args.details)
            print(text)
            return 2 if draft["missing"] else 0
        draft = down.compile_draft(terms, original, task, answers, args.lang)
    text = down.preview(draft, args.lang, details=args.details)
    if args.command != "show":
        exchange.save(args.output, draft)
    print(text)
    return 2 if draft["missing"] else 0


def main(argv=None):
    fallback = argv is None and not utf8_output()
    argv = sys.argv[1:] if argv is None else argv
    args = parser(requested_language(argv)).parse_args(argv)
    if fallback:
        args.lang = "en"
    try:
        return _run(args)
    except (ValueError, OSError, TypeError, AttributeError, KeyError, IndexError, RecursionError) as exc:
        messages = [
            ("Answer the open", "还有问题没回答。请先读草案，补上答案。", "Answer the open questions before confirming."),
            ("The draft changed", "摘要和这份草案对不上。请重新查看草案。", "The digest does not match. Read the draft again."),
            ("Contract differs", "合同和确认过的草案不一致。请核对原件。", "The contract differs from the confirmed draft. Check the originals."),
            ("Invalid profile", "业务说明缺少内容或格式不对。请核对指定字段。", "Check the indicated field in the domain description."),
            ("Invalid option", "选项不在草案里，请查看可选答案。", "Choose one of the options in this draft."),
            ("Expected one", "每个新问题只能回答一次。要改答案，请从原草案重新选择。", "Answer each new question once. To change a choice, start from the earlier draft."),
            ("", "无法完成这一步。请核对文件、任务和输入内容。", "Could not complete this step. Check the files, task and inputs.")]
        if isinstance(exc, FileExistsError):
            text = ("这个位置已经有文件或目录，请换个名字。", "That output already exists. Choose a new name.")
        else:
            text = next((zh, en) for prefix, zh, en in messages if str(exc).startswith(prefix))
        print(text[args.lang == "en"], file=sys.stderr)
        print(str(exc), file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
