"use strict";
// Each record stays attached to its own scope. No dynamic HTML or preview code is evaluated.
function fileType(name) {
    const suffix = str(name).split(".").at(-1).toLowerCase();
    if (["sqlite", "sqlite3", "db", "duckdb"].includes(suffix))
        return "database";
    if (["json", "jsonl"].includes(suffix))
        return "file-json";
    if (["py", "c", "js", "rs", "sh"].includes(suffix))
        return "file-code-2";
    return "file-text";
}
function fileLabel(r) {
    if (!r.origin && r.name === "receipt.json") {
        if (r.roles?.host === "output" && r.roles.delivery === "context")
            return t("验收收据", "Acceptance receipt");
        if (r.roles?.delivery === "output")
            return t("导出清单", "Export manifest");
    }
    if (r.side)
        return r.side === "plan" ? t("交接清单", "Handoff plan") :
            (r.channel || "") + " · " + roleName(r.side);
    const byRole = {
        draft: t("需求与草案", "Request and draft"), confirmation: t("合同确认", "Confirmation"),
        check_permission: t("执行授权", "Execution permission"), repair_permission: t("返工授权", "Repair permission"),
        delivery_decision: t("交付决定", "Delivery decision")
    };
    const known = {
        "contract.json": t("本轮合同", "Run contract"), "selection.json": t("工具选择", "Tool selection"),
        "request.json": t("请求", "Request"), "receipt.json": t("收据", "Receipt"),
        "response.json": t("回复", "Reply"), "observations.json": t("观察值", "Observations"),
        "acceptance/acceptance-report.json": t("M 原判", "Original verdict"),
        "acceptance/sealed-acceptance-plan.json": t("封存的验收规则", "Sealed rules"),
        "result.json": t("接收的结果", "Received result"), "reconciliation.json": t("对账报告", "Reconciliation"),
        "received.json": t("交付端收到的裁决", "Verdict at delivery"), "outcome.json": t("交付回执", "Delivery receipt")
    };
    if (r.role && Object.hasOwn(byRole, r.role))
        return byRole[r.role];
    if (Object.hasOwn(known, r.name))
        return known[r.name];
    if (/^checks\/[^/]+\/response.json$/.test(r.name))
        return t("检查器回复", "Checker reply");
    if (/^checks\/[^/]+\/observation.json$/.test(r.name))
        return t("适配后的观察", "Adapted observation");
    if (/^checks\/[^/]+\/process\/process.json$/.test(r.name))
        return t("执行进程", "Process record");
    return r.name.split("/").at(-1);
}
function fileLink(n, r, label = "", cls = "mini-file", pointer = "") {
    const title = label || fileLabel(r);
    const b = btn(title, cls, () => preview(n, r, pointer), icon(fileType(r.name), 14), span("truncate", title));
    b.title = r.name + (pointer ? " #" + pointer : "");
    b.dataset.file = r.name;
    return b;
}
function fileRow(n, r, role = "") {
    const label = fileLabel(r);
    const path = review.files[r.file];
    const detail = label === r.name ? path.path : r.name;
    const btnRow = btn(label, "file-row", () => preview(n, r), icon(fileType(r.name), 17), div("name", span("wrap", label), span("muted mono", detail)), role ? span("role", roleName(role)) : null, code(short(path.sha256, 9)), icon("chevron-right", 13));
    btnRow.dataset.file = r.name;
    btnRow.title = path.path;
    return btnRow;
}
function sectionFiles(n, records, component = state.tab, initial = 8) {
    const list = div("file-list");
    let shown = 0;
    function more(size) {
        for (const rec of records.slice(shown, shown + size))
            list.append(fileRow(n, rec, component !== "dossier" ? rec.roles[component] : ""));
        shown += size;
        if (records.length > shown) {
            const left = records.length - shown;
            const label = t("再看 " + Math.min(50, left) + " 份，剩余 " + left, "Show " + Math.min(50, left) + " more of " + left);
            const button = btn(label, "more-line", () => { button.remove(); more(50); }, icon("chevron-down", 14), label);
            list.append(button);
        }
    }
    more(initial);
    return list;
}
function material(n, component = state.tab, open = false) {
    const records = filesBy(n, component);
    if (!records.length)
        return null;
    const box = el("details", "material");
    box.open = open;
    const summary = el("summary", "", icon("chevron-right", 15), icon("folder", 16), t("查阅原件", "Inspect originals"), span("count", records.length));
    box.append(summary);
    let loaded = false;
    function fill() {
        if (loaded || !box.open)
            return;
        loaded = true;
        const groups = new Map();
        if (component === "dossier") {
            for (const section of review.sections) {
                const refs = records.filter(r => r.section === section.id);
                if (refs.length)
                    groups.set(section.id + "  " + section[lang], refs);
            }
        }
        else {
            for (const key of ["input", "basis", "output", "original", "sent", "received", "available", "handoff",
                "process", "context", "unverified", "unmatched", "declaration", "snapshot"]) {
                const refs = records.filter(r => r.roles[component] === key);
                if (refs.length)
                    groups.set(roleName(key), refs);
            }
        }
        for (const [label, refs] of groups) {
            box.append(el("h4", "", label, span("count", refs.length)));
            const sources = refs.filter(r => !r.origin && r.name.startsWith("tool-sources/"));
            if (!sources.length) {
                box.append(sectionFiles(n, refs, component));
                continue;
            }
            const other = refs.filter(r => !r.name.startsWith("tool-sources/") || !!r.origin);
            if (other.length)
                box.append(sectionFiles(n, other, component));
            const sourceBox = el("details", "tool-files", el("summary", "", icon("chevron-right", 14), t("工具源码快照", "Tool source snapshot"), span("count", sources.length)));
            sourceBox.addEventListener("toggle", () => {
                if (sourceBox.open && sourceBox.childElementCount === 1)
                    sourceBox.append(sectionFiles(n, sources, component));
            });
            box.append(sourceBox);
        }
    }
    box.addEventListener("toggle", fill);
    fill();
    return box;
}
function fullValue(label, value) {
    const line = div("full-value", span("subtle", label), code(value || unknown()));
    if (value)
        line.append(tool("copy", t("复制", "Copy") + " " + label, () => copy(value)));
    return line;
}
function fileCitation(n, r, pointer) {
    const c = n.checks.find(c => r.check_id === c.check_id);
    const target = review.files[r.file];
    return citation(n, { check_id: r.check_id, checker_version: c?.version, transfer_id: r.transfer_id,
        channel: r.channel, side: r.side, role: r.role, file: r.name, file_id: r.file, path: target.path, sha256: target.sha256,
        pointer: pointer || r.pointer, field: r.field });
}
// Add whitespace around punctuation only. Never stringify the JS values of evidence numbers.
function readableJSON(text) {
    const raw = text.trim();
    if (!raw || raw.includes("\n") || !["[", "{"].includes(raw[0]))
        return null;
    try {
        JSON.parse(raw);
    }
    catch {
        return null;
    } // Syntax check only.
    let line = "", depth = 0, quoted = false, escaped = false;
    const lines = [];
    function flush() {
        if (line)
            lines.push("  ".repeat(depth) + line);
        line = "";
    }
    for (let i = 0; i < raw.length; i++) {
        const c = raw[i];
        if (quoted) {
            line += c;
            if (escaped)
                escaped = false;
            else if (c === "\\")
                escaped = true;
            else if (c === '"')
                quoted = false;
        }
        else if (c === '"') {
            quoted = true;
            line += c;
        }
        else if (c === "[" || c === "{") {
            line += c;
            if (raw[i + 1] === (c === "[" ? "]" : "}"))
                line += raw[++i];
            else {
                flush();
                depth++;
            }
        }
        else if (c === "]" || c === "}") {
            flush();
            depth--;
            line += c;
        }
        else if (c === ",") {
            line += c;
            flush();
        }
        else if (c === ":")
            line += ": ";
        else if (c !== " " && c !== "\t" && c !== "\r")
            line += c;
        if (depth > 40 || lines.length > 3000)
            return null;
    }
    flush();
    return lines.length > 1 ? lines.join("\n") : null;
}
function preview(n, r, pointer = "", match = "") {
    const p = previews[r.file], target = review.files[r.file];
    const path = pointer || r.pointer || r.field;
    const actions = div("flex", action(t("复制原件引用", "Copy reference"), () => copy(fileCitation(n, r, pointer)), "copy"));
    if (!embedded && p.state !== "changed" && p.state !== "unavailable") {
        const raw = anchor(p.href, t("打开或下载原件", "Open or download original"), "action", true);
        raw.target = "_blank";
        raw.prepend(icon("download", 15));
        actions.append(raw);
    }
    const body = [div("scope-mini", icon(treeIcon[n.kind]), locationName(n)), actions];
    if (path)
        body.push(fullValue(t("字段", "Field"), path));
    const info = el("details", "meta-box", el("summary", "", icon("chevron-right", 14), t("原件路径与 SHA-256", "Path and SHA-256")), fullValue(t("路径", "Path"), target.path), fullValue("SHA-256", target.sha256));
    info.open = p.state !== "preview";
    if (target.source_mode)
        info.append(fullValue(t("归档时原件权限位（八进制）", "Source mode at collection (octal)"), target.source_mode));
    if (n.run_id)
        info.append(fullValue(t("操作编号", "Run ID"), n.run_id));
    if (r.check_id)
        info.append(meta(t("检查项", "Check"), r.check_id));
    if (embedded)
        info.append(hint(originalHint()));
    if (r.attachments?.length) {
        body.push(groupHeading(t("本条附件", "Attachments")), div("chips", r.attachments.map(a => fileLink(n, a))));
    }
    if (p.state === "preview") {
        const selected = path && p.fields && Object.hasOwn(p.fields, path) ? p.fields[path] : undefined;
        const absent = !!path && p.absent?.includes(path);
        if (selected !== undefined) {
            const at = el("pre", "source selected-value", selected);
            at.tabIndex = 0;
            body.push(groupHeading(t("定位到的值", "Value at this path")), at);
        }
        else if (absent) {
            const note = cue(t("原件中未找到这个字段", "Path absent from this record"), t("保存的 JSON 在这个位置没有值。若字段值为 null，这里会显示 null。", "No value was found at this path in the saved JSON. An explicit null would appear as null."), "warn");
            note.dataset.pathStatus = "absent";
            body.push(note);
        }
        else if (path && p.long_fields?.includes(path)) {
            body.push(hint(t("值较长，请在下方查阅全文。", "The value is long. Read it in the full text below.")));
        }
        else if (path) {
            body.push(hint(t("未能单独显示这个位置，请核对下方原文。", "This path has no separate preview. Check the original below.")));
        }
        if (p.text === "")
            body.push(hint(t("空文件 · 0 字节", "Empty file · 0 bytes")));
        if (p.arrays) {
            const list = div("array-counts");
            for (const arr of p.arrays)
                list.append(div("array-row", code(arr.path || t("根列表", "Root array")), span("array-num", count(arr.size, "项", "item"))));
            body.push(groupHeading(p.more_arrays ? t("前 8 个列表", "First 8 arrays") : t("列表条目数", "Array lengths")), list);
        }
        const json = r.name.toLowerCase().endsWith(".json");
        const formatted = json && !match && p.text && p.text.length > 120 ? readableJSON(p.text) : null;
        if (formatted) {
            const readable = el("pre", "formatted", formatted);
            readable.tabIndex = 0;
            const box = el("details", "meta-box json-layout", el("summary", "", icon("chevron-right", 14), t("分行阅读 · 仅调整空白", "Readable JSON · spacing only")), readable);
            box.open = selected === undefined;
            body.push(box);
        }
        const raw = el("pre", "source", p.text);
        // Keep the original spelling and digits when highlighting a text match.
        if (match && p.text) {
            const literal = match.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
            const hit = new RegExp(literal, "iu").exec(p.text);
            if (hit)
                raw.replaceChildren(p.text.slice(0, hit.index), el("mark", "", hit[0]), p.text.slice(hit.index + hit[0].length));
        }
        raw.tabIndex = 0;
        const full = el("details", "meta-box", el("summary", "", icon("chevron-right", 14), json ? t("JSON 原文", "Original JSON") : t("生成时的原文", "Text at generation")), hint(t("预览是生成索引时的副本。可用原件摘要核对现在的文件。", "Preview captured when indexing. Use the original hash to verify the file now.")), raw);
        full.open = !!match || (!formatted && selected === undefined);
        body.push(full);
    }
    else if (p.state === "changed" || p.state === "unavailable") {
        body.push(cue(t("原件待核实", "Check this original"), p.state === "changed" ?
            t("生成预览时文件摘要发生变化。请直接复核原件。", "The hash changed while building this preview. Check the original.") :
            t("无法可靠读取为完整文本。请按路径查原件。", "Could not read the full text reliably. Follow the path to check it."), "warn"));
    }
    else {
        body.push(cue(p.state === "large" ? t("未嵌入这份大文件", "Large file omitted from preview") :
            t("仅提供原件入口", "Original link only"), t("页面不执行附件。请用合适的只读工具核对原件。", "The page never executes attachments. Inspect the original with a read-only tool.")));
    }
    body.push(info);
    const shared = Object.entries(review.files).filter(([id, f]) => f.sha256 === target.sha256 && owners.has(id));
    const others = shared.flatMap(([id]) => owners.get(id) ?? []).filter(v => v.r !== r);
    if (others.length) {
        const d = el("details", "material", el("summary", "", icon("chevron-right", 14), t("相同摘要的引用", "References with this hash"), span("count", others.length)), hint(t("内容相同仍可能属于不同事件。", "Equal content can belong to different events.")));
        const showRows = () => {
            if (!d.open)
                return;
            d.removeEventListener("toggle", showRows);
            d.append(div("plain-list", others.map(item => btn(locationName(item.n), "jump", () => preview(item.n, item.r), span("wrap", locationName(item.n)), span("subtle", item.r.name), icon("chevron-right", 14)))));
        };
        d.addEventListener("toggle", showRows);
        body.push(d);
    }
    const drawer = showDialog(fileLabel(r), body, "drawer");
    if (match)
        drawer.querySelector("mark")?.scrollIntoView({ block: "nearest" });
}
function originalSet(n, checkId = null) {
    const files = n.records.filter(r => r.roles.provider === "original" && (checkId === null || r.check_id === checkId));
    if (!files.length)
        return null;
    const names = new Map();
    for (const r of files)
        names.set(fileLabel(r), (names.get(fileLabel(r)) || 0) + 1);
    return div("chips originals", files.map(r => {
        const label = fileLabel(r);
        const title = (names.get(label) || 0) > 1 ? r.name.replace(/^checks\//, "") : label;
        return fileLink(n, r, title);
    }));
}
function search() {
    if (state.missing)
        return;
    const input = el("input", "search-input");
    input.type = "search";
    input.autocomplete = "off";
    input.spellcheck = false;
    input.placeholder = t("查任务、状态、字段、原文或摘要", "Task, status, path, text or hash");
    input.setAttribute("aria-label", input.placeholder);
    const result = div("search-results"), note = hint("");
    note.classList.add("search-summary");
    const locate = div("scope-mini", icon("folder"), locationName(scope));
    const index = [], originals = new Map();
    const norm = (v) => str(v).toLowerCase();
    function append(n, r, title, subtitle, values, open, location = false) {
        index.push({ n, r, title, subtitle, open, location, text: [title, subtitle, ...values].map(norm).join(" ") });
    }
    for (const n of region) {
        const key = locationName(n);
        const summary = [n.execution_status, n.process_status, n.source_verdict, n.goal || n.run_id].filter(Boolean).join(" · ");
        append(n, null, key, summary, [n.run_id, n.action, n.contract_sha256, n.candidate_sha256, n.received_verdict,
            ...n.checks.flatMap(c => [c.check_id, c.version, c.configuration])], () => go(n), true);
        for (const item of issues(n)) {
            append(n, null, item.code + " · " + nameOf("reconciliation"), key, [item.transfer_id], () => go(n, "reconciliation"));
        }
        for (const rule of n.rules) {
            append(n, null, rule.statement, key + " · " + rule.id, [rule.left.path, rule.right.path, rule.status, rule.id], () => { go(n, "m"); setTimeout(() => focusRule(rule.id), 50); });
        }
        for (const r of n.records) {
            const ref = review.files[r.file], p = previews[r.file];
            const label = fileLabel(r), title = r.decision ? label + " · " + decisionName(r.decision) : label;
            const subtitle = key + " · " + r.name;
            const terms = [title, subtitle, ref.path, ref.sha256, r.channel, r.side, r.check_id, r.role, r.transfer_id, r.decision].map(norm).join(" ");
            index.push({ n, r, title, subtitle, text: terms, open: () => preview(n, r) });
            if (p?.state === "preview" && p.text && !originals.has(r.file))
                originals.set(r.file, norm(p.text));
            // Match a relative field in a finding, but always open the full original pointer.
            for (const pointer of [...Object.keys(p?.fields ?? {}), ...(p?.absent ?? []), ...(p?.long_fields ?? [])]) {
                const path = norm(pointer);
                index.push({ n, r, title: title + " · " + pointer + (p?.absent?.includes(pointer) ? t(" · 字段缺失", " · Missing field") : ""), subtitle, path, text: terms + " " + path,
                    open: () => preview(n, r, pointer) });
            }
        }
    }
    function filter() {
        const phrase = input.value.trim(), query = norm(phrase), parts = query.split(/\s+/);
        // A task ID can also be the name of a check in unrelated runs.
        const prefix = /^(\S+)\s+(.+)$/.exec(phrase);
        const tasks = [], statuses = [], other = [], matches = [];
        for (const row of index) {
            if (!query) {
                if (row.location)
                    other.push(row);
                continue;
            }
            // A filename alone should not repeat its file once per field.
            const path = row.path;
            if (path && !parts.some(word => path.includes(word)))
                continue;
            if (row.location && row.n.kind === "task" && norm(row.n.task_id) === query)
                tasks.push(row);
            else if (row.location && row.n.kind === "agent" && [norm(runName(row.n)), norm(row.n.action)].includes(query))
                statuses.push({ ...row, open: () => go(row.n, "dossier") });
            else if (row.location && [row.n.execution_status, row.n.process_status, row.n.source_verdict].some(value => norm(value) === query))
                statuses.push({ ...row, open: () => go(row.n, "dossier") });
            else if (parts.every(word => row.text.includes(word)))
                other.push(row);
            else if (row.r && !path) {
                const raw = originals.get(row.r.file);
                if (raw?.includes(query))
                    matches.push({ ...row, match: phrase });
                else if (prefix && norm(row.n.task_id) === norm(prefix[1]) && raw?.includes(norm(prefix[2])))
                    matches.push({ ...row, match: prefix[2] });
            }
        }
        const rows = tasks.concat(statuses, other);
        result.replaceChildren();
        function listing(hits, textOnly) {
            const list = div("plain-list");
            let shown = 0;
            function page() {
                const end = Math.min(shown + 60, hits.length);
                for (const item of hits.slice(shown, end)) {
                    const open = textOnly ? () => preview(item.n, item.r, "", item.match) : item.open;
                    list.append(btn(item.title, "search-hit", open, icon(item.r ? fileType(item.r.name) : treeIcon[item.n.kind]), div("", span("wrap", item.title), span("muted", item.subtitle)), icon("chevron-right", 13)));
                }
                shown = end;
                if (shown < hits.length) {
                    const left = hits.length - shown;
                    const label = t("继续查看，剩余 " + left + " 条", "Show more · " + left + " remaining");
                    const more = btn(label, "more-line", () => {
                        const last = more.previousElementSibling;
                        more.remove();
                        page();
                        last?.nextElementSibling?.focus({ preventScroll: true });
                    }, icon("chevron-down", 14), label);
                    list.append(more);
                }
            }
            page();
            return list;
        }
        function sharedFiles(hits) {
            const refs = hits.flatMap(h => h.r ? [h.r.file] : []);
            const total = new Set(refs).size;
            return refs.length > total ? t("（" + refs.length + " 处引用对应 " + total + " 份原件）", " (" + refs.length + " references to " + total + (total === 1 ? " file)" : " files)")) : "";
        }
        const additional = matches.length ? t(" · 另有 " + matches.length + " 条原文匹配", " · " + matches.length + " more in the original text") : "";
        note.textContent = query ? t("索引 " + rows.length + " 条", rows.length + (rows.length === 1 ? " index match" : " index matches")) +
            sharedFiles(rows) + additional : t("当前范围 · " + rows.length + " 个位置", "In this scope · " + rows.length + " locations");
        result.append(listing(rows, false));
        if (matches.length) {
            const extra = el("details", "material", el("summary", "", icon("chevron-right", 14), t("在已收录的原文中找到", "Found in preview text") + sharedFiles(matches), span("count", matches.length)), listing(matches, true));
            extra.open = !rows.length;
            result.append(extra);
        }
        if (!rows.length && !matches.length)
            result.append(noData(t("当前范围内没有匹配记录", "No match in this scope")));
    }
    input.addEventListener("input", filter);
    input.addEventListener("keydown", e => { if (e.key === "Enter")
        result.querySelector(".search-hit")?.click(); });
    filter();
    showDialog(t("查找卷宗", "Search dossier"), [locate, input, note, result,
        hint(t("可输入任务名和原文，中间留空格。只查当前范围的索引和内嵌原文。", "Type a task ID followed by a space and some text. Only this scope’s index and embedded text are searched."))], "wide");
    input.focus();
}
