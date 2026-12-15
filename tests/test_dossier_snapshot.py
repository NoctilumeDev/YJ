"""Boundary tests for the optional MCP reader, also runnable without the SDK."""
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from io import StringIO
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from yanji.mcp import main
from yanji.inspection import _node, page, trace
from yanji.inspection.catalog import catalogue, route_catalogue
from yanji.inspection.snapshot import CHUNK, PAGE_SIZE, Snapshot


class SavedDossier(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.path = self.root / "index.html"
        self.tokens = ["10000000000000000", "10000000000000001", "1.0", "1.0000000000000001",
                       "false", "0", "null", '"1"']
        self.raw = '{"a/b~":[' + ",".join(self.tokens) + '],"text":"' + "树" * CHUNK + '"}\n'
        digest = sha256(self.raw.encode()).hexdigest()
        self.ref = dict(node="attempt/t/r", file_id="f", sha256=digest)
        nodes = [_node("project", "project", "p"), _node("module", "module/m", "m", "project", module="m")]
        for task in ("t", "u"):
            nodes.append(_node("task", "task/" + task, task, "module/m",
                               module="m", task_id=task, coverage="unknown"))
        node = _node("attempt", "attempt/t/r", "r", "task/t", task_id="t", module="m", run_id="r",
                     source_verdict="PASS", coverage="unknown")
        nodes.append(node)
        node["records"] = [dict(file="f", name="check.json", roles={"checker": "input"}, pointer="/a~1b~0")]
        (self.root / "check.json").write_bytes(self.raw.encode())
        files = {"f": dict(path="check.json", sha256=digest)}
        files["db"] = dict(path="source.db", sha256="0" * 64)
        nodes[0]["records"] = [dict(file="db", name="source.db", roles={"provider": "original"})]
        self.review = dict(schema_version="yanji-review/1", project="p", generated_at="2026-01-02T04:05:06Z",
                           selected_tasks=["t", "u"], components=catalogue(), nodes=nodes, files=files,
                           reverse=trace.reverse_index(nodes), limits=["historical-verdict"])
        self.html = page.render(self.root, self.review, "zh")

    def load(self, html=None):
        data = self.html if html is None else html
        self.path.write_bytes(data)
        return Snapshot(self.path, sha256(data).hexdigest())

    def test_bilingual_help_and_mismatched_page_never_start_transport(self):
        self.path.write_bytes(self.html)
        for lang, help_text, error_text in (("zh", "只读", "无法核实卷宗快照"), ("en", "pinned", "Cannot verify")):
            out, err = StringIO(), StringIO()
            with redirect_stdout(out), redirect_stderr(err), self.assertRaises(SystemExit) as exit_code:
                main(["--lang", lang, "--help"])
            self.assertEqual(exit_code.exception.code, 0)
            self.assertIn(help_text, out.getvalue())
            self.assertIn("--page", out.getvalue())
            out = StringIO()
            with redirect_stdout(out), redirect_stderr(err), self.assertRaises(SystemExit) as exit_code:
                main(["--lang", lang, "--page", str(self.path), "--sha256", "a" * 64])
            self.assertEqual(exit_code.exception.code, 2)
            self.assertEqual(out.getvalue(), "")
            self.assertIn(error_text, err.getvalue())

    def test_preserve_exact_values_and_paged_text_even_if_external_source_changes(self):
        (self.root / "check.json").write_bytes(b"unrelated")
        saved = self.load()
        self.path.write_bytes(b"changed")
        for index, token in enumerate(self.tokens):
            row = saved.record(**self.ref, pointer="/a~1b~0/" + str(index))
            self.assertEqual(row["text"]["items"], token)
        first = saved.record(**self.ref, snapshot_sha256=saved.sha256)["text"]
        second = saved.record(**self.ref, offset=first["next_offset"])["text"]
        self.assertEqual(first["items"] + second["items"], self.raw)
        self.assertIsNone(second["next_offset"])
        with self.assertRaises(ValueError):
            Snapshot(self.path, saved.sha256)
        for changed in ({"node": "task/u"}, {"file_id": "../check.json"}, {"sha256": "0" * 64},
                        {"pointer": "/a~1b~0/8"}, {"snapshot_sha256": "f" * 64}, {"review_sha256": "f" * 64},
                        {"pointer": "/a~b"}, {"offset": True}, {"offset": -1}):
            with self.subTest(changed=changed), self.assertRaises((KeyError, ValueError)):
                saved.record(**{**self.ref, **changed})

    def test_coordinates_only_for_binary_and_no_execution_of_imported_html(self):
        untrusted = b'<script>fake_external_code()</script>'
        saved = self.load(self.html.replace(b"</head>", untrusted + b"</head>"))
        record = saved.record("project", "db", "0" * 64)
        self.assertEqual(record["state"], "link")
        self.assertNotIn("text", record)
        with self.assertRaises(ValueError):
            saved.record("project", "db", "0" * 64, pointer="/orders")
        for lang in ("zh", "en"):
            fresh = page.render_snapshot(saved.review, saved.previews, lang, embedded=True)
            self.assertIn(b"data-app", fresh)
            self.assertNotIn(untrusted, fresh)
            self.assertNotIn(b'<a href=', fresh)
            self.assertNotIn(b'"href":', fresh)
            self.assertIn(b"ui/initialize", fresh)
        self.assertNotIn(b"ui/initialize", self.html)

    def test_repin_does_not_hide_wrong_field_digest_or_node(self):
        saved = self.load()
        changes = (
            lambda r, p: r["nodes"][-1].update(parent="task/u"),
            lambda r, p: r["nodes"][1].update(parent="task/t"),
            lambda r, p: r["nodes"].append(r["nodes"][-1]),
            lambda r, p: r["components"].pop(),
            lambda r, p: r["selected_tasks"].pop(),
            lambda r, p: r["reverse"]["unresolved"].clear(),
            lambda r, p: r["nodes"][-1]["records"][0].update(file="missing"),
            lambda r, p: p["f"].update(text="[]"),
            lambda r, p: p["f"]["fields"].update({"/a~1b~0": "[1]"}),
            lambda r, p: p["db"].update(text="secret"),
        )
        for i, change in enumerate(changes):
            review, previews = deepcopy(saved.review), deepcopy(saved.previews)
            change(review, previews)
            with self.subTest(i=i), self.assertRaises(ValueError):
                self.load(page.render_snapshot(review, previews, "zh"))

    def test_distinguish_absence_long_text_and_null_even_in_older_snapshots(self):
        ref = self.review["nodes"][-1]["records"][0]
        ref.update(field="/text", pointer="/unknown")
        view = self.load(page.render(self.root, self.review, "zh"))
        item, = view.scope(self.ref["node"])["entries"]["items"]
        self.assertEqual(item["data"]["absent"], ["/unknown"])
        self.assertEqual(item["data"]["long_fields"], ["/text"])
        self.assertIn("/a~1b~0", item["data"]["field_pointers"])
        self.assertEqual(view.record(**self.ref, pointer="/a~1b~0/6")["text"]["items"], "null")
        self.assertEqual(view.record(**self.ref, pointer="/text")["text"]["total"], CHUNK + 2)
        for key in ("absent", "long_fields"):
            previews = deepcopy(view.previews)
            previews["f"][key] = ["/a~1b~0/6"]
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "preview location"):
                self.load(page.render_snapshot(view.review, previews, "zh"))
            previews["f"].pop(key)
            legacy = self.load(page.render_snapshot(view.review, previews, "zh"))
            self.assertEqual(legacy.previews["f"][key], view.previews["f"][key])

    def _old_page(self):
        # e310d45 wrote this two-key payload, before the separate review digest.
        view = self.load()
        review = view.review
        review.update(routes=route_catalogue(), sections=[], channels_selected=False, pins=[])
        adapter = next(c for c in review["components"] if c["id"] == "adapter")
        adapter["guide"] = {
            "zh": "逐字段比较回复、有效标记和 Evidence。区分空值、缺失与无效。旧格式的 captured_at 取自请求时间，实际采样时间另查。",
            "en": "Compare replies, validity and Evidence field by field. Distinguish null, absent and invalid. "
                  "Legacy captured_at uses request time. Check sampling time separately.",
        }
        return dict(review=review, previews=view.previews)

    @staticmethod
    def _encode_old(data):
        return (b'<script id="payload" type="application/json">' +
                json.dumps(data, ensure_ascii=False).encode("utf-8") + b"</script>")

    def test_saved_04_catalogue_keeps_the_original_guide_pin_and_field(self):
        data = self._old_page()
        data["review"]["components"].reverse()
        html = self._encode_old(data)
        view = self.load(html)
        self.assertEqual(view.review, data["review"])
        self.assertEqual(view.sha256, sha256(html).hexdigest())
        self.assertIn("Legacy captured_at", view.components["adapter"]["guide"]["en"])
        self.assertEqual(view.record(**self.ref, pointer="/a~1b~0/3")["text"]["items"], "1.0000000000000001")
        self.assertEqual(self.path.read_bytes(), html)
        with self.assertRaisesRegex(ValueError, "snapshot"):
            Snapshot(self.path, "0" * 64)

    def test_04_guide_is_not_a_bypass_for_inventory_or_evidence_checks(self):
        data = self._old_page()
        mutations = {
            "wrong translation": lambda r: r["components"][0]["guide"].update(en="PASS"),
            "missing component": lambda r: r["components"].pop(),
            "duplicate": lambda r: r["components"].append(r["components"][0]),
            "missing route": lambda r: r["routes"].pop(),
            "mixed inventory": lambda r: r.update(store_paths={}),
            "mixed file": lambda r: r["files"]["f"].update(source_mode=420),
            "mixed chronology": lambda r: r["nodes"][2].update(event_order=[]),
            "wrong owner": lambda r: r["nodes"][-1].update(parent="task/u"),
        }
        for name, change in mutations.items():
            altered = deepcopy(data)
            change(altered["review"])
            reason = {"missing route": "route inventory", "wrong owner": "node binding"}.get(name, "component inventory")
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, reason):
                self.load(self._encode_old(altered))
        with self.assertRaisesRegex(ValueError, "component inventory"):
            self.load(page.render_snapshot(data["review"], data["previews"], "zh"))
        data["previews"]["f"]["text"] = "[]"
        with self.assertRaisesRegex(ValueError, "preview digest"):
            self.load(self._encode_old(data))

    def test_scope_stays_local_and_retains_empty_components(self):
        report = self.review
        report["nodes"][0]["notes"] = [{"code": str(i)} for i in range(PAGE_SIZE)]
        saved = self.load(page.render(self.root, report, "zh"))
        view = saved.scope()
        self.assertEqual(view["scope"]["id"], "project")
        self.assertEqual(view["entries"]["total"], PAGE_SIZE + 2)
        self.assertEqual(view["entries"]["next_offset"], PAGE_SIZE)
        tail = saved.scope(offset=PAGE_SIZE)["entries"]
        self.assertEqual(len(tail["items"]), 2)
        self.assertEqual(tail["items"][-1]["data"]["file_id"], "db")
        self.assertEqual(view["components"], [c["id"] for c in catalogue()])
        self.assertEqual(saved.scope("attempt/t/r", "checker")["record_count_here"], 1)
        self.assertEqual(saved.scope("attempt/t/r", "delivery")["record_count_here"], 0)
        self.assertNotIn("source_verdict", saved.scope("task/t")["scope"])
        self.assertEqual(saved.scope("attempt/t/r")["scope"]["source_verdict"], "PASS")
        for args in [("absent",), ("project", "missing"), ("project", "checker", 12345)]:
            with self.assertRaises((KeyError, ValueError)):
                saved.scope(*args)
        for args in [("short",), ("a" * 64, "/facts/test"), ("a" * 64, "", "false")]:
            with self.assertRaises(ValueError):
                saved.trace(*args)
