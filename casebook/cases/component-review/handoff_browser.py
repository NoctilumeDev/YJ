"""Open the wire fixtures in Chromium and compare visible values with the copied originals."""
from __future__ import annotations

import argparse
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
from urllib.parse import urlencode

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
PROBES = {
    "different_integer": ("n", "10000000000000000", "10000000000000001"),
    "different_decimal": ("decimal", "1.0", "1.0000000000000001"),
    "missing_vs_null": ("nullable", "null", None),
    "boolean_vs_one": ("flag", "1", "true"),
    "number_vs_text": ("n", "10000000000000000", '"10000000000000000"'),
}


def require(ok, *detail):
    if not ok:
        raise ValueError(detail)


def follow(page, root, case, routes):
    dossier = root / case
    review = json.loads((dossier / "review.json").read_bytes())
    node, = [n for n in review["nodes"] if n["kind"] == "attempt"]
    field, a, b = PROBES[case]
    pointer = "/data/payload/probe/" + field
    entry = (dossier / "index.html").as_uri()
    page.goto(entry + "#" + urlencode(dict(at=node["id"], view="channels")))
    reads = 0
    for lang in ("zh", "en"):
        if page.locator("html").get_attribute("lang").split("-")[0] != lang:
            page.locator(".language").click()
        page.set_viewport_size(dict(width=700 if lang == "zh" else 1180, height=820))
        pairs = page.locator("main .issue-pair")
        require(pairs.count() == len(routes), case, lang, pairs.count())
        require(page.evaluate("document.documentElement.scrollWidth <= innerWidth"), case, lang, "overflow")
        seen = set()
        for group in pairs.all():
            buttons = group.locator("button.stage")
            require(buttons.count() == 2, case, "both originals")
            name = None
            for idx, token in enumerate((a, b)):
                control = buttons.nth(idx)
                record, = [r for r in node["records"] if r["name"] == control.get_attribute("data-file")]
                if idx == 0:
                    name = record["channel"]
                    seen.add(name)
                role = "sent" if not idx else routes[name][-1]
                require(record["channel"] == name and record["side"] == role, case, name, role)
                if role == "available":
                    label = control.locator(".stage-title").inner_text()
                    require(("可查阅" if lang == "zh" else "Available") in label, case, label)
                expected = token if token is not None else ("字段缺失" if lang == "zh" else "Field absent")
                require(control.locator(".stage-value").inner_text() == expected, case, name, role)
                control.click()
                if token is not None:
                    require(page.locator("dialog .selected-value").inner_text() == token, case, name, "field")
                else:
                    require(page.locator('dialog [data-path-status="absent"]').count() == 1, name, "missing")
                title = "复制原件引用" if lang == "zh" else "Copy reference"
                page.locator(f'dialog [title="{title}"]').click()
                ref = page.evaluate("window.copied")
                require(ref["pointer"] == pointer and ref["side"] == role and ref["run_id"] == node["run_id"]
                        and ref["sha256"] == review["files"][record["file"]]["sha256"], case, name, ref)
                raw = (dossier / ref["path"]).read_bytes()
                require(sha256(raw).hexdigest() == ref["sha256"], name, "digest")
                probe = json.loads(raw, parse_float=Decimal)["data"]["payload"]["probe"]
                if token is None:
                    require(field not in probe, name, "presence")
                else:
                    value = json.loads(token, parse_float=Decimal)
                    require(type(probe[field]) is type(value) and probe[field] == value, name, token)
                page.keyboard.press("Escape")
                reads += 1
        require(seen == set(routes), case, "coverage")
    print(case, reads, "linked fields verified", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    routes = {name: row for name, *row in json.loads((HERE / "handoffs.json").read_bytes())["routes"]}
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(offline=True, reduced_motion="reduce")
        page.set_default_timeout(5000)
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.add_init_script("""Object.defineProperty(navigator, 'clipboard', {value:{
          writeText: async s => {window.copied = JSON.parse(s);}
        }});""")
        for case in PROBES:
            follow(page, args.output.resolve(), case, routes)
        require(not errors, errors)
        browser.close()


if __name__ == "__main__":
    main()
