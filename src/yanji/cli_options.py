"""Shared command-line input and output encoding; no report renderer imports."""
import argparse
import sys


def choose(pair, language="zh"):
    if language not in {"zh", "en"}:
        raise ValueError("language must be 'zh' or 'en'")
    return pair[language == "en"]


def utf8_output():
    """Keep redirected output readable even on Windows with a legacy code page."""
    for stream in (sys.stdout, sys.stderr):
        if not getattr(stream, "encoding", None) or stream.encoding.lower() in ("utf8", "utf-8"):
            continue
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError, OSError):
            # Avoid rerunning a command after a failed print. A fixed text stream
            # may only support ASCII. Preserve user text through visible escapes.
            try:
                stream.reconfigure(errors="backslashreplace")
            except (AttributeError, ValueError, OSError):
                pass
    return (getattr(sys.stdout, "encoding", None) or "utf-8").lower() in ("utf-8", "utf8")


def requested_language(argv):
    language = "zh"
    for index, token in enumerate(argv):
        candidate = argv[index + 1] if token == "--lang" and index + 1 < len(argv) else token[7:] if token.startswith("--lang=") else None
        if candidate in {"zh", "en"}:
            language = candidate
    return language


class HumanArgumentParser(argparse.ArgumentParser):
    """Translate usage guidance, while retaining argparse's diagnostic details."""
    def __init__(self, *args, language="zh", **kwargs):
        self.language = language
        kwargs["add_help"] = False
        super().__init__(*args, **kwargs)
        self._positionals.title = choose(("命令", "commands"), language)
        self._optionals.title = choose(("选项", "options"), language)
        self.add_argument("-h", "--help", action="help", help=choose(("显示用法并退出", "show usage and exit"), language))

    def format_usage(self):
        value = super().format_usage()
        return value.replace("usage: ", "用法：", 1) if self.language == "zh" else value

    def format_help(self):
        value = super().format_help()
        return value.replace("usage: ", "用法：", 1) if self.language == "zh" else value

    def error(self, message):
        guidance = choose(("参数有误。请按用法补充或修改参数；使用 --help 查看说明。", "Invalid arguments. Check the command usage or use --help."), self.language)
        if self.language == "zh":
            if message.startswith("the following arguments are required: "):
                missing = message.partition(": ")[2]
                guidance = ("缺少 --input。请用 --input 指定要查看的文件。" if missing == "--input"
                            else f"请补上必填参数 {missing}。用 --help 查看用法。")
            elif message.startswith("unrecognized arguments: "):
                guidance = f"无法识别这些参数 {message.partition(': ')[2]}。用 --help 查看用法。"
        if "--input" in message and "--attempt" in message:
            if "required" in message:
                guidance = choose(("缺少 --input 或 --attempt。请指定结果文件或整轮记录目录。",
                                   "Choose --input for one file or --attempt for the full attempt folder."), self.language)
            else:
                guidance = choose(("请只选一种查看方式。用 --input 读文件，或用 --attempt 读整轮目录。",
                                   "Use either --input or --attempt, not both."), self.language)
        self.exit(2, self.format_usage() + guidance + "\n" + choose(("技术详情：{value}", "Technical details: {value}"), self.language).format(value=message) + "\n")


def add_display_arguments(parser, *, subcommand=False, language="zh", readable_default=False):
    human_help = (("默认使用普通语言显示结果；此选项可省略", "readable reports are the default; this option is optional") if readable_default else
                  ("用普通语言显示结果；省略时仍输出 JSON", "show a readable report; otherwise output JSON"))
    parser.add_argument("--human", action="store_true", default=argparse.SUPPRESS if subcommand else False,
                        help=choose(human_help, language))
    parser.add_argument("--lang", choices=("zh", "en"), default=argparse.SUPPRESS if subcommand else language,
                        help=choose(("选择帮助、错误提示和报告的语言（默认中文，en 表示英文）", "language for help, errors and readable reports (default: zh)"), language))
    parser.add_argument("--details", action="store_true", default=argparse.SUPPRESS if subcommand else False,
                        help=choose(("在报告中列出每项检查及其实际结果", "include all check items and values in readable reports"), language))
