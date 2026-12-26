"""Write a self-contained, read-only view from the new dossier inventory only."""
from __future__ import annotations

from base64 import b64encode
from collections import defaultdict
from hashlib import sha256
from pathlib import Path, PurePosixPath
from urllib.parse import quote

from veritrail.jsonio import read_stable_bytes

from .. import json_values
from ..artifacts import checked_path
from .bindings import ERRORS, field, NO_VALUE, show, valid_pointer


ASSETS = Path(__file__).with_name("web")
SCRIPTS = ("shell", "toolbar", "navigation", "history", "files", "checks", "viewer")
TEXT = frozenset((".json", ".jsonl", ".txt", ".log", ".csv", ".md", ".out", ".sql", ".toml"))
MAX_FILE = 128 * 1024
MAX_TOTAL = 8 * 1024 * 1024


def _address(name):
    """Paths came from the writer. Only allow relative, segment-encoded links."""
    if not name or name.startswith(("/", "\\")) or "\\" in name or ":" in name:
        raise ValueError("Expected a relative dossier reference")
    return quote(name, safe="/")


def _priority(ref):
    path = PurePosixPath(ref["path"])
    if path.suffix.lower() not in TEXT:
        return 4
    if path.name in {"readback.json", "draft.json", "contract.json", "decision.json", "response.json"}:
        return 0
    if path.name in {"record.json", "observation.json", "request.json", "observations.json", "process.json"}:
        return 1
    return 3 if path.name in {"reconciliation.json", "selection.json"} else 2


def _fields(review):
    """Point into the same originals as the component view, using only declared operands."""
    pointers = defaultdict(set)
    for node in review["nodes"]:
        local = {r["name"]: r["file"] for r in node["records"] if not r.get("origin")}
        # Link both saved endpoints of a difference. The transfer name alone may recur in another plan.
        reported = {r["name"]: r for r in node["records"] if r.get("origin") == "channels"}
        for issue in node.get("findings", ()):
            if issue["code"] != "DIFFERENT" or issue.get("scope") != "channels" or not issue.get("original"):
                continue
            for name in (issue["original"], issue["file"]):
                record = reported.get(name)
                if record and record.get("pointer") == "/data/payload":
                    for change in issue.get("changes", []):
                        pointers[record["file"]].add(record["pointer"] + change["field"])
        for ref in node["records"]:
            if (ref["name"] == "reconciliation.json" and not ref.get("origin") and ref.get("pointer")
                    and node.get("kind") == "delivery" and "actual_sha256" in node):
                for key in ("readback", "destination", "actual_sha256", "receipt_sha256", "actual_receipt_sha256"):
                    pointers[ref["file"]].add(ref["pointer"] + "/" + key)
            for key in ("field", "pointer"):
                if ref.get(key):
                    pointers[ref["file"]].add(ref[key])
            for path in ref.get("values", {}):
                pointers[ref["file"]].add(ref.get("value_pointer", "/data/payload/message/data") + path)
        checks = {c["check_id"]: c for c in node["checks"]}
        report = local.get("acceptance/acceptance-report.json")
        for check in checks.values():
            if check.get("adapter") == "builtin" and check.get("domain") == "ledger":
                for name in check.get("ledger_snapshots", {}).values():
                    if name in local:
                        pointers[local[name]].update(
                            f"/{phase}/accounts/{key}" for phase in ("before", "after") for key in ("payer", "merchant"))
            for row in check.get("raw_checks", ()):
                if row["file"] in local and row["pointer"] is not None:
                    pointers[local[row["file"]]].add(row["pointer"])
                if "observations.json" in local and row["host_pointer"]:
                    pointers[local["observations.json"]].add(row["host_pointer"])
            for item in check.get("evidence_rules", []):
                if report and item["pointer"]:
                    pointers[report].add(item["pointer"])
        for rule in node["rules"]:
            if rule["pointer"] and "acceptance/acceptance-report.json" in local:
                pointers[local["acceptance/acceptance-report.json"]].add(rule["pointer"])
            for op in [rule["left"], rule["right"]]:
                if "check_id" not in op:
                    continue
                key, path = op["check_id"], op["path"]
                check = checks[key]
                locations = [(check["evidence"], path), ("observations.json", "/" + key + path)]
                if op.get("validity_pointer"):
                    locations.append(("observations.json", op["validity_pointer"]))
                if check["reply"] in {"linked", "local_only"}:
                    prefix = "/data" if check["reply"] == "linked" else ""
                    locations.append(("checks/" + key + "/response.json", prefix + path))
                for name, pointer in locations:
                    if name in local:
                        pointers[local[name]].add(pointer)
    return pointers


def _describe(entry, pointers):
    """Count JSON elements, without interpreting a key or inferring a business fact."""
    try:
        value = json_values.loads(entry["text"])
        arrays = [("", value)] if isinstance(value, list) else []
        if isinstance(value, dict):
            arrays = [("/" + key.replace("~", "~0").replace("/", "~1"), rows)
                      for key, rows in value.items() if isinstance(rows, list)]
        if arrays:
            entry["arrays"] = [{"path": key, "size": len(rows)} for key, rows in arrays[:8]]
            entry["more_arrays"] = len(arrays) > 8
        fields = {}
        # List lengths link to the escaped pointer for the same list, even without a rule.
        paths = pointers | {name for name, _ in arrays[:8] if name}
        for pointer in sorted(p for p in paths if valid_pointer(p))[:200]:
            part = field(value, pointer)
            if part is NO_VALUE:
                entry.setdefault("absent", []).append(pointer)
                continue
            token = show(part)
            if len(token) <= 2048:
                fields[pointer] = token
            else:
                entry.setdefault("long_fields", []).append(pointer)
        if fields:
            entry["fields"] = fields
    except ERRORS:
        pass  # Keep the original text even if the file is invalid or uses an unsupported number.


def _checker_sources(review):
    """Only the saved pack and checker attachments, never arbitrary workspace source."""
    for node in review["nodes"]:
        for record in node["records"]:
            name = PurePosixPath(record["name"])
            if name.suffix.lower() not in {".py", ".ts", ".js", ".mjs", ".rs", ".c", ".go", ".java"}:
                continue
            if record.get("origin") or "checker" not in record["roles"]:
                continue
            if (node["kind"] == "task" and name.parts[:1] == ("authorities",)
                    and name.parts[3:4] == ("pack",)):
                yield record["file"]
            if (node["kind"] == "attempt" and record["roles"]["checker"] == "original"
                    and name.parts[:1] == ("checks",)):
                yield record["file"]


def basis_files(review):
    """JSON needed for index validation even when its text will not be displayed."""
    for node in review["nodes"]:
        for ref in node["records"]:
            name = ref["name"]
            if (ref.get("report_status") or ref.get("origin") == "channels"
                    or name == "commits/HEAD" or name.endswith(".json")
                    and not name.startswith(("candidate/", "tool-sources/"))):
                yield ref["file"]


def _previews(root, review, *, include_checker_source=False):
    """No subprocess, database parser or URL fetch. Copy whole small text files only."""
    files = review["files"]
    pointers = _fields(review)
    remaining = MAX_TOTAL
    basis = set(basis_files(review))
    available = MAX_TOTAL  # separate bounded copy for validation, never displayed as a preview
    sources = set(_checker_sources(review)) if include_checker_source else set()
    output = {}
    for fid in sorted(files, key=lambda key: _priority(files[key])):
        ref = files[fid]
        entry = output[fid] = dict(href=_address(ref["path"]), state="link")
        display = _priority(ref) != 4 or fid in sources
        if not display and fid not in basis:
            continue
        try:
            path = checked_path(root / ref["path"])
            if not display or path.stat().st_size > min(remaining, MAX_FILE):
                if display:
                    entry["state"] = "large"
                if fid in basis and path.stat().st_size <= available:
                    raw = read_stable_bytes(path, label="validation source", max_bytes=available)
                    if sha256(raw).hexdigest() != ref["sha256"]:
                        entry["state"] = "changed"
                        continue
                    entry["basis"] = raw.decode("utf-8")
                    available -= len(raw)
                continue
            raw = read_stable_bytes(path, label="dossier preview", max_bytes=min(MAX_FILE, remaining))
            if sha256(raw).hexdigest() != ref["sha256"]:
                entry["state"] = "changed"
                continue
            entry.update(state="preview", text=raw.decode("utf-8"))
            remaining -= len(raw)
            if path.suffix.lower() == ".json":
                _describe(entry, pointers[fid])
        except ERRORS:
            entry["state"] = "unavailable"
    return output


def _integrity(content):
    return b64encode(sha256(content.encode("utf-8")).digest()).decode("ascii")


def _asset(name):
    return (ASSETS / name).read_text(encoding="utf-8")


def render(output, review, lang, *, include_checker_source=False):
    """Keep values as exact text through the DOM, including JSON in original files."""
    return render_snapshot(review, _previews(output, review, include_checker_source=include_checker_source), lang)


def render_snapshot(review, previews, lang, *, embedded=False, snapshot_sha256=None):
    """Render saved data with the installed assets. Never reuse scripts from an imported page."""
    from ..dossier_format import _json
    payload = {"review": review, "previews": previews, "review_sha256": sha256(_json(review)).hexdigest()}
    if embedded:
        payload["snapshot_sha256"] = snapshot_sha256
    data = json_values.dumps(payload, compact=True, exact=True)
    data = data.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    css = _asset("style.css")
    mark = b64encode((ASSETS / "yanji.png").read_bytes()).decode("ascii")
    boot = _asset("app.js") if embedded else "render();"
    js = '(() => {\n"use strict";\n' + "\n".join(_asset(n + ".js") for n in SCRIPTS) + "\n" + boot + "\n})();"
    language, title, fallback = (("zh-CN", "验迹", "如无法打开互动视图，请查阅文字卷宗。")
                                 if lang == "zh" else ("en", "Yanji", "Open the text dossier if this page cannot load."))
    fallback_html = title if embedded else f'<a href="README.md">{fallback}</a>'
    mode = " data-app" if embedded else ""
    policy = (f"default-src 'none'; script-src 'sha256-{_integrity(js)}'; style-src 'sha256-{_integrity(css)}'; "
              "base-uri 'none'; form-action 'none'; object-src 'none'; img-src data:; connect-src 'none'")
    return f"""<!doctype html>
<html lang="{language}" data-theme="dark">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="{policy}">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="referrer" content="no-referrer">
<meta name="color-scheme" content="dark light">
<title>{title}</title>
<link rel="icon" type="image/png" href="data:image/png;base64,{mark}">
<style>{css}</style>
</head>
<body{mode}>
<!-- {_asset("LICENSE.lucide")} -->
{_asset("symbols.svg")}
<header id="header"></header>
<aside id="explorer" hidden></aside>
<main id="main" tabindex="-1"><p>{fallback_html}</p></main>
<dialog id="overlay" aria-labelledby="dialog-title"></dialog>
<div id="notice" role="status" aria-live="polite"></div>
<script id="payload" type="application/json">{data}</script>
<script>{js}</script>
</body>
</html>
""".encode("utf-8")
