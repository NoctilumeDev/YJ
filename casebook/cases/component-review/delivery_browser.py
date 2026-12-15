"""Verify the web view against the databases and actual export left by scripts/smoke_review.py."""
from __future__ import annotations

import argparse
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from urllib.parse import urlencode

from playwright.sync_api import sync_playwright


def require(ok, *detail):
    if not ok:
        raise ValueError(detail)


def inspect(root, page):
    guide = root / "checked"
    review = json.loads((guide / "review.json").read_bytes())
    runs = [n for n in review["nodes"] if n["kind"] == "attempt"]
    require([n["source_verdict"] for n in runs] == ["FAIL", "PASS"], "run order")
    delivery, = [n for n in review["nodes"] if n["kind"] == "delivery" and n["published"]]
    refused, = [n for n in review["nodes"] if n["kind"] == "delivery" and not n["published"]]
    require(refused["attempt_id"] == runs[0]["run_id"] and refused["status"] == "BLOCKED", "refused")
    receipt = root / "export" / "receipt.json"
    record = json.loads(receipt.read_bytes())
    files = root / "export/artifact"
    actual = {p.relative_to(files).as_posix(): sha256(p.read_bytes()).hexdigest()
              for p in files.rglob("*") if p.is_file()}
    require(actual and actual == record["candidate"]["files"] and delivery["attempt_id"] == runs[1]["run_id"]
            and sha256(receipt.read_bytes()).hexdigest() == delivery["actual_receipt_sha256"], "export files")

    def visit(node, component, language):
        page.goto("about:blank")
        page.goto((guide / "index.html").as_uri() + "#" + urlencode(dict(at=node["id"], view=component)))
        page.wait_for_selector(f'main[data-component="{component}"]')
        if page.locator("html").get_attribute("lang").split("-")[0] != language:
            page.locator(".language").click()
        require(page.locator("html").get_attribute("lang").split("-")[0] == language, "language", language)
        require(page.evaluate("document.documentElement.scrollWidth <= innerWidth"), "overflow")

    for w, view, language in ((700, "checker", "zh"), (1180, "provider", "en"), (420, "checker", "en")):
        page.set_viewport_size(dict(width=w, height=820))
        for n in runs:
            visit(n, view, language)
            for case in ("normal", "concurrent", "lost_ack", "rollback"):
                row = page.locator(f'table.ledger tr[data-scenario="{case}"]')
                name = row.locator('th button').get_attribute('data-file')
                snap = root / "tasks/transfer/attempts" / n["run_id"] / name
                require(snap.parent.name == case and snap.name == "snapshot.json", name)
                with closing(sqlite3.connect(snap.with_name("ledger.sqlite3").as_uri() + "?mode=ro&immutable=1",
                                             uri=True)) as db:
                    balances = dict(db.execute("SELECT account_id, balance FROM accounts"))
                source = json.loads(snap.read_bytes())
                require(source["after"]["accounts"] == balances, case)
                values = row.locator(".ledger-value")
                expected = [str(source[phase]["accounts"][key]) for key in ("payer", "merchant")
                            for phase in ("before", "after")]
                require(values.all_text_contents() == expected, case, n["run_id"])
                for idx, value in enumerate(expected):
                    values.nth(idx).click()
                    require(page.locator("dialog .selected-value").inner_text() == value, case, idx, value)
                    page.keyboard.press("Escape")
        visit(runs[0], "dossier", language)
        button = page.locator("main .formal .decision .text-action").first
        require(("拒" if language == "zh" else "refused") in button.inner_text(), "blocked export visibility")
        button.click()
        require(page.locator("main").get_attribute("data-node") == refused["id"], "wrong blocked delivery")
        visit(delivery, "delivery", language)
        page.locator('main .summary-record button[data-file="reconciliation.json"]').first.click()
        require(page.locator("dialog .selected-value").inner_text() == '"MATCH"', "readback")
        page.keyboard.press("Escape")
        print(w, language, "both transfers and deliveries verified", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(offline=True, reduced_motion="reduce")
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.set_default_timeout(5000)
        inspect(args.root.resolve(), page)
        require(not errors, errors)
        browser.close()
