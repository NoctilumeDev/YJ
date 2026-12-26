"use strict";
// Offline reader. Only appearance and toolbar preferences persist.
const payload = document.getElementById("payload");
const data = JSON.parse(payload.textContent || "");
if (!Array.isArray(data?.review?.nodes) || !Array.isArray(data.review.components) || !data.previews)
    throw new Error("Invalid dossier snapshot");
const { review, previews } = data;
const embedded = document.body.hasAttribute("data-app");
let appRoute = "";
const originalHint = () => t("原件保存在本地卷宗。按路径和 SHA-256 复核。", "Check originals in the local dossier using the path and SHA-256.");
payload.remove();
const byId = new Map(review.nodes.map(n => [n.id, n]));
const components = new Map(review.components.map(c => [c.id, c]));
const children = new Map(review.nodes.map(n => [n.id, []]));
const owners = new Map();
function nodeAt(id) {
    const node = byId.get(id);
    if (!node)
        throw new Error("Unlinked scope: " + id);
    return node;
}
function childNodesOf(id) { return children.get(id) ?? []; }
const project = nodeAt("project");
const header = document.getElementById("header"), main = document.getElementById("main");
const dialog = document.querySelector("#overlay"), notice = document.getElementById("notice");
const scheme = matchMedia("(prefers-color-scheme: light)");
const defaultLang = document.documentElement.lang === "en" ? "en" : "zh";
let lang = defaultLang;
let mode = "dark";
let state, scope, region, activeFocus, timer;
const folded = new Set();
const labels = {
    dossier: "folder-tree", intent: "message-square", down: "file-text", contract: "scroll-text",
    ai: "cpu", agent: "bot", harness: "square-terminal", sandbox: "box", provider: "database",
    checker: "scan-line", adapter: "shuffle", m: "shield-check", channels: "arrow-left-right",
    reconciliation: "diff", up: "languages", authorization: "user-round", delivery: "package", host: "workflow",
};
const navOrder = ["dossier", ...Array.from(components.keys()).filter(k => k !== "dossier")];
const treeIcon = { project: "boxes", module: "folder", task: "file-text", agent: "bot",
    attempt: "file-check", delivery: "package-check" };
const t = (zh, en) => lang === "zh" ? zh : en;
const str = (x) => x == null ? "" : String(x);
const short = (s, w = 10) => str(s).slice(0, w);
const unknown = () => t("未知", "Unknown");
const issues = (n) => [...n.findings, ...n.notes];
const nameOf = (k) => components.get(k)?.label[lang] ?? k;
const count = (n, word, one, plural) => t(n + " " + word, n + " " + (n === 1 ? one : (plural || one + "s")));
const nodesBy = (list, kind) => list.filter(n => n.kind === kind);
const filesBy = (node, component) => node.records.filter(r => component === "dossier" || Object.hasOwn(r.roles, component));
const roleName = (k) => ({
    input: t("输入", "Input"), basis: t("依据", "Basis"), output: t("输出", "Output"),
    handoff: t("交接", "Handoff"), process: t("实际进程", "Process"), original: t("原件", "Original"),
    context: t("相关记录", "Context"), snapshot: t("版本快照", "Snapshot"), unmatched: t("归属待核实", "Unmatched"),
    sent: t("发出", "Sent"), received: t("收到", "Received"), available: t("可查阅", "Available"),
    unverified: t("待核实", "Unverified"), declaration: t("来源声明", "Declaration"),
}[k] || k);
for (const n of review.nodes) {
    if (n.parent)
        children.get(nodeAt(n.parent).id).push(n);
    for (const r of n.records) {
        if (!owners.has(r.file))
            owners.set(r.file, []);
        owners.get(r.file).push({ n, r });
    }
}
const taskEvents = new Map();
for (const n of review.nodes)
    if (n.kind === "task" && n.event_order?.length) {
        const rows = childNodesOf(n.id), ids = new Set(rows.map(child => child.id));
        const order = n.event_order;
        if (order.length !== ids.size || !order.every(e => ids.delete(e.node)))
            continue;
        for (const event of order)
            taskEvents.set(event.node, event);
        rows.sort((a, b) => taskEvents.get(a.id).sequence - taskEvents.get(b.id).sequence);
    }
function el(tag, cls = "", ...content) {
    const x = document.createElement(tag);
    if (cls)
        x.className = cls;
    for (const child of content.flat()) {
        if (child !== undefined && child !== null && child !== false)
            x.append(child instanceof Node ? child : str(child));
    }
    return x;
}
const div = (cls, ...children) => el("div", cls, ...children);
const span = (cls, ...children) => el("span", cls, ...children);
const code = (value) => el("code", "", value);
const hint = (...txt) => el("p", "hint", ...txt);
function icon(key, size = 16) {
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    const use = document.createElementNS(ns, "use");
    use.setAttribute("href", "#i-" + key);
    svg.setAttribute("width", str(size));
    svg.setAttribute("height", str(size));
    svg.setAttribute("aria-hidden", "true");
    svg.append(use);
    return svg;
}
function btn(label, cls, fn, ...contents) {
    const b = el("button", cls, ...(contents.length ? contents : [label]));
    b.type = "button";
    b.title = label;
    b.setAttribute("aria-label", label);
    b.addEventListener("click", fn);
    return b;
}
const tool = (key, label, fn) => btn(label, "icon-button", fn, icon(key, 17));
function anchor(href, label, cls, download = false) {
    const a = el("a", cls, label);
    a.href = href;
    if (download)
        a.setAttribute("download", "");
    a.rel = "noopener noreferrer";
    return a;
}
const badge = (text, cls = "") => span("badge " + cls, text);
function verdict(value = "") {
    const valid = ["PASS", "FAIL", "PENDING", "INCONCLUSIVE", "NOT_EVALUATED", "ERROR"].includes(value);
    const tone = value === "PASS" ? "good" : value === "FAIL" ? "bad" : valid ? "warn" : "quiet";
    return span("verdict " + tone, icon(tone === "good" ? "circle-check" : tone === "bad" ? "circle-x" : "circle-dashed", 14), valid ? value : unknown());
}
function lineage(n) {
    const list = [];
    for (let parent = n; parent; parent = byId.get(parent.parent))
        list.unshift(parent);
    return list;
}
function members(n) {
    return [n, ...childNodesOf(n.id).flatMap(members)];
}
function runName(n) {
    if (n.kind === "project")
        return t("全工程", "Project");
    if (!n.run_id)
        return n.label;
    const id = n.run_id;
    if (n.kind === "attempt") {
        const m = /^attempt-([0-9]{1,10})-/.exec(id);
        return m ? t("第 " + Number(m[1]) + " 轮", "Run " + Number(m[1])) : id;
    }
    if (n.kind !== "agent")
        return t("交付记录", "Delivery");
    // Agent responses request work. Only an acceptance run has a verdict.
    switch (n.action) {
        case "candidate": return t("Agent 请求验收", "Agent requested acceptance");
        case "ask": return t("Agent 提问", "Agent asked a question");
        case "blocked": return t("Agent 报告受阻", "Agent reported a blocker");
        default: return t("Agent 执行", "Agent run") + (n.action ? " · " + n.action : "");
    }
}
function locationName(n) {
    return n.kind === "project" ? review.project : lineage(n).slice(1).map(runName).join(" / ");
}
function issueCount(list) { return list.reduce((total, n) => total + issues(n).length, 0); }
function findOwned(n, name) { return n.records.find(r => !r.origin && r.name === name); }
function putPref(key, value) {
    try {
        localStorage.setItem("yanji." + key, value);
    }
    catch (_) { /* optional */ }
}
function appearance() {
    document.documentElement.dataset.theme = mode === "system" ? (scheme.matches ? "light" : "dark") : mode;
}
try {
    const pref = localStorage.getItem("yanji.appearance");
    if (pref && ["dark", "light", "system"].includes(pref))
        mode = pref;
}
catch (_) { /* file origins can disable persistent preferences */ }
scheme.addEventListener("change", appearance);
appearance();
function flash(message) {
    clearTimeout(timer);
    (dialog.open ? dialog : document.body).append(notice);
    notice.textContent = message;
    notice.classList.add("visible");
    timer = setTimeout(() => notice.classList.remove("visible"), 2400);
}
async function copy(text) {
    try {
        await navigator.clipboard.writeText(text);
        flash(t("已复制", "Copied"));
    }
    catch (_) {
        const box = el("textarea", "copybox");
        box.value = text;
        box.readOnly = true;
        showDialog(t("复制引用", "Copy reference"), [hint(t("浏览器不允许直接复制。请复制下方选中的文字。", "Copy the selected text below. The browser blocked automatic copying.")), box]);
        box.focus();
        box.select();
    }
}
function citation(n = scope, extra = {}) {
    const keys = ["task_id", "module", "run_id", "attempt_id", "contract_sha256", "candidate_sha256", "tools_sha256"];
    const context = Object.fromEntries(keys.filter(k => n[k] != null).map(k => [k, n[k]]));
    const filter = n === scope && state.check ? { check_id: state.check } : {};
    return JSON.stringify({ project: review.project, index: "review.json", generated_at: review.generated_at,
        review_sha256: data.review_sha256, snapshot_sha256: data.snapshot_sha256,
        component: state.tab, node: n.id, ...context, ...filter, ...extra }, null, 2);
}
function closeDialog() {
    if (dialog.open)
        dialog.close();
}
function showDialog(title, contents, type = "small", actions = []) {
    if (!dialog.open)
        activeFocus = document.activeElement;
    if (notice.parentElement === dialog)
        document.body.append(notice);
    const name = el("h2", "", title);
    name.id = "dialog-title";
    const head = div("dialog-head", name, ...actions, tool("x", t("关闭", "Close"), closeDialog));
    const body = div("dialog-body", ...contents);
    dialog.className = type;
    dialog.replaceChildren(head, body);
    if (!dialog.open)
        dialog.showModal();
    body.scrollTop = 0;
    return body;
}
dialog.addEventListener("click", e => {
    if (e.target !== dialog)
        return;
    const b = dialog.getBoundingClientRect();
    if (e.clientX < b.left || e.clientX > b.right || e.clientY < b.top || e.clientY > b.bottom)
        closeDialog();
});
dialog.addEventListener("close", () => {
    // A close event is queued. This same dialog may already show a new view.
    if (dialog.open)
        return;
    if (notice.parentElement === dialog)
        document.body.append(notice);
    dialog.replaceChildren();
    if (activeFocus instanceof HTMLElement && activeFocus.isConnected)
        activeFocus.focus({ preventScroll: true });
});
function readState() {
    const p = new URLSearchParams((embedded ? appRoute : location.hash).slice(1));
    const id = p.get("at") || "project", tab = p.get("view") || "dossier";
    const version = p.get("version") || "";
    const check = p.get("check") || "";
    const runs = p.get("list") === "runs";
    const ambiguous = ["at", "view", "version", "check", "list"].some(k => p.getAll(k).length > 1 || p.get(k) === "");
    const missing = ambiguous || !byId.has(id) || !components.has(tab) ||
        (p.has("list") && (!runs || tab !== "dossier" ||
            !!version || !!check || !["project", "module", "task"].includes(nodeAt(id).kind))) || (!!version &&
        (tab !== "checker" || !review.reverse.versions.some(row => row.sha256 === version))) || (!!check &&
        (tab !== "checker" || nodeAt(id).kind !== "attempt" || !nodeAt(id).checks.some(row => row.check_id === check && (!version || row.version === version))));
    return { id: byId.has(id) ? id : "project", tab: components.has(tab) ? tab : "dossier",
        version: (!missing && tab === "checker") ? version : "", check: missing ? "" : check, runs: !missing && runs, missing };
}
function go(n, tab = state.tab, version = "", check = "") {
    closeDialog();
    const params = new URLSearchParams();
    if (n !== project)
        params.set("at", n.id);
    if (tab !== "dossier")
        params.set("view", tab);
    if (version)
        params.set("version", version);
    if (check)
        params.set("check", check);
    visit(params.size ? "#" + params.toString() : "#");
}
// Runs is a list inside the dossier. It never creates a component or selects an attempt.
function openDirectory(n, runs, parent) {
    closeDialog();
    if (!state.missing && state.tab === "dossier" && state.runs === runs && n === scope) {
        main.scrollTop = 0;
        main.focus({ preventScroll: true });
        return;
    }
    if (!runs)
        return go(n, "dossier");
    const params = new URLSearchParams();
    if (n !== project)
        params.set("at", n.id);
    params.set("list", "runs");
    visit("#" + params.toString(), false, parent?.id);
}
function chooseTheme() {
    const choices = div("settings-list");
    for (const [value, key, label] of [["dark", "moon", t("深色", "Dark")], ["light", "sun", t("浅色", "Light")],
        ["system", "monitor", t("跟随系统", "System")]]) {
        choices.append(btn(label, "choice", () => {
            mode = value;
            putPref("appearance", mode);
            appearance();
            closeDialog();
            refreshHeader();
        }, icon(key), label, mode === value ? icon("check") : null));
    }
    showDialog(t("外观", "Appearance"), [choices]);
}
function help() {
    showDialog(t("如何查卷宗", "Reading this dossier"), [
        el("h3", "", t("从问题出发", "Start with a question")),
        hint(t("直接点组件，查全工程。先打开模块、任务或轮次，再点组件，就只查选中的范围。在左侧切换轮次，点左上角的验迹标志回到工程首页。每轮单列，不自动选择最新一轮。", "Choose a component to review this project. Open a folder or a run first to narrow the scope. Use the explorer to switch runs. Choose the Yanji logo to return home. No run is preselected.")),
        hint(t("点「轮次」查看当前范围的验收记录，点「卷宗目录」查看工程目录。点多轮任务的名称查看它的所有轮次。任务和文件夹旁的小箭头只展开或收起子项。「返回」回到上一页。轻点顶栏箭头移一项，按住连续滑动，松手对齐。点「全部组件」筛选和勾选。拖动组件或按 Alt + ↑ / ↓ 排序，点名称打开。顶栏也能拖动，右键可隐藏。", "Select Runs for the current scope or Dossier for the project directory. Select a multi-run task to see its runs. Arrows beside tasks and folders only expand or collapse their children. Back restores the previous view. Tap an arrow to move one tab or hold to scroll. In All components, filter and check items, drag or use Alt + ↑ / ↓ to reorder, and select a name to open it. You can also drag a tab or right-click to hide it.")),
        el("h3", "", t("从记录追到原件", "Follow records back to originals")),
        hint(t("检查器可能一开始就报错。对照实际输入、原始记录、发出和收到的值，最后看验迹采用了什么。点「复制引用」可把同一条证据交给 Agent。", "A checker can be wrong at the source. Compare its input, raw records and both ends of the handoff with the value used by Yanji. Copy a reference to share it with an agent.")),
        el("h3", "", t("这里能证明什么", "What this covers")),
        hint(t("这是所选记录的只读快照。没有记录的环节仍然未知。这里不能核实所有记录者的身份或云端权限，也不能授权或交付。", "This read-only snapshot covers selected records. Missing records leave questions open. It cannot authenticate all writers, verify cloud permissions or authorize delivery.")),
        div("metadata", t("生成时间", "Generated"), code(review.generated_at)),
        embedded ? hint(originalHint()) : div("flex", anchor("README.md", t("文字卷宗", "Text guide"), "action", true), anchor("review.json", t("组件索引", "Component index"), "action", true), anchor("index.json", t("完整目录", "Dossier index"), "action", true)),
    ]);
}
function handoffDetail(n, item, record) {
    if (item.scope !== "channels" || item.code !== "DIFFERENT" || record.origin !== "channels" ||
        !item.transfer_id || !item.changes?.length)
        return;
    const links = n.handoffs.filter(h => h.transfer_id === item.transfer_id && h.channel === record.channel &&
        h[h.recipient_side].includes(record.file));
    if (links.length !== 1)
        return;
    const h = links[0];
    const dest = h.recipient_side;
    if (h.sent.length !== 1 || h[dest].length !== 1 || h.sent[0] === h[dest][0] ||
        (item.recipient_side && dest !== item.recipient_side))
        return;
    const end = (side) => {
        const refs = n.records.filter(r => r.file === h[side][0] && r.side === side && r.origin === "channels" &&
            r.channel === h.channel && r.transfer_id === h.transfer_id);
        return refs.length === 1 ? refs[0] : undefined;
    };
    const sent = end("sent"), received = end(dest);
    if (!sent?.pointer || !received?.pointer || (item.original && item.original !== sent.name))
        return;
    const details = div("issue-detail", span("code-label", item.code), span("", t("两端保存的内容不同。", "The two ends recorded different content.")), code(h.transfer_id));
    const route = review.routes.find(r => r.channel === h.channel);
    const checker = h.channel === "checker_findings";
    const sender = checker ? t("检查器", "Checker") : route?.source ?? unknown();
    const recipient = checker ? t("验迹", "Yanji") : route?.recipient ?? unknown();
    let rows = 0;
    for (const change of item.changes) {
        if (checker && ["/message/recorded_at", "/message/sha256", "/value/recorded_at", "/value/sha256"].includes(change.field))
            continue;
        const left = sent.pointer + change.field, right = received.pointer + change.field;
        // Never borrow a value from another handoff or mask missing sides.
        const matches = (file, path, token) => token === undefined
            ? previews[file]?.absent?.includes(path)
            : previews[file]?.fields?.[path] === token;
        if (!change.field.startsWith("/") || !matches(sent.file, left, change.sent) ||
            !matches(received.file, right, change.received))
            return;
        const absent = t("字段缺失", "Field absent");
        details.append(span("mono", change.field), div("issue-pair", stage(n, sender + " · " + roleName("sent"), change.sent ?? absent, sent, left), stage(n, recipient + " · " + roleName(dest), change.received ?? absent, received, right)));
        rows++;
    }
    if (!rows)
        return;
    if (checker)
        details.append(span("subtle", t("这里比较检查器和验迹保存的字段值。实际业务结果请查本轮原件。", "These are the values saved by the checker and Yanji. Check the original records for the business outcome.")));
    function jump(tab, label) {
        if (n.id === scope.id && state.tab === tab)
            return null;
        return action(label, () => go(n, tab), "arrow-right", "text-action");
    }
    details.append(div("flex", jump("channels", t("查交接记录", "View handoff")), checker ? jump("adapter", t("看验迹采用的值", "View the values used")) : null, jump("provider", t("查业务原件", "View business records"))));
    return div("issue-line", icon("triangle-alert"), details);
}
function alertRow(n, item) {
    const f = recordForIssue(n, item);
    const detail = f && handoffDetail(n, item, f);
    if (detail)
        return detail;
    const where = [item.transfer_id, item.source, item.side ? roleName(item.side) : null,
        item.location, item.field, ...(item.fields || [])].filter(Boolean).join(" · ");
    const details = [div("issue-detail", span("code-label", item.code), span("", item[lang] || item.code), where ? span("mono", where) : null, item.file ? span("subtle mono", item.file) : null)];
    if (f)
        return btn(item[lang] || item.code, "issue-line clickable", () => preview(n, f), icon("triangle-alert"), ...details, icon("chevron-right", 14));
    return div("issue-line", icon("triangle-alert"), ...details);
}
function recordForIssue(n, item) {
    if (item.file_id)
        return n.records.find(r => r.file === item.file_id);
    const same = n.records.filter(r => r.name === item.file);
    return same.length === 1 ? same[0] : null;
}
function noData(first, second = "") {
    return div("empty", icon("inbox", 22), el("strong", "", first), second ? hint(second) : null);
}
function groupHeading(title, countLabel = "", ...extras) {
    return div("group-heading", el("h2", "", title), countLabel ? span("count", countLabel) : null, ...extras);
}
function action(label, fn, key = "arrow-right", cls = "action") {
    return btn(label, cls, fn, label, icon(key, 14));
}
function cue(title, body, kind = "info") {
    return div("cue " + kind, icon(kind === "warn" ? "triangle-alert" : "info", 16), div("", el("strong", "", title), body ? hint(body) : null));
}
function meta(label, value) {
    return div("meta", span("subtle", label), span("wrap", value ?? unknown()));
}
function hashValue(value) {
    if (!value)
        return span("subtle", unknown());
    const row = btn(t("复制完整 SHA-256", "Copy full SHA-256"), "hash", () => copy(value), code(short(value, 12)), icon("copy", 12));
    row.title = value;
    return row;
}
