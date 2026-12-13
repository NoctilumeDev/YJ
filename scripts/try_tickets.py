"""Exercise both languages with a scripted choice and two real local reservation runs."""
from __future__ import annotations

import argparse
from contextlib import closing, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import shutil
import sqlite3

from yanji import exchange
from yanji.human import utf8_output
from yanji.reconcile import load_record, reconcile
from yanji.store import write_json
from yanji.workflow import Product
from yanji_language import render_both
from yanji_language.__main__ import main as language

SAMPLE = Path(__file__).resolve().parents[1] / "examples" / "tickets"


def run(output):
    """Use the actual command parser. Save each output next to its original records."""
    output = output.absolute()
    output.mkdir(parents=True, exist_ok=False)
    for locale in ("zh", "en"):
        (output / locale).mkdir()

    def command(locale, name, *args, expected=0):
        log = StringIO()
        with redirect_stdout(log):
            code = language([*map(str, args), "--lang", locale])
        if code != expected:
            raise RuntimeError(f"{args[0]} exited with {code}, expected {expected}")
        text = log.getvalue()
        (output / locale / f"{name}.txt").write_text(text, encoding="utf-8", newline="\n")
        return text

    first, final, agreement = output / "open.json", output / "draft.json", output / "agreement"
    command("zh", "question", "draft", "--profile", SAMPLE / "profile.json", "--task", "tickets",
            "--intent", "不能超卖", "--output", first, expected=2)
    command("en", "question", "show", "--draft", first, expected=2)
    command("zh", "preview", "answer", "--draft", first, "--answer", "winner=one", "--output", final)
    command("en", "preview", "show", "--draft", final)
    draft = exchange.load(final, event="draft")
    # This is a test fixture. No human decision, permission or model is claimed.
    command("zh", "scripted-choice", "confirm", "--draft", final, "--digest", draft["sha256"],
            "--output", agreement)
    confirmation = exchange.load(agreement / "confirmation.json", parent=draft, event="confirmation")
    workspace = output / "workspace"
    product = Product(output / "host")
    delivery = output / "delivery"
    summary = {"choice": "scripted", "real_payment": False, "contract_sha256": draft["contract_sha256"]}
    for phase, program, expected, count in [("before", "broken", "FAIL", 2), ("after", "fixed", "PASS", 1)]:
        if phase == "before":
            shutil.copytree(SAMPLE / program, workspace, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            product.create("tickets", load_record(agreement / "contract.json"), workspace)
        else:
            shutil.copyfile(SAMPLE / program / "reserve.py", workspace / "reserve.py")
        checked = product.verify("tickets")
        if checked["m_verdict"] != expected or checked["delivery_eligible"] != (expected == "PASS"):
            raise RuntimeError(f"Unexpected result for {program}: {checked}")
        run_id = checked["request"]["attempt_id"]
        root = output / "host" / "tickets" / "attempts" / run_id
        original = root / "checks" / "sale"
        question = exchange.load(root / "messages" / "request-sale.json", event="check_request")
        reply = exchange.load(original / "response.json", parent=question, event="observation")
        db_path = original / "tickets.sqlite3"
        with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            stock = db.execute("SELECT available FROM inventory").fetchone()[0]
            reserved = db.execute("SELECT SUM(quantity) FROM holds").fetchone()[0]
            orders = db.execute("SELECT COUNT(*) FROM requests WHERE result='held'").fetchone()[0]
        if ((reserved, orders, stock) != (count, count, 1-count)
                or reply["data"]["facts"] != dict(requests=2, available_before=1, reserved=reserved,
                                                    successful_orders=orders, completed=True)):
            raise RuntimeError("The original database and the recorded facts disagree")
        destinations = []
        if phase == "after":
            product.deliver("tickets", delivery)
            destinations = [delivery]
        reports = render_both(product.root, "tickets", run_id, draft, confirmation, destinations, details=True)
        for locale, reading, rule in [("zh", f"订票数量 {reserved} 张", "要求恰好 1 笔"),
                                      ("en", f"Tickets reserved — {reserved}", "Expected exactly 1")]:
            report = reports[locale]
            (output / locale / f"{phase}.txt").write_text(report + "\n", encoding="utf-8", newline="\n")
            order_line = next((line for line in report.splitlines() if "[one-order]" in line), "")
            if reading not in report or rule not in order_line or "tickets.sqlite3" not in report:
                raise RuntimeError(f"Report lost a reading or an evidence link: {report}")
        summary[phase] = {"run_id": run_id, "verdict": checked["m_verdict"], "version": question["version"],
                          "reserved": reserved, "successful_orders": orders, "remaining": stock,
                          "database": db_path.relative_to(output).as_posix()}
    history = reconcile(product.root, "tickets", [delivery])
    if history["findings"] or history["deliveries"][0]["readback"] != "MATCH":
        raise RuntimeError("The exported files or original records differ")
    from yanji.message_io import wrap_review
    exchange.save(output / "review.json", wrap_review(history))
    write_json(output / "summary.json", summary)
    return summary


if __name__ == "__main__":
    utf8_output()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="new review directory")
    print(json.dumps(run(parser.parse_args().output), indent=2))
