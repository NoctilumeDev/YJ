"use strict";
const visits = new Map();
const marker = "yanji-" + performance.timeOrigin;
let currentVisit = 0, nextVisit = 0;
// Traverse in document order, skipping closed subtrees. Opening a section can
// lazily create nested sections. Populate them before restoring their state.
function sectionStates(saved) {
    const result = [];
    function walk(root) {
        for (const child of root.children) {
            if (child instanceof HTMLDetailsElement) {
                const value = saved?.[result.length];
                if (value !== undefined && child.open !== value) {
                    child.open = value;
                    if (value)
                        child.dispatchEvent(new Event("toggle"));
                }
                result.push(child.open);
                if (!child.open)
                    continue;
            }
            if (child.childElementCount)
                walk(child);
        }
    }
    walk(main);
    return result;
}
function capturePlace() {
    return { folded: [...folded], branches: [...collapsedBranches], openRuns: [...openRunTasks],
        fields: Array.from(main.querySelectorAll(".field-select"), s => s.value),
        sections: sectionStates(), main: main.scrollTop,
        tree: explorer.querySelector(".branch-list")?.scrollTop || 0,
        runs: explorer.querySelector(".run-list")?.scrollTop || 0 };
}
function restorePlace(p) {
    main.querySelectorAll(".field-select").forEach((s, i) => {
        if (p.fields[i]) {
            s.value = p.fields[i];
            s.dispatchEvent(new Event("change"));
        }
    });
    sectionStates(p.sections);
    explorer.querySelector(".branch-list").scrollTop = p.tree;
    explorer.querySelector(".run-list").scrollTop = p.runs;
    main.scrollTop = p.main;
}
function rememberVisit() {
    const last = visits.get(currentVisit);
    if (last)
        last.place = capturePlace();
}
function registerVisit(fragment, previous) {
    const id = ++nextVisit;
    visits.set(id, { fragment, previous });
    // Bound retained display state even for a long-running embedded session.
    if (visits.size > 100)
        visits.delete(id - 100);
    return id;
}
function entryId() {
    return history.state?.[marker];
}
function startHere() {
    currentVisit = registerVisit(embedded ? "#" : location.hash || "#");
    if (!embedded) {
        try {
            history.replaceState({ [marker]: currentVisit }, "");
        }
        catch { /* restricted file reader */ }
    }
}
function moveTo(id) {
    const target = visits.get(id);
    currentVisit = id;
    if (embedded)
        appRoute = target.fragment;
    const p = target.place;
    if (p) {
        folded.clear();
        p.folded.forEach(key => folded.add(key));
        collapsedBranches.clear();
        p.branches.forEach(key => collapsedBranches.add(key));
        openRunTasks.clear();
        p.openRuns.forEach(key => openRunTasks.add(key));
    }
    render(true, p);
}
function visit(fragment, reset = false, runParent) {
    const here = visits.get(currentVisit);
    if (here.fragment === fragment) {
        if (reset) {
            resetLayout();
            render(true);
        }
        return;
    }
    rememberVisit();
    const id = registerVisit(fragment, currentVisit);
    if (runParent)
        visits.get(id).runParent = runParent;
    if (reset)
        resetLayout();
    if (!embedded) {
        try {
            history.pushState({ [marker]: id }, "", fragment);
        }
        catch {
            location.hash = fragment;
        }
    }
    moveTo(id);
}
function previousVisit() {
    const id = visits.get(currentVisit)?.previous;
    return id === undefined ? undefined : visits.get(id);
}
function backWithinDossier() {
    const target = previousVisit();
    if (!target)
        return;
    if (!embedded && entryId() === currentVisit) {
        history.back();
        return;
    }
    rememberVisit();
    if (!embedded)
        location.replace(target.fragment);
    moveTo(visits.get(currentVisit).previous);
}
function returnRow() {
    const prev = previousVisit()?.route;
    const title = prev?.missing ? t("无效引用", "Invalid reference") :
        prev ? [prev.runs ? t("轮次", "Runs") : nameOf(prev.tab), locationName(nodeAt(prev.id)), short(prev.version, 10), prev.check].filter(Boolean).join(" · ") : "";
    const label = t("返回", "Back");
    const b = btn(label, "back-action", backWithinDossier, icon("arrow-right", 15), label, title ? span("truncate", title) : null);
    b.disabled = !prev;
    b.title = prev ? label + " · " + title : t("本次查阅还没有上一页", "No previous view in this visit");
    return div("return-row", b, activeTool());
}
if (!embedded) {
    function onLocationChange() {
        const fragment = location.hash || "#", id = entryId();
        const here = visits.get(currentVisit);
        if (!here)
            return;
        const known = id !== undefined && visits.get(id)?.fragment === fragment;
        if (known ? id === currentVisit : here.fragment === fragment)
            return;
        rememberVisit();
        if (known)
            moveTo(id);
        else {
            // A pasted link is a fresh starting point, never a reason to navigate
            // to an unrelated browser history entry.
            startHere();
            render(true);
        }
    }
    window.addEventListener("popstate", onLocationChange);
    window.addEventListener("hashchange", onLocationChange);
}
