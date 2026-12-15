"""Open the trusted MCP resource from the order demo in a local test host. No Codex account required."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path

from playwright.sync_api import sync_playwright

HOST = """<!doctype html><meta charset=utf-8>
<style>*{margin:0;border:0}iframe{display:block;width:100%;height:100vh}</style>
<iframe sandbox="allow-scripts"></iframe>
<script>
const messages=[];
const panel=document.querySelector("iframe");
window.addEventListener("message",e=>{
  if(e.source!==panel.contentWindow)return;
  messages.push(e.data);
  if(e.data.method==="ui/initialize"){
    e.source.postMessage({jsonrpc:"2.0",id:e.data.id,result:{
      protocolVersion:"2026-01-26",hostInfo:{name:"offline-test",version:"1.0.0"},
      hostCapabilities:{}, hostContext:{displayMode:"inline",availableDisplayModes:window.modes}
    }},"*");
  }
});
</script>"""


def require(value, label):
    if not value:
        raise ValueError(label)


def inspect(browser, html, width, fullscreen, pictures):
    page = browser.new_page(viewport=dict(width=width, height=800), reduced_motion="reduce",
                            color_scheme="dark", service_workers="block")
    page.set_default_timeout(6000)
    errors, requests = [], []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
    page.on("request", lambda r: requests.append(r.url) if r.url.startswith(("http:", "https:", "file:")) else None)
    page.context.set_offline(True)
    page.set_content(HOST)
    modes = ["inline", "fullscreen"] if fullscreen else ["inline"]
    page.evaluate("([html,modes])=>{window.modes=modes;panel.srcdoc=html}", [html, modes])
    page.wait_for_function("messages.some(x=>x.method==='ui/notifications/initialized')")
    frame = page.frame_locator("iframe")
    find = frame.locator
    require(find(".open-dossier").inner_text() == "验迹", "single opt-in entry")
    require(find(".tabs").count() == 0, "no auto-open")
    require(not page.evaluate("messages.some(x=>x.method==='ui/request-display-mode')"), "no automatic enlargement")
    if pictures:
        page.screenshot(path=pictures / f"entry-{width}.png", clip=dict(x=0, y=0, width=width, height=100))
    find(".open-dossier").click()
    find('main[data-node="project"][data-component="dossier"]').wait_for()
    require(find(".tabs .tab:visible").count() == 18, "all navigation links")
    if pictures:
        page.screenshot(path=pictures / f"open-{width}.png")
    require(find(".back-action").is_disabled(), "no embedded history on entry")
    host_history = page.evaluate("history.length")
    find(".all-tabs").click()
    find(".hide-tabs").click()
    for key in ("dossier", "checker", "channels"):
        find(f'.tab-option[data-sort="{key}"] input').click()
    find('[data-filter="shown"]').click()
    require(find(".tab-moves").count() == 0, "no move buttons")
    source = find('.tab-option[data-sort="channels"] strong')
    destination = find('.tab-option[data-sort="checker"] strong')
    source.hover()
    page.mouse.down()
    box = destination.bounding_box()
    page.mouse.move(box["x"] + box["width"]/2, box["y"] + box["height"]/2, steps=8)
    page.mouse.up()
    require(find(".tabs .tab").evaluate_all("rows=>rows.map(r=>r.dataset.tab)") ==
            ["dossier", "channels", "checker"], "immediate order in sandbox")
    require(find(".tabs .tab").count() == 3, "ephemeral toolbar when storage is unavailable")
    if pictures:
        page.screenshot(path=pictures / f"preferences-{width}.png")
    page.keyboard.press("Escape")
    find('[data-tab="channels"]').click(button="right")
    find(".hide-tab").click()
    require(find(".tabs .tab").count() == 2, "isolated tab removal")
    find(".all-tabs").click()
    require(find(".topic-entry").count() == 18, "independent full list")
    require(not find('.tab-option[data-sort="channels"] input').is_checked(), "right-click unchecks")
    find('.topic-entry[title="检查器"]').click()
    find(".field-select").select_option("/facts/orders")
    find('button[data-use^="attempt/stock/"]').first.click()
    find(".back-action").click()
    require(find(".field-select").input_value() == "/facts/orders", "local back preserves filter")
    find(".back-action").click()
    require(find(".back-action").is_disabled(), "stop at the start of the dossier")
    require(page.evaluate("history.length") == host_history, "no host navigation")
    find(".all-tabs").click()
    find(".reset-tabs").click()
    page.keyboard.press("Escape")
    if width < 680:
        find(".toggle-rail").click()
    panel = "dialog " if width < 680 else "#explorer "
    task = find(panel + '[data-run-group="task/confirm"]')
    require(task.get_attribute("aria-expanded") == "false", "multi-run task collapsed")
    require(find(panel + ".run-jump").count() == 3, "three single runs")
    task.click()
    require(find(panel + ".run-children .verdict").all_inner_texts() == ["FAIL", "PASS"], "two separate verdicts")
    require(find("main").get_attribute("data-node") == "project" and page.evaluate("history.length")==host_history,
            "opening the run group does not navigate")
    task.click()
    find(panel + ".runs-open").click()
    require(find(".run-directory .enter").count() == 5, "run directory")
    if width < 680:
        find(".toggle-rail").click()
    find(panel + '[data-run-folder="task/confirm"]').click()
    require(find(".run-directory .verdict").all_inner_texts() == ["FAIL", "PASS"], "open folder by name")
    require(find("#explorer .run-group-toggle").get_attribute("aria-expanded") == "false", "no inline disclosure")
    if width < 680:
        find(".toggle-rail").click()
    require(find(panel + ".rail-heading button").count() == 2 and
            not find(panel + ".rail-heading [aria-expanded]").count(), "headings only open directories")
    require(find(panel + ".run-list").is_visible() and find(panel + ".branch-list").is_visible(),
            "both sidebar lists remain visible")
    find(panel + ".tree-open").click()
    require(not find(".run-directory").count() and find("main").get_attribute("data-node") == "project",
            "dossier heading opens project")
    find(".back-action").click()
    require(find(".run-directory .enter").count() == 2, "return to task list")
    find(".back-action").click()
    require(find(".run-directory .enter").count() == 5, "return to project list")
    find(".back-action").click()
    require(find(".back-action").is_disabled() and page.evaluate("history.length") == host_history,
            "folder visits never leave the embedded dossier")
    if width >= 680:
        require(find(".run-list").is_visible() and find(".branch-list").is_visible() and
                find(".divider.runs").is_visible(), "both directories and the divider survived navigation")
    find('[data-tab="checker"]').click()
    find('button[data-use^="attempt/stock/"]').first.click()
    node = find("main").get_attribute("data-node")
    require(node.startswith("attempt/stock/"), node)
    require(find(".run-result .verdict").inner_text() == "PASS", "original verdict")
    require(find(".run-result .decision-link").inner_text() == "暂缓交付", "recorded hold")
    require(find('.data-table[aria-label="/orders"] tbody tr').count() == 2, "two rows retained")
    if pictures:
        page.screenshot(path=pictures / f"checker-{width}.png")
    require(find('.trace[data-operand="/facts/orders"] .stage-value').all_text_contents() == ["1"] * 6, "adopted value")
    find('.source-part button[title$=" /orders"]').click()
    orders = json.loads(find(".selected-value").inner_text())
    require(orders == [["A-410", 1], ["A-410", 2]], "raw orders")
    require(find("a[href]").count() == 0, "no live links in the embedded panel")
    if pictures:
        page.screenshot(path=pictures / f"orders-{width}.png")
    find('dialog [title="复制原件引用"]').click()
    ref = json.loads(find("dialog textarea.copybox").input_value())
    require(ref["node"] == node and ref["pointer"] == "/orders" and ref["file_id"], "record coordinates")
    require(len(ref["snapshot_sha256"]) == len(ref["sha256"]) == 64, "page and record digests")
    page.keyboard.press("Escape")
    find('[title="切换外观"]').click()
    find('[title="浅色"]').click()
    require(find("html").get_attribute("data-theme") == "light", "light theme in sandbox")
    find(".language").click()
    find('[data-tab="channels"]').click()
    require(find("main").get_attribute("data-node") == node, "scope after language and component change")
    require(find("html").evaluate("el=>el.scrollWidth<=el.clientWidth"), "overflow")
    if pictures:
        page.screenshot(path=pictures / f"light-{width}.png")
    messages = page.evaluate("messages")
    require(sum(m.get("method") == "ui/request-display-mode" for m in messages) == int(fullscreen), "display mode")
    require(all(m["method"] in {"ui/initialize", "ui/notifications/initialized", "ui/notifications/size-changed",
                                "ui/request-display-mode"} for m in messages), "unexpected host request")
    require("A-410" not in json.dumps(messages), "orders sent to host")
    page.evaluate("panel.contentWindow.postMessage({jsonrpc:'2.0',method:'ui/resource-teardown',id:84},'*')")
    page.wait_for_function("messages.some(x=>x.id===84 && x.result)")
    require(not errors and not requests, (errors, requests))
    page.close()
    return dict(width=width, fullscreen=fullscreen, records=len(orders), tabs=18,
                back="local", customization="session",
                lookup={k: ref[k] for k in ("node","file_id","sha256","pointer","snapshot_sha256")},
                messages=[m["method"] for m in messages], errors=errors, requests=requests)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("resource", type=Path)
    parser.add_argument("--screenshots", type=Path)
    args = parser.parse_args()
    if args.screenshots:
        args.screenshots.mkdir(parents=True, exist_ok=False)
    html = args.resource.read_bytes()
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        checks = [inspect(browser, html.decode("utf-8"), w, full, args.screenshots)
                  for w, full in [(700, True), (390, False), (1180, True)]]
        browser.close()
    print(json.dumps(dict(host="offline-test", resource_sha256=sha256(html).hexdigest(), checks=checks)))


if __name__ == "__main__":
    main()
