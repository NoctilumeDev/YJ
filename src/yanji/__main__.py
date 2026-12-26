"""Machine-readable CLI; commands do not silently convert unfinished to success."""
from __future__ import annotations

import argparse
from functools import partial
import re
import sys
from pathlib import Path

from . import __version__, json_values
from .cli_options import (HumanArgumentParser, add_display_arguments, choose, requested_language, utf8_output)
from .records import describe, dumps as format_record



def render_error(*args, **kwargs):
    from .human import render_error as render
    return render(*args, **kwargs)


def render_attempt(*args, **kwargs):
    from .human import render_attempt as render
    return render(*args, **kwargs)


def render_file(*args, **kwargs):
    from .human import render_file as render
    return render(*args, **kwargs)


def render_report(*args, **kwargs):
    from .human import render_report as render
    return render(*args, **kwargs)


def dumps(value):
    """Escape only when the destination cannot encode the original JSON text."""
    text = format_record(value)
    try:
        text.encode(getattr(sys.stdout, "encoding", None) or "utf-8")
    except UnicodeEncodeError:
        return json_values.dumps(value, ensure_ascii=True, indent=2)
    return text


def parser(language="zh") -> argparse.ArgumentParser:
    t = lambda zh, en: choose((zh, en), language)
    result = HumanArgumentParser(prog="yanji", language=language,
        description=t("按约定要求检查程序、保留结果并导出通过检查的文件。默认输出 JSON；加 --human 看普通语言说明。",
                      "Check a program against agreed requirements, retain results, and export checked files. Output is JSON by default; use --human for a readable report."))
    result.add_argument("--version", action="version", version=__version__, help=t("显示版本并退出", "show version and exit"))
    result.add_argument("--store", type=Path, default=Path(".yanji"), help=t("保存任务记录的目录，须与待检查程序分开", "task record directory, separate from the candidate workspace"))
    add_display_arguments(result, language=language)
    commands = result.add_subparsers(dest="command", required=True, parser_class=partial(HumanArgumentParser, language=language))
    descriptions = {
        "init": ("登记兼容测试任务；正式任务使用 controlled-init", "register a legacy test task; use controlled-init for controlled work"),
        "controlled-init": ("消费用户确认并登记受控任务", "consume operator confirmation and register a controlled task"),
        "verify": ("运行检查并保存结果", "run checks and retain the results"),
        "status": ("只读已提交状态和历史原判", "read committed state and the original verdict"),
        "recheck": ("用保留的证据复判当前交付资格", "reassess current export eligibility from retained evidence"),
        "work-order": ("查看任务要求和最近反馈", "show task requirements and latest feedback"),
        "propose-revision": ("提出具体的任务要求修改，供人审查", "propose exact requirement changes for review"),
        "revise": ("应用已获授权的修改建议", "apply an authorized revision proposal"),
        "answer": ("保存你对未解决问题的回答", "record answers to open questions"),
        "run": ("运行配置好的助手，按限定次数修改并检查", "run the configured agent for a bounded repair-and-check loop"),
        "deliver": ("重新核对后将文件导出到新目录", "recheck and export the artifact to a new directory"),
    }
    def command(name, description):
        p = commands.add_parser(name, help=description, description=description)
        add_display_arguments(p, subcommand=True, language=language, readable_default=name == "explain")
        return p
    for name in ("init", "controlled-init", "verify", "status", "recheck", "work-order", "propose-revision", "revise", "answer", "run", "deliver"):
        p = command(name, choose(descriptions[name], language))
        p.add_argument("--task", required=True, help=t("任务编号", "task identifier"))
        if name == "verify":
            p.add_argument("--channels", type=Path, help=t("另存公共消息检查器的交接记录", "record handoffs with public-message checkers separately"))
        if name in {"init", "controlled-init", "propose-revision"}:
            p.add_argument("--contract", type=Path, required=True, help=t("任务要求 JSON 文件", "task requirements JSON file"))
        if name in {"init", "controlled-init"}:
            p.add_argument("--workspace", type=Path, required=True, help=t("待检查程序所在目录", "candidate program directory"))
            p.add_argument("--revision-key", type=Path, help=t("操作者在外部保管的密钥；不提供则不允许修改要求", "operator key kept outside the task; omit to disable revisions"))
        if name == "controlled-init":
            p.add_argument("--confirmation", type=Path, required=True, help=t("用户签署的草案或机器合同确认", "operator-signed draft or direct contract confirmation"))
            p.add_argument("--operator-key", type=Path, required=True, help=t("本地操作者密钥", "local operator key"))
        if name in {"verify", "run", "deliver"}:
            p.add_argument("--operator-key", type=Path, help=t("受控任务的本地操作者密钥", "local operator key for a controlled task"))
            if name == "run":
                p.add_argument("--work-permission", type=Path, help=t("启动助手的独立许可", "separate permission to start agent work"))
                p.add_argument("--check-permission", type=Path, help=t("运行检查的独立许可", "separate permission to run checks"))
            else:
                p.add_argument("--permission", type=Path, help=t("当前操作的独立许可", "separate permission for this operation"))
        if name == "propose-revision":
            p.add_argument("--ttl-seconds", type=int, default=3600, help=t("修改建议有效期，单位秒", "proposal lifetime in seconds"))
            p.add_argument("--output", type=Path, required=True, help=t("保存具体修改建议的文件", "file for the exact revision proposal"))
        if name == "revise":
            p.add_argument("--proposal-id", required=True, help=t("修改建议编号", "revision proposal identifier"))
            p.add_argument("--authorization", type=Path, required=True, help=t("操作者已签署的授权文件", "signed operator authorization file"))
            p.add_argument("--key", type=Path, required=True, help=t("用于核验授权的已登记操作者密钥", "enrolled operator key used to verify authorization"))
        if name == "answer":
            p.add_argument("--text", required=True, help=t("回答内容", "answer text"))
        if name == "run":
            p.add_argument("--agent", type=Path, required=True, help=t("助手命令配置 JSON，含 argv 和 timeout_seconds", "agent command JSON with argv and timeout_seconds"))
            p.add_argument("--max-attempts", type=int, default=3, help=t("本次最多尝试次数", "maximum attempts for this run"))
            p.add_argument("--channels", type=Path, metavar="PATH", help=t(
                "逐轮另存宿主与公共消息检查器的新交接记录。检查器端须自行记录。不会补记旧轮次。",
                "Save the host's handoffs for each new check attempt. Public-message checkers must record "
                "their own side. Earlier attempts stay unchanged."))
        if name == "deliver":
            p.add_argument("--output", type=Path, required=True, help=t("新的导出目录；不会覆盖已有目录", "new export directory; existing directories are not overwritten"))
    p = command("confirm-task", t("明确确认一份草案或直接提交的机器合同", "explicitly confirm a draft or a directly supplied machine contract"))
    p.add_argument("--task", required=True, help=t("任务编号", "task identifier"))
    p.add_argument("--source", type=Path, required=True, help=t("草案或合同原件", "original draft or contract"))
    p.add_argument("--workspace", type=Path, required=True, help=t("任务工作目录", "task workspace"))
    p.add_argument("--key", type=Path, required=True, help=t("本地操作者密钥", "local operator key"))
    p.add_argument("--output", type=Path, required=True, help=t("确认原件的新位置", "new confirmation record"))
    for name in ("authorize-action", "revoke-action"):
        p = command(name, t("签发有范围的本地许可" if name == "authorize-action" else "撤销本地许可",
                            "issue a bounded local permission" if name == "authorize-action" else "revoke a local permission"))
        p.add_argument("--task", required=True, help=t("任务编号", "task identifier"))
        p.add_argument("--key", type=Path, required=True, help=t("本地操作者密钥", "local operator key"))
        if name == "revoke-action":
            p.add_argument("--permission", type=Path, required=True, help=t("待撤销许可", "permission to revoke"))
        else:
            p.add_argument("--operation", choices=["verify", "agent_work", "deliver"], required=True, help=t("允许的操作", "permitted operation"))
            p.add_argument("--decision", choices=["allow", "deny"], default="allow", help=t("允许或拒绝", "allow or deny"))
            p.add_argument("--destination", type=Path, help=t("交付目的地", "delivery destination"))
            p.add_argument("--ttl-seconds", type=int, default=900, help=t("有效秒数", "lifetime in seconds"))
            p.add_argument("--max-uses", type=int, default=1, help=t("最多使用次数", "maximum uses"))
            p.add_argument("--version-scope", choices=["exact", "task_workspace"], default="exact", help=t("精确版本或明确授权本任务工作区", "exact candidate or explicit task workspace preauthorization"))
            p.add_argument("--output", type=Path, required=True, help=t("许可原件的新位置", "new permission record"))
    p = command("operator-keygen", t("创建操作者密钥，请保存在程序和任务目录之外", "create an operator key outside the candidate and task directories"))
    p.add_argument("--output", type=Path, required=True, help=t("新密钥文件位置", "new key file location"))
    p = command("authorize-revision", t("由操作者逐项签署修改决定", "sign explicit change decisions as the operator"))
    p.add_argument("--proposal", type=Path, required=True, help=t("具体修改建议文件", "exact revision proposal file"))
    p.add_argument("--decisions", type=Path, required=True, help=t("逐项决定 JSON 列表，含 change_id 和 action", "JSON list of change_id and action decisions"))
    p.add_argument("--key", type=Path, required=True, help=t("操作者密钥文件", "operator key file"))
    p.add_argument("--ttl-seconds", type=int, default=900, help=t("授权有效期，单位秒", "authorization lifetime in seconds"))
    p.add_argument("--output", type=Path, required=True, help=t("保存授权的文件", "authorization output file"))
    p.add_argument("--message", action="store_true", help=t("用公共消息保存签名授权", "save the signed approval as a message"))
    p = command("sample", t("复制一个有明确范围的示例", "copy a bounded example"))
    p.add_argument("--domain", choices=["ledger", "distributed", "compiler", "operating_system"], default="ledger", help=t("示例：转账、分布式、编译器或操作系统", "example: ledger, distributed system, compiler, or operating system"))
    p.add_argument("--output", type=Path, required=True, help=t("新的示例目录", "new example directory"))
    p = command("demo", t("运行脚本模拟修复示例，实际检查并导出；不是模型能力评测", "run a scripted repair demo with real checks and export; not an AI capability evaluation"))
    p.add_argument("--output", type=Path, required=True, help=t("新的演示目录", "new demo directory"))
    for name in ("method-sample", "method-demo"):
        p = command(name, t("准备原因排查示例；不修复程序" if name == "method-sample" else "运行有明确范围的 SQLite 原因排查；不修复程序", "prepare a bounded diagnosis example; no repair" if name == "method-sample" else "run a bounded SQLite diagnosis; no repair"))
        p.add_argument("--output", type=Path, required=True, help=t("新的示例目录", "new example directory"))
    p = command("channels", t("只读核对清单和交接两端的记录", "compare the planned handoffs with both ends' records"))
    p.add_argument("--input", type=Path, required=True, help=t("各方的交接记录目录", "directory holding each writer's records"))
    p.add_argument("--pin", action="append", default=[], help=t("另存的清单摘要，可重复指定", "separately saved plan digest, repeat for each plan"))
    p = command("watch", t("跟踪这个任务目录，变动后另存新卷宗", "save a new dossier when this task store changes"))
    p.add_argument("--output", type=Path, required=True, help=t(
        "专用本地目录。每版都保留所选原件，请预留空间。", "dedicated local directory with room for each edition's originals"))
    p.add_argument("--once", action="store_true", help=t("只生成一版", "publish once and exit"))
    p.add_argument("--interval", type=int, default=3, help=t("两次查看间隔的秒数，默认 3 秒", "seconds between scans, default 3"))
    p.add_argument("--channels", type=Path, help=t("本工程的交接记录目录", "this project's handoff directory"))
    p.add_argument("--pin", action="append", default=[], help=t("另存的清单摘要，可重复指定", "saved plan digest, repeat per plan"))
    p.add_argument("--include-checker-source", action="store_true", help=t(
        "在页面和 MCP 预览中包含检查器源码", "include checker source in page and MCP previews"))
    p = command("dossier", t("按模块、任务和轮次建立原件目录", "index originals by module, task and run"))
    p.add_argument("--portable", action="store_true", help=t(
        "把所选原件复制到卷宗，保留当时的内容。含 --review，分享前请检查隐私。",
        "Copy selected originals into the dossier. Includes --review. Check for private data before sharing."))
    p.add_argument("--include-checker-source", action="store_true", help=t(
        "在 --web 页面和 MCP 预览中包含检查器源码，请先检查敏感内容。",
        "Include checker source in --web and MCP previews. Check for sensitive content first."))
    scope = p.add_mutually_exclusive_group(required=True)
    scope.add_argument("--task", action="append", help=t("任务编号或编号=模块名，可重复指定", "task ID or ID=module, repeat for each task"))
    scope.add_argument("--all-tasks", action="store_true", help=t("登记本目录中的所有任务，含未完成任务",
                                                                  "include all tasks in this store, including unfinished ones"))
    p.add_argument("--checker-note", type=Path, action="append", default=[],
                   help=t("另列检查器版本的来源声明，未经独立核实。可重复指定，包含 --review",
                          "link an unverified checker version declaration. Repeat for more files. Includes --review"))
    p.add_argument("--web", action="store_true", help=t("另存离线只读页面、原文预览和 review.json",
                                                        "include a read-only offline page, text previews and review.json"))
    p.add_argument("--review", action="store_true", help=t("另存含字段值和版本引用的 review.json",
                                                           "also write review.json with field values and version links"))
    p.add_argument("--operator-record", action="append", nargs=2, metavar=("TASK", "FILE"), default=[],
                   help=t("登记一份需求草案、确认、执行授权或交付决定。每份文件指定一次",
                          "link a draft, confirmation, execution permission or delivery decision. Repeat for each file"))
    p.add_argument("--report", action="append", type=Path, default=[],
                   help=t("指定已保存的 reconciliation.json。多份报告可重复指定",
                          "choose a saved reconciliation.json, repeat for earlier reports"))
    p.add_argument("--delivery", action="append", nargs=2, metavar=("TASK", "DIR"), default=[],
                   help=t("核对这个任务实际导出的程序和收据。每个目标目录指定一次",
                          "check the exported files and receipt for this task. Repeat for each destination"))
    p.add_argument("--output", type=Path, required=True, help=t("新的目录，须在原件目录之外", "new directory outside the original records"))
    p.add_argument("--channels", type=Path, help=t("另存的交接记录目录", "separate directory of handoff records"))
    p.add_argument("--pin", action="append", default=[], help=t("另存的清单摘要，可重复指定", "separately saved plan digest, repeat for each plan"))
    p = command("trace", t("按检查器版本反查卷宗中的要求和原判", "find requirements and original decisions by checker version"))
    p.add_argument("--index", required=True, type=Path, help=t("所查卷宗的 review.json", "review.json for the selected dossier"))
    p.add_argument("--version-sha256", required=True, help=t("检查器版本的完整摘要", "full checker version digest"))
    p.add_argument("--field", help=t("可选，原判采用的 /facts/ 字段路径", "optional /facts/ path in an original decision"))
    p.add_argument("--equals", help=t("与 --field 一起用，填写 JSON 值", "JSON value to compare with --field"))
    p = command("reconcile", t("只读核对历次验收和交付，列出差异与缺失", "compare checks with delivery records without authorizing or changing anything"))
    p.add_argument("--output", type=Path, help=t("在原件目录外另存基础报告及提供记录", "publish the base report and availability outside the original store"))
    p.add_argument("--channels", type=Path, help=t("同时查这项任务的交接记录", "include this task's handoffs"))
    p.add_argument("--pin", action="append", default=[], help=t("另存的清单摘要，可重复指定", "separately saved plan digest, repeat for each plan"))
    p.add_argument("--message", action="store_true", help=t("按公共消息格式输出报告", "output the report as a message"))
    p.add_argument("--task", required=True, help=t("任务编号", "task identifier"))
    p.add_argument("--delivery", type=Path, action="append", default=[], help=t("直接核对这个导出目录。多个目录可重复指定", "read back this exported directory. Repeat for multiple deliveries"))
    p = command("message", t("核对一条公共消息的格式、摘要和对应的请求", "check a message, its digest and optionally its request"))
    p.add_argument("--input", type=Path, required=True, help=t("要核对的消息", "message to check"))
    p.add_argument("--parent", type=Path, help=t("回复对应的原请求", "original request for this reply"))
    p = command("records", t("查看 JSON 阅读副本和字段说明", "show a JSON record with field descriptions and the original values"))
    p.add_argument("--input", type=Path, required=True, help=t("要查看的 JSON 文件", "JSON file to inspect"))
    p = command("explain", t("查看一轮检查或单个 JSON 文件，不重跑实验", "explain a saved attempt or a single file without rerunning the experiment"))
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--input", type=Path, help=t("已有结果、任务要求或收据 JSON 文件", "existing result, requirements, or receipt JSON file"))
    group.add_argument("--attempt", type=Path, help=t("完整检查目录，包含本轮要求、收据和原始记录", "attempt directory with its requirements, receipt and original records"))
    p.add_argument("--contract", type=Path, help=t("可选。只有与本次检查用的是同一份要求，才会用它解释结果", "optional requirements file, used only if its identity matches the result"))
    return result


def _selected_reports(args, tasks):
    """The CLI's explicit --delivery operation publishes an independent report first."""
    if not args.delivery:
        return args.report
    from .artifacts import checked_path, paths_overlap
    from .reconcile import save_report

    root = checked_path(args.output, exists=False)
    destination = root.with_name(root.name + ".readback")
    if root.exists() or destination.exists():
        raise FileExistsError("Choose a new location for the dossier and requested readback")
    by_task = {}
    for task, name in args.delivery:
        path = checked_path(Path(name), exists=False)
        if task not in tasks or any(paths_overlap(path, out) for out in (root, destination)):
            raise ValueError("Select a task and a delivery separate from the output")
        by_task.setdefault(task, []).append(path)
    reports = list(args.report)
    for i, (task, paths) in enumerate(by_task.items(), 1):
        folder = destination / str(i)
        save_report(args.store, task, folder, paths)
        reports.append(folder / "reconciliation.json")
    return reports


def _show_run_handoffs(captures, args):
    def t(zh, en):
        return choose((zh, en), args.lang)

    if not captures:
        print(t("本次没有新的验收，未补记旧轮次的交接记录。",
                "No new verification ran. No handoff records were added for earlier attempts."))
        return
    print(t("下列清单只反映宿主一侧。请另查检查器发出和收到的原件。",
            "These summaries cover the host only. Check the checker's own sent and received records separately."))
    print(t("交接记录目录 ", "Handoff directory ") + str(args.channels))
    for capture in captures:
        attempt = args.store / args.task / "attempts" / capture["attempt_id"]
        print(t("本轮原件 ", "Attempt records ") + str(attempt))
        print(t("交接清单摘要 ", "Handoff plan digest ") + (capture.get("plan_sha256") or t("未知", "unknown")))
        if capture["missing"]:
            print(t("宿主缺少以下记录 ", "Missing host records ") + ", ".join(capture["missing"]))


def _emit(value, args, product=None):
    if not args.human and args.command != "explain":
        print(dumps(value))
        return
    contract = None
    if product is not None:
        try:
            contract = product.store.current_contract(args.task)
        except Exception:
            # Missing context is displayed as missing; presentation cannot change the command result.
            pass
    if args.command == "init" and not value.get("attempts") and contract:
        from veritrail.canonical import sha256_json
        if (value.get("revision") == 1 and value.get("original_contract_sha256") == sha256_json(contract)):
            print(choose(("任务已登记，尚未运行检查。", "Task registered. No checks have run yet."), args.lang))
            print(choose(("任务编号 ", "Task ID "), args.lang) + args.task)
            for question in contract["open_questions"]:
                print(question)
            if args.details:
                print(render_report(contract, language=args.lang, details=True))
            return
    try:
        bound = None
        request = value.get("request") or {}
        attempt_id = request.get("attempt_id")
        if (product is not None and args.command in {"verify", "status", "run"} and
                request.get("task_id") == args.task and isinstance(attempt_id, str) and
                re.fullmatch(r"attempt-[0-9]{4,}-[0-9a-f]{8}", attempt_id)):
            from .report_evidence import load_attempt
            try:
                bound = load_attempt(product.store.task_dir(args.task) / "attempts" / attempt_id, live=value)
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
                print(choose(("记录缺失或对不上。以下是宿主给出的结果，请核对原件。",
                              "Records are missing or disagree. Check the originals before relying on this host result."), args.lang))
                print(str(exc))
        demo = args.output if args.command in {"demo", "method-demo"} else None
        print(render_report(value, contract=contract, language=args.lang, details=args.details,
                            operation=args.command, bound=bound, demo_root=demo))
    except Exception as exc:
        print(choose(("无法生成报告。下面是原始结果。", "The readable view could not be produced. The original result follows."), args.lang))
        print(choose(("技术详情：", "Technical details: "), args.lang) + str(exc))
        print(dumps(value))


def main(argv: list[str] | None = None) -> int:
    fallback = argv is None and not utf8_output()
    argv = list(sys.argv[1:] if argv is None else argv)
    args = parser(requested_language(argv)).parse_args(argv)
    if fallback or (args.command == "records" and not any(
            option == "--lang" or option.startswith("--lang=") for option in argv)):
        args.lang = "en"
    try:
        if args.command == "watch":
            from .inspection.inbox import run
            return run(args)
        if args.command == "channels":
            from .channels import review_channels, render_channels
            from .message_io import technical_review
            report = review_channels(args.input, pins=args.pin)
            print(render_channels(report, args.lang, args.details) if args.human else dumps(technical_review(report)))
            return 0
        if args.command == "trace":
            from .inspection.trace import trace_file
            result = trace_file(args.index, args.version_sha256, args.field, args.equals)
            if args.human:
                from .inspection.trace import describe_trace
                print(describe_trace(result, args.lang))
            else:
                print(dumps(result))
            return 0
        if args.command == "dossier":
            from .dossier import build_dossier
            tasks = {}
            if args.all_tasks:
                from .inspection import all_tasks
                tasks = all_tasks(args.store)
            for spec in args.task or []:
                task, sep, module = spec.partition("=")
                if task in tasks:
                    raise ValueError("Select each task only once")
                tasks[task] = module if sep else args.store.absolute().name or "project"
            if args.pin and not args.channels:
                raise ValueError("Provide --channels with --pin")
            index = build_dossier(args.store, args.output, tasks, channels=args.channels,
                                  lang=args.lang, pins=args.pin, operator_records=args.operator_record,
                                  deliveries=args.delivery, reports=_selected_reports(args, tasks),
                                   review=args.review, web=args.web, checker_notes=args.checker_note,
                                   portable=args.portable, include_checker_source=args.include_checker_source)
            entry = args.output / "README.md"
            count = len(index["findings"])
            extra = {"review": str(args.output / "review.json")} if "review_notes" in index else {}
            if extra:
                extra["review_notes"] = index["review_notes"]
            if args.web:
                extra["page"] = str(args.output / "index.html")
            if args.human:
                total = count + extra.get("review_notes", 0)
                print(choose((f"有 {total} 处需要核实。打开 {entry} 查看原件。",
                              f"Items to check · {total}. Open {entry} to find the originals."), args.lang))
                if extra:
                    print(choose(("组件反查", "Component index"), args.lang), extra["review"])
                if args.web:
                    print(choose(("打开验迹", "Open Yanji"), args.lang), extra["page"])
            else:
                print(dumps({"index": str(args.output / "index.json"), "guide": str(entry), "findings": count, **extra}))
            return 0
        if args.command == "message":
            from . import exchange, message_io
            parent = exchange.load(args.parent) if args.parent else None
            message = exchange.load(args.input, parent=parent)
            print(message_io.render(message, args.lang, paired=bool(parent), details=args.details)
                  if args.human else dumps(message))
            return 0
        if args.command == "records":
            from .record_io import load_record
            print(dumps(describe(load_record(args.input), language=args.lang, source=str(args.input))))
            return 0
        if args.command == "reconcile":
            from .reconcile import reconcile, render_reconciliation, save_report
            from .message_io import technical_review
            report = (save_report(args.store, args.task, args.output, args.delivery, channels=args.channels, pins=args.pin)
                      if args.output else reconcile(args.store, args.task, args.delivery, channels=args.channels, pins=args.pin))
            if args.message:
                from .message_io import wrap_review
                if args.human:
                    raise ValueError("Choose --message or --human")
                print(dumps(wrap_review(report)))
                return 0
            print(render_reconciliation(report, args.lang, args.details) if args.human else dumps(technical_review(report)))
            # Successful reporting is never an approval to deliver.
            return 0
        if args.command == "explain":
            if args.attempt is not None:
                if args.contract:
                    raise ValueError(choose(("完整目录自带合同，请去掉 --contract。", "The attempt already contains its contract. Omit --contract."), args.lang))
                print(render_attempt(args.attempt, language=args.lang, details=args.details))
                return 0
            print(render_file(args.input, contract_path=args.contract, language=args.lang, details=args.details))
            return 0
        from .store import read_json, write_json
        from .workflow import Product
        name = args.command
        product = None
        if name not in {"operator-keygen", "authorize-revision", "sample", "demo", "method-sample", "method-demo"}:
            product = Product(args.store)
        if name == "controlled-init":
            value = product.create(args.task, read_json(args.contract), args.workspace, revision_key=args.revision_key,
                                   confirmation=args.confirmation, operator_key=args.operator_key)
        elif name == "confirm-task":
            from .permissions import confirm
            value = confirm(args.source, task_id=args.task, store=args.store, workspace=args.workspace,
                            key_path=args.key, output=args.output)
        elif name == "authorize-action":
            from .permissions import issue
            value = issue(product.store, args.task, args.operation, key_path=args.key, output=args.output,
                destination=args.destination, ttl_seconds=args.ttl_seconds, max_uses=args.max_uses,
                version_scope=args.version_scope, decision=args.decision)
        elif name == "revoke-action":
            from .permissions import revoke
            value = revoke(product.store, args.task, args.permission, key_path=args.key)
        elif name == "init":
            value = product.create(args.task, read_json(args.contract), args.workspace, revision_key=args.revision_key)
        elif name == "propose-revision":
            value = product.propose_revision(args.task, read_json(args.contract), ttl_seconds=args.ttl_seconds)
            write_json(args.output, value)
        elif name == "operator-keygen":
            from .revision import create_operator_key
            value = create_operator_key(args.output)
        elif name == "authorize-revision":
            from .revision import authorize
            from .record_io import load_record
            proposal = load_record(args.proposal, legacy=True)
            value = authorize(proposal, args.key, load_record(args.decisions, legacy=True), ttl_seconds=args.ttl_seconds)
            if args.message:
                from . import exchange, message_io
                value = message_io.wrap_approval(proposal, value)
                exchange.save(args.output, value)
                print(message_io.render(value, args.lang, details=args.details) if args.human else dumps(value))
                return 0
            write_json(args.output, value)
        elif name == "revise":
            from .record_io import load_record
            from . import exchange, message_io, revision
            approval = load_record(args.authorization, legacy=True)
            if isinstance(approval, dict) and approval.get("schema_version") == exchange.PROTOCOL:
                folder = revision.proposal_directory(product.store, args.task, args.proposal_id)
                approval = message_io.approval_for(approval, load_record(folder / "proposal.json", legacy=True))
            value = product.revise(args.task, args.proposal_id, approval, args.key)
        elif name == "verify":
            value = product.verify(args.task, channels=args.channels, permission=args.permission, operator_key=args.operator_key)
            if args.human and args.channels:
                capture = value["channel_capture"]
                if capture["missing"]:
                    print(choose(("交接记录不完整，请查原件。", "Some handoff records are missing. Check the originals."), args.lang))
                print(choose(("交接清单摘要 ", "Handoff plan digest "), args.lang) + str(capture["plan_sha256"]))
        elif name == "recheck":
            value = product.recheck(args.task)
        elif name == "status":
            value = product.status(args.task)
        elif name == "work-order":
            value = product.work_order(args.task)
        elif name == "answer":
            value = product.answer(args.task, args.text)
        elif name == "run":
            value = product.run_agent(args.task, read_json(args.agent), args.max_attempts, channels=args.channels,
                work_permission=args.work_permission, check_permission=args.check_permission, operator_key=args.operator_key)
        elif name == "deliver":
            value = product.deliver(args.task, args.output, permission=args.permission, operator_key=args.operator_key)
        elif name in {"method-sample", "method-demo"}:
            from .method_examples import sample, demo
            value = sample(args.output) if name == "method-sample" else demo(args.output)
        else:
            from .examples import sample, demo
            value = sample(args.domain, args.output) if name == "sample" else demo(args.output)
        _emit(value, args, product)
        if name == "run" and args.human and args.channels is not None:
            _show_run_handoffs(value["channel_captures"], args)
        if value.get("aborted") or value.get("stop_reason") == "ABORTED":
            return 130
        if name in {"verify", "recheck", "run"} and not value.get("delivery_eligible", False):
            return 2
        return 0
    except KeyboardInterrupt:
        value = {"error": "ABORTED"}
        if args.command not in {"records", "reconcile", "message", "channels", "dossier", "trace", "watch"}:
            value["delivery_eligible"] = False
        print(render_error(value, language=args.lang) if args.human or args.command == "explain" else dumps(value))
        return 130
    except Exception as exc:
        value = {"error": type(exc).__name__, "detail": str(exc)}
        if args.command == "deliver" and getattr(exc, "delivery", {}).get("published") is True:
            value.update(exc.delivery)
        elif args.command not in {"records", "reconcile", "message", "channels", "dossier", "trace", "watch"}:
            value["delivery_eligible"] = False
        print(render_error(value, language=args.lang) if args.human or args.command == "explain" else dumps(value))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
