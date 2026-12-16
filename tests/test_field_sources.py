"""The field being reviewed determines the source, even with one shared checker."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
from runpy import run_path
import shutil
from tempfile import TemporaryDirectory
import unittest

from yanji import raw_bindings
from yanji.dossier import build_dossier
from yanji.inspection import page, trace
from yanji.inspection.snapshot import Snapshot
from yanji.store import write_json
from yanji_language import compile_draft, confirm, preview, render_both


DEMO = run_path(str(Path(__file__).resolve().parents[1] / "scripts/try_dossier.py"))


def snapshot(path):
    return Snapshot(path, sha256(path.read_bytes()).hexdigest())


class FieldSources(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        root = Path(temp.name).resolve() / "lab"
        product = DEMO["prepare"](root)
        workspace = root / "candidate"
        workspace.mkdir()
        shutil.copyfile(DEMO["SAMPLE"] / "submit.py", workspace / "submit.py")
        # Both attempts write an order. Only the first emits a notification.
        write_json(workspace / "policy.json", dict(deduplicate_order=False, deduplicate_message=True))
        channels = root / "handoffs"
        pins, cls.examples = [], {}
        for task, fact, pointer in (("plain", None, None), ("partial", "notifications", "/notifications"),
                                    ("wrong", "orders", "/notifications"), ("right", "orders", "/orders")):
            profile = DEMO["profile"](root, "orders", "source")
            contract = profile["contract"]
            if fact:
                contract["checks"][0]["adapter"]["raw_bindings"] = [
                    dict(fact=fact, file="readback.json", pointer=pointer, compare="array_length")]
            draft = compile_draft(profile, contract["goal"], task, {}, "zh")
            confirmation = confirm(draft, draft["sha256"])
            product.create(task, draft["data"]["contract"], workspace)
            result = product.verify(task, channels=channels)
            pins.append(result["channel_capture"]["plan_sha256"])
            run = result["request"]["attempt_id"]
            report = render_both(product.root, task, run, draft, confirmation)
            cls.examples[task] = draft, report, result["m_verdict"]
        cls.out = root / "guide"
        build_dossier(product.root, cls.out, {k: "orders" for k in cls.examples}, channels=channels, pins=pins,
                      portable=True, web=True)
        cls.saved = snapshot(cls.out / "index.html")

    def test_draft_and_report_disclose_the_selected_field_and_unrelated_bindings(self):
        for lang, unbound, count in (("zh", "未指定原件核对", "按行计数"), ("en", "No source comparison", "Count rows")):
            previews = {}
            for task, (draft, report, verdict) in self.examples.items():
                self.assertEqual(verdict, "PENDING" if task == "right" else "PASS")
                previews[task] = preview(draft, lang)
                for text in (previews[task], report[lang]):
                    line, = (s for s in text.splitlines() if "/facts/orders" in s)
                    if task in ("plain", "partial"):
                        self.assertIn(unbound, line)
                        self.assertNotIn("/notifications", line)
                        self.assertEqual("readback.json" in text, task == "partial" or text == report[lang])
                    else:
                        self.assertIn("readback.json", line)
                        self.assertIn("/orders" if task == "right" else "/notifications", line.split("readback.json")[1])
                        self.assertIn(count, line)
            self.assertIn("/notifications", previews["partial"])
            self.assertNotIn("PENDING", previews["right"])
            self.assertIn("原件 2 行" if lang == "zh" else "2 source rows", self.examples["right"][1][lang])

    def test_one_attempt_one_source_and_separate_channel_endpoints(self):
        rows = [self.saved.scope("task/" + k, rule_id="one-orders")["attempts"]["items"][0] for k in self.examples]
        self.assertEqual(len({row["candidate_sha256"] for row in rows}), 1)
        self.assertEqual(len({row["left"]["version"] for row in rows}), 1)
        self.assertEqual([row["left"]["adopted"] for row in rows], ["1", "1", "1", None])
        self.assertEqual([row["left"]["source_check"]["status"] for row in rows],
                         ["unbound", "unbound", "match", "different"])
        self.assertEqual(rows[2]["left"]["source_check"]["pointer"], "/notifications")
        self.assertEqual(rows[3]["left"]["source_check"]["pointer"], "/orders")
        reverse = trace.query(self.saved.review, rows[0]["left"]["version"])
        for row in rows:
            op = row["left"]
            node = self.saved.nodes[row["node"]]
            self.assertEqual(node["rules"][0]["left"]["source_check"], op["source_check"])
            self.assertNotIn("source_check", row["right"])
            run, = [run for run in reverse["runs"] if run["node"] == node["id"]]
            dep, = [dep for dep in run["dependencies"] if dep["rule_id"] == row["rule_id"]]
            self.assertEqual(dep["source_check"], op["source_check"])
            slot, = op["handoffs"]
            self.assertTrue(slot["pinned"])
            for side in ("sent", "received"):
                link, = slot[side]
                self.assertEqual(link["value_json"], "1")
                self.assertEqual(self.saved.record(row["node"], link["file_id"], link["sha256"],
                                                   link["pointer"])["text"]["items"], "1")
            self.assertNotEqual(slot["sent"][0]["file_id"], slot["received"][0]["file_id"])

    def test_repinned_projection_cannot_promote_an_unbound_sibling(self):
        review = deepcopy(self.saved.review)
        node, = [n for n in review["nodes"] if n["kind"] == "attempt" and n["task_id"] == "partial"]
        node["rules"][0]["left"]["source_check"] = dict(fact="orders", status="match", pointer="/notifications")
        path = self.out / "altered.html"
        path.write_bytes(page.render(self.out, review, "zh"))
        with self.assertRaisesRegex(ValueError, "Field source"):
            snapshot(path)

    def test_keyed_rows_and_nested_operands_preserve_both_pointers(self):
        spec = dict(fact="a/b~", file="rows.json", pointer="/items", row_key="/key", compare="exact")
        result = dict(fact="a/b~", file="rows.json", pointer="/1/items", compare="exact", status="match")
        path = "/facts/a~1b~0/qty"
        describe = raw_bindings.describe
        self.assertEqual(describe(path, None)["status"], "unverified")
        self.assertEqual(describe(path, [spec])["status"], "declared")
        self.assertEqual(describe(path, [spec], [])["status"], "unverified")
        self.assertEqual(describe(path, [spec], [result, result])["status"], "unverified")
        source = describe(path, [spec], [result])
        self.assertEqual((source["scope"], source["pointer"], source["resolved_pointer"]),
                         ("parent_fact", "/items", "/1/items"))
