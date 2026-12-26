"""One checker, two questions. Use new local folders and simulated decisions only."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil

from yanji import exchange
from yanji.artifacts import tree_identity
from yanji.dossier import build_dossier
from yanji.reconcile import save_report
from yanji.store import write_json
from yanji.workflow import Product
from yanji_language import compile_draft, confirm

SAMPLE = Path(__file__).resolve().parents[1] / "examples/orders"
SITE = str(Path(exchange.__file__).resolve().parents[1])


def pair(zh, en):
    return dict(zh=zh, en=en)


def profile(root, topic, mode, lang="zh"):
    terms = {"orders": pair("订单数", "Order count"), "notifications": pair("消息数", "Notification count"),
             "finished": pair("重试结束", "Retry finished")}
    require = {"orders": pair("最后一件库存只能生成一笔订单。", "Exactly one order for the last item."),
               "notifications": pair("重试后只能产生一条确认消息。", "Exactly one confirmation after a retry.")}
    goal = require[topic]
    scope = pair("同一请求在本机提交两次，第一次返回丢失。", "Submit one request twice locally after a lost reply.")
    program = dict(kind="command", pack=str(root / "checker"), timeout_seconds=30, protocol=exchange.PROTOCOL,
                   argv=["{python}", "-I", "-B", "{pack}/check.py", SITE, "{candidate}", "{response}",
                         str(root / "handoffs"), mode])
    check = dict(id="retry", adapter=program)
    results = [
        dict(id="one-" + topic, kind="invariant", statement=goal[lang],
             left=dict(check="retry", path="/facts/" + topic), operator="eq", right=1),
        dict(id="finished", kind="closure", statement=pair("第二次提交已结束。", "The retry finished.")[lang],
             left=dict(check="retry", path="/facts/finished"), operator="eq", right=True)]
    contract = dict(schema_version=1, id=topic, version=1, goal=goal[lang], scope=scope[lang], assumptions=[],
                    exclusions=[pair("真实支付与外部通知", "Live payments and external notifications")[lang]],
                    open_questions=[], controls=[scope[lang]], artifact={"entrypoint": "submit.py"},
                    checks=[check], obligations=results)
    fields = {"retry." + k: dict(label=v, unit=pair("", "")) for k, v in terms.items()}
    return dict(schema_version="yanji-language/1", contract=contract, phrases={k: [v] for k, v in goal.items()},
                scope=scope, fields=fields, questions=[], scenarios=[])


def prepare(root, lang="zh"):
    root.mkdir(parents=True, exist_ok=False)
    (root / "checker").mkdir()
    shutil.copyfile(SAMPLE / "check.py", root / "checker/check.py")
    return Product(root / pair("订单演示", "Order demo")[lang])


def register(product, root, task, topic, mode, lang="zh", *, bind_rows=False):
    data = profile(root, topic, mode, lang)
    if bind_rows:
        data["contract"]["checks"][0]["adapter"]["raw_bindings"] = [
            dict(fact=topic, file="readback.json", pointer="/" + topic, compare="array_length")]
    draft = compile_draft(data, data["contract"]["goal"], task, {}, lang)
    op = root / "operator" / task
    op.mkdir(parents=True)
    exchange.save(op / "draft.json", draft)
    exchange.save(op / "confirmation.json", confirm(draft, draft["sha256"]))
    candidate = root / "work" / task
    candidate.mkdir(parents=True)
    shutil.copyfile(SAMPLE / "submit.py", candidate / "submit.py")
    write_json(candidate / "policy.json", {"deduplicate_order": False, "deduplicate_message": False})
    product.create(task, draft["data"]["contract"], candidate)
    return op


def example(root, lang="zh", *, bind_rows=False):
    product = prepare(root, lang)
    journal = root / "handoffs"
    note = root / "operator/checker-note.json"
    write_json(note, dict(schema_version="yanji-checker-note/1", version_kind="pack",
                          version_sha256=tree_identity(root / "checker")["sha256"],
                          declared_by="scripts/try_dossier.py", author="Codex",
                          statement=pair("示例程序与检查器由同一个 Agent 编写。读回的每一行是 [订单编号 order_id, 第几次提交 attempt]。"
                                         "本例按行计数，同一订单编号出现两次也算两行。部分场景故意改变上报值。",
                                         "One agent wrote both the example and checker. Each row is [order_id, attempt]. "
                                         "This example counts rows, including repeated order IDs. Some cases deliberately "
                                         "change the reported value.")[lang]))
    pins, selected, operators = [], {}, []
    for task, topic, mode in (("stock", "orders", "source"), ("confirm", "notifications", "normal"),
                              ("retry", "notifications", "changed"), ("receipt", "notifications", "missing"),
                              ("planned", "orders", "planned")):
        selected[task] = (pair("库存服务", "Inventory") if topic == "orders" else
                          pair("订单消息", "Notifications"))[lang]
        op = register(product, root, task, topic, mode, lang, bind_rows=bind_rows)
        if mode != "planned":
            outcome = product.verify(task, channels=journal)
            pins.append(outcome["channel_capture"]["plan_sha256"])
            if task == "confirm":
                agent = dict(argv=["{python}", "-I", "-B", str(SAMPLE / "repair.py"), "{response}"],
                             timeout_seconds=30)
                repair = product.run_agent(task, agent, 1, channels=journal)
                pins.extend(rec["plan_sha256"] for rec in repair["channel_captures"])
            if task in ("stock", "confirm"):
                state = product.store.load(task)
                attempt = state["latest_attempt"]
                request = json.loads((product.store.task_dir(task) / "attempts" / attempt / "request.json").read_bytes())
                # The two decisions belong to the demonstration. Nothing is exported.
                write_json(op / "decision.json", dict(task_id=task, attempt_id=attempt,
                           contract_sha256=request["contract_sha256"], candidate_sha256=request["candidate_sha256"],
                           action="local_export", destination=str(root / "not-exported"), decision="hold",
                           recorded_at=datetime.now(timezone.utc).isoformat()))
        operators.extend((task, p) for p in sorted(op.glob("*.json")))
    write_json(root / "pins.json", pins)
    return dict(store=product.root, tasks=selected, lang=lang, channels=journal, pins=pins,
                operator_records=operators, review=True, checker_notes=[note])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--lang", choices=["zh", "en"], default="zh")
    parser.add_argument("--bind-rows", action="store_true", help="Compare the reported count with the saved array length")
    parser.add_argument("--portable", action="store_true", help="Keep copies of the originals with the page")
    args = parser.parse_args()
    path = args.output.resolve()
    options = example(path, args.lang, bind_rows=args.bind_rows)
    reports = []
    for task in options["tasks"]:
        folder = path / "reports" / task
        save_report(options["store"], task, folder)
        reports.append(folder / "reconciliation.json")
    build_dossier(output=path / "guide", web=True, portable=args.portable, reports=reports, **options)
    print(path / "guide/index.html")
    print(path / "guide/review.json")
