"""Read a portable edition before and after the underlying store changes."""
from hashlib import sha256
from io import StringIO
from contextlib import redirect_stdout
import json
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import unquote

from yanji.__main__ import main
from yanji.dossier import build_dossier
from yanji.examples import sample
from yanji.inspection import archive, inbox, page
from yanji.inspection.snapshot import Snapshot
from yanji.workflow import Product


class EditionTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name).resolve()
        self.store = self.root / "project"
        self.out = self.root / "卷宗 #2"
        self.product = Product(self.store)
        info = sample("ledger", self.root / "example")
        self.workspace = Path(info["workspace"])
        self.contract = json.loads(Path(info["contract"]).read_bytes())
        self.reader = inbox.Inbox(self.store, self.out)

    def create(self, task="one"):
        self.product.create(task, self.contract, self.workspace)

    def check_all(self, snapshot):
        folder = snapshot.path.parent
        self.assertEqual(snapshot.review_sha256, sha256((folder / "review.json").read_bytes()).hexdigest())
        self.assertEqual(snapshot.scope(review_sha256=snapshot.review_sha256)["scope"]["id"], "project")
        with self.assertRaises(ValueError):
            snapshot.scope(review_sha256="a" * 64)
        for ref in snapshot.review["files"].values():
            path = (folder / ref["path"]).resolve()
            self.assertTrue(path.is_relative_to(folder))
            self.assertEqual(sha256(path.read_bytes()).hexdigest(), ref["sha256"])
        for md in folder.rglob("README.md"):
            if "originals" in md.parts:
                continue
            for href in re.findall(r"\]\(([^)\s]+)\)", md.read_text(encoding="utf8")):
                path = (md.parent / unquote(href)).resolve()
                self.assertTrue(path.is_relative_to(folder) and path.is_file(), path)

    def test_two_generations_without_rebinding_or_changes_to_inputs(self):
        self.assertIsNone(self.reader.refresh())
        self.create()
        before = {p: p.stat().st_mtime_ns for p in self.store.rglob("*")}
        a = self.reader.refresh()
        first = inbox.current(self.out, a["sha256"])
        self.assertEqual({p: p.stat().st_mtime_ns for p in self.store.rglob("*")}, before)
        self.assertIsNone(self.reader.refresh())
        self.product.verify("one")
        self.create("two")
        b = self.reader.refresh()
        self.assertNotEqual(a["sha256"], b["sha256"])
        self.assertEqual(first.review["selected_tasks"], ["one"])
        self.assertEqual(first.children["task/one"], [])
        second = inbox.current(self.out)
        self.assertEqual(second.review["selected_tasks"], ["one", "two"])
        self.assertEqual(second.children["task/one"][0]["source_verdict"], "FAIL")
        self.assertEqual(second.children["task/two"], [])
        with self.assertRaises(ValueError):
            inbox.current(self.out, a["sha256"])
        self.store.rename(self.root / "elsewhere")
        self.check_all(first)
        self.check_all(second)
        self.assertEqual(Snapshot(first.path, first.sha256).review, first.review)

    @unittest.skipUnless(os.name == "posix", "POSIX mode bits")
    def test_portable_bytes_keep_source_modes_without_making_the_copy_executable(self):
        self.create()
        result = self.product.verify("one")
        candidate = self.store / "one" / "attempts" / result["request"]["attempt_id"] / "candidate"
        sources = {}
        for name, mode in (("a", 0o600), ("b", 0o700)):
            path = candidate / name
            path.write_bytes(b"identical bytes")
            path.chmod(mode)
            sources["candidate/" + name] = mode
        edition = self.reader.refresh()
        saved = inbox.current(self.out, edition["sha256"])
        node, = [n for n in saved.nodes.values() if n["kind"] == "attempt"]
        refs = {r["name"]: saved.review["files"][r["file"]] for r in node["records"] if r["name"] in sources}
        self.assertEqual(refs["candidate/a"]["sha256"], refs["candidate/b"]["sha256"])
        self.assertEqual(stat.S_IMODE(saved.path.parent.stat().st_mode) & 0o077, 0)
        for name, mode in sources.items():
            ref = refs[name]
            self.assertEqual(ref["source_mode"], f"{mode:04o}")
            self.assertEqual((saved.path.parent / ref["path"]).stat().st_mode & 0o177, 0)
            self.assertEqual(stat.S_IMODE((candidate / Path(name).name).stat().st_mode), mode)
            fid = next(r["file"] for r in node["records"] if r["name"] == name)
            self.assertEqual(saved.record(node["id"], fid, ref["sha256"])["source_mode"], ref["source_mode"])

    def test_busy_store_and_changed_original_leave_previous_edition(self):
        self.create()
        a = self.reader.refresh()
        self.create("two")
        poll = self.reader._inputs
        with patch.object(self.reader, "_inputs", side_effect=[poll(), ({}, [])]), self.assertRaises(ValueError):
            self.reader.refresh()
        self.assertEqual(inbox.current(self.out).sha256, a["sha256"])
        with patch.object(archive, "_copy", side_effect=OSError), self.assertRaises(OSError):
            self.reader.refresh()
        self.assertEqual(inbox.current(self.out).sha256, a["sha256"])
        self.assertEqual(len(list((self.out / "editions").iterdir())), 1)
        with self.assertRaises(ValueError):
            archive._copy(self.store / "one/state.json", self.root / "copy", "f" * 64)
        self.assertEqual(self.reader.refresh()["tasks"], ["one", "two"])

    def test_reject_pointer_escape_wrong_store_and_overlaps(self):
        self.create()
        for target in (self.store, self.store / "journal", self.root):
            with self.assertRaises(ValueError):
                inbox.Inbox(self.store, target)
        with self.assertRaises(ValueError):
            inbox.Inbox(self.store, self.workspace / "here").refresh()
        self.reader.refresh()
        with self.assertRaises(ValueError):
            inbox.Inbox(shutil.copytree(self.store, self.root / "other"), self.out).refresh()
        path = self.out / "current.json"
        data = inbox.head(self.out)
        for key, value in [("edition", "../other"), ("sha256", "f" * 64), ("extra", True)]:
            path.write_text(json.dumps({**data, key: value}), encoding="utf-8")
            with self.assertRaises(ValueError):
                inbox.current(self.out)

    def test_watch_retries_a_write_in_progress_and_keeps_the_previous_edition(self):
        self.create()
        initial = self.reader.refresh()
        self.create("two")
        before = self.reader._inputs()
        with patch.object(inbox, "sleep"), patch.object(self.reader, "_inputs", side_effect=[before, ({}, [])]), \
                patch.object(self.reader, "_publish") as publish, self.assertRaises(inbox.RecordsChanging):
            self.reader.refresh(settle=True)
        publish.assert_not_called()
        self.assertEqual(inbox.current(self.out).sha256, initial["sha256"])
        with patch.object(self.reader, "_inputs", side_effect=[before, ({}, [])]), \
                patch.object(self.reader, "_publish", side_effect=ValueError), self.assertRaises(inbox.RecordsChanging):
            self.reader.refresh()
        self.assertEqual(self.reader.refresh()["tasks"], ["one", "two"])
        last = inbox.head(self.out)
        self.store.rename(self.root / "stored")
        self.store.mkdir()
        with self.assertRaises(inbox.EmptyStore):
            inbox.Inbox(self.store, self.out).refresh()
        self.assertEqual(inbox.head(self.out), last)

    def test_bilingual_publish_and_source_selection(self):
        self.create()
        for lang in ("zh", "en"):
            output = self.out / lang
            with redirect_stdout(StringIO()) as out:
                self.assertEqual(main(["--store", str(self.store), "watch", "--lang", lang, "--output",
                                       str(output), "--once", "--human"]), 0)
            self.assertIn("打开卷宗" if lang == "zh" else "Open", out.getvalue())
            self.check_all(inbox.current(output))
        with self.assertRaises(ValueError):
            build_dossier(self.store, self.out / "invalid", {"one": "m"}, include_checker_source=True)

    def test_only_explicit_checker_sources_get_text(self):
        names = ["authorities/0001/check/pack/x.py", "checks/check/observer.py", "candidate/x.py",
                 "tool-sources/yanji/observer.py", "other/pack.py", "checks/check/binary.exe"]
        files, nodes = {}, []
        for i, name in enumerate(names):
            content = b'print("</script>")'
            k = str(i)
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
            files[k] = dict(path=name, sha256=sha256(content).hexdigest())
            nodes.append(dict(kind="task" if not i else "attempt",
                              records=[dict(name=name, file=k, roles={"checker": "original"})],
                              rules=[], checks=[], handoffs=[]))
        review = dict(nodes=nodes, files=files)
        self.assertEqual({p["state"] for p in page._previews(self.root, review).values()}, {"link"})
        previews = page._previews(self.root, review, include_checker_source=True)
        self.assertEqual([f for f, row in previews.items() if "text" in row], ["0", "1"])
