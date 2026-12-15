"use strict";
// This entry point is used only inside an MCP App. A host cannot choose a different file.
const embeddedTitle = t("验迹", "Yanji");
const openButton = btn(embeddedTitle, "open-dossier", openSnapshot, brandMark(), embeddedTitle, icon("chevron-right", 15));
const panelInfo = div("details", el("strong", "truncate", review.project), span("subtle", t("只读快照", "Read-only snapshot") + " · " + count(review.selected_tasks.length, "个任务", "task")));
main.classList.add("launcher");
main.replaceChildren(div("launch-row", openButton, panelInfo));
let ready = false, context = {}, opened = false, peerOrigin = "*", lastHeight;
const post = (packet) => window.parent.postMessage({ jsonrpc: "2.0", ...packet }, peerOrigin);
function reportHeight() {
    if (!ready || context.displayMode === "fullscreen") {
        lastHeight = undefined;
        return;
    }
    const height = opened ? Math.min(780, context.containerDimensions?.maxHeight || 780) : Math.ceil(main.getBoundingClientRect().height);
    if (height === lastHeight)
        return;
    lastHeight = height;
    post({ method: "ui/notifications/size-changed", params: { height } });
}
function openSnapshot() {
    opened = true;
    main.classList.remove("launcher");
    render(true);
    if (ready && context.displayMode !== "fullscreen" && context.availableDisplayModes?.includes("fullscreen")) {
        post({ id: 2, method: "ui/request-display-mode", params: { mode: "fullscreen" } });
    }
    reportHeight();
}
function receive(event) {
    const msg = event.data;
    if (event.source !== window.parent || msg?.jsonrpc !== "2.0" || (peerOrigin !== "*" && event.origin !== peerOrigin))
        return;
    if (!ready && msg.id === 1 && msg.result?.protocolVersion === "2026-01-26") {
        if (event.origin !== "null")
            peerOrigin = event.origin;
        context = msg.result.hostContext || {};
        ready = true;
        post({ method: "ui/notifications/initialized", params: {} });
        reportHeight();
    }
    else if (ready && msg.method === "ui/notifications/host-context-changed") {
        context = { ...context, ...msg.params };
        reportHeight();
    }
    else if (ready && msg.method === "ui/resource-teardown" && msg.id != null) {
        window.removeEventListener("message", receive);
        post({ id: msg.id, result: {} });
    }
}
if (window.parent !== window) {
    window.addEventListener("message", receive);
    post({ id: 1, method: "ui/initialize", params: { protocolVersion: "2026-01-26",
            appInfo: { name: "yanji", version: "1.0.0" }, appCapabilities: { availableDisplayModes: ["inline", "fullscreen"] } } });
}
