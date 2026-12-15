"use strict";
function defaultTabs() { return { order: navOrder.slice(), hidden: [] }; }
function loadTabs() {
    try {
        const data = JSON.parse(localStorage.getItem("yanji.tabs.v1") || "null");
        if (Array.isArray(data?.order) && Array.isArray(data?.hidden)) {
            const valid = (key) => typeof key === "string" && components.has(key);
            return { order: [...new Set([...data.order.filter(valid), ...navOrder])],
                hidden: [...new Set(data.hidden.filter(valid))] };
        }
    }
    catch { /* No storage in a sandbox, or an unreadable preference. */ }
    return defaultTabs();
}
let tabSettings = loadTabs();
let refreshTopics;
dialog.addEventListener("close", () => { if (!dialog.open)
    refreshTopics = undefined; });
function toolbarKeys() {
    return tabSettings.order.filter(k => !tabSettings.hidden.includes(k));
}
function activeTool() {
    const tag = span("active-tool truncate");
    if (tabSettings.hidden.includes(state.tab))
        tag.textContent = nameOf(state.tab);
    return tag;
}
// Finish both projections before returning to the event loop. Storage is only
// a convenience for the next visit, never the transport between the two views.
function applyTabs(next, focusKey) {
    tabSettings = next;
    const { strip, resize } = componentStrip(focusKey);
    header.querySelector(".tab-strip").replaceWith(strip);
    // Size immediately, including the empty and all-fit cases. ResizeObserver
    // is for subsequent changes to available space, never a commit barrier.
    resize();
    main.querySelector(".active-tool")?.replaceWith(activeTool());
    if (dialog.open) {
        activeFocus = header.querySelector(".all-tabs");
        if (dialog.classList.contains("catalogue"))
            refreshTopics?.();
    }
    putPref("tabs.v1", JSON.stringify(next));
}
function setPinned(keys, show) {
    const hidden = new Set(tabSettings.hidden);
    for (const key of keys) {
        if (show)
            hidden.delete(key);
        else
            hidden.add(key);
    }
    applyTabs({ order: tabSettings.order, hidden: [...hidden] });
}
// Only permute the slots in the displayed subset. Derive their order at
// drop time so a filter can never delete, duplicate or move other entries.
function reorderTabs(keys, key, target, after, focusKey) {
    if (key === target)
        return;
    const slots = new Set(keys);
    const ordered = tabSettings.order.filter(k => slots.has(k));
    if (!ordered.includes(key) || !ordered.includes(target))
        return;
    ordered.splice(ordered.indexOf(key), 1);
    ordered.splice(ordered.indexOf(target) + Number(after), 0, key);
    let i = 0;
    const order = tabSettings.order.map(k => slots.has(k) ? ordered[i++] : k);
    applyTabs({ order, hidden: tabSettings.hidden }, focusKey);
}
function tabContext(key, tab, event) {
    const caption = t("从顶栏隐藏", "Hide from toolbar");
    const hide = btn(caption, "hide-tab", () => {
        setPinned([key], false);
        closeDialog();
    }, icon("x", 15), caption);
    const all = t("全部组件", "All components");
    showDialog(nameOf(key), [hide, btn(all, "menu-edit", topicList, icon("sliders-horizontal", 15), all)], "tab-context");
    const r = tab.getBoundingClientRect();
    const x = event.clientX || r.left, y = event.clientY || r.bottom;
    dialog.style.setProperty("--menu-x", Math.max(4, Math.min(innerWidth - dialog.offsetWidth - 6, x)) + "px");
    dialog.style.setProperty("--menu-y", Math.max(4, Math.min(innerHeight - dialog.offsetHeight - 6, y)) + "px");
    hide.focus();
}
// Pointer capture keeps a drag local. Never put dossier data on the system drag
// clipboard. A click, scroll, Escape or cancelled gesture must not change tabs.
function sortable(list, grid, drop, scrollTab) {
    const rowOf = (target) => target instanceof Element ?
        target.closest("[data-sort]") : null;
    list.addEventListener("pointerdown", e => {
        if (!e.isPrimary || e.button !== 0 || !(e.target instanceof Element))
            return;
        if (grid ? e.target.closest(".tab-pin") : e.pointerType === "touch")
            return;
        const row = rowOf(e.target), key = row?.dataset.sort;
        if (!row || !key)
            return;
        let dragging = false, cancelled = false, after = false, target, turn = 0;
        const pointer = e.pointerId, initial = tabSettings;
        // Capture on the actual button so a press without a drag still opens it.
        // Touch scrolling stays native on labels. Touch users can drag the grip in any direction.
        const handle = e.target.closest(".topic-entry") || row;
        let preview;
        const scroll = list;
        const removeMarker = () => target?.classList.remove("before-drop", "after-drop");
        function move(ev) {
            if (ev.pointerId !== pointer || cancelled)
                return;
            const dx = ev.clientX - e.clientX, dy = ev.clientY - e.clientY;
            if (!dragging && (grid ? Math.hypot(dx, dy) : Math.abs(dx)) < 5)
                return;
            if (!dragging) {
                dragging = true;
                row.classList.add("moving");
                if (grid) {
                    preview = div("drag-preview", icon(labels[key], 16), span("truncate", nameOf(key)));
                    preview.setAttribute("aria-hidden", "true");
                    dialog.append(preview);
                }
            }
            if (preview) {
                const area = dialog.getBoundingClientRect();
                const x = Math.min(ev.clientX + 12, area.right - preview.offsetWidth - 6);
                const y = Math.min(ev.clientY + 12, area.bottom - preview.offsetHeight - 6);
                preview.style.transform = `translate(${Math.max(area.left + 6, x)}px,${Math.max(area.top + 6, y)}px)`;
            }
            const r = scroll.getBoundingClientRect();
            const pos = grid ? ev.clientY : ev.clientX;
            const start = grid ? r.top : r.left, end = grid ? r.bottom : r.right;
            const outside = grid ? ev.clientX < r.left || ev.clientX > r.right : ev.clientY < r.top || ev.clientY > r.bottom;
            const dir = pos < start + 12 ? -1 : pos > end - 12 ? 1 : 0;
            clearTimeout(turn);
            removeMarker();
            target = undefined;
            if (outside || pos < start - 20 || pos > end + 20)
                return;
            if (dir && (grid ? scroll.scrollHeight > scroll.clientHeight : scroll.scrollWidth > scroll.clientWidth)) {
                turn = setTimeout(() => {
                    if (!row.isConnected) {
                        finish();
                        return;
                    }
                    if (grid)
                        scroll.scrollBy(0, dir * 21);
                    else
                        scrollTab?.(dir);
                    move(ev);
                }, grid ? 55 : 300);
            }
            let nearest = Infinity;
            for (const item of list.querySelectorAll("[data-sort]")) {
                const box = item.getBoundingClientRect();
                if (box.bottom <= r.top || box.top >= r.bottom || box.right <= r.left || box.left >= r.right)
                    continue;
                // Use both coordinates so a grip can cross columns in the catalogue.
                const x = Math.max(box.left - ev.clientX, 0, ev.clientX - box.right);
                const y = Math.max(box.top - ev.clientY, 0, ev.clientY - box.bottom);
                const distance = x * x + y * y;
                if (distance >= nearest)
                    continue;
                nearest = distance;
                target = item;
            }
            if (target && target !== row) {
                const box = target.getBoundingClientRect();
                const share = (ev.clientX - box.left) / box.width;
                // A card or the middle of a tab takes that slot in either direction.
                // The edges of a tab also allow explicit before/after insertion.
                after = grid || Math.abs(share - .5) <= .15 ?
                    !!(row.compareDocumentPosition(target) & Node.DOCUMENT_POSITION_FOLLOWING) : share > .5;
                target.classList.add(after ? "after-drop" : "before-drop");
            }
        }
        function finish(ev) {
            if (ev && ev.pointerId !== pointer)
                return;
            clearTimeout(turn);
            list.removeEventListener("pointermove", move);
            list.removeEventListener("pointerup", finish);
            list.removeEventListener("pointercancel", finish);
            list.removeEventListener("lostpointercapture", finish);
            document.removeEventListener("keydown", escape, true);
            if (handle.hasPointerCapture(pointer))
                handle.releasePointerCapture(pointer);
            preview?.remove();
            removeMarker();
            row.classList.remove("moving");
            if (!dragging)
                return;
            // Suppress only the click synthesized from this release. A checkbox,
            // keyboard activation or a different row can be used immediately.
            const block = (event) => {
                if (!event.detail || event instanceof PointerEvent && event.pointerId !== pointer)
                    return;
                event.preventDefault();
                event.stopImmediatePropagation();
            };
            handle.addEventListener("click", block, true);
            setTimeout(() => handle.removeEventListener("click", block, true), 0);
            if (!cancelled && ev?.type === "pointerup" && initial === tabSettings && row.isConnected && !row.hidden &&
                target && target !== row && !target.hidden)
                drop(key, target.dataset.sort, after);
        }
        function escape(ev) {
            if (ev.key === "Escape" && dragging) {
                ev.preventDefault();
                cancelled = true;
                preview?.remove();
                clearTimeout(turn);
                removeMarker();
                row.classList.remove("moving");
            }
        }
        handle.setPointerCapture(pointer);
        list.addEventListener("pointermove", move);
        list.addEventListener("pointerup", finish);
        list.addEventListener("pointercancel", finish);
        list.addEventListener("lostpointercapture", finish);
        document.addEventListener("keydown", escape, true);
    });
}
function topicList() {
    const title = t("全部组件", "All components");
    const reset = btn(t("恢复默认", "Reset"), "plain-action reset-tabs", () => {
        searchBox.value = "";
        filter = "all";
        grid.scrollTop = 0;
        applyTabs(defaultTabs());
    });
    const place = span("catalogue-scope truncate", locationName(scope));
    place.title = locationName(scope);
    const searchBox = el("input", "component-search");
    searchBox.type = "search";
    searchBox.placeholder = t("筛选组件", "Filter components");
    searchBox.setAttribute("aria-label", searchBox.placeholder);
    searchBox.autocomplete = "off";
    const filters = div("component-filters");
    filters.setAttribute("role", "group");
    filters.setAttribute("aria-label", t("按顶栏显示状态筛选", "Filter by toolbar visibility"));
    const captions = { all: t("全部", "All"), shown: t("已显示", "Shown"), hidden: t("已隐藏", "Hidden") };
    let filter = "all";
    const switches = Object.keys(captions).map(value => {
        const number = span("filter-count");
        const b = btn(captions[value], "filter-choice", () => {
            filter = value;
            filterResults();
        }, captions[value], number);
        b.dataset.filter = value;
        filters.append(b);
        return { value, b, number };
    });
    const grid = div("topic-list");
    const empty = div("topic-empty", t("没有匹配的组件", "No matching components"));
    empty.setAttribute("role", "status");
    const result = div("topic-results", grid, empty);
    const hintLine = span("sort-guide", t("勾选显示在顶栏，拖动排序，点名称打开。", "Check to show, drag to reorder, or select a name to open."));
    const show = btn(t("全选", "Select all"), "plain-action show-tabs", () => setPinned(matches(), true));
    const hide = btn(t("全不选", "Clear all"), "plain-action hide-tabs", () => setPinned(matches(), false));
    show.title = t("勾选筛选结果中的全部组件", "Show every match on the toolbar");
    hide.title = t("取消勾选筛选结果中的全部组件", "Hide every match from the toolbar");
    const controls = div("catalogue-controls", el("label", "catalogue-search", icon("search", 15), searchBox), filters);
    const tools = div("catalogue-actions", hintLine, show, hide);
    const entries = new Map();
    function matchingNames() {
        const query = searchBox.value.trim().toLowerCase();
        return tabSettings.order.filter(key => entries.get(key).words.includes(query));
    }
    function matches(keys = matchingNames()) {
        return keys.filter(key => filter === "all" || (filter === "hidden") === tabSettings.hidden.includes(key));
    }
    function refresh() {
        const keys = matchingNames(), selected = matches(keys);
        const hidden = keys.filter(key => tabSettings.hidden.includes(key)).length;
        const counts = { all: keys.length, shown: keys.length - hidden, hidden };
        for (const { value, b, number } of switches) {
            number.textContent = str(counts[value]);
            b.setAttribute("aria-pressed", String(value === filter));
        }
        show.disabled = !selected.some(k => tabSettings.hidden.includes(k));
        hide.disabled = !selected.some(k => !tabSettings.hidden.includes(k));
        empty.hidden = selected.length > 0;
        const top = grid.scrollTop;
        // Keep the actual controls for each id, including unchecked entries.
        // A filter changes visibility only. Reorder the nodes only when necessary.
        tabSettings.order.forEach((key, index) => {
            const { row, check } = entries.get(key);
            row.hidden = !selected.includes(key);
            check.checked = !tabSettings.hidden.includes(key);
            if (grid.children[index] !== row)
                grid.insertBefore(row, grid.children[index] || null);
        });
        grid.scrollTop = top;
    }
    function filterResults() {
        refresh();
        grid.scrollTop = 0;
    }
    function reorder(key, target, after) {
        reorderTabs(matches(), key, target, after);
        const entry = entries.get(key);
        entry.check.focus({ preventScroll: true });
        entry.row.scrollIntoView({ block: "nearest" });
    }
    function step(key, dir) {
        const keys = matches(), i = keys.indexOf(key);
        if (i >= 0 && keys[i + dir])
            reorder(key, keys[i + dir], dir > 0);
    }
    for (const key of navOrder) {
        const c = components.get(key), name = c.label[lang];
        const grip = span("tab-grip");
        grip.title = t("拖动排序", "Drag to reorder");
        // A fast release on this drag-only handle must not start a kinetic scroll
        // that consumes the next tap. Leave native touch scrolling on the label.
        grip.addEventListener("touchstart", e => e.preventDefault(), { passive: false });
        const check = el("input");
        check.type = "checkbox";
        check.setAttribute("aria-label", t("在顶栏显示", "Show on toolbar") + " · " + name);
        check.addEventListener("click", () => {
            const position = matches().indexOf(key);
            setPinned([key], check.checked);
            const shown = matches();
            if (!shown.includes(key)) {
                const next = entries.get(shown[Math.min(position, shown.length - 1)]);
                (next?.check || searchBox).focus({ preventScroll: true });
            }
        });
        const pin = el("label", "tab-pin", check);
        pin.title = t("在顶栏显示", "Show on toolbar") + " · " + name;
        const open = btn(name, "topic-entry", () => go(scope, key), icon(labels[key], 17), div("", el("strong", "", name), span("subtle", c.question[lang])));
        check.setAttribute("aria-keyshortcuts", "Alt+ArrowUp Alt+ArrowDown");
        const row = div("tab-option", grip, open, pin);
        if (key === state.tab) {
            open.setAttribute("aria-current", "page");
            row.classList.add("chosen");
        }
        row.dataset.sort = key;
        row.addEventListener("keydown", e => {
            if (e.altKey && (e.key === "ArrowUp" || e.key === "ArrowDown")) {
                e.preventDefault();
                step(key, e.key === "ArrowUp" ? -1 : 1);
            }
        });
        entries.set(key, { row, check, words: [key, c.label.zh, c.label.en].join(" ").toLowerCase() });
    }
    searchBox.addEventListener("input", filterResults);
    sortable(grid, true, reorder);
    refresh();
    showDialog(title, [controls, tools, result], "wide catalogue", [place, reset]);
    refreshTopics = refresh;
    if (!matchMedia("(pointer: coarse)").matches)
        searchBox.focus({ preventScroll: true });
}
