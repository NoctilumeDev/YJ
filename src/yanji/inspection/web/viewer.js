"use strict";
// The tree chooses the review scope. A component never changes the selected run.
function nodeJump(n, tab = state.tab, detail = "") {
    const name = locationName(n);
    const a = btn(name, "jump", () => go(n, tab), icon(treeIcon[n.kind], 16), span("wrap", name), n.kind === "attempt" ? verdict(n.source_verdict) : null, detail ? span("subtle", detail) : null, icon("chevron-right", 14));
    a.dataset.node = n.id;
    return a;
}
function folderRow(n, depth, redraw) {
    const kids = childNodesOf(n.id), all = members(n), target = nodesBy(all, "attempt");
    const expanded = kids.length && !folded.has(n.id);
    const group = n.kind === "module";
    const task = n.kind === "task";
    const problem = issueCount(all);
    const row = div("tree-item level-" + depth + (group ? " module" : ""));
    const lead = div("tree-lead");
    if (redraw && kids.length) {
        const text = (expanded ? t("收起", "Collapse") : t("展开", "Expand")) + " " + runName(n);
        const toggle = btn(text, "fold", () => {
            if (expanded)
                folded.add(n.id);
            else
                folded.delete(n.id);
            redraw(n.id);
        }, icon(expanded ? "chevron-down" : "chevron-right", 14));
        toggle.setAttribute("aria-expanded", String(!!expanded));
        toggle.dataset.fold = n.id;
        lead.append(toggle);
    }
    else
        lead.append(span("fold-space"));
    const label = state.runs ? locationName(n) : task ? (n.task_id || n.label) :
        n.kind === "delivery" ? runName(n) + " · " + publication(n) : runName(n);
    const name = n.kind === "delivery" ? locationName(nodeAt(n.parent)) + " / " + label : locationName(n);
    const extra = group ? count(kids.length, "个任务", "task") : task ? n.goal : n.run_id;
    const enter = btn(name, "enter tree-name", () => go(n, "dossier"), icon(group && expanded ? "folder-open" : treeIcon[n.kind], 17), span("node-text", span("node-label", label), group ? span("tree-caption", extra) : null));
    const stats = div("tree-stats");
    if (group)
        stats.append(span("subtle", count(target.length, "轮验收", "run")));
    else if (task) {
        if (!target.length)
            stats.append(span("muted", t("未见验收", "No run")));
        else if (target.length <= 3) {
            for (const a of target) {
                const v = verdict(a.source_verdict);
                v.title = runName(a) + " · " + a.run_id;
                if (stats.childElementCount)
                    stats.append(icon("arrow-right", 12));
                stats.append(v);
            }
        }
        else
            stats.append(span("subtle", count(target.length, "轮验收", "run")));
    }
    else if (n.kind === "attempt")
        stats.append(verdict(n.source_verdict));
    const detail = div("tree-attention");
    if (problem)
        detail.append(span("flag", icon("triangle-alert", 13), count(problem, "处待核实", "finding")));
    else if (task && !target.length)
        detail.append(span("muted", n.checks.length ? t("仅登记", "Registered") : unknown()));
    else if (target.some(a => a.source_verdict === "PENDING"))
        detail.append(span("subtle", t("证据未齐", "Incomplete")));
    else if (!group && target.length) {
        const text = target.some(r => !findOwned(r, "reconciliation.json")) ? t("未见完整对账", "Report missing") :
            review.channels_selected ? t("对账未列差异", "No listed differences") : t("未选入信道", "No handoffs selected");
        detail.append(span("muted", text));
    }
    const decision = div("tree-decision");
    if (task || n.kind === "attempt") {
        // Do not promote one round's decision to a multi-round task.
        if (target.length === 1) {
            const [run] = target, linked = decisions(run);
            for (const rec of linked) {
                const text = decisionName(rec.decision);
                const title = locationName(run) + " · " + text + t(" · 查决定原件", " · View decision record");
                decision.append(btn(title, "decision-text", () => preview(run, rec), text, icon("arrow-up-right", 12)));
            }
            if (!linked.length)
                decision.append(span("muted", t("未见决定", "No record")));
        }
        else if (target.length)
            decision.append(span("muted", t("按轮查看", "By run")));
    }
    const summary = [stats, detail, decision].map(cell => [...cell.children].map(x => x.textContent).join(" → ")).filter(Boolean);
    if (summary.length)
        enter.setAttribute("aria-description", summary.join(" · "));
    enter.dataset.node = n.id;
    enter.title = [name, n.action, extra].filter(Boolean).join("\n");
    row.append(lead, div("tree-cells", enter, stats, detail, decision, icon("chevron-right", 14)));
    return row;
}
for (const n of review.nodes)
    if (n.kind === "task")
        folded.add(n.id);
function directoryHead() {
    return div("tree-head", span("", t("名称", "Name")), span("", t("历史裁决", "Verdicts")), span("", t("核对情况", "Review")), span("decision-col", t("交付决定", "Decision")));
}
function runDirectory(n) {
    const rows = runGroups(n).flatMap(group => group.runs);
    const title = titleRow(t("轮次", "Runs"), locationName(n) + " · " + count(rows.length, "轮验收", "run"));
    const list = div("tree-rows");
    for (const row of rows)
        list.append(folderRow(row, 0));
    if (!rows.length)
        list.append(noData(t("当前范围未见验收记录", "No recorded runs here"), t("可在卷宗目录中查看任务和已登记的材料。", "Open Dossier to see the tasks and registered materials.")));
    return div("stack dossier run-directory", title, div("directory", directoryHead(), list), n.kind === "task" ? runValues(n) : null);
}
function directory(n) {
    const list = div("tree-rows");
    const folder = div("directory");
    const head = directoryHead();
    const actions = div("flex");
    const collapsible = region.filter(x => childNodesOf(x.id).length && x !== scope);
    head.firstElementChild.append(actions);
    folder.append(head, list);
    function draw(focusID) {
        actions.replaceChildren();
        if (collapsible.length) {
            const canExpand = collapsible.some(x => folded.has(x.id));
            actions.append(action(canExpand ? t("全部展开", "Expand all") : t("全部收起", "Collapse all"), () => {
                for (const x of collapsible)
                    if (canExpand)
                        folded.delete(x.id);
                    else
                        folded.add(x.id);
                draw();
                actions.querySelector("button")?.focus();
            }, canExpand ? "expand" : "shrink", "plain-action"));
        }
        list.replaceChildren();
        function add(row, depth) {
            list.append(folderRow(row, depth, draw));
            if (!folded.has(row.id))
                childNodesOf(row.id).forEach(child => add(child, depth + 1));
        }
        childNodesOf(n.id).forEach(row => add(row, 0));
        if (!list.childElementCount)
            list.append(noData(t("没有已登记的操作", "No runs on file"), t("未见验收、返工或交付记录。", "No acceptance, agent or delivery run was found.")));
        if (focusID)
            Array.from(list.querySelectorAll("[data-fold]")).find(x => x.dataset.fold === focusID)?.focus({ preventScroll: true });
    }
    draw();
    return folder;
}
function titleRow(title, below = "", ...buttons) {
    return div("title-row", div("title-copy", el("h1", "", title), below ? div("subtitle", below) : null), div("flex", ...buttons));
}
function scopeNumbers() {
    const mods = nodesBy(region, "module").length, tasks = nodesBy(region, "task").length, runs = nodesBy(region, "attempt").length;
    const info = [];
    if (scope.kind === "project")
        info.push(count(mods, "个模块", "module"));
    if (scope.kind !== "task")
        info.push(count(tasks, "个任务", "task"));
    info.push(count(runs, "轮验收", "run"));
    return info.join("   ·   ");
}
function concerns(list) {
    const box = div("concerns");
    for (const n of list) {
        const items = issues(n);
        if (!items.length)
            continue;
        const part = div("issue-group");
        if (n !== scope)
            part.append(nodeJump(n, "reconciliation"));
        for (const item of items)
            part.append(alertRow(n, item));
        box.append(part);
    }
    return box.childElementCount ? box : null;
}
// A row is only a shortcut to comparable original reports. Never pick the latest run
// or compare by position, display name, or an approximate JS number.
function comparableValues(runs) {
    if (runs.length < 2)
        return [];
    const groups = new Map();
    const numbers = new Set();
    for (const n of runs) {
        const seq = /^attempt-([0-9]{1,10})-/.exec(n.run_id || "");
        if (!seq || !n.contract_sha256 || n.coverage !== "declared")
            return [];
        const number = Number(seq[1]);
        if (numbers.has(number))
            return [];
        numbers.add(number);
        const tools = new Map(n.checks.map(c => [c.check_id, c]));
        if (tools.size !== n.checks.length)
            return [];
        for (const r of n.rules) {
            if (!r.pointer)
                continue;
            for (const side of ["left", "right"]) {
                const op = r[side], c = op.check_id && tools.get(op.check_id);
                if (!c || !c.version || !op.path || op.binding !== "linked" || op.adopted == null || op.validity !== true)
                    continue;
                const key = JSON.stringify([n.task_id, n.contract_sha256, r.id, r.statement, r.operator, side,
                    c.check_id, c.version_kind, c.version, c.configuration, op.path]);
                if (!groups.has(key))
                    groups.set(key, { path: op.path, statement: r.statement, rule: r.id + " · " + c.check_id, cells: new Map() });
                const cells = groups.get(key).cells;
                if (cells.has(number))
                    return [];
                cells.set(number, { value: op.adopted, pointer: r.pointer });
            }
        }
    }
    return [...groups.values()].filter(g => g.cells.size === runs.length && new Set([...g.cells.values()].map(c => c.value)).size > 1);
}
function runValues(task) {
    const runs = nodesBy(childNodesOf(task.id), "attempt");
    const groups = comparableValues(runs);
    if (!groups.length)
        return null;
    const reports = runs.map(n => ({ n, report: findOwned(n, "acceptance/acceptance-report.json"),
        seq: Number(n.run_id.split("-")[1]) })).sort((a, b) => a.seq - b.seq);
    if (reports.some(r => !r.report))
        return null;
    const panel = div("run-values");
    for (const group of groups) {
        const line = div("run-values-line", span("subtle", t("M 采用值", "Values used by M")), code(group.path));
        if (groups.length > 1)
            line.prepend(code(group.rule));
        for (const { n, seq, report } of reports) {
            const cell = group.cells.get(seq);
            const button = fileLink(n, report, runName(n) + " · " + cell.value, "mini-file run-value", cell.pointer);
            button.title = group.statement + "\n" + button.title;
            line.append(button);
        }
        panel.append(line);
    }
    if (groups.length === 1 && reports.length <= 3)
        return panel;
    return el("details", "meta-box", el("summary", "", icon("chevron-right", 14), t("查看各轮采用值的变化", "Compare changed values across runs")), panel);
}
function showScope(n) {
    const panel = div("stack dossier");
    const num = issueCount(region);
    if (!n.run_id) {
        const title = n === project ? review.project : n.label;
        const jumps = num ? [btn(t("查看核对提示", "Review findings"), "attention", () => go(scope, "reconciliation"), icon("triangle-alert", 15), t("对账与索引 · " + num + " 处待核实", "Review notes · " + num), icon("chevron-right", 14))] : [];
        panel.append(titleRow(title, scopeNumbers(), ...jumps));
        if (n.goal)
            panel.append(btn(n.goal, "goal", () => go(n, "contract"), icon("scroll-text", 16), span("wrap", n.goal), icon("chevron-right", 14)));
        if (n.kind === "task" && n.event_order === null)
            panel.append(hint(t("任务事件不足以确认先后顺序。以下按记录类型列出。", "The task events do not establish a full sequence. Entries are grouped by type.")));
        panel.append(directory(n));
        if (n.kind === "task") {
            const changes = runValues(n);
            if (changes)
                panel.append(changes);
        }
        if (n === project) {
            const note = t("先选卷宗，再沿上方组件核对这件事。也可以直接点组件，查全工程。", "Choose a folder to narrow the scope, or a component to review the entire project.");
            const tip = div("quiet-tip", icon("info", 15), div("", span("", note), span("muted", t("原判只覆盖合同与当时采用的证据。收发一致时，仍可抽查原件。", "Verdicts cover the agreed checks and evidence used. Even matching records can share an error."))));
            panel.append(tip);
        }
        if (n.kind === "task" && n.checks.length)
            panel.append(action(t("查当前合同登记的检查器", "View registered checkers"), () => go(n, "checker"), "scan-line", "plain-action"));
    }
    else {
        panel.append(titleRow(runName(n), n.goal || n.run_id));
        panel.append(executive(n));
        if (n.kind === "attempt") {
            const line = div("jump-links");
            for (const key of ["checker", "provider", "channels", "m"])
                line.append(btn(nameOf(key), "action", () => go(n, key), icon(labels[key]), nameOf(key)));
            panel.append(line);
            const orig = originalSet(n);
            if (orig)
                panel.append(div("block", groupHeading(t("本轮业务原件", "Run originals")), orig));
            const checks = ruleList(n, n.rules, "m");
            if (checks)
                panel.append(div("block", groupHeading(t("合同逐项核对", "Contract checks"), n.rules.length), checks));
        }
    }
    const issuesHere = concerns([n]);
    if (issuesHere)
        panel.insertBefore(issuesHere, n.run_id ? panel.children[1] : panel.children[2] || null);
    const records = material(n, "dossier", n.kind === "agent" || n.kind === "delivery");
    if (records)
        panel.append(records);
    return panel;
}
function componentItems(tab) {
    const list = div("component-list");
    const direct = region.filter(n => filesBy(n, tab).length > 0 || (tab === "delivery" && n.kind === "attempt")
        || (tab === "contract" && n.goal) || (tab === "channels" && n.handoffs.length));
    const openSet = direct.length === 1 ? new Set(direct) : new Set([scope]);
    const total = direct.reduce((sum, n) => sum + filesBy(n, tab).length, 0);
    if (scope.run_id) {
        const target = nodeAt(scope.parent);
        const context = filesBy(target, tab);
        const related = (tab === "agent" || tab === "ai" || tab === "harness") && childNodesOf(target.id)
            .some(n => n.kind === "agent" && filesBy(n, tab).length > 0);
        if (!filesBy(scope, tab).length && (context.length || related))
            list.append(div("context-link", hint(t("下面只列本次记录。另可查任务级材料，不能把它们当作本轮的执行证据。", "Only run records are shown here. Task-level records do not establish activity in this run.")), nodeJump(target, tab, t("查任务原件", "Task originals"))));
        list.append(componentContent(scope, tab));
        return list;
    }
    if (!direct.length) {
        if (tab === "channels")
            list.append(handoffs(scope));
        else
            list.append(noData(t("当前范围未见相关记录", "No related records in this scope"), t("可能未接入、未发生或未留证。仅凭缺失不能确定原因。", "The component may be disconnected, unused or unrecorded. Missing data cannot distinguish these cases.")));
    }
    else {
        list.append(groupHeading(t("相关记录", "Related records"), count(total, "处引用", "reference")));
        for (const n of direct) {
            const row = el("details", "node-entry");
            const title = el("summary", "", icon("chevron-right", 15), div("node-title", span("wrap", locationName(n)), n.run_id ? span("muted mono", n.run_id) :
                n.goal ? span("muted", n.goal) : null), n.kind === "attempt" ? verdict(n.source_verdict) : null, span("count", filesBy(n, tab).length));
            row.append(title);
            row.dataset.node = n.id;
            row.open = openSet.has(n);
            function populate() {
                if (!row.open || row.children.length > 1)
                    return;
                const body = div("node-content");
                if (n !== scope)
                    body.append(action(t("只看此范围", "Narrow to this scope"), () => go(n, tab), "arrow-right", "text-action"));
                body.append(componentContent(n, tab));
                row.append(body);
            }
            row.addEventListener("toggle", populate);
            populate();
            list.append(row);
        }
    }
    const absent = region.filter(n => n.kind === "task" && !direct.some(row => row.task_id === n.task_id));
    if (absent.length) {
        const text = t("未见相关记录的任务", "Tasks without related records");
        list.append(el("details", "material", el("summary", "", icon("chevron-right", 14), text, span("count", absent.length)), div("plain-list", absent.map(n => nodeJump(n, tab)))));
    }
    return list;
}
function componentPage(tab) {
    const c = components.get(tab);
    const inspecting = tab === "checker" && scope.kind === "attempt";
    const panel = div(inspecting ? "stack inspection" : "stack");
    if (inspecting) {
        panel.append(el("h1", "", scope.goal || c.label[lang]));
    }
    else {
        panel.append(titleRow(c.label[lang], scope.run_id ? locationName(scope) : scopeNumbers(), action(t("切换范围", "Change scope"), scopePicker, "list-tree", "plain-action")), div("question", icon(labels[tab], 18), div("", el("h3", "", c.question[lang]), hint(c.guide[lang]))));
    }
    const problems = concerns(region);
    if (problems) {
        if (tab === "reconciliation" || scope.run_id)
            panel.append(problems);
        else
            panel.append(btn(t("查看范围内的核对提示", "See findings in this scope"), "finding-strip", () => go(scope, "reconciliation"), icon("triangle-alert"), count(issueCount(region), "处待核实", "finding"), span("muted", t("当前范围的对账与索引", "Across the current scope")), icon("chevron-right", 14)));
    }
    else if (tab === "reconciliation") {
        panel.append(cue(t("所选材料未列出差异", "No listed differences"), review.channels_selected ? t("仍需留意共同遗漏和源头的错误。", "Shared omissions and source errors can still occur.") :
            t("本卷没有选入交接目录。", "No handoff directory was selected.")));
    }
    if (tab === "checker" && ["project", "module", "task"].includes(scope.kind)) {
        panel.append(checkerIndex());
        if (scope.kind === "task") {
            const raw = material(scope, "checker");
            if (raw)
                panel.append(raw);
        }
    }
    else {
        if (["ai", "sandbox", "harness"].includes(tab))
            panel.append(cue(t("独立取证情况未知", "Independent collection unknown"), t("以下仅列关联材料，无法据此确认厂商留证或云端权限隔离。", "These references alone cannot establish provider logging or cloud isolation.")));
        panel.append(componentItems(tab));
    }
    return panel;
}
function render(reset = false, place) {
    if (!currentVisit)
        startHere();
    else if (!reset)
        place = capturePlace();
    closeDialog();
    state = readState();
    scope = nodeAt(state.id);
    region = members(scope);
    document.documentElement.lang = lang === "zh" ? "zh-CN" : "en";
    document.title = t("验迹", "Yanji");
    document.body.classList.add("reader");
    refreshHeader();
    showExplorer(!!place);
    visits.get(currentVisit).route = state;
    main.replaceChildren(scopeBar(), returnRow());
    main.dataset.node = state.missing ? "" : scope.id;
    main.dataset.component = state.missing ? "" : state.tab;
    if (state.missing) {
        main.append(noData(t("找不到指定范围或版本", "Unknown scope or version"), t("此引用与当前卷宗不匹配。", "The reference does not match this dossier.")), action(t("回到全工程", "Project home"), () => go(project, "dossier")));
    }
    else if (state.tab === "dossier")
        main.append(state.runs ? runDirectory(scope) : showScope(scope));
    else
        main.append(componentPage(state.tab));
    const links = embedded ? div("foot", hint(originalHint())) : div("foot", span("", t("只读 · 所选原件", "Read-only · Selected originals")), span("stretch"), anchor("README.md", t("文字卷宗", "Text guide"), "", true), anchor("review.json", "review.json", "", true), anchor("index.json", "index.json", "", true));
    main.append(links);
    if (reset) {
        main.scrollTop = 0;
        main.focus({ preventScroll: true });
    }
    if (place)
        restorePlace(place);
}
document.addEventListener("keydown", e => {
    if (scope && !dialog.open && e.key === "/" && !e.ctrlKey && !e.altKey && !e.metaKey) {
        e.preventDefault();
        search();
    }
});
