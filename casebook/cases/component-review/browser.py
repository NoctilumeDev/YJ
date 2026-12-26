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
        if not row.is_visible():
            click(".trace-list:not([open]) summary")
        for idx, value in enumerate(values[:2]):
            row.locator(".stage").nth(idx).click()
            require(find("dialog .selected-value").inner_text() == value, ("endpoint trace", task, number, idx))
            page.keyboard.press("Escape")
        label = row.locator(".trace-label").inner_text()
        require("检查项 retry" in label, ("check name is not the task", label))
        require(find(".run-result .verdict").text_content() == expected, (task, expected))
        item = "NOT_EVALUATED" if task == "receipt" else expected
        require(find(f'[data-rule="one-{path}"] .verdict').text_content() == item, (task, item))
        if task == "receipt":
            coverage = find('[data-admission="complete-retry"]')
            require(coverage.is_visible() and coverage.locator(".verdict").text_content() == "FAIL",
                    "coverage failure visible")
            require(coverage.locator(".admission-values code").all_text_contents() == ['"PARTIAL"', '"COMPLETE"'],
                    "coverage comparison")
            if "validity_pointer" in run(task)["rules"][0]["left"]:
                row.locator(".validity-link").click()
                require(find("dialog .selected-value").inner_text() == "false", "flag points to false")
                page.keyboard.press("Escape")
                row.locator(".absent-link").click()
                require(find('dialog [data-path-status="absent"]').is_visible(), "identify the missing field")
                require(find("dialog .selected-value").count() == 0, "absence is not null")
                text = find("dialog .formatted").inner_text()
                raw = find("dialog .source").text_content()
                require(len(text.splitlines()) > 2, "readable JSON uses line breaks")
                require(json.loads(text, parse_float=str, parse_int=str) == json.loads(raw, parse_float=str, parse_int=str),
                        "readable and raw JSON")
                require("notifications" not in json.loads(raw)["facts"], "absence in the evidence itself")
                page.keyboard.press("Escape")
        require("Codex" in find(".note-heading").inner_text(), "authorship declaration")
        require("未经独立核实" in find(".note-heading").inner_text(), "declaration qualification")

    wait("project", "dossier")
    require(page.title() == "验迹", "title")
    require(find("html").get_attribute("data-theme") == "dark", "default theme")
    require(find("button.enter").count() == 7, "two modules and five tasks")
    require(find('button.enter[data-node^="attempt/"]').count() == 0, "no run selected")
    stock = find('button.enter[data-node="task/stock"]').get_attribute("aria-description")
    require("PASS" in stock and "暂缓交付" in stock, "status and decision in accessible description")
    require(find('button.enter[data-node="task/planned"] ~ .tree-stats .verdict').count() == 0, "registration without verdict")
    names = {row["id"]: row["label"]["zh"] for row in review["components"]}
    require(list(names) == list(plan["components"]), "independent component list")
    require(find(".back-action").is_disabled(), "fresh view cannot leave this dossier")
    require(find('button.enter[data-node="task/stock"] ~ .tree-decision').inner_text() == "暂缓交付",
            "single run decision is distinct from reconciliation")
    require("对账未列差异" in find('button.enter[data-node="task/stock"] ~ .tree-attention').inner_text(),
            "reconciliation does not imply release")
    require(find('button.enter[data-node="task/confirm"] ~ .tree-decision').inner_text() == "按轮查看",
            "no guessed latest decision")

    def check_decision(button, task, number, keyboard=False):
        attempt = run(task, number)
        before = page.url
        if keyboard:
            button.press("Enter")
        else:
            button.click()
        require(find("dialog .selected-value").inner_text() == '"hold"', "decision field")
        raw = json.loads(find("dialog .source:not(.selected-value)").text_content())
        require(raw["attempt_id"] == attempt["run_id"] and raw["task_id"] == task and raw["decision"] == "hold",
                "open the decision for this task and run only")
        click('dialog [title="复制原件引用"], dialog [title="Copy reference"]')
        ref = page.evaluate("window.copied")
        original = (guide / ref["path"]).read_bytes()
        require(ref["pointer"] == "/decision" and ref["run_id"] == raw["attempt_id"] and
                sha256(original).hexdigest() == ref["sha256"] and json.loads(original) == raw,
                "the shortcut cites the run and the original bytes")
        page.keyboard.press("Escape")
        require(page.url == before, "opening the decision preserves directory location")

    direct = find('button.enter[data-node="task/stock"] ~ .tree-decision .decision-text')
    require(not find(".tree-item button button").count(), "no nested controls")
    for width in (360, 700, 1180):
        page.set_viewport_size({"width": width, "height": 790})
        check_decision(direct, "stock", 1)
    click(".language")
    check_decision(direct, "stock", 1, keyboard=True)
    click(".language")
    require(find(".back-action").is_disabled(), "no history entries from previews")
    page.set_viewport_size({"width": 840, "height": 790})

    def order():
        return find(".tabs [data-tab]").evaluate_all("rows=>rows.map(r=>r.dataset.tab)")

    def drag(source, target, vertical=False, center=False):
        a, b = find(source).bounding_box(), find(target).bounding_box()
        page.mouse.move(a["x"] + a["width"] / 2, a["y"] + a["height"] / 2)
        page.mouse.down()
        page.mouse.move(b["x"] + b["width"] * (.5 if vertical or center else .2),
                        b["y"] + b["height"] * (.5 if not vertical or center else .2), steps=8)
        page.mouse.up()

    def catalogue(expected, matches=None):
        # Inspect both surfaces in one browser turn, without loading app state
        # or treating a later close, storage write or reload as synchronization.
        result = page.evaluate("""() => {
            const grid = Array.from(document.querySelectorAll('dialog[open] .tab-option'));
            const keys = rows => rows.map(el=>el.dataset.sort);
            return {
                ids:keys(grid),
                names:grid.map(el=>el.querySelector('.topic-entry').title),
                visible:keys(grid.filter(el=>!el.hidden)),
                checked:keys(grid.filter(el=>el.querySelector('input').checked)),
                strip:Array.from(document.querySelectorAll('.tabs .tab'),el=>el.dataset.tab)
            };
        }""")
        require(sorted(result["ids"]) == sorted(names), ("full inventory", result))
        require(result["names"] == [names[key] for key in result["ids"]], ("name binding", result))
        require(result["strip"] == result["checked"] == expected, ("synchronous selection", result, expected))
        if matches is not None:
            require(result["visible"] == matches, ("filtered order", result, matches))
        return result["ids"]

    # No waits, microtasks, closing the sheet or reloading between these edits.
    # The expected sequence is independent of both the display and preferences.
    def verify_immediate_updates():
        result = page.evaluate("""expected => {
            const shown = new Set(expected);
            const all = () => [...document.querySelectorAll('dialog[open] .tab-option')];
            const row = key => all().find(el=>el.dataset.sort===key);
            const view = document.querySelector('main');
            const route = [location.hash,view.dataset.node,view.dataset.component,history.length].join();
            let steps = 0;
            function verify(){
                const list = all();
                const ids = list.map(el=>el.dataset.sort);
                const checked = list.filter(el=>el.querySelector('input').checked).map(el=>el.dataset.sort);
                const strip = [...document.querySelectorAll('.tabs .tab')].map(el=>el.dataset.tab);
                const wanted = expected.filter(id=>shown.has(id));
                const now = [location.hash,view.dataset.node,view.dataset.component,history.length].join();
                const totals = [...document.querySelectorAll('.filter-count')].map(el=>Number(el.textContent));
                // In this 840 px fixture up to three tabs always fit, all 18 never fit.
                const arrows = [...document.querySelectorAll('.tab-strip>button')].map(b=>b.hidden);
                if(arrows.length!==2 || wanted.length<=3 && !arrows.every(Boolean)
                   || wanted.length===expected.length && arrows.some(Boolean))
                    throw Error(JSON.stringify({steps,arrows,wanted}));
                if(ids.join()!==expected.join() || checked.join()!==wanted.join() || strip.join()!==wanted.join()
                   || totals.join()!==[expected.length,shown.size,expected.length-shown.size].join() || now!==route)
                    throw Error(JSON.stringify({steps,ids,expected,checked,strip,wanted,totals,route,now}));
                steps++;
            }
            for(const id of expected){
                shown.delete(id);
                row(id).querySelector('input').click();
                verify();
            }
            for(const id of [...expected].reverse()){
                shown.add(id);
                row(id).querySelector('input').click();
                verify();
            }
            const id = expected[0];
            for(const direction of [1,-1]){
                for(let i=1;i<expected.length;i++){
                    const slot=expected.indexOf(id);
                    expected.splice(slot,1);
                    expected.splice(slot+direction,0,id);
                    row(id).querySelector('input').dispatchEvent(new KeyboardEvent('keydown', {
                        bubbles:true,cancelable:true,altKey:true,key:direction>0?'ArrowDown':'ArrowUp'
                    }));
                    verify();
                }
            }
            return steps;
        }""", baseline)
        require(result == 4 * len(baseline) - 2, "every change has an immediate readback")
        return result

    def option(key):
        return f'.tab-option[data-sort="{key}"]'

    def select(key):
        click(option(key) + " input")

    def dialog_drag(source, target):
        drag(option(source) + " .tab-grip", option(target) + " .tab-grip", True, True)

    baseline = order()
    require(find(".edit-tabs").count() == 0, "no second settings surface")
    right = find(".tabs + button")
    require(right.get_attribute("title") == "后面的组件" and right.is_enabled(), "right pager")
    first_width = find(".tabs .tab").first.bounding_box()["width"]
    right.click()
    offset = find(".tabs").evaluate("bar=>bar.scrollLeft")
    require(abs(offset-first_width) < 1, ("one label with reduced motion", offset, first_width))
    require(not find("dialog").is_visible() and order() == baseline, "paging only")
    click(".tab-strip button[title='前面的组件']")
    page.wait_for_function("document.querySelector('.tabs').scrollLeft < 1")
    wait("project", "dossier")
    # The close event from a preceding popup is queued. Open the catalogue in
    # this turn, wait for that exact old event, then edit the new sheet again.
    reopened = page.evaluate("""async () => {
        const popup=document.querySelector('dialog');
        const closed=new Promise(done=>popup.addEventListener('close',()=>done(),{once:true}));
        const tab=document.querySelector('.tab[data-tab="intent"]');
        tab.dispatchEvent(new MouseEvent('contextmenu',{bubbles:true}));
        document.querySelector('.hide-tab').click();
        document.querySelector('.all-tabs').click();
        function read(){
            return [popup.open,document.querySelectorAll('.tabs .tab').length,
                    popup.querySelectorAll('.tab-option input:checked').length];
        }
        const before=read();
        await closed;
        return [before,read()];
    }""")
    remaining = len(names) - 1
    require(reopened == [[True, remaining, remaining]] * 2, ("stale close event", reopened))
    select("intent")
    catalogue(baseline, baseline)
    page.keyboard.press("Escape")
    drag('[data-tab="intent"]', '[data-tab="down"]', center=True)
    require(order()[1:3] == ["down", "intent"], ("drop on next tab", order()))
    drag('[data-tab="intent"]', '[data-tab="down"]', center=True)
    require(order() == baseline, ("drop on previous tab", order()))
    drag('[data-tab="contract"]', '[data-tab="intent"]')
    moved = ["dossier", "contract", "intent", "down", *baseline[4:]]
    require(order() == moved, ("drag", order()))
    require(find(".back-action").is_disabled(), "drag must not open a component")
    click(".all-tabs")
    catalogue(moved, moved)
    require(find(".tab-option input:enabled").count() == len(names), "all entries configurable")
    require(find(".tab-moves,.move-up,.move-down").count() == 0, "no step buttons in the list")
    drag(option("contract") + " strong", option("dossier") + " .subtle", True, True)
    catalogue(["contract", "dossier", *moved[2:]])
    require(find(".drag-preview,.moving").count() == 0, "drop removes preview")
    wait("project", "dossier")
    dialog_drag("contract", "dossier")
    catalogue(moved, moved)
    click(".reset-tabs")
    catalogue(baseline, baseline)
    # Escape cancels a drag without triggering the click underneath.
    name = find(option("contract") + " strong")
    name.hover()
    page.mouse.down()
    dest = find(option("dossier") + " .tab-grip").bounding_box()
    page.mouse.move(dest["x"]+5, dest["y"]+20, steps=6)
    require(find(".drag-preview").is_visible(), "drag feedback")
    page.keyboard.press("Escape")
    page.mouse.up()
    catalogue(baseline, baseline)
    require(find(".drag-preview,.moving").count() == 0, "cancel removes preview")
    same_turn = verify_immediate_updates()
    search = find(".component-search")
    search.fill("语言编译")
    pair = ["down", "up"]
    catalogue(baseline, pair)
    dialog_drag("up", "down")
    swapped = baseline.copy()
    i, j = swapped.index("down"), swapped.index("up")
    swapped[i], swapped[j] = swapped[j], swapped[i]
    catalogue(swapped, pair[::-1])
    rest = [key for key in baseline if key not in pair]
    click(".hide-tabs")
    catalogue(rest, pair[::-1])
    click('[data-filter="hidden"]')
    dialog_drag("up", "down")
    require(catalogue(rest, pair) == baseline, "reorder hidden components in place")
    click(".show-tabs")
    catalogue(baseline, [])
    require(find(".topic-empty").is_visible(), "empty filter is not an empty catalogue")
    click(".reset-tabs")
    click(".hide-tabs")
    catalogue([], baseline)
    require(find(".no-tabs").is_visible(), "empty strip")
    select("dossier")
    select("checker")
    select("channels")
    picked = ["dossier", "checker", "channels"]
    click('[data-filter="shown"]')
    catalogue(picked, picked)
    dialog_drag("channels", "checker")
    picked = ["dossier", "channels", "checker"]
    changed = catalogue(picked, picked)
    require([k for k in changed if k not in picked] == [k for k in baseline if k not in picked],
            "nonmatching items retained")
    find(option("checker") + " input").press("Alt+ArrowUp")
    catalogue(["dossier", "checker", "channels"])
    find(option("checker") + " input").press("Alt+ArrowDown")
    catalogue(picked, picked)
    require(find(".back-action").is_disabled(), "preferences never create a visit")
    page.keyboard.press("Escape")
    require(find(".tabs + button").is_hidden(), "no paging when the tabs fit")
    page.reload()
    wait("project", "dossier")
    require(order() == picked, "toolbar survives reload")
    # Even the first component can be moved. Off-strip entries retain their slots.
    drag('[data-tab="dossier"]', '[data-tab="channels"]', center=True)
    click(".all-tabs")
    channel_slot = changed.index("channels")
    changed[0], changed[channel_slot] = "channels", "dossier"
    actual = catalogue(["channels", "dossier", "checker"])
    require(actual == changed, ("toolbar to full catalogue", actual, changed))
    page.keyboard.press("Escape")
    drag('[data-tab="dossier"]', '[data-tab="channels"]', center=True)
    click('[data-tab="checker"]')
    wait("project", "checker")
    find('[data-tab="checker"]').click(button="right")
    click(".hide-tab")
    require(order() == ["dossier", "channels"], "hide the selected tab")
    require(find(".active-tool").inner_text() == names["checker"], "still identify the open component")
    wait("project", "checker")
    click(".all-tabs")
    catalogue(["dossier", "channels"])
    require(not find(option("checker") + " input").is_checked(), "right-click changes the checkbox")
    click('[data-filter="hidden"]')
    search.fill("合同")
    catalogue(["dossier", "channels"], ["contract"])
    click('.topic-entry[title="' + names["contract"] + '"]')
    wait("project", "contract")
    require(order() == ["dossier", "channels"], "opening a hidden component does not pin it")
    click(".back-action")
    wait("project", "checker")
    click(".back-action")
    wait("project", "dossier")
    require(find(".back-action").is_disabled(), "no browser escape from first entry")
    click(".all-tabs")
    select("checker")
    catalogue(picked)
    click(".reset-tabs")
    catalogue(baseline, baseline)
    page.keyboard.press("Escape")
    click('[data-fold="task/confirm"]')
    agent = find('button.enter[data-node^="agent/confirm/"]')
    require(agent.locator(".node-label").inner_text() == "Agent 请求验收"
            and not find('button.enter[data-node^="agent/confirm/"] ~ .tree-stats').inner_text(),
            "candidate is an action, not a verdict")
    agent_id = agent.get_attribute("data-node")
    page.keyboard.press("/")
    for term in ("candidate", "Agent 请求验收"):
        find(".search-input").fill(term)
        require("Agent 请求验收" in find(".search-results > .plain-list .search-hit").first.inner_text(),
                ("find the action by name or recorded value", term))
    find(".search-input").press("Enter")
    wait(agent_id, "dossier")
    require("Agent 请求验收" in find("main .title-copy").first.inner_text() and
            "candidate" in find(".summary-record").inner_text() and not find(".summary-record .verdict").count(),
            "agent detail keeps both the human label and the action code")
    click(".back-action")
    wait("project", "dossier")
    click('button.enter[data-node^="attempt/confirm/attempt-0001-"]')
    wait(run("confirm")["id"], "dossier")
    click(".back-action")
    wait("project", "dossier")
    require(find('[data-fold="task/confirm"]').get_attribute("aria-expanded") == "true", "restore open task")
    click('[data-fold="task/confirm"]')
    def search_handoff(total):
        page.keyboard.press("/")
        for pointer in ("/value/data/facts/notifications", "/data/payload/value/data/facts/notifications"):
            find(".search-input").fill(pointer)
            require(find(".search-results > .plain-list .search-hit").count() == total, ("field search within scope", pointer, total))
        find(".search-input").fill("retry /value/data/facts/notifications")
        # A check ID can be shared by other tasks. Read both sides of the current run.
        if total == 2:
            find(".search-results > .plain-list .search-hit").last.click()
            require(find(".selected-value").inner_text() == "1", "search opens the exact received field")
        click('dialog [title="关闭"]')

    click(".attention")
    wait("project", "reconciliation")
    search_handoff(8)
    page.keyboard.press("/")
    box = find(".search-input")
    for query in ("hold", "暂缓交付", "DIFFERENT"):
        box.fill(query)
        require(find(".search-results > .plain-list .search-hit").count() > 0, ("indexed", query))
    box.fill("暂缓交付")
    require("4 处引用对应 2 份原件" in find(".search-summary").inner_text(),
            "task and run refer to the same two decisions")
    box.fill("ERROR")
    first = find(".search-results > .plain-list .search-hit").first.inner_text()
    require("receipt" in first and "ERROR" in first, "execution status before matching filenames")
    box.fill("retry")
    require(find(".search-results > .plain-list .search-hit").first.inner_text().startswith("订单消息 / retry\n"),
            "exact task before a check with the same name")
    require(find(".search-results > .plain-list .search-hit").count() == 60, "bounded first page")
    click(".search-results > .plain-list .more-line")
    require(find(".search-results > .plain-list .search-hit").count() > 60, "continue past first 60")
    box.fill("stock A-410")
    one = find(".search-results details[open] .search-hit")
    require(one.count() == 1 and "stock" in one.inner_text() and "readback.json" in one.inner_text(),
            "task and embedded text in one search")
    one.click()
    require(find(".source mark").inner_text() == "A-410", "only the text portion is highlighted")
    page.keyboard.press("Escape")
    click(".language")
    page.keyboard.press("/")
    box.fill("hold")
    require("4 references to 2 files" in find(".search-summary").inner_text(),
            ("reference count in English", find(".search-summary").inner_text(),
             find(".search-results > .plain-list .search-hit").all_inner_texts()[:5]))
    box.fill("Agent requested acceptance")
    require("Agent requested acceptance" in find(".search-results > .plain-list .search-hit").first.inner_text(),
            "find the displayed action in English")
    box.fill("RETRY")
    require(" / retry\n" in find(".search-results > .plain-list .search-hit").first.inner_text(),
            "exact task in English")
    box.press("Enter")
    wait("task/retry", "reconciliation")
    click(".back-action")
    wait("project", "reconciliation")
    click(".language")
    page.keyboard.press("/")
    box.fill("A-410")
    require(find(".search-results details[open] .search-hit").count() > 0, "embedded records")
    click(".search-results details[open] .search-hit")
    require(find(".source mark").inner_text() == "A-410", "original occurrence")
    click('dialog [title="关闭"]')
    click(f'.issue-group .jump[data-node="{run("retry")["id"]}"]')
    wait(run("retry")["id"], "reconciliation")
    search_handoff(2)
    for english in (False, True):
        if english:
            click(".language")
        sides = find(".issue-pair .stage")
        require(sides.count() == 2, "issue distinguishes the two endpoint records")
        for idx, (side, value) in enumerate([("sent", "2"), ("received", "1")]):
            label = (["Checker", "Yanji"] if english else ["检查器", "验迹"])[idx]
            require(label in sides.nth(idx).inner_text(), "endpoint owner")
            sides.nth(idx).click()
            require(find("dialog .selected-value").inner_text() == value, ("exact value", side))
            click('dialog [title="Copy reference"]' if english else 'dialog [title="复制原件引用"]')
            ref = page.evaluate("window.copied")
            require(ref["pointer"] == "/data/payload/value/data/facts/notifications" and ref["side"] == side
                    and ref["run_id"] == run("retry")["run_id"], "copy points into the right endpoint")
            raw = (guide / ref["path"]).read_bytes()
            require(sha256(raw).hexdigest() == ref["sha256"] and
                    str(json.loads(raw)["data"]["payload"]["value"]["data"]["facts"]["notifications"]) == value,
                    "original field independently checked")
            page.keyboard.press("Escape")
    click(".language")
    click('.issue-detail [title="看验迹采用的值"]')
    wait(run("retry")["id"], "adapter")
    require(not find('.issue-detail [title="看验迹采用的值"]').count(), "skip link to the open view")
    click('.issue-detail [title="查业务原件"]')
    wait(run("retry")["id"], "provider")
    require(not find('.issue-detail [title="查业务原件"]').count() and
            find('.issue-detail [title="看验迹采用的值"]').count(), "keep the other links")
    click(".brand")
    wait("project", "dossier")
    click('[data-run-group="task/confirm"]')
    click('[data-run^="attempt/confirm/attempt-0002"]')
    wait(run("confirm", 2)["id"], "dossier")
    switch("delivery")
    page.set_viewport_size({"width": 320, "height": 760})
    page.wait_for_function("""() => {
        const trail = document.querySelector('.trail');
        return trail.querySelector('.at').getBoundingClientRect().right <= trail.getBoundingClientRect().right+1;
    }""")
    require("第 2 轮" in find(".trail .at").inner_text(), "current run stays in view after resizing")
    page.set_viewport_size({"width": 840, "height": 790})
    click(".brand")
    wait("project", "dossier")
    page.reload()
    wait("project", "dossier")
    # Fit whole tabs in one strip. The inventory is independent of the selected run.
    widths = {}
    for width in (360, 390, 679, 680, 700, 1080, 1180, 1920):
        page.set_viewport_size({"width": width, "height": 790})
        page.evaluate("() => new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done)))")
        layout = find(".tabs .tab").evaluate_all("""tabs => {
            const boxes=tabs.map(t=>t.getBoundingClientRect());
            const bar=document.querySelector('.tabs').getBoundingClientRect();
            return {order:tabs.map(t=>t.dataset.tab),rows:new Set(boxes.map(r=>r.y)).size,
              sized:boxes.every(b=>b.width>0 && b.height>0),
              whole:boxes.every(b=>b.right<=bar.left+1 || b.left>=bar.right-1 ||
                (b.left>=bar.left-1 && b.right<=bar.right+1))};
        }""")
        require(layout["rows"] == 1 and layout["sized"] and layout["whole"], (width, layout))
        require(layout["order"] == ["dossier", *(key for key in names if key != "dossier")], layout)
        require(find("#explorer").is_visible() == (width >= 680), width)
        widths[width] = layout["rows"]
    page.set_viewport_size({"width": 390, "height": 790})
    click(".toggle-rail")
    group = '[data-run-group="task/confirm"]'
    picker = find("dialog " + group)
    require(find("dialog .runs-open .muted").inner_text() == "5", "count runs, not groups")
    require(picker.count() == 1 and picker.get_attribute("aria-expanded") == "false", "one collapsed task")
    require(find("dialog .run-jump").count() == 3 and not picker.locator(".verdict").count(),
            "single runs go straight to the record, no group verdict")
    picker.press("Enter")
    require(find("dialog .run-jump").count() == 5, "five distinct runs in compact mode")
    require(find("dialog .run-children .verdict").all_inner_texts() == ["FAIL", "PASS"], "separate history")
    require(find("#explorer " + group).get_attribute("aria-expanded") == "true", "compact and rail agree")
    require(find(".back-action").is_disabled() and find("main").get_attribute("data-node") == "project",
            "opening a group does not navigate")
    def check_headings(panel):
        for section in ("run-panel", "branch-panel"):
            heading = find(f"{panel} .{section} .rail-heading")
            require(heading.locator("button").count() == 1 and not heading.locator("[aria-expanded]").count(),
                    "one navigation action per heading")
        require(find(panel + " .run-list").is_visible() and find(panel + " .branch-list").is_visible(),
                "both lists remain available")

    check_headings("dialog")
    click('dialog [data-run^="attempt/confirm/attempt-0001-"]')
    wait(run("confirm")["id"], "dossier")
    switch("checker")
    require(find(".decision-link").count() == 0, "no decision inferred for the first run")
    click(".toggle-rail")
    click('dialog [data-run^="attempt/confirm/attempt-0002-"]')
    wait(run("confirm", 2)["id"], "checker")
    require(find(".decision-link").inner_text() == "暂缓交付", "decision bound to the second run")
    require(find("main h1").inner_text() == run("confirm", 2)["goal"], "exact contract wording")
    page.set_viewport_size({"width": 700, "height": 790})
    find("#explorer").wait_for()
    require(find(".run-jump").count() == 2 and not find(group).count(), "only runs from the current task")
    check_headings("#explorer")
    require(find(".runs-open .muted").inner_text() == "2", "scoped total")
    find(".runs-open").press("Space")
    wait("task/confirm", "dossier")
    values = find(".run-value")
    require(values.all_text_contents() == ["第 1 轮 · 2", "第 2 轮 · 1"], "two separate adopted values")
    for index, expected in enumerate([2, 1]):
        values.nth(index).click()
        source = json.loads(find("dialog .selected-value").text_content())
        require(source["left"]["value"] == expected and source["id"] == "obligation-one-notifications",
                ("original per run", index))
        require(f"第 {index+1} 轮" in find("dialog .scope-mini").inner_text(), "reference has correct run")
        page.keyboard.press("Escape")
    require(find(".run-directory .verdict").all_inner_texts() == ["FAIL", "PASS"], "scoped runs from checker")
    click(".back-action")
    wait(run("confirm", 2)["id"], "checker")
    require(find(".run-jump[aria-current]").get_attribute("data-run") == run("confirm", 2)["id"], "selected run")
    click('.tree-link[data-scope="task/confirm"]')
    wait("task/confirm", "checker")
    click('[data-scope="task/planned"]')
    wait("task/planned", "checker")
    require(find(".run-jump").count() == 0, "no borrowed run")
    click(".runs-open")
    require(find(".run-directory .empty").count() == 1 and find("main .verdict").count() == 0,
            "empty scope stays empty")
    click(".brand")
    wait("project", "dossier")
    require(find(group).get_attribute("aria-expanded") == "false", "home collapses run groups")
    require(find(".runs-open .muted").inner_text() == "5", "home run total")
    find(group).press("Space")
    require(find(".run-jump").count() == 5 and not find(".run-jump[aria-current]").count(), "home scope")
    require(find(".run-jump").evaluate_all("links=>links.map(a=>a.dataset.run)") ==
            [n["id"] for n in review["nodes"] if n["kind"] == "attempt"], "every run retained exactly once")
    click(".language")
    folder = '[data-run-folder="task/confirm"]'
    require(find(folder + " .run-count").inner_text() == "2 runs", "English task count")
    click(".language")
    click(group)
    require(find(".run-jump").count() == 3, "close just one task")
    # Only child folders fold. Neither sidebar fold changes the main list.
    check_headings("#explorer")
    branch = '[data-branch="module/库存服务"]'
    before = page.url
    find(branch).press("Space")
    require(find(branch).get_attribute("aria-expanded") == "false" and page.url == before, "local module fold")
    tree_y = find(".tree-open").bounding_box()["y"]
    find(".runs-open").press("Enter")
    rows = find(".run-directory .enter")
    require(rows.evaluate_all("a=>a.map(r=>r.dataset.node)") ==
            [n["id"] for n in review["nodes"] if n["kind"] == "attempt"], "the whole run directory")
    require(find(".run-directory .tree-stats .verdict").all_inner_texts() == ["PASS", "FAIL", "PASS", "PENDING", "PASS"],
            "actual verdicts in the directory")
    check_headings("#explorer")
    require(find(group).get_attribute("aria-expanded") == find(branch).get_attribute("aria-expanded") == "false",
            "full list does not unfold either child")
    require(find(".tree-open").bounding_box()["y"] == tree_y and find(".divider.runs").is_visible(),
            "directory stays beside the run list")
    click(folder + " .run-count")
    wait("task/confirm", "dossier")
    require(rows.count() == 2 and find(group).get_attribute("aria-expanded") == "false",
            "read the folder on the right without expanding on the left")
    require(find(folder).get_attribute("aria-current") == "page" and not find(".run-jump[aria-current]").count(),
            "folder selected without choosing a run")
    require(find(".run-directory .tree-stats .verdict").all_inner_texts() == ["FAIL", "PASS"], "confirm only")
    hold = find(".run-directory .decision-text")
    require(hold.all_inner_texts() == ["暂缓交付"], "one hold")
    check_decision(hold, "confirm", 2)
    require(rows.count() == 2, "preview returns to both rounds")
    rows.first.click()
    wait(run("confirm")["id"], "dossier")
    require("轮次" in find(".back-action").inner_text(), "return to the folder, not a generic dossier")
    click(".back-action")
    wait("task/confirm", "dossier")
    require(rows.count() == 2, "task folder restored")
    click(".tree-open")
    wait("project", "dossier")
    require(not rows.count() and find('[data-fold="task/confirm"]').count() == 1, "project directory")
    click(".back-action")
    wait("task/confirm", "dossier")
    click(".back-action")
    wait("project", "dossier")
    find(".run-directory").wait_for()
    require(rows.count() == 5 and find(".run-list").is_visible(), "return to five runs")
    click(".back-action")
    find(".run-directory").wait_for(state="detached")
    check_headings("#explorer")
    require(find(branch).get_attribute("aria-expanded") == "false", "restore local module fold")
    click(branch)
    click('[data-scope="module/订单消息"]')
    wait("module/订单消息", "dossier")
    require(find(".runs-open .muted").inner_text() == "4" and find(".run-jump").count() == 2,
            "module inventory excludes the other module")
    click(".runs-open")
    require(rows.count() == 4 and "stock" not in find(".run-directory").inner_text(), "module run directory")
    click(".back-action")
    find(".run-directory").wait_for(state="detached")
    click(group)
    click('.run-children [data-run^="attempt/confirm/attempt-0001-"]')
    wait(run("confirm")["id"], "dossier")
    click(".back-action")
    wait("module/订单消息", "dossier")
    require(find(group).get_attribute("aria-expanded") == "true", "return to expanded group")
    click(".back-action")
    wait("project", "dossier")
    require(find(group).get_attribute("aria-expanded") == "false", "return to folded group")
    require(find('.run-jump[data-run^="attempt/receipt"] .run-number').is_visible(), "run id retained")
    find('.tab[data-tab="dossier"]').press("End")
    require(find('.tab[data-tab="delivery"]:focus').count() == 1, "keyboard across tab pages")
    find('.tab[data-tab="delivery"]').press("Home")
    for axis, prop in (("sidebar", "width"), ("runs", "height")):
        grip = find(".divider." + axis)
        panel = find("#explorer" if axis == "sidebar" else ".run-panel")
        initial = panel.bounding_box()[prop]
        box = grip.bounding_box()
        x, y = box["x"] + box["width"]/2, box["y"] + box["height"]/2
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x+35, y+35)
        page.mouse.up()
        require(abs(panel.bounding_box()[prop]-initial-35)<3, ("drag", axis))
        grip.dblclick()
        require(abs(panel.bounding_box()[prop]-initial)<2, ("reset", axis))
    page.set_viewport_size({"width": 1080, "height": 790})
    click(".all-tabs")
    require(find(".topic-entry").count() == len(names), "all components in the menu")
    page.keyboard.press("Escape")
    click('[data-tab="checker"]')
    wait("project", "checker")
    require(find(".uses").count() == 5 and find("[data-use]").count() == 10, "runs and registrations")
    require("4 个任务有启动记录" in find(".launch-tasks").inner_text(), "launches and selections are distinct")
    find(".field-select").select_option("/facts/orders")
    click('[data-use^="attempt/stock/"] + .use-info summary')
    require(find(".use-info .launch-args").count() == 5, "only the five runs have recorded arguments")
    click(".use-info[open] .launch-args")
    process = next(item for item in run("stock")["records"] if item["name"] == "checks/retry/process/process.json")
    argv = json.loads((guide / review["files"][process["file"]]["path"]).read_bytes())["argv"]
    require(json.loads(find("dialog .selected-value").inner_text()) == argv
            and argv[-1] == "source", "command points at this run's arguments")
    page.keyboard.press("Escape")
    stock_link = find('button[data-use^="attempt/stock/"]')
    stock_link.evaluate("el=>el.scrollIntoView({block:'center'})")
    offset = find("main").evaluate("el=>el.scrollTop")
    require(offset > 0, "scroll control exercised")
    stock_link.click()
    wait(run("stock")["id"], "checker")
    require("检查器" in find(".back-action").inner_text(), "previous location")
    click(".back-action")
    wait("project", "checker")
    require(find(".field-select").input_value() == "/facts/orders", "filter restored")
    click(".all-tabs")
    select("checker")
    catalogue([key for key in baseline if key != "checker"])
    click(".reset-tabs")
    catalogue(baseline)
    page.keyboard.press("Escape")
    require(find(".field-select").input_value() == "/facts/orders", "toolbar leaves evidence filter intact")
    require(find(".use-info[open]").count() == 1, "details restored")
    require(abs(find("main").evaluate("el=>el.scrollTop") - offset) < 2, "reader scroll restored")
    page.go_forward()
    wait(run("stock")["id"], "checker")
    page.go_back()
    wait("project", "checker")
    click(".use-info[open] summary")
    for field, regs, attempts in [("orders", 2, 1), ("notifications", 3, 4)]:
        find(".field-select").select_option("/facts/" + field)
        require(find('[data-use^="task/"]:visible').count() == regs, field)
        require(find('[data-use^="attempt/"]:visible').count() == attempts, field)
        require(all("/facts/" + field in text for text in find("[data-use]:visible").all_text_contents()), field)
    find(".field-select").select_option("")
    click('[data-use^="attempt/stock/"] + .use-info summary')
    find(".use-info[open] .originals").wait_for()
    trace("stock", ["1"] * 6, "PASS")
    require(find(".compared-row").count() == 2, "both rule operands")
    require(find(".compared-row").first.locator(".reading code").all_text_contents() == ["1", "1"], "two sources")
    require(find('.data-table[aria-label="/orders"] tbody tr').count() == 2, "two rows, no new verdict")
    require(find('.data-table[aria-label="/orders"] tbody td').all_text_contents() ==
            ['"A-410"', '1', '"A-410"', '2'], "unlabelled array values retained")
    click('.primary-sources button[title$="pack/check.py"]')
    require("stock" in find("dialog .scope-mini").inner_text(), "task-bound checker pack")
    page.keyboard.press("Escape")
    page.set_viewport_size({"width": 390, "height": 790})
    click('[data-tab="delivery"]')
    wait(run("stock")["id"], "delivery")
    require("未见对应交付记录" in find(".decision").last.inner_text(), "delivery status")
    require("验收收据" in find('main .file-row[data-file="receipt.json"]').inner_text(), "acceptance receipt")
    click('[data-tab="provider"]')
    wait(run("stock")["id"], "provider")
    require(find(".source-part").count() == 2, "raw arrays on the original records tab")
    click('main [title="对照检查器回复和 M 采用值"]')
    wait(run("stock")["id"], "checker")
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
    require("检查器回复" in find(".compared-row").first.inner_text(), "reply is not the sending end")
    for side, value in (("sent", "2"), ("received", "1")):
        click(f'.field-wire [data-side="{side}"]')
        require(find(".selected-value").inner_text() == value, ("original endpoint value", side))
        page.keyboard.press("Escape")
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
    require(find(".search-results > .plain-list .search-hit").count() == 4, "scoped search")
    click('dialog [title="关闭"]')
    click('[title="切换外观"]')
    click('[title="浅色"]')
    require(find("html").get_attribute("data-theme") == "light", "light")
    page.reload()
    wait("module/订单消息", "checker")
    require(find("html").get_attribute("data-theme") == "light", "saved preference")
    require(find(".back-action").is_disabled(), "reload does not adopt earlier browser entries")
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
                require(find("main").evaluate("m => m.scrollWidth<=m.clientWidth+1"), ("reader overflow",width,component,node))
                require(find("main").inner_text().strip(), "empty component")
    for bad in [{"at": run("confirm")["id"], "list": "runs"}, {"list": "runs", "view": "checker"},
                [("at", run("stock")["id"]), ("at", run("retry")["id"])],
                [("view", "m"), ("view", "checker")], {"at": ""}, {"at": "task/missing"},
                {"view": "provider", "version": run("stock")["checks"][0]["version"]}]:
        page.goto(url + "#" + urlencode(bad))
        wait("", "")
        page.keyboard.press("/")
        require(find(".copy-scope").is_disabled() and not find("dialog").is_visible(),
                "invalid reference cannot be copied or searched as a different scope")
        require(find(".runs-open").is_disabled() and not find("main .verdict").count(),
                "an invalid directory cannot expand into all runs")
        click(".toggle-rail")
        require(find("dialog .runs-open").is_disabled(), "guard the compact picker too")
        click("dialog .tree-open")
        wait("project", "dossier")
    page.evaluate("location.hash='at=attempt%2Fmissing&view=m'")
    wait("", "")
    require(find("main .verdict").count() == 0 and find("main .empty").count() == 1, "unknown scope")
    return dict(components=len(names), runs=5, task_selections=5, languages=["zh", "en"],
                rows_by_width=widths, views=4 * len(names), immediate_readbacks=same_turn,
                interactions=["back", "restore", "single-action-headings", "child-collapse", "open-folders", "scoped-run-list", "task-run-groups", "group-history", "single-step", "toolbar-drag", "list-drag", "name-drag",
                              "cancel-drag", "filtered-sort",
                              "sync-both-ways", "immediate-reopen", "bulk-filter", "empty-strip", "hidden-sort",
                              "right-click-hide", "reset", "reload", "direct-open", "evidence-endpoints",
                              "search-original-pointer", "paired-finding", "resize-breadcrumb"],
                cases=["same-source", "in-transit", "invalid", "repair", "hold", "planned"])


def inspect_motion(page, guide):
    """Check animation via observed offsets, never by trusting a configured duration."""
    page.set_viewport_size({"width": 846, "height": 790})
    page.emulate_media(reduced_motion="no-preference")
    page.goto((guide / "index.html").as_uri())
    bar = page.locator(".tabs")
    right = page.locator(".tabs + button")
    left = page.locator(".tab-strip button[title='前面的组件']")
    right.wait_for()
    route = page.url
    edges = bar.evaluate("""b=>[...b.querySelectorAll('.tab')].map(t=>
        t.getBoundingClientRect().left-b.getBoundingClientRect().left+b.scrollLeft)""")
    require(len(edges) == 18 and 0 < edges[1] < bar.bounding_box()["width"]/2, "overflow fixture")
    motion = bar.evaluate("""async b=>{
        const offset=b.scrollLeft, positions=[offset];
        b.nextElementSibling.click();
        for(let i=0;i<120;i++){
            await new Promise(requestAnimationFrame);
            positions.push(b.scrollLeft);
            if(positions.at(-1)>offset && positions.slice(-5).every(n=>n===positions.at(-1)))break;
        }
        return positions;
    }""")
    require(motion == sorted(motion) and len(set(motion)) >= 4 and abs(motion[-1]-edges[1]) < 1,
            ("continuous one-label step", motion, edges))

    def at(x):
        page.wait_for_function("x=>Math.abs(document.querySelector('.tabs').scrollLeft-x)<1", arg=x)

    right.dblclick()
    at(edges[3])
    left.click()
    at(edges[2])
    right.hover()
    page.mouse.down()
    page.wait_for_function("x=>document.querySelector('.tabs').scrollLeft>x", arg=edges[4])
    release = bar.evaluate("b=>b.scrollLeft")
    page.mouse.up()
    # Allow the nearest label to settle. A synthesized extra click would move one more.
    settled = bar.evaluate("""async b=>{
        let last=-1, stable=0;
        for(let i=0;i<120 && stable<12;i++){
            await new Promise(requestAnimationFrame);
            stable=b.scrollLeft===last?stable+1:0;
            last=b.scrollLeft;
        }
        return last;
    }""")
    i = min(range(len(edges)), key=lambda j: abs(edges[j]-settled))
    require(i >= 4 and abs(settled-edges[i]) < 1 and abs(settled-release) < max(
            edges[i]-edges[i-1], edges[min(i+1,len(edges)-1)]-edges[i-1])/2 + 2,
            ("release between labels", release, settled, edges))
    require(page.url == route and page.locator(".tab[aria-current]").get_attribute("data-tab") == "dossier",
            "scrolling never opens a component")
    page.emulate_media(reduced_motion="reduce")
    return dict(first_label=round(edges[1], 2), one_tap=motion[-1], offsets=len(set(motion)),
                held=True, aligned_on_release=True, unchanged_scope=True)


def inspect_long_list(page, guide):
    """In-memory UI fixture only. It contributes zero business runs or evidence."""
    entry = (guide / "index.html").read_text(encoding="utf-8")
    tag = '<script id="payload" type="application/json">'
    lead, body = entry.split(tag, 1)
    data, tail = body.split("</script>", 1)
    components = json.loads(data)["review"]["components"]
    empty = dict(checks=[], rules=[], findings=[], notes=[], records=[], handoffs=[])
    nodes = [dict(empty, id="project", kind="project", label="Fixture"),
             dict(empty, id="module/test", kind="module", label="test", parent="project"),
             dict(empty, id="task/long", kind="task", label="long", task_id="long", parent="module/test")]
    for i in range(1, 201):
        rid = f"attempt-{i:04d}-test"
        nodes.append(dict(empty, id=f"attempt/long/{rid}", kind="attempt", label=rid, run_id=rid,
                          parent="task/long", task_id="long", source_verdict="PENDING"))
    fixture = dict(project="Fixture", nodes=nodes, components=components, reverse=dict(versions=[], unresolved=[]),
                   files={}, sections=[], channels_selected=False, routes=[], selected_tasks=["long"])
    payload = json.dumps(dict(review=fixture, previews={})).replace("<", r"\u003c")
    page.goto("about:blank")
    page.set_viewport_size({"width": 820, "height": 575})
    page.set_content(lead + tag + payload + "</script>" + tail)
    find = page.locator
    group = find('#sidebar-runs [data-run-group="task/long"]')
    folder = find('#sidebar-runs [data-run-folder="task/long"]')
    require(group.count() == 1 and folder.locator(".run-count").inner_text() == "200 轮", "one row for 200 runs")
    require(not find("#sidebar-runs .run-jump").count(), "do not build 200 buttons on entry")
    folder.click()
    require(find(".run-directory .enter").count() == 200 and not find("#sidebar-runs .run-jump").count(),
            "clicking the name opens 200 records only on the right")
    chosen = 'attempt/long/attempt-0174-test'
    entry = find(f'.run-directory .enter[data-node="{chosen}"]')
    entry.evaluate("e=>e.scrollIntoView({block:'center'})")
    position = find("main").evaluate("e=>e.scrollTop")
    require(position > 0, "scroll down the run directory")
    entry.click()
    find(f'main[data-node="{chosen}"]').wait_for()
    find(".back-action").click()
    entry.wait_for()
    require(abs(position - find("main").evaluate("e=>e.scrollTop")) < 2 and
            group.get_attribute("aria-expanded") == "false", "restore right list, keep left folded")
    find(".back-action").click()
    find('main[data-node="project"]').wait_for()
    group.click()
    require(find("#sidebar-runs .run-jump").count() == 200, "long list")
    target = find(f'#sidebar-runs [data-run="{chosen}"]')
    target.evaluate("e=>e.scrollIntoView({block:'center'})")
    require(abs(group.bounding_box()["y"]-find("#sidebar-runs").bounding_box()["y"]) < 2,
            "task still identifiable at run 174")
    target.click()
    find(f'main[data-node="{chosen}"]').wait_for()
    find(".divider.runs").press("Home")
    find(".runs-open").click()
    require(find(".run-directory .enter").count() == 200 and find(".runs-open .muted").inner_text() == "200",
            "heading lists the whole task with a short sidebar")
    entry.click()
    find(f'main[data-node="{chosen}"]').wait_for()
    box = find(".run-list").bounding_box()
    row = find(".run-jump[aria-current]").bounding_box()
    require(find(".run-jump[aria-current]").get_attribute("data-run") == chosen, "selection after opening from the run directory")
    require(box["y"]-1 <= row["y"] and row["y"]+row["height"] <= box["y"]+box["height"]+1, "selected row in view")
    require(find(".run-list").evaluate("el=>el.scrollTop") > 0, "nonzero scroll for run 174")
    return dict(synthetic_list_size=200, selected_from_full_list=174, returned_to_directory_row=174)


def inspect_counts(page, guide):
    """Check both the count and the underlying arrays without relying on their captions."""
    entry = guide / "index.html"
    index = guide / "review.json"
    review = json.loads(index.read_bytes())
    pin = sha256(index.read_bytes()).hexdigest()
    runs = {(r["task_id"], r["run_id"].split("-")[1]): r for r in review["nodes"] if r["kind"] == "attempt"}
    page.set_default_timeout(5000)
    page.add_init_script("""Object.defineProperty(navigator, "clipboard", {value:{
        writeText: async text => { window.copied = JSON.parse(text); }
    }});""")
    results = []
    for task, number, width, count, reported, adopted in [
            ("stock", "0001", 1120, 2, "1", None), ("stock", "0001", 390, 2, "1", None),
            ("receipt", "0001", 700, 2, "2", None), ("retry", "0001", 1100, 2, "1", None),
            ("confirm", "0001", 800, 2, "2", "2"), ("confirm", "0002", 800, 1, "1", "1")]:
        node = runs[task, number]
        page.set_viewport_size(dict(width=width, height=790))
        page.goto("about:blank")
        page.goto(entry.as_uri() + "#" + urlencode(dict(at=node["id"], view="checker")))
        require(page.evaluate("document.documentElement.scrollWidth<=window.innerWidth"), "horizontal overflow")
        row = page.locator(".compared-row.with-original")
        require(row.count() == 1, task)
        values = row.locator(":scope > .reading .field-value")
        require(values.count() == 3, task)
        expected = [["A-410", i + 1] for i in range(count)]
        require(json.loads(values.nth(0).inner_text()) == expected, "raw rows")
        require(values.nth(1).inner_text().strip() == reported, "reply value")
        used = values.nth(2).inner_text().strip()
        require(used in (["未进入证据", "Excluded from evidence"] if adopted is None else [adopted]), "adopted value")
        wire = row.locator(".field-wire .field-value")
        require([s.strip() for s in wire.all_inner_texts()] == (["2", "1"] if task == "retry" else []), "handoff")
        row.locator(".source-line button").last.click()
        ref = page.evaluate("window.copied.inspect_scope")
        require(ref["node"] == node["id"] and ref["review_sha256"] == pin, "wrong edition")
        require(ref["rule_id"] == ("one-orders" if task == "stock" else "one-notifications"), "wrong rule")
        for i, name in enumerate(["readback.json", "response.json", "acceptance-report.json"]):
            values.nth(i).click()
            require(name in page.locator("#overlay[open]").text_content(), name)
            page.keyboard.press("Escape")
        page.goto(entry.as_uri() + "#" + urlencode(dict(at=node["id"], view="contract")))
        page.locator('main[data-component="contract"] .component-body .mini-file[data-file$="/readback.json"]').click()
        require(json.loads(page.locator("dialog .selected-value").inner_text()) == expected, "contract evidence")
        page.locator('dialog [title="Copy reference"], dialog [title="复制原件引用"]').click()
        copied = page.evaluate("window.copied")
        pointer = "/orders" if task == "stock" else "/notifications"
        require(copied.get("pointer") == pointer and copied["run_id"] == node["run_id"], "contract pointer")
        raw = (guide / copied["path"]).read_bytes()
        require(sha256(raw).hexdigest() == copied["sha256"] and json.loads(raw)[pointer[1:]] == expected,
                "contract field in original")
        page.keyboard.press("Escape")
        results.append([task, number, width])
    return dict(counts=results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("demo", type=Path)
    parser.add_argument("--bind-rows", action="store_true", help="Inspect the row count version of the example")
    args = parser.parse_args()
    root = args.demo.resolve(strict=True)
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
        if args.bind_rows:
            report = inspect_counts(page, root / "guide")
        else:
            report = inspect(page, root / "guide")
            report["layout_only"] = inspect_long_list(page, root / "guide")
            report["motion"] = inspect_motion(page, root / "guide")
        browser.close()
    require(not errors and not requests, (errors, requests))
    require(snapshot(root) == before, "originals changed")
    print(json.dumps(dict(report, unchanged_files=len(before), javascript_errors=errors, network_requests=requests)))


if __name__ == "__main__":
    main()
