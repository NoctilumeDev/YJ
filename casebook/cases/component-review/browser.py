"""Optional offline browser controls. Use the trusted Chinese order demo only."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
from urllib.parse import urlencode

from playwright.sync_api import sync_playwright


def require(ok, label):
    if not ok:
        raise ValueError(label)


def snapshot(root):
    return {p.relative_to(root).as_posix(): sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*") if p.is_file()}


def inspect(page, guide):
    """Use the visible controls and hand-calculated expectations, without importing Yanji."""
    entry = guide / "index.html"
    plan = json.loads(Path(__file__).with_name("plan.json").read_bytes())
    review = json.loads((guide / "review.json").read_bytes())
    url = entry.as_uri()
    page.set_default_timeout(5000)
    page.add_init_script("""
        Object.defineProperty(navigator, "clipboard", {value:{
          writeText: async text => { window.copied = JSON.parse(text); }
        }});
    """)
    page.goto(url)
    find = page.locator

    def click(css):
        find(css).first.click()

    def wait(node, tab):
        page.wait_for_function("""([node,tab]) => {
            const v = document.querySelector('main').dataset;
            return v.node===node && v.component===tab;
        }""", arg=[node, tab])

    def switch(key):
        click(".all-tabs")
        click('.topic-entry[title="' + names[key] + '"]')
        find(f'.tab[data-tab="{key}"][aria-current]').wait_for()

    def run(task, number=1):
        return next(n for n in review["nodes"] if n.get("task_id") == task
                    and n.get("run_id", "").startswith(f"attempt-{number:04d}-"))

    def trace(task, values, expected, number=1):
        click(f'button[data-use^="attempt/{task}/attempt-{number:04d}-"]')
        wait(run(task, number)["id"], "checker")
        path = "orders" if task == "stock" else "notifications"
        row = find(f'.trace[data-operand="/facts/{path}"]')
        require(row.locator(".stage-value").all_text_contents() == values, (task, number, values))
        require(find(".run-result .verdict").text_content() == expected, (task, expected))
        item = "NOT_EVALUATED" if task == "receipt" else expected
        require(find(f'[data-rule="one-{path}"] .verdict').text_content() == item, (task, item))
        if task == "receipt":
            coverage = find('[data-admission="complete-retry"]')
            require(coverage.is_visible() and coverage.locator(".verdict").text_content() == "FAIL",
                    "coverage failure visible")
            require(coverage.locator(".admission-values code").all_text_contents() == ['"PARTIAL"', '"COMPLETE"'],
                    "coverage comparison")
        require("Codex" in find(".note-heading").inner_text(), "authorship declaration")
        require("未经独立核实" in find(".note-heading").inner_text(), "declaration qualification")

    wait("project", "dossier")
    require(page.title() == "验迹", "title")
    require(find("html").get_attribute("data-theme") == "dark", "default theme")
    require(find("button.enter").count() == 7, "two modules and five tasks")
    require(find('button.enter[data-node^="attempt/"]').count() == 0, "no run selected")
    require(find('[data-node="task/planned"] .verdict').count() == 0, "registration without verdict")
    names = {row["id"]: row["label"]["zh"] for row in review["components"]}
    require(list(names) == list(plan["components"]), "independent component list")
    # Keyboard order and the component inventory must survive line wrapping.
    widths = {}
    for width, expected in ((390, 3), (700, 3), (1080, 2), (1920, 1)):
        page.set_viewport_size({"width": width, "height": 790})
        layout = find(".tabs .tab").evaluate_all("""tabs => {
            const boxes=tabs.map(t=>t.getBoundingClientRect());
            return {order:tabs.map(t=>t.dataset.tab),rows:new Set(boxes.map(r=>r.y)).size,
              visible:boxes.every(b=>b.width>0 && b.height>0 && b.left>=0 && b.right<=innerWidth)};
        }""")
        require(layout["rows"] == expected and layout["visible"], (width, layout))
        require(layout["order"] == ["dossier", *(key for key in names if key != "dossier")], layout)
        widths[width] = expected
    page.set_viewport_size({"width": 1080, "height": 790})
    click(".all-tabs")
    require(find(".topic-entry").count() == len(names), "all components in the menu")
    page.keyboard.press("Escape")
    click('[data-tab="checker"]')
    wait("project", "checker")
    require(find(".uses").count() == 5 and find("[data-use]").count() == 10, "runs and registrations")
    for field, regs, attempts in [("orders", 2, 1), ("notifications", 3, 4)]:
        find(".field-select").select_option("/facts/" + field)
        require(find('[data-use^="task/"]:visible').count() == regs, field)
        require(find('[data-use^="attempt/"]:visible').count() == attempts, field)
        require(all("/facts/" + field in text for text in find("[data-use]:visible").all_text_contents()), field)
    find(".field-select").select_option("")
    click('[data-use^="attempt/stock/"] + .use-info summary')
    find(".use-info[open] .originals").wait_for()
    trace("stock", ["1"] * 6, "PASS")
    page.set_viewport_size({"width": 390, "height": 790})
    click('[data-tab="delivery"]')
    wait(run("stock")["id"], "delivery")
    page.set_viewport_size({"width": 1080, "height": 790})
    click('[data-tab="checker"]')
    wait(run("stock")["id"], "checker")
    click('.source-part button[title$=" /orders"]')
    require(json.loads(find(".selected-value").inner_text()) == [["A-410", 1], ["A-410", 2]], "original orders")
    click('dialog [title="复制原件引用"]')
    ref = page.evaluate("window.copied")
    require(ref["pointer"] == "/orders" and ref["task_id"] == "stock" and
            ref["run_id"] == run("stock")["run_id"] and ref["check_id"] == "retry", "copied coordinates")
    require(review["files"][ref["file_id"]] == {"path": ref["path"], "sha256": ref["sha256"]}, "copied record")
    require(sha256((guide / ref["path"]).read_bytes()).hexdigest() == ref["sha256"], "copied hash")
    page.keyboard.press("Escape")
    click(".reply-row")
    require(find(".selected-value").inner_text() == "1", "same run checker reply")
    page.keyboard.press("Escape")
    click('[title="全工程反查此版本"]')
    wait("project", "checker")
    require(find(".filter-row").count() == 1, "version filter")
    trace("retry", ["2", "1", "1", "1", "1", "1"], "PASS")
    switch("channels")
    require("DIFFERENT" in find(".issue-line").first.inner_text(), "handoff difference")
    ends = find('[data-transfer="checker_findings/retry"] .end')
    require(ends.count() == 2 and all(end.locator(".wire-value code").last.text_content() == value
                                      for end, value in zip(ends.all(), ["2", "1"])), "two endpoints")
    click(".crumbs .crumb")
    wait("project", "channels")
    switch("checker")
    trace("receipt", ["2", "2", "2", "2", "未知", "未知"], "PENDING")
    for attempt, result, value in [(1, "FAIL", "2"), (2, "PASS", "1")]:
        click(".crumbs .crumb")
        wait("project", "checker")
        trace("confirm", [value] * 6, result, attempt)
        switch("dossier")
        require(("暂缓交付" in find(".formal").inner_text()) == (attempt == 2), "hold scope")
        switch("checker")
    click(".brand")
    wait("project", "dossier")
    click('[data-node="module/订单消息"]')
    wait("module/订单消息", "dossier")
    switch("checker")
    require(find(".uses").count() == 3 and find('[data-use^="attempt/stock"]').count() == 0, "module")
    page.go_back()
    wait("module/订单消息", "dossier")
    page.go_forward()
    wait("module/订单消息", "checker")
    page.keyboard.press("/")
    find(".search-input").fill("readback.json")
    require(find(".search-hit").count() == 4, "scoped search")
    click('dialog [title="关闭"]')
    click('[title="切换外观"]')
    click('[title="浅色"]')
    require(find("html").get_attribute("data-theme") == "light", "light")
    page.reload()
    wait("module/订单消息", "checker")
    require(find("html").get_attribute("data-theme") == "light", "saved preference")
    click('[title="切换外观"]')
    click('[title="跟随系统"]')
    require(find("html").get_attribute("data-theme") == "dark", "system theme")
    page.emulate_media(color_scheme="light")
    page.wait_for_selector('html[data-theme="light"]')
    click(".brand")
    wait("project", "dossier")
    for lang, width in (("zh", 700), ("en", 360)):
        if lang == "en":
            click(".language")
        page.set_viewport_size({"width": width, "height": 790})
        for component in names:
            for node in ("project", run("stock")["id"]):
                page.evaluate("qs => {location.hash=qs}", urlencode({"at": node, "view": component}))
                wait(node, component)
                require(find("main h1").count() == 1, (lang, component, node))
                require(page.evaluate("document.documentElement.scrollWidth<=innerWidth"), (width, component, node))
                require(find("main").inner_text().strip(), "empty component")
    page.evaluate("location.hash='at=attempt%2Fmissing&view=m'")
    wait("", "")
    require(find("main .verdict").count() == 0 and find("main .empty").count() == 1, "unknown scope")
    return dict(components=len(names), runs=5, task_selections=5, languages=["zh", "en"],
                rows_by_width=widths, views=4 * len(names), cases=["same-source", "in-transit", "invalid", "repair", "hold", "planned"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("demo", type=Path)
    root = parser.parse_args().demo.resolve(strict=True)
    before = snapshot(root)
    errors, requests = [], []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1080, "height": 790}, color_scheme="dark",
                                reduced_motion="reduce", service_workers="block")
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("console", lambda event: errors.append(event.text) if event.type == "error" else None)
        page.on("request", lambda r: requests.append(r.url) if r.url.startswith(("http:", "https:")) else None)
        page.context.set_offline(True)
        report = inspect(page, root / "guide")
        browser.close()
    require(not errors and not requests, (errors, requests))
    require(snapshot(root) == before, "originals changed")
    print(json.dumps(dict(report, unchanged_files=len(before), javascript_errors=errors, network_requests=requests)))


if __name__ == "__main__":
    main()
