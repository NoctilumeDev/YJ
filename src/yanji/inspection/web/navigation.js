"use strict";
// The task tree and the run list navigate the same scope as the component strip.
// Layout changes never select a run or discard a component.
const explorer = document.getElementById("explorer");
const compact = matchMedia("(max-width: 679px)");
const collapsedBranches = new Set();
const openRunTasks = new Set();
let collapsedRail = false;
let tabsObserver;
function brandMark() {
    const img = el("img", "brand-mark");
    img.alt = "";
    img.src = document.querySelector("link[rel=icon]").href;
    return img;
}
function home() {
    visit("#", true);
}
function resetLayout() {
    folded.clear();
    for (const n of review.nodes)
        if (n.kind === "task")
            folded.add(n.id);
    collapsedBranches.clear();
    openRunTasks.clear();
    collapsedRail = false;
    document.body.style.removeProperty("--rail-size");
    document.body.style.removeProperty("--runs-size");
}
function componentStrip(focusKey) {
    const tabs = el("nav", "tabs");
    tabs.setAttribute("aria-label", t("组件", "Components"));
    const boundaries = new Set(["intent", "ai", "provider", "channels", "authorization"]);
    const keys = toolbarKeys();
    const defaultOrder = keys.length === navOrder.length && keys.every((k, i) => k === navOrder[i]);
    const buttons = keys.map(key => {
        const tab = btn(nameOf(key), "tab", () => go(scope, key), span("truncate", nameOf(key)));
        tab.dataset.tab = key;
        if (defaultOrder && boundaries.has(key))
            tab.classList.add("start-group");
        tab.dataset.sort = key;
        tab.addEventListener("contextmenu", e => {
            e.preventDefault();
            tabContext(key, tab, e);
        });
        if (key === state.tab)
            tab.setAttribute("aria-current", "page");
        return tab;
    });
    const back = tool("chevron-left", t("前面的组件", "Earlier components"), () => step(-1));
    const next = tool("chevron-right", t("后面的组件", "More components"), () => step(1));
    const strip = div("tab-strip", back, tabs, next);
    if (!buttons.length)
        tabs.append(span("no-tabs truncate", t("未选择顶栏组件", "No pinned components")));
    // One continuous row, with a stop at each leading label until the last fits.
    // Reserve the unused right edge so neither end cuts a label at rest.
    const stops = [];
    const reduced = matchMedia("(prefers-reduced-motion: reduce)");
    let index = 0, frame = 0, settle = 0;
    function nearest(x) {
        return stops.reduce((best, s, i) => Math.abs(s.x - x) < Math.abs(stops[best].x - x) ? i : best, 0);
    }
    function draw(x) {
        const i = Math.max(0, stops.findLastIndex(s => s.x <= x));
        const a = stops[i], b = stops[i + 1];
        const trim = b ? a.trim + (b.trim - a.trim) * (x - a.x) / (b.x - a.x) : a.trim;
        tabs.style.marginRight = trim + "px";
        tabs.scrollLeft = x;
    }
    function stopMotion() {
        cancelAnimationFrame(frame);
        clearTimeout(settle);
        frame = 0;
    }
    function seek(to, ms) {
        stopMotion();
        if (!stops.length)
            return;
        index = Math.max(0, Math.min(stops.length - 1, to));
        back.disabled = index === 0;
        next.disabled = index === stops.length - 1;
        const from = tabs.scrollLeft, goal = stops[index].x, start = performance.now();
        if (!ms || reduced.matches || Math.abs(goal - from) < 1) {
            draw(goal);
            return;
        }
        function slide(now) {
            if (!strip.isConnected)
                return;
            const p = Math.max(0, Math.min(1, (now - start) / ms));
            draw(from + (goal - from) * p * p * (3 - 2 * p));
            frame = p < 1 ? requestAnimationFrame(slide) : 0;
        }
        frame = requestAnimationFrame(slide);
    }
    function step(dir) {
        // A second click during motion advances from the destination, not a half label.
        seek(index + dir, frame ? 215 : 320);
    }
    function arrow(button, dir) {
        button.setAttribute("aria-description", t("轻点移动一项，按住连续滑动", "Tap for one tab, hold to scroll"));
        let held = false;
        button.addEventListener("click", e => {
            if (held && e.detail)
                e.stopImmediatePropagation();
            held = false;
        }, true);
        button.addEventListener("pointerdown", e => {
            if (!e.isPrimary || e.button !== 0 || button.disabled)
                return;
            held = false;
            const id = e.pointerId;
            button.setPointerCapture(id);
            const delay = setTimeout(() => {
                if (!button.hasPointerCapture(id) || !strip.isConnected || button.disabled)
                    return;
                held = true;
                stopMotion();
                let x = tabs.scrollLeft, last = performance.now();
                const start = last, end = stops[stops.length - 1].x;
                function glide(now) {
                    if (!strip.isConnected || !button.hasPointerCapture(id))
                        return;
                    const dt = Math.max(0, now - last);
                    if (reduced.matches) {
                        if (dt >= 200) {
                            x = stops[nearest(x) + dir]?.x ?? x;
                            last = now;
                        }
                    }
                    else {
                        const speed = .22 + .20 * Math.min(1, Math.max(0, now - start) / 850);
                        x = Math.max(0, Math.min(end, x + dir * speed * Math.min(50, dt)));
                        last = now;
                    }
                    draw(x);
                    frame = (dir > 0 ? x < end : x > 0) ? requestAnimationFrame(glide) : 0;
                }
                if (reduced.matches)
                    x = stops[index + dir].x;
                frame = requestAnimationFrame(glide);
            }, 320);
            function release() {
                clearTimeout(delay);
                button.removeEventListener("lostpointercapture", release);
                window.removeEventListener("blur", release);
                if (held && strip.isConnected)
                    seek(nearest(tabs.scrollLeft), 135);
            }
            button.addEventListener("lostpointercapture", release);
            window.addEventListener("blur", release);
        });
    }
    arrow(back, -1);
    arrow(next, 1);
    let measured = -1;
    function resize() {
        if (!strip.isConnected)
            return;
        const width = strip.getBoundingClientRect().width;
        if (width === measured)
            return;
        measured = width;
        stopMotion();
        stops.length = 0;
        back.hidden = next.hidden = true;
        if (!buttons.length)
            return;
        const focused = buttons.find(b => b === document.activeElement || b.dataset.tab === focusKey);
        focusKey = undefined;
        tabs.style.marginRight = "";
        tabs.style.removeProperty("--tab-size");
        if (tabs.scrollWidth > tabs.clientWidth)
            back.hidden = next.hidden = false;
        const space = tabs.getBoundingClientRect().width;
        tabs.style.setProperty("--tab-size", space + "px");
        const edges = [0];
        for (const b of buttons)
            edges.push(edges[edges.length - 1] + b.getBoundingClientRect().width);
        for (let first = 0, last = 0; first < buttons.length; first++) {
            last = Math.max(last, first);
            while (last + 1 < buttons.length && edges[last + 2] - edges[first] <= space + .5)
                last++;
            stops.push({ x: edges[first], trim: Math.max(0, space - edges[last + 1] + edges[first]), last });
            if (last === buttons.length - 1)
                break;
        }
        const active = buttons.indexOf(focused || buttons.find(tab => tab.hasAttribute("aria-current")) || buttons[0]);
        seek(stops.findIndex(s => s.last >= active), 0);
        focused?.focus({ preventScroll: true });
    }
    // Native trackpad and touch scrolling can also stop between labels.
    tabs.addEventListener("scroll", () => {
        if (frame || !stops.length || Math.abs(tabs.scrollLeft - stops[index].x) < 1)
            return;
        clearTimeout(settle);
        settle = setTimeout(() => seek(nearest(tabs.scrollLeft), 135), 105);
    }, { passive: true });
    let lastWheel = -Infinity;
    tabs.addEventListener("wheel", e => {
        if (e.ctrlKey || e.shiftKey || e.deltaX || !e.deltaY || (e.deltaY < 0 ? back : next).disabled)
            return;
        e.preventDefault();
        if (e.timeStamp - lastWheel > 140)
            step(Math.sign(e.deltaY));
        lastWheel = e.timeStamp;
    }, { passive: false });
    tabs.addEventListener("focusin", e => {
        const i = buttons.findIndex(b => b === e.target);
        if (i < 0 || !stops.length)
            return;
        if (i < index)
            seek(i, 0);
        else if (i > stops[index].last)
            seek(stops.findIndex(s => s.last >= i), 0);
    });
    tabs.addEventListener("keydown", e => {
        const i = buttons.findIndex(b => b === e.target);
        if (i < 0 || e.altKey || e.ctrlKey || e.metaKey)
            return;
        const choices = { ArrowRight: buttons[i + 1], ArrowLeft: buttons[i - 1],
            Home: buttons[0], End: buttons[buttons.length - 1] };
        const target = choices[e.key];
        if (!target)
            return;
        e.preventDefault();
        target.focus({ preventScroll: true });
    });
    sortable(tabs, false, (key, target, after) => reorderTabs(keys, key, target, after, key), dir => seek(index + dir, 0));
    tabsObserver?.disconnect();
    tabsObserver = new ResizeObserver(resize);
    tabsObserver.observe(strip);
    tabs.append(...buttons);
    return { strip, resize };
}
function refreshHeader() {
    const brand = btn(t("验迹 · 工程首页", "Yanji · Project home"), "brand", home, brandMark(), span("", t("验迹", "Yanji")));
    const menu = btn(t("全部组件", "All components"), "all-tabs", topicList, icon("sliders-horizontal", 16), span("menu-label", t("全部组件", "All components")));
    menu.setAttribute("aria-haspopup", "dialog");
    menu.setAttribute("aria-controls", "overlay");
    const find = tool("search", t("查找卷宗  /", "Search  /"), search);
    find.disabled = state.missing;
    const actions = div("tools", menu, find, tool(mode === "system" ? "monitor" : mode === "light" ? "sun" : "moon", t("切换外观", "Change appearance"), chooseTheme));
    const toggle = tool("list-tree", t("卷宗导航", "Dossier navigation"), () => {
        if (compact.matches)
            return scopePicker();
        collapsedRail = !collapsedRail;
        syncRail();
    });
    toggle.classList.add("toggle-rail");
    const { strip, resize } = componentStrip();
    header.replaceChildren(div("brand-area", brand, toggle), strip, actions);
    syncRail();
    resize();
}
function syncRail() {
    const visible = !compact.matches && !collapsedRail;
    document.body.classList.toggle("with-rail", visible);
    explorer.hidden = !visible;
    const toggle = header.querySelector(".toggle-rail");
    if (!toggle)
        return;
    toggle.setAttribute("aria-expanded", String(visible));
    toggle.setAttribute("aria-controls", compact.matches ? "overlay" : "explorer");
    toggle.title = compact.matches ? t("选择查阅范围", "Select scope") :
        visible ? t("收起侧栏", "Collapse sidebar") : t("展开侧栏", "Show sidebar");
}
compact.addEventListener("change", () => {
    if (!state)
        return;
    if (dialog.open && dialog.classList.contains("explorer-dialog"))
        closeDialog();
    syncRail();
});
// Keep the current run in view when the host resizes an already open panel.
const trailObserver = new ResizeObserver(entries => {
    for (const { target } of entries)
        target.scrollLeft = target.scrollWidth;
});
function breadcrumb() {
    const bar = el("nav", "crumbs");
    bar.setAttribute("aria-label", t("当前范围", "Current scope"));
    const box = div("trail");
    for (const [idx, n] of lineage(scope).entries()) {
        if (idx)
            box.append(icon("chevron-right", 13));
        const item = btn(runName(n), "crumb" + (n === scope ? " at" : ""), () => go(n, state.tab, state.version), !idx ? icon("boxes", 15) : null, span("truncate", runName(n)));
        if (n === scope)
            item.setAttribute("aria-current", "page");
        item.title = locationName(n);
        box.append(item);
    }
    bar.append(box);
    trailObserver.disconnect();
    trailObserver.observe(box);
    return bar;
}
function scopeBar() {
    const swap = btn(t("English", "简体中文"), "language", () => { lang = lang === "zh" ? "en" : "zh"; render(false); }, t("EN", "中"));
    const snapshot = btn(t("只读快照", "Snapshot"), "snapshot", help, icon("clock-3", 14), span("", t("只读快照", "Snapshot")));
    snapshot.title = review.generated_at;
    const copyScope = btn(t("复制当前引用", "Copy current reference"), "copy-scope", () => copy(citation(scope, state.version ? { checker_version: state.version } : {})), icon("copy", 15), span("", t("复制引用", "Copy reference")));
    copyScope.disabled = state.missing;
    return div("scope-bar", breadcrumb(), div("tools", snapshot, copyScope, swap, tool("circle-help", t("如何查卷宗", "Reading this dossier"), help)));
}
// In both layouts a chevron only discloses children. Its sibling opens a folder.
function setDisclosure(toggle, open, label) {
    const caption = (open ? t("收起", "Collapse") : t("展开", "Expand")) + " " + label;
    toggle.setAttribute("aria-expanded", String(open));
    toggle.setAttribute("aria-label", caption);
    toggle.title = caption;
}
// Headings navigate to the full list. Only child folders have disclosure controls.
function railHeading(key, where, ...extra) {
    const runs = key === "runs", label = runs ? t("轮次", "Runs") : t("卷宗目录", "Dossier");
    const open = btn(label, "rail-open " + key + "-open", () => openDirectory(where, runs), span("rail-title", label), ...extra);
    open.title = label + " · " + locationName(where);
    open.setAttribute("aria-description", open.title);
    if (runs && state.missing)
        open.disabled = true;
    if (!state.missing && state.tab === "dossier" && state.runs === runs && where === scope)
        open.setAttribute("aria-current", "page");
    return div("rail-heading", el("h2", "", open));
}
function revealSelection(root) {
    for (const item of root.querySelectorAll(".run-list [aria-current], .tree-link[aria-current]"))
        item.scrollIntoView({ block: "nearest" });
}
function runLink(n, showTask) {
    const label = span("run-label", showTask ? span("truncate", n.task_id) : null, showTask ? span("run-dot", "·") : null, span("run-number", runName(n)));
    const item = btn(locationName(n), "run-jump", () => go(n), label, verdict(n.source_verdict));
    item.setAttribute("aria-description", item.querySelector(".verdict")?.textContent || unknown());
    item.dataset.run = n.id;
    item.title = locationName(n) + " · " + n.run_id;
    if (n === scope)
        item.setAttribute("aria-current", "page");
    return item;
}
// Task IDs keep identically named runs in different folders separate.
function showRunGroup(toggle) {
    const id = toggle.dataset.runGroup;
    const list = toggle.parentElement.nextElementSibling;
    const open = openRunTasks.has(id);
    setDisclosure(toggle, open, locationName(nodeAt(id)));
    list.hidden = !open;
    if (!open)
        list.replaceChildren();
    else if (!list.childElementCount) {
        for (const n of nodesBy(childNodesOf(id), "attempt"))
            list.append(runLink(n, false));
    }
}
function runGroup(where, task, total, id) {
    const amount = count(total, "轮", "run");
    const toggle = btn(locationName(task) + " · " + amount, "run-group-toggle", () => {
        if (openRunTasks.has(task.id))
            openRunTasks.delete(task.id);
        else
            openRunTasks.add(task.id);
        for (const peer of document.querySelectorAll(".run-group-toggle")) {
            if (peer.dataset.runGroup === task.id)
                showRunGroup(peer);
        }
        (list.firstElementChild || toggle).scrollIntoView({ block: "nearest" });
    }, icon("chevron-right", 14));
    const open = btn(locationName(task) + " · " + amount, "run-group-open", () => openDirectory(task, true, where), span("truncate", task.task_id), span("run-count", amount));
    open.dataset.runFolder = task.id;
    if (state.runs && task === scope)
        open.setAttribute("aria-current", "page");
    toggle.dataset.runGroup = task.id;
    toggle.setAttribute("aria-controls", id);
    const list = div("run-children");
    list.id = id;
    list.setAttribute("role", "group");
    list.setAttribute("aria-label", locationName(task));
    const group = div("run-group", div("run-group-row", toggle, open), list);
    showRunGroup(toggle);
    return group;
}
function runGroups(where) {
    const tasks = where.kind === "task" ? [where] : nodesBy(members(where), "task");
    return tasks.map(owner => ({ owner, runs: nodesBy(childNodesOf(owner.id), "attempt") }));
}
function runList(picker = false) {
    // A folder opened from the run tree keeps its siblings in view. A direct
    // task or attempt link has no parent view and starts in that task.
    const parent = visits.get(currentVisit)?.runParent;
    const where = parent ? nodeAt(parent) : lineage(scope).find(n => n.kind === "task") || scope;
    const task = where.kind === "task" ? where : undefined;
    const groups = state.missing ? [] : runGroups(where);
    const total = groups.reduce((sum, g) => sum + g.runs.length, 0);
    const tag = task || parent ? span("truncate", runName(where)) : null;
    const list = div("run-list");
    list.id = picker ? "picker-runs" : "sidebar-runs";
    const heading = railHeading("runs", where, tag, span("muted", total));
    if (state.missing)
        list.append(hint(t("引用无效，请重新选取范围", "Invalid reference. Choose a scope.")));
    else if (!total)
        list.append(hint(t("当前范围未见验收记录", "No recorded runs here")));
    for (const { owner, runs } of groups) {
        // A task scope already lists its own runs directly.
        if (!task && runs.length > 1)
            list.append(runGroup(where, owner, runs.length, list.id + "-" + list.childElementCount));
        else
            for (const n of runs)
                list.append(runLink(n, !task));
    }
    return div("run-panel", heading, list);
}
function projectTree(picker = false) {
    const tree = div("branch-list");
    tree.id = picker ? "picker-tree" : "sidebar-tree";
    const selected = lineage(scope).find(n => n.kind === "task") || scope;
    const draw = () => {
        tree.replaceChildren();
        function add(n) {
            const branch = n.kind !== "task";
            const label = n === project ? review.project : n.label;
            const open = !collapsedBranches.has(n.id);
            const row = div("rail-row " + n.kind);
            if (branch) {
                const caption = (open ? t("收起", "Collapse") : t("展开", "Expand")) + " " + label;
                const toggle = btn(caption, "branch-toggle", () => {
                    if (open)
                        collapsedBranches.add(n.id);
                    else
                        collapsedBranches.delete(n.id);
                    draw();
                    if (picker)
                        explorer.querySelector(".branch-panel")?.replaceWith(projectTree());
                    Array.from(tree.querySelectorAll("[data-branch]")).find(b => b.dataset.branch === n.id)?.focus({ preventScroll: true });
                }, icon(open ? "chevron-down" : "chevron-right", 14));
                toggle.dataset.branch = n.id;
                toggle.setAttribute("aria-expanded", String(open));
                row.append(toggle);
            }
            const jump = btn(locationName(n), "tree-link", () => go(n), icon(branch ? (open ? "folder-open" : "folder") : "file-text", 15), span("truncate", label));
            jump.dataset.scope = n.id;
            if (n === selected && !state.missing)
                jump.setAttribute("aria-current", "true");
            row.append(jump);
            tree.append(row);
            if (branch && open)
                for (const child of childNodesOf(n.id))
                    add(child);
        }
        add(project);
    };
    draw();
    return div("branch-panel", railHeading("tree", project), tree);
}
function scopePicker() {
    const body = showDialog(t("选择查阅范围", "Select scope"), [runList(true), projectTree(true)], "explorer-dialog");
    revealSelection(body);
}
// Panel geometry is ephemeral and never enters the dossier route or citations.
function divider(axis) {
    const horizontal = axis === "runs";
    const handle = div("divider " + axis);
    const variable = horizontal ? "--runs-size" : "--rail-size";
    const bounds = () => horizontal ? [92, Math.max(92, explorer.clientHeight - 130)] : [180, Math.min(420, innerWidth - 420)];
    const measure = () => horizontal ? explorer.querySelector(".run-panel").clientHeight : explorer.offsetWidth;
    const change = (value) => {
        const [min, max] = bounds();
        document.body.style.setProperty(variable, Math.round(Math.max(min, Math.min(value, max))) + "px");
        update();
    };
    function update() {
        const [min, max] = bounds();
        handle.setAttribute("aria-valuemin", String(min));
        handle.setAttribute("aria-valuemax", String(max));
        handle.setAttribute("aria-valuenow", String(measure()));
    }
    handle.tabIndex = 0;
    handle.setAttribute("role", "separator");
    handle.setAttribute("aria-orientation", horizontal ? "horizontal" : "vertical");
    handle.setAttribute("aria-label", horizontal ? t("调整轮次高度", "Resize runs") : t("调整侧栏宽度", "Resize sidebar"));
    handle.title = t("拖动调整，双击复原", "Drag to resize, double-click to reset");
    let start = 0, size = 0;
    const point = (e) => horizontal ? e.clientY : e.clientX;
    handle.addEventListener("pointerdown", e => {
        if (e.button !== 0 || !e.isPrimary)
            return;
        start = point(e);
        size = measure();
        handle.setPointerCapture(e.pointerId);
        e.preventDefault();
    });
    handle.addEventListener("pointermove", e => {
        if (handle.hasPointerCapture(e.pointerId))
            change(size + point(e) - start);
    });
    handle.addEventListener("dblclick", () => { document.body.style.removeProperty(variable); update(); });
    handle.addEventListener("focus", update);
    handle.addEventListener("keydown", e => {
        const [min, max] = bounds();
        const delta = horizontal ? ["ArrowUp", "ArrowDown"] : ["ArrowLeft", "ArrowRight"];
        if (!delta.includes(e.key) && e.key !== "Home" && e.key !== "End")
            return;
        e.preventDefault();
        change(e.key === "Home" ? min : e.key === "End" ? max : measure() + (e.key === delta[0] ? -16 : 16));
    });
    requestAnimationFrame(() => { if (handle.isConnected)
        update(); });
    return handle;
}
function showExplorer(restoring = false) {
    // Preserve manual folds when opening an index or restoring a previous visit.
    if (!restoring && !state.runs) {
        for (const n of lineage(scope).slice(0, -1))
            collapsedBranches.delete(n.id);
    }
    const listScroll = explorer.querySelector(".run-list")?.scrollTop || 0;
    const treeScroll = explorer.querySelector(".branch-list")?.scrollTop || 0;
    explorer.setAttribute("aria-label", t("卷宗导航", "Dossier navigation"));
    explorer.replaceChildren(runList(), divider("runs"), projectTree(), divider("sidebar"));
    explorer.querySelector(".run-list").scrollTop = listScroll;
    explorer.querySelector(".branch-list").scrollTop = treeScroll;
    revealSelection(explorer);
}
