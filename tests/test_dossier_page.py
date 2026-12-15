"""The offline page is an optional projection. Preserve original values and command behavior."""
from contextlib import redirect_stdout
from base64 import b64encode
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest
from urllib.parse import unquote

from yanji.__main__ import main
from yanji.examples import sample
from yanji.inspection import page
from yanji.workflow import Product


def read_page(path):
    html = path.read_text(encoding="utf-8")
    payload, = re.findall(r'<script id="payload" type="application/json">(.*?)</script>', html, re.S)
    return html, json.loads(payload)


class DossierPage(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()

    def call(self, code, *args):
        output = StringIO()
        with redirect_stdout(output):
            result = main([str(arg) for arg in args])
        self.assertEqual(result, code, output.getvalue())
        return output.getvalue()

    def test_explicit_page_only_same_projection_and_safe_text(self):
        spec = sample("ledger", self.root / "sample")
        product = Product(self.root / "store #1")
        product.create("open", json.loads(Path(spec["contract"]).read_bytes()), Path(spec["workspace"]))
        args = ("--store", product.root, "dossier")
        ordinary = self.root / "ordinary"
        summary = json.loads(self.call(0, *args, "--all-tasks", "--output", ordinary))
        self.assertEqual(set(summary), {"index", "guide", "findings"})
        self.assertFalse((ordinary / "index.html").exists())
        self.assertFalse((ordinary / "review.json").exists())
        name = "</script><b> & '\" \\ 新 / A  #%"
        for lang, title in (("zh", "验迹"), ("en", "Yanji")):
            out = self.root / lang
            result = json.loads(self.call(0, "--lang", lang, *args, "--task", "open=" + name,
                                          "--web", "--output", out))
            target = out / "index.html"
            self.assertEqual(result["page"], str(target))
            self.assertIn("](index.html)", (out / "README.md").read_text(encoding="utf-8"))
            html, data = read_page(target)
            self.assertEqual(data["review"], json.loads(Path(result["review"]).read_bytes()))
            self.assertIn("<title>" + title + "</title>", html)
            self.assertEqual(name, data["review"]["nodes"][1]["label"])
            self.assertNotIn("</script><b>", html)
            self.assertNotIn("delivery_eligible", result)
            self.assertIn("connect-src 'none'", html)
            self.assertEqual(html.count("<script"), 2)
            self.assertNotIn("innerHTML", html)
            for tag in ("style", "script"):
                content, = re.findall(f"<{tag}>(.*?)</{tag}>", html, re.S)
                expected = b64encode(sha256(content.encode()).digest()).decode()
                self.assertIn(f"{tag}-src 'sha256-{expected}'", html)
            for fid, ref in data["review"]["files"].items():
                link = data["previews"][fid]
                self.assertEqual(unquote(link["href"]), ref["path"])
                if link["state"] == "preview":
                    self.assertEqual(sha256(link["text"].encode()).hexdigest(), ref["sha256"])
            old = target.read_bytes()
            error = self.call(1, "--lang", lang, "--human", *args, "--all-tasks", "--web", "--output", out)
            self.assertEqual(old, target.read_bytes())
            self.assertNotIn("delivery_eligible", error)

    def test_no_numeric_roundtrip_in_html_and_missing_is_not_null(self):
        text = ('{"a":[10000000000000000,10000000000000001,1.0,1.0000000000000001,0,false,null],'
                '"a/b~":["</script>","&"]}')
        path = self.root / "data #50%.json"
        path.write_bytes(text.encode())
        review = dict(files={"f": {"path": path.name, "sha256": sha256(text.encode()).hexdigest()}},
                      nodes=[dict(records=[dict(name=path.name, file="f", pointer=f"/a/{i}") for i in range(8)],
                                  checks=[], rules=[])])
        file = self.root / "index.html"
        file.write_bytes(page.render(self.root, review, "zh"))
        html, raw = read_page(file)
        item = raw["previews"]["f"]
        self.assertIn(r"\u003c/script\u003e", html)
        self.assertEqual(item["href"], "data%20%2350%25.json")
        self.assertEqual(item["text"], text)
        self.assertEqual(item["arrays"], [dict(path="/a", size=7), dict(path="/a~1b~0", size=2)])
        self.assertEqual([item["fields"][f"/a/{i}"] for i in range(7)],
                         ["10000000000000000", "10000000000000001", "1.0", "1.0000000000000001",
                          "0", "false", "null"])
        self.assertNotIn("/a/7", item["fields"])
        self.assertEqual(item["absent"], ["/a/7"])
        self.assertEqual(json.loads(item["fields"]["/a~1b~0"]), ["</script>", "&"])
        self.assertIn("10000000000000001", item["fields"]["/a"])

    def test_unreadable_unindexed_and_invalid_paths_cannot_establish_absence(self):
        for invalid in ('{"a":', '{"x":1,"x":2}'):
            entry = {"text": invalid}
            page._describe(entry, {"/x"})
            self.assertEqual(entry, {"text": invalid})
        entry = {"text": '{"x":null}'}
        page._describe(entry, {"/x", "x", "/bad~", "/~9", "/X"})
        self.assertEqual(entry["absent"], ["/X"])
        self.assertEqual(entry["fields"], {"/x": "null"})
        capped = {"text": "{}"}
        page._describe(capped, {"/%03d" % i for i in range(205)})
        self.assertEqual(len(capped["absent"]), 200)
        self.assertNotIn("/204", capped["absent"])

    def test_change_after_inventory_never_becomes_preview_or_code(self):
        raw = {
            "text.txt": b"original",
            "large.json": b"[" + b" " * page.MAX_FILE + b"]",
            "binary.db": bytes(range(256)),
            "encoded.json": b"\xff",
            "empty.txt": b"",
            "data.json": b'{"k":1,"k":2}',
            "report.html": b"<body>not-a-page</body>",
        }
        refs = {}
        for name, value in raw.items():
            (self.root / name).write_bytes(value)
            refs[name] = dict(path=name, sha256=sha256(value).hexdigest())
        (self.root / "text.txt").write_bytes(b"replacement")
        entries = page._previews(self.root, {"files": refs, "nodes": []})
        self.assertEqual([entries[k]["state"] for k in raw],
                         ["changed", "large", "link", "unavailable", "preview", "preview", "link"])
        self.assertNotIn("text", entries["text.txt"])
        self.assertNotIn("fields", entries["data.json"])
        for path in ["file:///a", "//remote/dir", "C:/file", "\\\\remote\\file", "", "http://test/"]:
            with self.assertRaises(ValueError):
                page._address(path)
