"""Follow the generated guide back to the product's retained files."""
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import unquote

from yanji import channels, exchange, revision
from yanji.dossier import build_dossier
from yanji.examples import demo, sample
from yanji.inspection import page
from yanji.inspection.snapshot import Snapshot
from yanji.reconcile import reconcile
from yanji.store import read_json, write_json
from yanji.workflow import Product


def inventory(root):
    return {p.relative_to(root): (p.stat().st_mtime_ns, sha256(p.read_bytes()).digest() if p.is_file() else None)
            for p in root.rglob("*")}


def files(node):
    return [file for group in node["sections"].values() for file in group]


class DossierTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        example = tempfile.TemporaryDirectory()
        cls.addClassCleanup(example.cleanup)
        cls.original = Path(example.name) / "example"
        demo(cls.original)
        Product(cls.original / "host").deliver("demo", cls.original / "second")

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.host = shutil.copytree(self.original / "host", self.root / "project #1")
        self.task = self.host / "demo"
        self.out = self.root / "index"
        self.handoffs = self.root / "handoffs"
        self.operator = self.root / "operator"

    def check_links(self, index, out):
        self.assertEqual(read_json(out / "index.json"), index)
        # Keep the caller's TEMP spelling when exercising the product. Compare resolved
        # paths on both sides here because Windows may supply the same root as an 8.3 alias.
        roots = tuple(p.resolve(strict=True) for p in (out, self.host, self.handoffs, self.operator) if p.is_dir())
        paths = set()
        for page in out.rglob("README.md"):
            for link in re.findall(r"\]\(([^)\s]+)\)", page.read_text(encoding="utf-8")):
                path = (page.parent / unquote(link)).resolve()
                self.assertTrue(path.is_file(), path)
                self.assertTrue(any(path.is_relative_to(root) for root in roots), (path, roots))
                paths.add(path)
        refs = list((index["channels"] or {}).get("records", []))
        refs += [attachment for ref in refs for attachment in ref["attachments"]]
        for module in index["modules"]:
            for task in module["tasks"]:
                for node in [task, *task["runs"]]:
                    self.assertIn(out.resolve(strict=True) / node["directory"] / "README.md", paths)
                    self.assertEqual([key[:2] for key in node["sections"]], [f"{i:02}" for i in range(9)])
                    refs.extend(files(node))
        for ref in refs:
            self.assertFalse(Path(ref["path"]).is_absolute())
            path = (out / ref["path"]).resolve()
            self.assertIn(path, paths)
            self.assertEqual(sha256(path.read_bytes()).hexdigest(), ref["sha256"])
            if "pointer" in ref:
                value = json.loads(path.read_bytes())
                for part in ref["pointer"].split("/")[1:]:
                    value = value[int(part) if isinstance(value, list) else part]

    def operator_files(self):
        self.operator.mkdir()
        first, second = sorted((self.task / "attempts").iterdir())
        request = read_json(second / "request.json")
        contract = read_json(second / "contract.json")
        common = dict(task_id="demo", contract_sha256=request["contract_sha256"])
        draft = exchange.make("draft", **common, object_id=contract["id"], run_id="draft-1", version=None,
                              data=dict(intent="Do not double charge", contract=contract, context={}))
        note = dict(**common, decision="allow", issued_at=request["created_at"], scope="Local only")
        decision = dict(**common, attempt_id=second.name, candidate_sha256=request["candidate_sha256"],
                        action="local_export", decision="hold", destination="unused", recorded_at=request["created_at"])
        return first, second, {
            "confirmation": exchange.reply(draft, "confirmation", {"decision": "confirm_draft"}),
            "draft": draft, "start": dict(**note, action="check", previous_attempt=None),
            "repair": dict(**note, action="repair", previous_attempt=first.name), "choice": decision}

    def register(self, docs):
        records = []
        for name, doc in docs.items():
            path = self.operator / (name + ".json")
            write_json(path, doc)
            records.append(("demo", path))
        return records

    def test_operator_files_are_read_only_and_decisions_follow_exact_attempts(self):
        first, second, docs = self.operator_files()
        records = self.register(docs)
        before = inventory(self.operator)
        for lang in ("en", "zh"):
            out = self.out / lang
            index = build_dossier(self.host, out, {"demo": "test"}, lang=lang, operator_records=records + records)
            self.check_links(index, out)
            task = index["modules"][0]["tasks"][0]
            roles = lambda n: [r["role"] for r in files(n) if r.get("origin") == "operator"]
            self.assertCountEqual(roles(task), ["draft", "confirmation", "check_permission", "repair_permission",
                                                 "delivery_decision"])
            for run in task["runs"]:
                expected = ["draft", "confirmation"] if run["kind"] == "attempt" else []
                if run["run_id"] == second.name:
                    expected.append("delivery_decision")
                self.assertCountEqual(roles(run), expected)
            self.assertEqual(next(r["previous_attempt"] for r in files(task)
                                  if r.get("role") == "repair_permission"), first.name)
            self.assertEqual({i["code"] for i in index["findings"]}, {"DELIVERY_NOT_REQUESTED"})
            for node in ({"directory": ""}, task, task["runs"][1]):
                text = (out / node["directory"] / "README.md").read_text(encoding="utf-8")
                self.assertIn("Hold delivery" if lang == "en" else "暂缓交付", text)
            self.assertTrue(all(run["published"] for run in task["runs"] if run["kind"] == "delivery"))
        self.assertEqual(before, inventory(self.operator))

    def test_operator_records_cannot_borrow_the_same_contract_or_candidate(self):
        first, second, docs = self.operator_files()
        original = docs.pop("choice")
        wrong = dict(docs["draft"], run_id="another")
        docs["draft"] = exchange.make("draft", **{k: wrong[k] for k in
            ("task_id", "contract_sha256", "object_id", "run_id", "version", "data")})
        docs["repair"]["previous_attempt"] = "unknown"
        for key, value in (("task_id", "other"), ("contract_sha256", "0" * 64), ("attempt_id", "unknown"),
                           ("candidate_sha256", "0" * 64), ("action", "check"), ("decision", "auto")):
            docs[key] = {**original, key: value}
        docs["earlier"] = dict(original, attempt_id=first.name)
        records = self.register(docs)
        records.append(("demo", self.operator / "missing.json"))
        result = build_dossier(self.host, self.out, {"demo": "ledger"}, operator_records=records)
        self.check_links(result, self.out)
        task = result["modules"][0]["tasks"][0]
        self.assertEqual(sum(i["code"] == "DOSSIER_UNMATCHED" for i in result["findings"]), len(docs) - 2)
        self.assertIn("DOSSIER_OMITTED", {i["code"] for i in result["findings"]})
        self.assertEqual(sum(ref.get("matched") is False for ref in files(task)), len(docs) - 2)
        self.assertEqual({r.get("role") for run in task["runs"] for r in files(run)
                          if r.get("origin") == "operator"}, {"draft"})
        self.assertIn("No delivery decision linked", (self.out / "README.md").read_text(encoding="utf-8"))

    def test_two_choices_for_one_attempt_stay_separate_and_a_link_is_not_followed(self):
        _, _, docs = self.operator_files()
        note = docs["choice"]
        records = self.register({"a": note, "b": dict(note, decision="decline")})
        linked = self.operator / "linked.json"
        unrelated = self.root / "private.json"
        write_json(unrelated, dict(note, decision="export"))
        os.link(unrelated, linked)
        with self.assertRaises(ValueError):
            build_dossier(self.host, self.out, {"demo": "ledger"}, operator_records=[("other", linked)])
        result = build_dossier(self.host, self.out, {"demo": "ledger"}, operator_records=records + [("demo", linked)])
        self.assertTrue({"DOSSIER_DECISIONS", "DOSSIER_OMITTED"} <= {item["code"] for item in result["findings"]})
        text = (self.out / "README.md").read_text(encoding="utf-8")
        self.assertIn("Hold delivery / Decline delivery", text)
        self.assertNotIn("Allow local export", text)

    def test_product_history_read_only_with_separate_runs_and_two_exports(self):
        before = inventory(self.host)
        with patch("yanji.store.TaskStore.__init__", side_effect=AssertionError), \
             patch("yanji.delivery_review._artifact", side_effect=AssertionError):
            result = build_dossier(self.host, self.out, {"demo": "ledger"})
        self.assertEqual(before, inventory(self.host))
        self.check_links(result, self.out)
        self.assertNotIn("delivery_eligible", result)
        self.assertNotIn("verdict", result)
        self.assertEqual({item["code"] for item in result["findings"]}, {"DELIVERY_NOT_REQUESTED"})
        task = result["modules"][0]["tasks"][0]
        failed, fixed, agent, first, second = task["runs"]
        finished = [e["data"]["delivery_id"] for f in sorted((self.host / "demo/events").glob("*.json"))
                    if (e := read_json(f))["kind"] == "DELIVERY_FINISHED"]
        exports = {x["run_id"]: x for x in (first, second)}
        expected = [failed, agent, fixed, *(exports[key] for key in finished)]
        self.assertEqual([step["node"].split("/")[-1] for step in task["event_order"]],
                         [run["run_id"] for run in expected])
        for directory in ("", task["directory"]):
            text = (self.out / directory / "README.md").read_text(encoding="utf-8")
            positions = [text.index("[" + run["run_id"] + "]") for run in expected]
            self.assertEqual(positions, sorted(positions))
            for step in task["event_order"]:
                self.assertIn("Task event #" + str(step["sequence"]), text)
        self.assertEqual([failed["source_verdict"], fixed["source_verdict"]], ["FAIL", "PASS"])
        raw = {ref["name"] for ref in failed["sections"]["03-original-observations"]}
        self.assertIn("checks/domain/request.json", raw)
        self.assertIn("checks/domain/concurrent/caller-a.stdout.txt", raw)
        self.assertIn("observations.json", {r["name"] for r in failed["sections"]["04-checker"]})
        self.assertEqual(agent["action"], "candidate")
        self.assertNotEqual(first["delivery_id"], second["delivery_id"])
        for delivery in (first, second):
            self.assertEqual(delivery["attempt_id"], fixed["run_id"])
            self.assertTrue(delivery["published"])
            self.assertEqual(delivery["readback"], "NOT_REQUESTED")
            self.assertIn("outcome.json", {r["name"] for r in delivery["sections"]["08-delivery"]})
            verdicts = {r["name"] for r in delivery["sections"]["05-verdict"]}
            self.assertTrue({"source/acceptance-report.json", "received.json"} <= verdicts)

    def test_snapshot_keeps_each_ledger_and_export_with_its_recorded_owner(self):
        build_dossier(self.host, self.out, {"demo": "ledger"}, web=True, portable=True)
        entry = self.out / "index.html"
        original = Snapshot(entry, sha256(entry.read_bytes()).hexdigest())
        target = self.root / "repinned.html"
        early = deepcopy(original.review)
        for fid, key in early["store_paths"].items():
            early["files"][fid]["store_key"] = key
        del early["store_paths"]
        early["store_keys"] = "yanji-store-keys/1"
        raw = page.render_snapshot(early, original.previews, "en")
        target.write_bytes(raw)
        self.assertEqual(Snapshot(target, sha256(raw).hexdigest()).nodes, original.nodes)
        for kind, name in (("attempt", "checks/domain/concurrent/snapshot.json"),
                           ("delivery", "outcome.json"), ("delivery", "receipt.json"),
                           ("delivery", "received.json"), ("delivery", "request.json"),
                           ("attempt", "contract.json")):
            with self.subTest(kind=kind, name=name):
                review = deepcopy(original.review)
                a, b = [r for n in review["nodes"] if n["kind"] == kind
                        for r in n["records"] if r["name"] == name and not r.get("origin")]
                self.assertNotEqual(a["file"], b["file"])
                for ref in (a, b):
                    self.assertTrue(review["store_paths"][ref["file"]].endswith("/" + name))
                    self.assertEqual(set(review["files"][ref["file"]]), {"path", "sha256", "source_mode"})
                if name == "contract.json":
                    self.assertEqual(review["files"][a["file"]]["sha256"], review["files"][b["file"]]["sha256"])
                a["file"], b["file"] = b["file"], a["file"]
                raw = page.render_snapshot(review, original.previews, "en")
                target.write_bytes(raw)
                with self.assertRaisesRegex(ValueError, "Store record owner"):
                    Snapshot(target, sha256(raw).hexdigest())
                # Old portable readers have no store keys. Check the receipts and IDs separately.
                if name != "contract.json":
                    del review["store_paths"]
                    raw = page.render_snapshot(review, original.previews, "en")
                    target.write_bytes(raw)
                    with self.assertRaisesRegex(ValueError, "Attempt receipt|Delivery record|Delivery receipt"):
                        Snapshot(target, sha256(raw).hexdigest())

    def test_snapshot_preserves_discrepancies_recorded_before_collection(self):
        run = sorted((self.host / "demo/attempts").iterdir())[-1]
        receipt = next((self.host / "demo/deliveries").glob("*/receipt.json"))
        for path in (run / "checks/domain/concurrent/snapshot.json", receipt):
            path.write_bytes(path.read_bytes() + b"\n")
        build_dossier(self.host, self.out, {"demo": "ledger"}, web=True, portable=True)
        entry = self.out / "index.html"
        saved = Snapshot(entry, sha256(entry.read_bytes()).hexdigest())
        for key, expected in (("attempt/demo/" + run.name, "ATTEMPT_FILES_MISMATCH"),
                              ("delivery/demo/" + receipt.parent.name, "DELIVERY_RECEIPT_MISMATCH")):
            self.assertIn(expected, {r["code"] for r in saved.nodes[key]["findings"]})
            self.assertEqual(saved.nodes[key]["source_verdict"], "PASS")

    def test_both_languages_keep_missing_conflicting_and_unsafe_records_visible(self):
        received = next((self.task / "deliveries").glob("*/received.json"))
        write_json(received, {**read_json(received), "m_verdict": "FAIL"}, replace=True)
        missing = next((self.task / "attempts").glob("*/acceptance/acceptance-report.json"))
        missing.unlink()
        external = self.root / "external"
        external.write_bytes(b"unrelated")
        os.link(external, missing.parent / "linked")
        before = inventory(self.host)
        for lang in ("en", "zh"):
            out = self.out / lang
            result = build_dossier(self.host, out, {"demo": "ledger"}, lang=lang)
            self.check_links(result, out)
            self.assertTrue(all("zh" not in issue for issue in result["findings"]))
            self.assertTrue({"DELIVERY_VERDICT_MISMATCH", "ATTEMPT_MISSING_FILE", "DOSSIER_OMITTED"}
                            <= {issue["code"] for issue in result["findings"]})
            runs = result["modules"][0]["tasks"][0]["runs"]
            self.assertFalse(any(ref["name"].endswith("/linked") for run in runs for ref in files(run)))
            page = (out / "README.md").read_text(encoding="utf-8")
            self.assertIn("M reported PASS. The recipient recorded FAIL." if lang == "en"
                          else "M 原始判定 PASS，接收方记录 FAIL。", page)
            self.assertIn("DELIVERY_VERDICT_MISMATCH", page)
        self.assertEqual(before, inventory(self.host))

    def test_channels_match_exact_coordinates_only_and_keep_other_tasks(self):
        attempt = next((self.task / "attempts").iterdir())
        request = read_json(attempt / "request.json")
        scope = dict(task_id="demo", object_id=read_json(attempt / "contract.json")["id"],
                     run_id=attempt.name, version=request["candidate_sha256"],
                     contract_sha256=request["contract_sha256"])
        slot = channels.transfer("check", "checker_findings")
        plan = channels.plan(**scope, transfers=[slot])
        channels.record(self.handoffs, plan)
        attachment = {"path": "output (1).txt", "sha256": sha256(b"observed").hexdigest()}
        record = channels.record(self.handoffs, channels.endpoint("sent", **scope, route=slot,
                                 payload={"value": "observed"}, plan_sha256=plan["sha256"], evidence=[attachment]),
                                 attachments={attachment["path"]: b"observed"})
        for changes in ({"version": "f" * 64}, {"contract_sha256": "0" * 64},
                        {"object_id": "elsewhere"}, {"task_id": "other"}, {"run_id": "other-run"}):
            channels.record(self.handoffs, channels.plan(**{**scope, **changes}, transfers=[slot]))
        delivery = next((self.task / "deliveries").iterdir())
        received = read_json(delivery / "received.json")
        second = channels.plan(**{**scope, "run_id": delivery.name, "version": received["candidate_sha256"]},
                               transfers=[channels.transfer("delivery", "delivery", delivery_id=delivery.name)])
        channels.record(self.handoffs, second)
        before = inventory(self.handoffs)
        result = build_dossier(self.host, self.out, {"demo": "ledger"}, channels=self.handoffs)
        self.check_links(result, self.out)
        self.assertIn("No independent plan digest", (self.out / "README.md").read_text(encoding="utf-8"))
        rows = result["channels"]["records"]
        self.assertEqual(len(rows), 8)
        self.assertEqual(sum("matched_run" in row for row in rows), 3)
        self.assertTrue(any(not row["task_id_in_selection"] for row in rows))
        issues = result["findings"]
        self.assertEqual(sum(item["code"] == "DOSSIER_COORDINATES" for item in issues), 3)
        self.assertIn("MISSING", {item["code"] for item in issues})
        runs = {r["run_id"]: r for r in result["modules"][0]["tasks"][0]["runs"]}
        self.assertIn("sent", {r.get("side") for r in runs[attempt.name]["sections"]["04-checker"]})
        self.assertIn("plan", {r.get("side") for r in runs[delivery.name]["sections"]["00-index"]})
        self.assertEqual(sum(len(row["attachments"]) for row in rows), 1)
        self.assertEqual(before, inventory(self.handoffs))
        (record.parent / attachment["path"]).write_bytes(b"changed")
        before = inventory(self.handoffs)
        pinned = build_dossier(self.host, self.root / "pinned", {"demo": "ledger"}, channels=self.handoffs,
                               pins=["a" * 64])
        self.assertTrue({"ATTACHMENT", "MISSING_PLAN"} <= {issue["code"] for issue in pinned["findings"]})
        self.assertFalse(any(row["attachments"] for row in pinned["channels"]["records"]))
        self.assertEqual(before, inventory(self.handoffs))

    def test_new_task_and_real_revision_approval_have_no_invented_runs(self):
        example = sample("ledger", self.root / "sample")
        product = Product(self.host)
        key = self.root / "operator.key"
        revision.create_operator_key(key)
        contract = read_json(Path(example["contract"]))
        product.create("draft", contract, Path(example["workspace"]), revision_key=key)
        proposal = product.propose_revision("draft", {**contract, "version": contract["version"] + 1})
        decisions = [{"change_id": c["change_id"], "action": c["required_action"], "reason": "Reviewed"}
                     for c in proposal["changes"]]
        product.revise("draft", proposal["proposal_id"], revision.authorize(proposal, key, decisions), key)
        key.unlink()
        result = build_dossier(self.host, self.out, {"draft": "../../a", "demo": "b"})
        self.check_links(result, self.out)
        self.assertEqual(len(result["modules"]), 2)
        task = result["modules"][0]["tasks"][0]
        self.assertFalse(task["runs"])
        self.assertIn("/authorization", [r.get("pointer") for r in task["sections"]["07-human-decision-authorization"]])
        self.assertFalse((self.root / "a").exists())

    def test_bad_roots_existing_output_and_write_failure_leave_originals_untouched(self):
        self.handoffs.mkdir()
        existing = self.root / "existing"
        existing.mkdir()
        before = inventory(self.root)
        for target in (self.host / "inside", self.handoffs / "inside", existing):
            with self.assertRaises((ValueError, FileExistsError)):
                build_dossier(self.host, target, {"demo": "ledger"}, channels=self.handoffs)
        for tasks in ({}, {"../demo": "ledger"}, {"missing": "ledger"}):
            with self.assertRaises(ValueError):
                build_dossier(self.host, self.out, tasks)
        self.assertEqual(before, inventory(self.root))
        before = inventory(self.host)
        with patch("yanji.dossier._write", side_effect=OSError("unavailable")), self.assertRaises(OSError):
            build_dossier(self.host, self.out, {"demo": "ledger"})
        self.assertEqual(before, inventory(self.host))

    def test_changed_between_reconciliation_and_linking_is_reported(self):
        example = sample("ledger", self.root / "example")
        Product(self.host).create("draft", read_json(Path(example["contract"])), Path(example["workspace"]))

        from yanji import dossier
        files = dossier._files
        def concurrent_update(task, omitted):
            snapshot = list(files(task, omitted))
            if not changed:
                changed.append(True)
                path = task / "state.json"
                path.write_bytes(path.read_bytes() + b"\n")
            return iter(snapshot)

        changed = []
        with patch("yanji.dossier._files", side_effect=concurrent_update), patch.dict(
                "sys.modules", {"yanji.reconcile": None}):
            result = build_dossier(self.host, self.out, {"draft": "ledger"})
        self.check_links(result, self.out)
        self.assertIn("DOSSIER_CHANGED", {issue["code"] for issue in result["findings"]})
        self.assertIn("Reconciliation may be stale", (self.out / "README.md").read_text(encoding="utf-8"))
