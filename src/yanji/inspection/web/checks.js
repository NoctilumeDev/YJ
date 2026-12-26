"use strict";
// Keep version, process, response, evidence and each adopted operand visibly separate.
function executionName(c) {
    return {
        selection_only: t("已登记", "Registered"), recorded: t("有启动记录", "Launch recorded"),
        observation_only: t("内置观察", "Built-in observation"), unbound: t("启动待核实", "Launch unverified"),
        unobserved: t("未见启动记录", "No launch record")
    }[c.execution] || unknown();
}
function archiveName(c) {
    return {
        retained: t("原件在卷", "On file"), sources_retained: t("保留了源码快照", "Sources on file"),
        different: t("摘要不一致", "Digest differs"), absent: t("未找到原件", "Original missing"),
        unverified: t("未核实", "Unverified")
    }[c.archive || c.status || ""] || unknown();
}
function bindingName(value) {
    return value === "linked" ? t("证据对应", "Linked") :
        value === "unverified" ? t("引用待核实", "Unverified") : t("未确认采用", "Unresolved");
}
function opName(value) {
    return { eq: "=", ne: "≠", gt: ">", gte: "≥", lt: "<", lte: "≤", ge: "≥", le: "≤" }[value] || value;
}
const ruleText = (op) => Object.hasOwn(op, "literal") ? op.literal : op.check_id + " " + op.path;
function ruleEquation(r) {
    return div("equation", code(ruleText(r.left)), span("operator", opName(r.operator)), code(ruleText(r.right)));
}
function endpointRecords(n, cid) {
    return n.records.filter(r => r.origin === "channels" && r.channel === "checker_findings" && r.check_id === cid);
}
function sourceFor(n, c, path) {
    const fact = path.split("/")[2]?.replace(/~1/g, "/").replace(/~0/g, "~");
    const binding = c?.raw_checks?.find(r => r.fact === fact);
    if (!binding)
        return null;
    const rec = findOwned(n, binding.file);
    const fields = rec && previews[rec.file]?.fields, pointer = binding.pointer;
    const value = fields && pointer !== null && Object.hasOwn(fields, pointer) ? fields[pointer] : null;
    return { binding, rec, value };
}
function sourceState(status, method) {
    if (method === "array_length") {
        if (status === "match")
            return t("条数与回复一致", "Count matches reply");
        if (status === "different")
            return t("条数与回复不同", "Count differs from reply");
    }
    return {
        match: t("原件与回复一致", "Original matches reply"),
        different: t("原件与回复不同", "Original differs from reply"),
        missing_file: t("缺少指定附件", "Attachment missing"),
        missing_field: t("未找到指定字段", "Field missing"),
        missing_row: t("未找到这条记录", "Row missing"),
        missing_fact: t("回复缺少该值", "Reply value missing"),
        duplicate_row: t("编号重复，无法确定是哪一条", "Duplicate ID, row ambiguous"),
        expected_arrays: t("需要两个列表才能核对", "Expected two arrays"),
        expected_array: t("原件字段应为列表", "Expected an array in the original"),
        expected_count: t("回复应为非负整数", "Expected a nonnegative integer in the reply"),
        invalid_rows: t("原件中应有记录列表", "Expected an array of records"),
        unreadable: t("无法读取指定原件", "Original unreadable")
    }[status] || t("原件对应关系待核实", "Original link unverified");
}
function sourceGap(c, path) {
    const fact = path.split("/")[2]?.replace(/~1/g, "/").replace(/~0/g, "~");
    if (!c.source_requirements)
        return t("原件核对要求待核实。", "Original-comparison requirements are unverified.");
    return c.source_requirements.some(r => r.fact === fact) ?
        t("未见本字段的原件核对记录。", "No original-comparison record for this field.") :
        t("本字段未指定原件自动核对。", "No automatic original comparison for this field.");
}
function fieldCount(value) {
    if (!value || value[0] !== "[")
        return "";
    // Read only the length. Render the original token even for numbers JavaScript cannot represent.
    try {
        const items = JSON.parse(value);
        return Array.isArray(items) ? " · " + count(items.length, "项", "item") : "";
    }
    catch {
        return "";
    }
}
function ruleCitation(n, r, op, c) {
    return citation(n, { checker_version: c?.version, check_id: op.check_id, field: op.path, rule: r.id,
        verdict_pointer: r.pointer, evidence: c?.evidence, adopted_json: op.adopted, binding: op.binding,
        inspect_scope: { node: n.id, rule_id: r.id, review_sha256: data.review_sha256, snapshot_sha256: data.snapshot_sha256 } });
}
function stage(n, title, value, rec, pointer = "", valid = true) {
    const val = span("stage-value" + (value == null ? " missing" : ""), value == null ? unknown() : code(value));
    const content = [span("stage-title", title, rec ? icon("arrow-up-right", 12) : null), val];
    const cls = "stage" + (!valid ? " invalid" : "");
    if (!rec)
        return div(cls, ...content);
    const b = btn(title + " · " + (value ?? unknown()), cls + " linked", () => preview(n, rec, pointer), ...content);
    b.dataset.file = rec.name;
    return b;
}
function operandTrace(n, op, r) {
    if (!op.check_id || !op.path)
        return hint(unknown());
    const id = op.check_id, check = n.checks.find(c => c.check_id === id);
    const box = div("trace");
    box.dataset.operand = op.path;
    const observations = findOwned(n, "observations.json");
    const evidence = findOwned(n, check?.evidence);
    const channels = endpointRecords(n, id);
    const shown = channels.filter(rec => rec.values && Object.hasOwn(rec.values, op.path));
    const steps = div("steps");
    const raw = sourceFor(n, check, op.path);
    if (raw)
        steps.append(stage(n, t("原件整项", "Original fact"), raw.value, raw.rec, raw.binding.pointer ?? "", raw.binding.status === "match"));
    const planned = n.handoffs.some(h => h.channel === "checker_findings" && h.check_id === id);
    if (channels.length || planned) {
        for (const side of ["sent", "received"]) {
            const rows = channels.filter(rec => rec.side === side);
            if (!rows.length)
                steps.append(stage(n, roleName(side), null));
            for (const rec of rows)
                steps.append(stage(n, roleName(side), rec.values?.[op.path], rec, (rec.value_pointer ?? "/data/payload/message/data") + op.path));
        }
    }
    if (check?.adapter === "command") {
        const doc = findOwned(n, "checks/" + id + "/response.json");
        steps.append(stage(n, t("回复文件", "Reply"), op.reported, doc, check.reply === "linked" ? "/data" + op.path : check.reply === "local_only" ? op.path : ""));
    }
    steps.append(stage(n, t("适配后", "Observation"), op.observed, observations, "/" + id + op.path, op.validity !== false), stage(n, t("证据值", "Evidence"), op.evidence, evidence, op.path), stage(n, t("M 采用", "Used by M"), op.adopted, findOwned(n, "acceptance/acceptance-report.json"), r.pointer || "", op.binding === "linked"));
    const copyRule = () => copy(ruleCitation(n, r, op, check));
    const tools = div("trace-label", span("subtle", t("检查项 ", "Check "), code(id)), code(op.path), span("stretch"), span(op.binding === "linked" ? "muted" : "warning", bindingName(op.binding)), tool("copy", t("复制证据引用", "Copy evidence reference"), copyRule));
    box.append(tools, steps);
    const missing = evidence && previews[evidence.file]?.absent?.includes(op.path);
    if (op.validity === false || missing) {
        const note = div("trace-note");
        if (op.validity === false) {
            note.append(span("warning", t("观察记录把这个值标为无效。", "The observation marks this value invalid.")));
            if (observations && op.validity_pointer) {
                note.append(fileLink(n, observations, t("查有效标记", "Check validity"), "mini-file validity-link", op.validity_pointer));
            }
        }
        if (missing && evidence)
            note.append(fileLink(n, evidence, t("证据缺少 ", "Missing from evidence ") + op.path, "mini-file absent-link", op.path));
        box.append(note);
    }
    if (check?.reply === "unverified")
        box.append(el("p", "warning", t("无法把回复与这轮请求对应。", "Could not match the reply to this request.")));
    if (shown.length < channels.length)
        box.append(hint(t("部分交接无法与这个字段对应，请查两端原件。", "Some handoffs could not be linked to this field. Check the originals.")));
    return box;
}
function ruleCard(n, rule, component = state.tab) {
    const box = div("rule");
    box.dataset.rule = rule.id;
    box.tabIndex = -1;
    const copyRef = () => copy(citation(n, { rule: rule.id, pointer: rule.pointer,
        file: rule.pointer ? "acceptance/acceptance-report.json" : undefined }));
    const source = findOwned(n, "acceptance/acceptance-report.json");
    const caption = div("rule-head", el("h4", "", rule.statement), n.kind === "attempt" ? verdict(rule.status) : null, tool("copy", t("复制规则引用", "Copy rule reference"), copyRef));
    box.append(caption, ruleEquation(rule));
    if (n.kind === "attempt" && !["contract", "intent", "down"].includes(component)) {
        for (const op of [rule.left, rule.right])
            if (op.check_id)
                box.append(operandTrace(n, op, rule));
    }
    const end = div("rule-end", code(rule.id));
    if (source && rule.pointer)
        end.append(fileLink(n, source, t("查原判", "Verdict"), "mini-file", rule.pointer));
    const contract = findOwned(n, "contract.json");
    if (contract)
        end.append(fileLink(n, contract, t("本轮合同", "Contract")));
    box.append(end);
    return box;
}
function ruleList(n, rules = n.rules, component = state.tab) {
    if (!rules.length)
        return null;
    const list = div("rule-list");
    function fill(start) {
        const slice = rules.slice(start, start + 12);
        list.append(...slice.map(r => ruleCard(n, r, component)));
        if (start + 12 < rules.length) {
            const button = btn(t("更多规则", "More rules"), "more-line", () => {
                button.remove();
                fill(start + 12);
            }, t("更多规则", "More rules"), icon("chevron-down", 15));
            button.dataset.moreRules = n.id;
            list.append(button);
        }
    }
    fill(0);
    return list;
}
function focusRule(id) {
    let dest;
    while (!(dest = Array.from(main.querySelectorAll("[data-rule]")).find(r => r.dataset.rule === id))) {
        const next = main.querySelector("[data-more-rules]");
        if (!next)
            return;
        next.click();
    }
    const details = dest.closest("details");
    if (details)
        details.open = true;
    dest.scrollIntoView({ block: "center" });
    dest.focus({ preventScroll: true });
}
function authorship(kind, version) {
    const notes = project.records.filter(r => r.origin === "checker_note" && r.matched === true &&
        r.declaration?.version_kind === kind && r.declaration.version_sha256 === version);
    if (!notes.length)
        return hint(t("作者未知，未见对应版本的来源声明。", "Author unknown. No declaration for this version."));
    const box = div("author-notes");
    for (const r of notes) {
        const a = r.declaration;
        box.append(div("author-note", div("note-heading", icon("user-round", 14), span("subtle", t("声明的作者", "Declared author")), el("strong", "wrap", a.author), badge(t("未经独立核实", "Unverified")), fileLink(project, r, t("查声明", "Read note"))), el("p", "note-text", a.statement), span("muted", t("声明方 ", "Declared by ") + a.declared_by)));
    }
    if (notes.length > 1)
        box.append(hint(t("这版有多份声明，请逐份比对。", "Review the separate declarations for this version.")));
    return box;
}
function evidenceRules(n, checks) {
    const rows = checks.flatMap(c => (c.evidence_rules || []).map(rule => ({ id: c.check_id, rule })));
    if (!rows.length)
        return null;
    const original = findOwned(n, "acceptance/acceptance-report.json");
    const block = el("details", "evidence-rules");
    const flagged = rows.filter(x => x.rule.status !== "PASS").length;
    block.open = flagged > 0;
    block.append(el("summary", "", icon("chevron-right", 13), t("原判中的证据检查", "Evidence checks in the verdict"), span("count", rows.length), flagged ? badge(count(flagged, "项需查看", "to review", "to review"), "warn") : null));
    for (const { id, rule } of rows) {
        const title = {
            coverage: t("证据是否齐全", "Evidence coverage"),
            request_seal_digest: t("请求摘要是否一致", "Request digest"),
            collection_session_id: t("轮次编号是否一致", "Run identity")
        }[rule.field.split("/").at(-1)] || rule.field;
        const link = rule.pointer && original ? fileLink(n, original, t("查原判", "View rule"), "mini-file", rule.pointer) : null;
        const heading = div("flex", span("subtle", title), code(id), verdict(rule.status), span("stretch"), link);
        const values = div("admission-values", span("muted", t("记录值", "Recorded")), code(rule.observed ?? unknown()), span("muted", t("要求值", "Required")), code(rule.expected));
        const item = div("evidence-check", heading, values);
        item.dataset.admission = rule.rule_id;
        block.append(item);
    }
    return block;
}
// reviver.source preserves exact spelling (large integers, decimals, null and quoted
// strings). Engines without it keep the original link instead of rounding values.
function exactRows(raw, size) {
    if (!raw || !size)
        return null;
    let rows;
    try {
        rows = JSON.parse(raw, (_key, value, context) => typeof value === "object" && value !== null ? value : (context?.source ?? null));
        // undefined deletes array elements in a reviver. Keep a sentinel so every()
        // cannot silently skip unrenderable cells in older engines.
    }
    catch {
        return null;
    }
    if (!Array.isArray(rows) || rows.length !== size || !Array.isArray(rows[0]))
        return null;
    const width = rows[0].length;
    if (!width || width > 4 || !rows.every(row => Array.isArray(row) && row.length === width &&
        row.every(cell => typeof cell === "string" && cell.length <= 120)))
        return null;
    return rows;
}
function matrix(raw, size, name) {
    const rows = exactRows(raw, size);
    if (!rows)
        return null;
    const width = rows[0].length;
    const head = el("tr");
    for (let i = 0; i < width; i++) {
        const th = el("th", "", "[" + i + "]");
        th.scope = "col";
        head.append(th);
    }
    const body = el("tbody");
    for (const row of rows.slice(0, 6))
        body.append(el("tr", "", row.map(cell => el("td", "", cell))));
    const table = el("table", "data-table", el("thead", "", head), body);
    table.setAttribute("aria-label", name);
    return div("table-wrap", table, size > 6 ? hint(t("仅显示前 6 行", "First 6 rows only")) : null);
}
function ledgerTable(n, c) {
    const snapshots = c.ledger_snapshots;
    if (!snapshots || c.adapter !== "builtin" || c.domain !== "ledger" || n.kind !== "attempt")
        return null;
    const cases = [
        ["normal", t("正常转账", "Single transfer")],
        ["concurrent", t("并发转账", "Concurrent transfers")],
        ["lost_ack", t("回执丢失重试", "Retry after lost acknowledgement")],
        ["rollback", t("失败回滚", "Rollback")]
    ];
    const heading = el("tr", "", ...[t("场景", "Scenario"), "payer", "merchant"].map(label => el("th", "", label)));
    const body = el("tbody");
    for (const [scenario, label] of cases) {
        const name = snapshots[scenario];
        const rec = name === "checks/" + c.check_id + "/" + scenario + "/snapshot.json" ? findOwned(n, name) : undefined;
        const row = el("tr", "", el("th", "", rec ? fileLink(n, rec, label) : label));
        row.dataset.scenario = scenario;
        for (const account of ["payer", "merchant"]) {
            const cell = el("td");
            for (const phase of ["before", "after"]) {
                if (phase === "after")
                    cell.append(span("subtle", "→"));
                const ptr = "/" + phase + "/accounts/" + account;
                const value = rec && previews[rec.file]?.fields?.[ptr];
                if (rec && value !== undefined) {
                    const button = btn(label + " · " + ptr + " · " + value, "ledger-value", () => preview(n, rec, ptr), value);
                    button.dataset.file = rec.name;
                    cell.append(button);
                }
                else
                    cell.append(span("muted", unknown()));
            }
            row.append(cell);
        }
        body.append(row);
    }
    const table = el("table", "data-table ledger", el("thead", "", heading), body);
    const title = t("转账快照 · 开始 → 结束", "Transfer snapshots · Before → after");
    table.setAttribute("aria-label", title);
    return div("readback", div("raw-title", title), div("table-wrap", table));
}
function readbacks(n, c, files) {
    const groups = div("raw-groups");
    for (const row of c.raw) {
        const rec = findOwned(n, row.file);
        const p = rec && previews[rec.file];
        const retained = row.status === "retained" && p && p.state !== "changed" && p.state !== "unavailable";
        if (retained && rec && p.state === "preview" && p.arrays?.length) {
            const grids = div("raw-grids");
            for (const arr of p.arrays) {
                const name = arr.path || t("根列表", "Root array");
                const link = btn(fileLabel(rec) + " " + name, "array-row", () => preview(n, rec, arr.path), code(name), span("array-num", count(arr.size, "项", "item")), icon("arrow-up-right", 12));
                const raw = p.fields && Object.hasOwn(p.fields, arr.path) ? p.fields[arr.path] : undefined;
                grids.append(div("source-part", link, matrix(raw, arr.size, name)));
            }
            const title = div("raw-title", el("h2", "", t("原始读回", "Readback")), fileLink(n, rec), p.more_arrays ? span("muted", t("前 8 个列表", "First 8 arrays")) : null);
            groups.append(div("readback", title, grids));
        }
        else if (rec && retained) {
            files.append(fileLink(n, rec, fileType(rec.name) === "database" ? t("数据库原件", "Database original") : fileLabel(rec)));
        }
        else {
            files.append(div("raw-ref", rec ? fileLink(n, rec) : code(row.file), span("warning", row.status === "retained" ? t("原件待核实", "Check original") : archiveName(row))));
        }
    }
    return groups;
}
// Only link sources that the *selected* tool pack lists and the index binds to that task.
function packLinks(task, c, files) {
    const frozen = findOwned(task, c.frozen);
    if (!c.version || !frozen || !frozen.name.endsWith("/frozen.json"))
        return;
    const p = previews[frozen.file];
    if (p?.state !== "preview" || !p.text)
        return;
    let pack;
    try {
        pack = JSON.parse(p.text)?.pack;
    }
    catch {
        return;
    }
    if (pack?.sha256 !== c.version || !pack.files || typeof pack.files !== "object")
        return;
    const base = frozen.name.slice(0, -"frozen.json".length) + "pack/";
    const names = Object.keys(pack.files);
    for (const name of names) {
        const ref = findOwned(task, base + name);
        if (ref && review.files[ref.file].sha256 === pack.files[name])
            files.append(fileLink(task, ref, names.length === 1 ? t("检查器源码", "Checker source") : name));
    }
}
function comparedFields(n, c) {
    const rows = div("compared-fields");
    const reply = findOwned(n, "checks/" + c.check_id + "/response.json");
    const report = findOwned(n, "acceptance/acceptance-report.json");
    for (const rule of n.rules)
        for (const op of [rule.left, rule.right]) {
            if (op.check_id !== c.check_id || !op.path)
                continue;
            const path = op.path;
            const dest = c.reply === "linked" ? "/data" + path : c.reply === "local_only" ? path : "";
            const left = c.adapter === "command" ? op.reported : op.observed;
            const sent = c.adapter === "command" && reply ?
                btn(path + " · " + (left ?? unknown()), "field-value reply-row", () => preview(n, reply, dest), code(left ?? unknown()), icon("arrow-up-right", 12)) :
                code(left ?? unknown());
            const used = op.adopted ?? (op.validity === false && rule.pointer ? t("未进入证据", "Excluded from evidence") : unknown());
            const adopted = report && rule.pointer ?
                btn(rule.id + " · " + used, "field-value", () => preview(n, report, rule.pointer), code(used), icon("arrow-up-right", 12)) : code(used);
            const ref = btn(rule.statement, "field-path", () => focusRule(rule.id), code(path));
            const raw = sourceFor(n, c, path);
            const row = div("compared-row" + (raw ? " with-original" : ""));
            if (raw) {
                const { binding, rec, value } = raw;
                const host = findOwned(n, "observations.json");
                const label = sourceState(binding.status, binding.compare);
                const warning = binding.status === "match" ? "subtle" : "warning";
                const reason = binding.host_pointer && host ?
                    btn(label, "source-status " + warning, () => preview(n, host, binding.host_pointer), label, icon("arrow-up-right", 12)) :
                    span(warning, label);
                const how = binding.compare === "array_length" ? t("按行计数，重复行也计入", "Count every row, including duplicates") :
                    binding.compare === "multiset" ? t("忽略列表顺序，保留重复项", "Order ignored, duplicates counted") :
                        t("逐值核对", "Exact comparison");
                const tools = div("source-line", ref, span("source-method", how), span("stretch"), reason, tool("copy", t("复制本项引用", "Copy rule reference"), () => copy(ruleCitation(n, rule, op, c))));
                const v = value ?? (rec && binding.pointer !== null ? t("查原件", "Open original") : unknown());
                const size = binding.source_length === undefined ? fieldCount(value) : " · " + count(binding.source_length, "行", "row");
                row.append(tools, div("reading", span("subtle", (path.split("/").length > 3 ? t("原件整项", "Original fact") :
                    t("原件", "Original")) + size), rec ? btn(binding.file + " · " + (binding.pointer ?? ""), "field-value", () => preview(n, rec, binding.pointer ?? ""), code(v), icon("arrow-up-right", 12)) : code(v)));
            }
            row.append(div("reading", span("subtle", (c.adapter === "command" ?
                t("检查器回复文件", "Reply file") : t("观察值", "Observed")) + (raw ? fieldCount(left) : "")), sent), div("reading", span("subtle", t("验迹采用", "Used by M") + (raw ? fieldCount(op.adopted) : "")), adopted));
            if (!raw)
                row.append(div("field-actions", ref, tool("copy", t("复制本项引用", "Copy rule reference"), () => copy(ruleCitation(n, rule, op, c)))));
            if (!raw && n.kind === "attempt" && c.adapter === "command")
                row.append(span("warning source-gap", sourceGap(c, path)));
            // A response file and a handoff record have different authors. Show
            // both endpoints when investigating findings, without inferring a verdict.
            const endpoints = endpointRecords(n, c.check_id);
            if (issues(n).length && (endpoints.length || n.handoffs.some(h => h.channel === "checker_findings" && h.check_id === c.check_id))) {
                const wire = div("field-wire");
                for (const side of ["sent", "received"]) {
                    const refs = endpoints.filter(r => r.side === side);
                    const text = side === "sent" ? t("信道发出", "Sent") : t("信道收到", "Received");
                    if (!refs.length)
                        wire.append(span("reading", span("subtle", text), unknown()));
                    for (const rec of refs) {
                        const val = rec.values?.[path] ?? unknown();
                        const link = btn(text + " · " + path + " · " + val, "field-value", () => preview(n, rec, (rec.value_pointer ?? "/data/payload/message/data") + path), code(val), icon("arrow-up-right", 12));
                        link.dataset.side = side;
                        wire.append(span("reading", span("subtle", text), link));
                    }
                }
                row.append(wire);
            }
            if ((!raw || raw.binding.status === "match") && (op.validity === false || op.binding !== "linked" || c.reply === "unverified")) {
                row.append(span("warning", op.validity === false ? t("观察无效", "Invalid observation") :
                    c.reply === "unverified" ? t("回复归属待核实", "Reply unverified") : bindingName(op.binding)));
            }
            rows.append(row);
        }
    return rows;
}
function launchRecord(n, id) {
    const process = findOwned(n, "checks/" + id + "/process/process.json");
    if (!process)
        return null;
    const argv = previews[process.file]?.fields?.["/argv"];
    return argv !== undefined ? fileLink(n, process, t("查启动参数", "Launch arguments"), "mini-file launch-args", "/argv") :
        fileLink(n, process);
}
function checkerMeta(n, c) {
    const top = div("check-meta", div("flex", icon("scan-line", 17), span("subtle", t("检查项", "Check")), el("strong", "mono", c.check_id), badge(executionName(c)), c.process_status ? code(c.process_status) : null), div("flex", span("subtle", c.version_kind === "builtin_bundle" ? t("内置工具组合", "Built-in bundle") : t("检查器版本", "Pack")), hashValue(c.version)));
    const full = el("details", "meta-box");
    full.append(el("summary", "", icon("chevron-right", 14), t("工具来源与实际调用", "Provenance and invocation")));
    const values = div("meta-grid", meta(t("封存材料", "Archive"), archiveName(c)), meta(t("完成取证", "Collection complete"), c.execution_complete == null ? unknown() : c.execution_complete ? t("是", "Yes") : t("否", "No")), meta(t("配置摘要", "Configuration"), hashValue(c.configuration)), meta(t("实际命令摘要", "Command"), hashValue(c.command_sha256)));
    for (const key of Object.keys(c.provenance)) {
        const label = {
            checker_author: t("已核实的检查器作者", "Verified checker author"), candidate_author: t("已核实的程序作者", "Verified program author"),
            positive_control: t("正对照", "Positive control"), negative_control: t("负对照", "Negative control"),
            independent_custody: t("独立保管", "Independent custody")
        }[key];
        values.append(meta(label || key, c.provenance[key]));
    }
    full.append(values, hint(t("可查启动参数和输入，不能仅凭启动记录认定内部使用了这些值。", "A launch can document arguments and input. It cannot establish their use inside the program.")));
    const task = n.kind === "task" ? n : nodeAt(n.parent);
    const links = div("chips");
    const launch = launchRecord(n, c.check_id);
    if (launch)
        links.append(launch);
    for (const rec of [findOwned(n, "selection.json"),
        findOwned(n, "checks/" + c.check_id + "/process/stdin.json"), findOwned(task, c.frozen)])
        if (rec)
            links.append(fileLink(rec.name === c.frozen ? task : n, rec));
    full.append(links);
    const files = div("chips primary-sources");
    const sources = readbacks(n, c, files);
    packLinks(task, c, files);
    const intro = div("checker-info");
    intro.dataset.check = c.check_id;
    if (n.checks.length > 1)
        intro.append(el("h2", "", c.check_id));
    const fields = comparedFields(n, c);
    const ledger = ledgerTable(n, c);
    if (ledger)
        intro.append(ledger);
    if (fields.childElementCount)
        intro.append(fields);
    if (sources.childElementCount)
        intro.append(sources);
    if (files.childElementCount)
        intro.append(files);
    if (!ledger && c.raw.length === 0 && n.kind === "attempt")
        intro.append(hint(t("未见单列的原始附件。", "No separately listed attachments.")));
    const by = div("byline", authorship(c.version_kind, c.version));
    if (c.version)
        by.append(action(t("全工程反查此版本", "Trace version across project"), () => go(project, "checker", c.version), "git-branch", "text-action"));
    intro.append(by);
    full.querySelector("summary").after(top);
    if (c.execution_complete === false || ["different", "absent", "unverified"].includes(c.archive || ""))
        full.open = true;
    const rules = evidenceRules(n, [c]);
    if (rules)
        intro.append(rules);
    intro.append(full);
    return intro;
}
function checkerDetail(n, list = n.checks) {
    const out = div("check-details");
    const choices = decisions(n);
    const decision = div("reading", span("subtle", t("人工决定", "Decision")));
    if (!choices.length)
        decision.append(span("muted", t("未见记录", "No record")));
    for (const r of choices)
        decision.append(fileLink(n, r, decisionName(r.decision), "decision-link"));
    if (choices.length > 1)
        decision.append(span("warning", t("多份决定", "Multiple decisions")));
    const found = issueCount([n]), rec = findOwned(n, "reconciliation.json");
    const bound = list.some(c => c.raw_checks?.length);
    const text = found ? count(found, "处待核实", "finding") : !rec ? t("未见报告", "No report") :
        bound ? t("查看报告", "Open report") :
            review.channels_selected ? t("未列出差异", "No listed differences") : t("未选入信道", "Handoffs omitted");
    out.append(div("run-result", div("reading", span("subtle", t("原裁决", "Verdict")), verdict(n.source_verdict)), decision, div("reading", span("subtle", t("对账与索引", "Review")), btn(text, found ? "flag" : "review-link", () => go(n, "reconciliation")))));
    if (!list.length) {
        out.append(noData(t("未能确定本轮检查器", "Checker unknown"), t("请查本轮请求、合同和工具选择记录。", "Inspect this request, contract and tool selection.")));
        return out;
    }
    for (const c of list) {
        const rules = n.rules.filter(r => r.left.check_id === c.check_id || r.right.check_id === c.check_id);
        out.append(checkerMeta(n, c));
        const cards = ruleList(n, rules);
        if (cards) {
            const traces = el("details", "trace-list", el("summary", "", icon("chevron-right", 14), t("合同逐项核对与传递记录", "Rules and evidence trail"), span("count", rules.length)), cards);
            traces.open = rules.some(rule => rule.status !== "PASS");
            out.append(traces);
        }
    }
    return out;
}
function pathSelect(paths, records) {
    const label = t("按合同字段查找", "Find by contract field");
    const pick = el("select", "field-select");
    pick.setAttribute("aria-label", label);
    pick.add(new Option(t("全部字段", "All fields"), ""));
    for (const p of paths)
        pick.add(new Option(p, p));
    const summary = span("muted");
    summary.setAttribute("aria-live", "polite");
    pick.addEventListener("change", () => {
        const visible = new Set();
        let listed = 0, runs = 0;
        for (const r of records) {
            r.summary.hidden = !!pick.value && !r.fields.includes(pick.value);
            if (!r.summary.hidden) {
                visible.add(r.folder);
                if (r.registered)
                    listed++;
                else
                    runs++;
            }
        }
        for (const r of records)
            r.folder.hidden = !visible.has(r.folder);
        summary.textContent = pick.value ? t("引用此字段的登记 " + listed + " 项，轮次检查 " + runs + " 项。其他关联已隐藏。", listed + " registrations and " + runs + " run checks reference this field. Other links are hidden.") : "";
    });
    return div("field-filter", el("label", "", icon("filter", 14), span("subtle", label), pick), summary);
}
function checkerIndex() {
    const out = div("stack");
    const local = new Set(region.map(n => n.id));
    const missing = review.reverse.unresolved.filter(u => local.has(u.node));
    const versions = review.reverse.versions.filter(v => !state.version || state.version === v.sha256)
        .map(v => ({ ...v, uses: v.uses.filter(u => local.has(u.node)) })).filter(v => v.uses.length);
    if (state.version)
        out.append(div("filter-row", icon("filter"), code(short(state.version, 16)), action(t("显示全部版本", "Show all versions"), () => go(scope, "checker"), "x", "text-action")));
    if (scope === project) {
        const separate = project.records.filter(r => r.origin === "checker_note" && !r.matched);
        if (separate.length)
            out.append(groupHeading(t("未关联的来源声明", "Unmatched declarations")), sectionFiles(project, separate));
    }
    if (!versions.length)
        out.append(noData(t("没有可确认的版本", "No confirmed version"), t("查看当前范围的合同和执行记录。", "See the contracts and runs in this scope.")));
    if (missing.length) {
        const box = div("block", groupHeading(t("无法确认范围或版本", "Scope or version unknown"), missing.length));
        for (const use of missing)
            box.append(nodeJump(nodeAt(use.node), "checker", unknown()));
        out.append(box);
    }
    for (const v of versions) {
        const entries = v.uses.filter(u => u.run_id);
        const tasks = new Map();
        for (const u of v.uses) {
            if (!tasks.has(u.task_id))
                tasks.set(u.task_id, []);
            tasks.get(u.task_id).push(u);
        }
        const same = entries.filter(u => u.execution === "recorded");
        const launchedTasks = new Set(same.map(u => u.task_id)).size;
        const rounds = new Set(entries.map(u => u.node)).size;
        const box = div("version");
        const id = div("version-id", icon(v.kind === "pack" ? "box" : "boxes", 18), el("strong", "", v.kind === "pack" ? t("检查器包", "Checker pack") : t("内置工具组合", "Built-in bundle")), hashValue(v.sha256));
        const jumps = scope !== project ? action(t("全工程反查", "Trace across project"), () => go(project, "checker", v.sha256), "git-branch") :
            state.version ? null : action(t("只看这版", "Only this version"), () => go(project, "checker", v.sha256), "filter");
        box.append(div("version-top", id, jumps), div("version-stats", count(tasks.size, "个关联任务", "linked task"), " · ", span("launch-tasks", t(launchedTasks + " 个任务有启动记录", launchedTasks + " with a recorded launch")), " · ", count(rounds, "轮验收", "run"), div("muted", count(v.uses.length - entries.length, "项当前登记", "current registration"), " · ", count(entries.length, "项轮次关联", "run reference"), " · ", count(same.length, "份启动记录", "launch record"))));
        box.append(div("version-author", authorship(v.kind, v.sha256)));
        const records = [];
        const paths = Array.from(new Set(v.uses.flatMap(u => u.dependencies.map(d => d.path)))).sort();
        if (paths.length > 1)
            box.append(pathSelect(paths, records));
        for (const [tid, uses] of tasks) {
            const tn = nodeAt("task/" + tid);
            const folder = div("uses", btn(locationName(tn), "use-label", () => go(tn, "checker", v.sha256), icon("folder", 15), span("wrap", locationName(tn)), icon("chevron-right", 14)));
            for (const u of uses) {
                const n = nodeAt(u.node);
                const fields = Array.from(new Set(u.dependencies.map(d => d.path)));
                const summary = div("use-row");
                const top = div("use-meta", span("name", n.kind === "task" ? t("当前登记", "Registered") : runName(n)), span("check-id", t("检查项 ", "Check "), code(u.check_id)), n.kind === "task" ? null : verdict(n.source_verdict), u.issues.length ? badge(t("本轮有差异", "Run finding"), "warn") : null);
                const lines = div("use-body", top, div("paths", fields.map(p => code(p))));
                const button = btn(locationName(n) + " · " + u.check_id, "use-link", () => n.kind === "task" ? go(n, "contract") : go(n, "checker", v.sha256, u.check_id), lines, icon("chevron-right", 16));
                button.dataset.use = n.id;
                button.dataset.check = u.check_id;
                records.push({ folder, summary, fields, registered: n.kind === "task" });
                summary.append(button);
                const details = el("details", "use-info", el("summary", "", icon("chevron-right", 13), n.kind === "task" ? t("约定", "Planned") : t("依据", "Evidence")));
                const refs = div("trace-refs");
                refs.append(meta(t("配置", "Config"), hashValue(u.configuration)));
                if (n.kind !== "task") {
                    refs.append(meta(t("执行", "Execution"), executionName(u)), meta(t("实际命令", "Command"), hashValue(u.command_sha256)));
                    const launch = launchRecord(n, u.check_id);
                    if (launch)
                        refs.append(div("chips", launch));
                    const originals = originalSet(n, u.check_id);
                    if (originals)
                        refs.append(originals);
                }
                for (const d of u.dependencies) {
                    const rule = n.rules.find(r => r.id === d.rule_id);
                    const text = div("dep", span("wrap", rule?.statement ?? unknown()), span("muted mono", d.path), n.kind === "task" ? null : span("subtle", bindingName(d.binding)), d.status ? verdict(d.status) : null);
                    refs.append(text);
                }
                details.append(refs);
                summary.append(details);
                folder.append(summary);
            }
            box.append(folder);
        }
        out.append(box);
    }
    out.append(hint(t("同版工具可以处理不同问题。重复出现的版本只指出复核范围，不能证明每一轮都受影响。", "A version can handle different questions. Check each run separately before drawing a conclusion.")));
    return out;
}
function handoffs(n, filter) {
    const seq = filter || n.handoffs;
    const panel = div("handoffs");
    for (const h of seq) {
        const row = div("transfer");
        row.dataset.transfer = h.transfer_id;
        const route = review.routes.find(r => r.channel === h.channel);
        const opts = [];
        if (h.plan.length !== 1)
            opts.push(badge(t("清单待核实", "Check plan"), "warn"));
        if (!h.pinned)
            opts.push(badge(t("未提供外存摘要", "No separate digest")));
        const sender = h.sent, recipient = h[h.recipient_side];
        const original = (fid) => n.records.find(v => v.file === fid);
        const paired = h.plan.length === 1 && sender.length === 1 && recipient.length === 1;
        const title = div("transfer-head", code(h.transfer_id), ...opts);
        row.append(title);
        const ends = div("ends");
        for (const [key, name, items] of [["sent", route?.source ?? unknown(), sender], [h.recipient_side, route?.recipient ?? unknown(), recipient]]) {
            const end = div("end", div("end-top", span("", name), span("subtle", roleName(key))));
            if (!items.length)
                end.append(span("warning", t("缺少这端的记录", "Record missing")));
            else if (items.length > 1)
                end.append(span("warning", t("有多份记录", "Multiple records")));
            for (const fid of items) {
                const rec = original(fid);
                if (!rec) {
                    end.append(span("warning", t("原件未关联", "Unlinked original")));
                    continue;
                }
                if (rec.values)
                    for (const [path, value] of Object.entries(rec.values))
                        end.append(div("wire-value", span("muted mono", path), code(value ?? unknown())));
                end.append(fileLink(n, rec, t("查原件", "Original")));
            }
            ends.append(end);
            if (key === "sent")
                ends.append(icon("arrow-right", 16));
        }
        row.append(ends);
        const tail = div("flex", hashValue(h.plan_sha256), ...h.plan.map(fid => {
            const plan = original(fid);
            return plan ? fileLink(n, plan, t("交接清单", "Plan")) : span("warning", t("清单未关联", "Unlinked plan"));
        }));
        for (const k of ["call_id", "case_id", "delivery_id"])
            if (h[k])
                tail.append(code(k + " " + h[k]));
        if (!paired)
            tail.append(badge(t("无法一一对应", "Unpaired"), "warn"));
        row.append(tail);
        panel.append(row);
    }
    if (!seq.length)
        panel.append(noData(review.channels_selected ? t("未见本次关联的交接", "No linked handoff here") :
            t("本卷未选入交接目录", "Handoff folder not selected"), t("缺少记录，无法确认收发是否一致。", "Agreement cannot be established without records.")));
    return panel;
}
function authorizations(n) {
    return n.records.filter(r => r.origin === "operator" && r.matched !== false);
}
function decisions(n) {
    return authorizations(n).filter(r => r.role === "delivery_decision" && r.attempt_id === n.run_id);
}
function decisionName(key = "") {
    return { hold: t("暂缓交付", "Hold"), export: t("允许导出", "Export permitted"), decline: t("拒绝交付", "Declined") }[key] || unknown();
}
function decisionSummary(n) {
    const opts = decisions(n);
    const deliveries = childNodesOf(n.parent).filter(d => d.kind === "delivery" && d.attempt_id === n.run_id
        && n.contract_sha256 && d.contract_sha256 === n.contract_sha256 && n.candidate_sha256
        && (d.candidate_sha256 === n.candidate_sha256 ||
            (d.status === "BLOCKED" && d.published === false && !d.candidate_sha256 &&
                d.reviewed_candidate_sha256 === n.candidate_sha256)));
    const card = div("formal");
    const section = div("decision", span("subtle", t("交付决定", "Decision")));
    if (!opts.length)
        section.append(span("", t("未见对应决定", "No linked decision")));
    for (const r of opts)
        section.append(fileLink(n, r, decisionName(r.decision)));
    const acts = div("decision", span("subtle", t("交付记录", "Delivery")));
    if (!deliveries.length)
        acts.append(span("", t("未见对应交付记录", "No linked delivery record")));
    for (const d of deliveries) {
        const label = d.published === true ? publication(d) + " · " + destinationStatus(d) : publication(d);
        acts.append(action(label, () => go(d, "delivery"), "chevron-right", "text-action"));
    }
    card.append(section, acts);
    if (opts.length > 1)
        card.append(span("warning", t("多份决定，需逐份核对。", "Multiple decisions. Check each original.")));
    return card;
}
function publication(n) {
    if (n.published === false && n.status === "BLOCKED")
        return t("请求被拒，未导出", "Request refused, no export");
    return n.published === true ? t("记录为已导出", "Recorded export") : n.published === false ?
        t("记录为未导出", "Recorded no export") : t("导出状态未知", "Export unknown");
}
function destinationStatus(n) {
    const states = {
        MATCH: t("程序和收据相符", "Files and receipt match"),
        CHANGED: t("程序或收据不同", "Files or receipt differ"),
        MISSING: t("程序或收据缺失", "Files or receipt missing"),
        UNREADABLE: t("无法核对程序或收据", "Could not check files or receipt"),
        NOT_REQUESTED: t("未核对导出目录", "Export folder not checked"),
        NOT_PUBLISHED: t("未确认有文件导出", "No export confirmed")
    };
    const key = n.readback || "";
    return Object.hasOwn(states, key) ? states[key] : unknown();
}
function executive(n) {
    const body = div("meta-grid");
    if (n.kind === "attempt") {
        body.append(meta(t("M 原判", "Original verdict"), verdict(n.source_verdict)), meta(t("接收端记录", "Received verdict"), verdict(n.received_verdict)), meta(t("执行状态", "Execution"), n.execution_status), meta(t("对账与索引", "Review"), n.findings.length ?
            count(n.findings.length, "处待核实", "finding") : t("未列出差异", "No listed differences")));
    }
    if (n.kind === "agent")
        body.append(meta(t("原始动作", "Recorded action"), n.action), meta(t("进程状态", "Process status"), n.process_status));
    if (n.kind === "delivery") {
        const report = findOwned(n, "reconciliation.json");
        const pointer = report?.pointer && "actual_sha256" in n ? report.pointer + "/readback" : "";
        const link = report ? fileLink(n, report, destinationStatus(n), "mini-file", pointer) : destinationStatus(n);
        body.append(meta(t("导出", "Export"), publication(n)), meta(t("关联验收", "Acceptance"), n.attempt_id), meta(t("接收的裁决", "Received verdict"), verdict(n.received_verdict)), meta(t("目标目录读回", "Destination check"), link));
    }
    const section = div("summary-record", body);
    const event = taskEvents.get(n.id);
    if (event) {
        const owner = nodeAt(n.parent), record = findOwned(owner, event.file);
        if (record)
            body.append(meta(t("任务事件", "Task event"), fileLink(owner, record, "#" + event.sequence)));
    }
    if (n.kind === "attempt")
        section.append(decisionSummary(n));
    if (n.kind === "delivery" && n.readback === "NOT_REQUESTED")
        section.append(hint(t("生成卷宗时加 --delivery 任务编号 导出目录，即可对照实际文件和收据。", "Add --delivery TASK DIR when building the dossier to compare the exported files and receipt.")));
    if (n.includes_diagnosis)
        section.append(hint(t("本轮包含原因排查。排查通过不代表已经修复。", "This run includes a diagnosis. A passed diagnosis cannot establish repair.")));
    const coords = el("details", "meta-box", el("summary", "", icon("chevron-right", 14), t("本次版本与编号", "Versions and IDs")));
    for (const [label, key] of [[t("操作编号", "Run ID"), "run_id"], [t("对象", "Object"), "object_id"],
        [t("请求时间", "Request time"), "created_at"], [t("合同", "Contract"), "contract_sha256"],
        [t("候选版本", "Candidate"), "candidate_sha256"], [t("导出前复验的版本", "Version checked before export"), "reviewed_candidate_sha256"],
        [t("目标端程序摘要", "Exported file tree"), "actual_sha256"], [t("记录中的收据摘要", "Recorded receipt"), "receipt_sha256"],
        [t("目标端收据摘要", "Exported receipt"), "actual_receipt_sha256"],
        [t("工具", "Tools"), "tools_sha256"]])
        if (n[key])
            coords.append(fullValue(label, n[key]));
    section.append(coords);
    return section;
}
function componentContent(n, tab) {
    const panel = div("component-body");
    if (["intent", "down", "contract", "authorization"].includes(tab)) {
        const items = authorizations(n).filter(r => Object.hasOwn(r.roles, tab));
        if (items.length) {
            const box = div("chips");
            for (const r of items) {
                if (r.intent)
                    panel.append(el("blockquote", "", r.intent));
                box.append(fileLink(n, r));
            }
            panel.append(box);
        }
    }
    if (["contract", "down"].includes(tab) && n.goal) {
        panel.append(el("h3", "", n.goal), hint(n.scope), meta(t("合同版本", "Contract version"), n.contract_version));
        if (n.exclusions?.length)
            panel.append(meta(t("排除范围", "Exclusions"), n.exclusions.join(" · ")));
    }
    if (tab === "contract")
        for (const c of n.checks) {
            if (!c.source_requirements)
                continue;
            const title = t("原件核对要求", "Required original checks") + (n.checks.length > 1 ? " · " + c.check_id : "");
            panel.append(el("h3", "", title));
            if (!c.source_requirements.length)
                panel.append(hint(t("合同未要求宿主逐项核对回复与附件。可在检查器页查看留存的原件。", "This contract does not require the host to compare replies with attachments. Review the originals under Checker.")));
            for (const r of c.source_requirements) {
                const method = r.compare === "array_length" ? t("按行数核对，重复行也计入", "Count all rows, including repeats") :
                    r.compare === "multiset" ? t("忽略列表顺序，保留重复项", "Ignore list order and keep repeats") : t("逐值核对", "Exact comparison");
                const source = r.file + (r.row_key ? " [" + r.row_key + " = " + r.fact + "]" : "") + (r.pointer ? " #" + r.pointer : "");
                const name = "checks/" + c.check_id + "/" + r.file;
                const record = findOwned(n, name);
                // A selector relative to a row is meaningful only after the host resolved a unique row.
                const resolved = c.raw_checks?.find(x => x.file === name && x.fact === r.fact && x.compare === r.compare);
                const pointer = r.row_key ? (resolved?.pointer ?? "") : r.pointer;
                panel.append(meta(r.fact, method), record ? fileLink(n, record, source, "mini-file", pointer) : code(source));
            }
        }
    if (n.coverage === "partial")
        panel.append(cue(t("部分要求或原判无法对应", "Partial coverage"), t("请核对合同和封存的验收清单。", "Check the contract and sealed plan."), "warn"));
    if (n.kind === "attempt" && ["authorization", "delivery"].includes(tab))
        panel.append(decisionSummary(n));
    if (n.kind === "delivery" && tab === "delivery")
        panel.append(executive(n));
    if (n.kind === "agent" && tab === "agent")
        panel.append(executive(n));
    if (tab === "provider" && n.kind === "attempt") {
        for (const c of n.checks) {
            const extras = div("chips primary-sources"), sources = readbacks(n, c, extras);
            const ledger = ledgerTable(n, c);
            if (ledger)
                panel.append(ledger);
            if (!sources.childElementCount && !extras.childElementCount)
                continue;
            if (n.checks.length > 1)
                panel.append(el("h3", "", c.check_id));
            if (sources.childElementCount)
                panel.append(sources);
            if (extras.childElementCount)
                panel.append(extras);
            panel.append(action(t("对照检查器回复和 M 采用值", "Compare reply and values used by M"), () => go(n, "checker", c.version || "", c.check_id), "scan-line", "text-action"));
        }
    }
    if (tab === "channels")
        panel.append(handoffs(n));
    if (tab === "checker" && n.kind === "attempt") {
        const chosen = n.checks.filter(c => (!state.version || state.version === c.version) && (!state.check || state.check === c.check_id));
        if (chosen.length < n.checks.length)
            panel.append(div("filter-row", icon("filter", 14), code(state.check || short(state.version, 16)), action(t("查看本轮全部检查器", "All checkers in this run"), () => go(n, "checker"), "x", "text-action")));
        panel.append(checkerDetail(n, chosen));
    }
    if (["m", "adapter", "up", "contract", "down"].includes(tab) && n.rules.length) {
        if (n.kind === "attempt" && tab === "m")
            panel.append(executive(n));
        if (n.kind === "attempt" && ["adapter", "m"].includes(tab)) {
            const rules = evidenceRules(n, n.checks);
            if (rules)
                panel.append(rules);
        }
        if (n.kind === "attempt" && ["m", "adapter"].includes(tab)) {
            const raw = originalSet(n);
            if (raw)
                panel.append(raw);
        }
        const list = ruleList(n);
        if (list)
            panel.append(list);
    }
    const open = !["checker", "m", "adapter", "channels"].includes(tab);
    const raw = material(n, tab, open);
    if (raw)
        panel.append(raw);
    if (!panel.childElementCount)
        panel.append(noData(t("未见这项记录", "No record here"), t("检查所选范围和材料。无法从空目录推断实际执行情况。", "Check the selected scope and records. An empty list leaves execution unknown.")));
    return panel;
}
