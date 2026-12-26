"""Trace selected originals without treating a shared checker as a shared decision."""
from contextlib import redirect_stdout
from copy import deepcopy
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
from runpy import run_path
import shutil
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from yanji import exchange, json_values
from yanji.__main__ import main
from yanji.dossier import build_dossier
from yanji.inspection import all_tasks, page
from yanji.inspection.snapshot import Snapshot
from yanji.inspection.bindings import field, NO_VALUE, show
from yanji.inspection.trace import query


ROOT = Path(__file__).resolve().parents[1]
DEMO = run_path(str(ROOT / "scripts/try_dossier.py"))


def read(path):
    return json_values.loads(path.read_bytes())


def signature(paths):
    return {p: sha256(p.read_bytes()).hexdigest() for root in paths for p in root.rglob("*") if p.is_file()}


class ComponentReview(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.home = Path(temp.name).resolve()
        cls.args = DEMO["example"](cls.home / "live")
        cls.base = cls.args["store"]
        cls.out = cls.home / "zh"
        paths = [cls.base, cls.args["channels"], cls.home / "live/operator"]
        before = signature(paths)
        build_dossier(**cls.args, output=cls.out)
        cls.unchanged = before == signature(paths)
        cls.review = read(cls.out / "review.json")
        cls.version = cls.review["reverse"]["versions"][0]["sha256"]

    def attempts(self, task, review=None):
        return [n for n in (review or self.review)["nodes"] if n["kind"] == "attempt" and n["task_id"] == task]

    def variant(self, task="stock"):
        temp = TemporaryDirectory(dir=self.home)
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        shutil.copytree(self.base / task, root / "store" / task)
        attempt = next((root / "store" / task / "attempts").glob("*"))
        return root, attempt

    def rebuild(self, root, task="stock"):
        build_dossier(root / "store", root / "view", {task: "review"}, review=True)
        return read(root / "view/review.json")

    def test_independent_inventory_bilingual_scope_and_bytes(self):
        self.assertTrue(self.unchanged)
        plan = read(ROOT / "casebook/cases/component-review/plan.json")
        self.assertEqual([c["id"] for c in self.review["components"]], list(plan["components"]))
        self.assertEqual({r["channel"] for r in self.review["routes"]}, set(exchange.ROUTES))
        self.assertTrue(all(r["components"] for r in self.review["routes"]))
        self.assertEqual(set(all_tasks(self.base)), set(self.args["tasks"]))
        for ref in self.review["files"].values():
            self.assertEqual(sha256((self.out / ref["path"]).read_bytes()).hexdigest(), ref["sha256"])
        compare = self.home / "en"
        build_dossier(output=compare, **{**self.args, "lang": "en"})
        other = read(compare / "review.json")
        # Timestamped reconciliation snapshots have different hashes. Originals and business views agree.
        for key in ("nodes", "components", "reverse", "routes", "selected_tasks"):
            self.assertEqual(self.review[key], other[key], key)

    def test_current_registrations_are_not_attempts(self):
        version, = self.review["reverse"]["versions"]
        self.assertEqual(version["kind"], "pack")
        current = query(self.review, self.version)
        self.assertEqual(len(current["registrations"]), 5)
        self.assertEqual(len(current["runs"]), 5)
        self.assertFalse(self.attempts("planned"))
        self.assertTrue(all(u["execution"] == "recorded" and u["archive"] == "retained"
                            for u in current["runs"]))
        self.assertEqual(len({u["configuration"] for u in current["runs"]}), 4)
        self.assertEqual([n["source_verdict"] for n in self.attempts("confirm")], ["FAIL", "PASS"])
        self.assertEqual({n["kind"] for n in self.review["nodes"]},
                         {"project", "module", "task", "agent", "attempt"})

    def test_equal_check_id_and_pack_do_not_join_different_questions(self):
        report = query(self.review, self.version, pointer="/facts/notifications", equals=1)
        stock, = [use for use in report["runs"] if use["task_id"] == "stock"]
        self.assertFalse(stock["requested_path_recorded"])
        rows = [d for use in report["runs"] for d in use["dependencies"]]
        self.assertEqual(sorted(d["condition"] for d in rows), ["differs", "matches", "matches", "unknown"])
        self.assertTrue(all(d["rule_id"] == "one-notifications" for d in rows))
        pending, = self.attempts("receipt")
        self.assertEqual(pending["source_verdict"], "PENDING")
        self.assertEqual(pending["rules"][0]["status"], "NOT_EVALUATED")
        coverage, request, attempt = pending["checks"][0]["evidence_rules"]
        self.assertEqual((coverage["status"], coverage["observed"], coverage["expected"]),
                         ("FAIL", '"PARTIAL"', '"COMPLETE"'))
        self.assertEqual((request["status"], attempt["status"]), ("PASS", "PASS"))
        linked = next(r for r in report["runs"] if r["task_id"] == "receipt")
        self.assertEqual(linked["evidence_rules"][0], coverage)
        claim = pending["rules"][0]["left"]
        self.assertEqual((claim["reported"], claim["validity"], claim["adopted"]), ("2", False, None))
        changed, = self.attempts("retry")
        self.assertEqual([item["code"] for item in changed["findings"]], ["DIFFERENT"])
        self.assertIn("/value/data/facts/notifications", changed["findings"][0]["en"])
        endpoints = [r for r in changed["records"] if r.get("channel") == "checker_findings"]
        self.assertCountEqual([(r["side"], r["values"]["/facts/notifications"]) for r in endpoints],
                              [("sent", "2"), ("received", "1")])
        self.assertIn({"field": "/value/data/facts/notifications", "sent": "2", "received": "1"},
                      changed["findings"][0]["changes"])
        self.assertEqual(len(changed["handoffs"]), 5)
        checks = [h for h in changed["handoffs"] if h["channel"] in ("check_request", "checker_findings")]
        self.assertEqual(len(checks), 2)
        self.assertEqual({h["channel"] for h in changed["handoffs"]},
                         {"requirements", "check_request", "checker_findings", "verdict_report", "original"})
        self.assertTrue(all(len(h["sent"]) == len(h["received"]) == 1 and h["pinned"]
                            for h in checks))

    def test_snapshot_reconciles_each_end_and_decision_before_serving(self):
        previews = page._previews(self.out, self.review)
        path = self.home / "repinned.html"

        def load(review):
            data = page.render_snapshot(review, previews, "zh")
            path.write_bytes(data)
            return Snapshot(path, sha256(data).hexdigest())

        saved = load(self.review)
        history = saved.nodes["task/confirm"]["event_order"]
        index = read(self.out / "index.json")
        confirm = next(t for m in index["modules"] for t in m["tasks"] if t["task_id"] == "confirm")
        self.assertEqual(confirm["event_order"], history)
        text = (self.out / confirm["directory"] / "README.md").read_text(encoding="utf-8")
        markers = [text.index("任务事件 #" + str(event["sequence"])) for event in history]
        self.assertEqual(markers, sorted(markers))
        self.assertEqual([saved.nodes[e["node"]]["kind"] for e in history], ["attempt", "agent", "attempt"])
        for entry in history:
            row = saved.scope(entry["node"])["scope"]["task_event"]
            self.assertEqual(row["sequence"], entry["sequence"])
            recorded = saved.record(row["node"], row["file_id"], row["sha256"], pointer="/sequence")
            self.assertEqual(recorded["text"]["items"], str(entry["sequence"]))
        changed = deepcopy(self.review)
        next(n for n in changed["nodes"] if n["id"] == "task/confirm")["event_order"].reverse()
        with self.assertRaisesRegex(ValueError, "History"):
            load(changed)
        pending, = self.attempts("receipt")
        evidence = next(r["file"] for r in pending["records"] if r["name"] == pending["checks"][0]["evidence"])
        self.assertIn("/facts/notifications", saved.previews[evidence]["absent"])
        observation = next(r["file"] for r in pending["records"] if r["name"] == "observations.json")
        valid = pending["rules"][0]["left"]["validity_pointer"]
        self.assertEqual(valid, "/retry/fact_validity/notifications")
        self.assertEqual(saved.previews[observation]["fields"][valid], "false")
        cases = (
            ("handoff references", lambda h, tx, d: h.update(sent=h["received"], received=h["sent"])),
            ("handoff references", lambda h, tx, d: h.update(sent=[])),
            ("handoff references", lambda h, tx, d: h["sent"].append(h["sent"][0])),
            ("handoff references", lambda h, tx, d: h.update(sent=[d["file"]])),
            ("handoff plan reference", lambda h, tx, d: h.update(plan=h["sent"])),
            ("handoff row", lambda h, tx, d: h.update(pinned=False)),
            ("handoff role", lambda h, tx, d: tx.update(side="received")),
            ("handoff values", lambda h, tx, d: tx["values"].update({"/facts/notifications": "1"})),
            ("decision record", lambda h, tx, d: d.update(decision="export")),
            ("decision attempt", lambda h, tx, d: d.update(attempt_id="other")),
        )
        for i, (error, mutate) in enumerate(cases):
            review = deepcopy(self.review)
            stock, = self.attempts("stock", review)
            retry, = self.attempts("retry", review)
            route = next(r for r in retry["handoffs"] if r["channel"] == "checker_findings")
            sent = next(r for r in retry["records"] if r["file"] == route["sent"][0])
            decision = next(r for r in stock["records"] if r.get("role") == "delivery_decision")
            mutate(route, sent, decision)
            with self.subTest(i=i), self.assertRaisesRegex(ValueError, error):
                load(review)
        for task, key, value, error in (
            ("retry", "reported", "9", "reply"), ("retry", "observed", "9", "observation"),
            ("retry", "evidence", "9", "evidence"), ("retry", "adopted", "9", "adopted"),
            ("retry", "validity", False, "validity"), ("receipt", "evidence", "null", "evidence"),
        ):
            review = deepcopy(self.review)
            node, = self.attempts(task, review)
            node["rules"][0]["left"][key] = value
            with self.subTest(task=task, key=key), self.assertRaisesRegex(ValueError, "operand " + error):
                load(review)
        review = deepcopy(self.review)
        retry, = self.attempts("retry", review)
        retry["records"].reverse()
        retry["handoffs"].reverse()
        reordered = load(review)
        self.assertEqual(reordered.scope(retry["id"])["scope"]["findings_here"], ["DIFFERENT"])

        for case in ("intent", "author", "version", "direction", "zh", "en", "omitted"):
            with self.subTest(case=case):
                review = deepcopy(self.review)
                stock, = self.attempts("stock", review)
                retry, = self.attempts("retry", review)
                draft = next(r for r in stock["records"] if "intent" in r)
                note = next(r for r in review["nodes"][0]["records"] if "declaration" in r)
                finding, = retry["findings"]
                if case == "intent":
                    draft["intent"] = "Two orders are fine."
                elif case == "author":
                    note["declaration"]["author"] = "Other author"
                elif case == "version":
                    note["matched"] = not note["matched"]
                elif case == "direction":
                    finding["changes"][0].update(sent="1", received="2")
                elif case == "omitted":
                    retry["findings"].clear()
                    from yanji.inspection.trace import reverse_index
                    review["reverse"] = reverse_index(review["nodes"])
                    # Also regenerate the linked field list. This must fail on the absent finding.
                    previews = page._previews(self.out, review)
                else:
                    finding[case] = "1 → 2"
                with self.assertRaisesRegex(ValueError, "operator request|checker (declaration|note)|handoff differences"):
                    load(review)

    def test_operator_plan_and_attachments_remain_bound_to_their_own_endpoints(self):
        from yanji import channels
        from yanji.inspection.inbox import Inbox
        stock, = self.attempts("stock")
        identity = {k: stock[k] for k in ("task_id", "object_id", "contract_sha256", "run_id")}
        identity["version"] = stock["candidate_sha256"]
        slot = channels.transfer("notice", "original", delivery_id=stock["run_id"])
        plan = channels.plan(**identity, transfers=[slot])
        journal = self.home / "operator-journal"
        channels.record(journal, plan)
        raw = b'{"count":10000000000000001}'
        digest = sha256(raw).hexdigest()
        for side in ("sent", "available"):
            record = channels.endpoint(side, **identity, route=slot, plan_sha256=plan["sha256"],
                                       payload={"label": "count"}, evidence=[dict(path="copy.json", sha256=digest)])
            channels.record(journal, record, attachments={"copy.json": raw})
        edition = Inbox(self.base, self.home / "operator-inbox", channels=journal, pins=[plan["sha256"]]).refresh()
        saved = Snapshot(Path(edition["page"]), edition["sha256"])
        node = stock["id"]
        endpoints = [r for r in saved.nodes[node]["records"] if r.get("attachments")]
        self.assertEqual({r["side"] for r in endpoints}, {"sent", "available"})
        self.assertEqual(len({r["attachments"][0]["file"] for r in endpoints}), 2)
        for endpoint in endpoints:
            row = saved._record_summary(endpoint, "channels")
            child, = row["attachments"]
            self.assertTrue(child["linked"])
            self.assertEqual(child["sha256"], digest)
            data = saved.record(node, child["file_id"], digest, pointer="/count")
            self.assertEqual(data["attachment_of"], [endpoint["file"]])
            self.assertEqual(data["text"]["items"], "10000000000000001")
            with self.assertRaisesRegex(ValueError, "record binding"):
                saved.record("task/stock", child["file_id"], digest)
        endpoints[0]["attachments"][0]["name"] = "other.json"
        path = self.home / "swapped-attachment.html"
        data = page.render_snapshot(saved.review, saved.previews, "zh")
        path.write_bytes(data)
        with self.assertRaisesRegex(ValueError, "attachment name"):
            Snapshot(path, sha256(data).hexdigest())

    def test_review_preserves_each_missing_party_and_does_not_claim_a_human_received_anything(self):
        from yanji import channels
        from yanji.inspection.trace import reverse_index
        root, _ = self.variant()
        stock, = self.attempts("stock")
        identity = {k: stock[k] for k in ("task_id", "object_id", "contract_sha256", "run_id")}
        identity["version"] = stock["candidate_sha256"]
        slots = [channels.transfer(key, "explanation") for key in ("one", "none", "several", "other")]
        plan = channels.plan(**identity, transfers=slots)
        journal = root / "journal"
        channels.record(journal, plan)
        for i, sides in enumerate((["sent", "available"], [], ["sent", "sent"], ["available"])):
            for side in sides:
                target = {**identity, "task_id": "other"} if i == 3 else identity
                channels.record(journal, channels.endpoint(
                    side, **target, route=slots[i], plan_sha256=plan["sha256"],
                    payload={"units": 10000000000000000 + int(side == "available")}))
        out = root / "guide"
        build_dossier(root / "store", out, {"stock": "Orders"}, channels=journal, pins=[plan["sha256"]], web=True)
        pagefile = out / "index.html"
        original = Snapshot(pagefile, sha256(pagefile.read_bytes()).hexdigest())
        node = original.nodes[stock["id"]]
        by_code = {f["code"]: f for f in node["findings"]}
        gap = by_code["DIFFERENT"]
        self.assertEqual(gap["recipient_side"], "available")
        self.assertIn("可供查阅 10000000000000001", gap["zh"])
        self.assertIn("available for review 10000000000000001", gap["en"])
        self.assertEqual(by_code["WRONG_TARGET"]["fields"], ["task_id"])
        self.assertEqual(len(by_code["DUPLICATE"]["files"]), 2)
        self.assertEqual({(f["side"], f["source"]) for f in node["findings"] if f.get("transfer_id") == "none"},
                         {("sent", "compiler"), ("available", "operator")})
        for variant in ("drop", "swap", "duplicate", "target", "destination", "question"):
            with self.subTest(variant=variant):
                review = deepcopy(original.review)
                changed = next(n for n in review["nodes"] if n["id"] == node["id"])
                issues = changed["findings"]
                if variant == "destination":
                    review["routes"][0]["recipient"] = "agent"
                elif variant == "question":
                    review["components"][0]["question"]["en"] = "Has the operator accepted the change?"
                elif variant == "swap":
                    next(f for f in issues if f.get("transfer_id") == "none" and f["side"] == "sent")["side"] = "available"
                else:
                    code = {"drop": "MISSING", "duplicate": "DUPLICATE", "target": "WRONG_TARGET"}[variant]
                    issues.remove(next(f for f in issues if f["code"] == code))
                review["reverse"] = reverse_index(review["nodes"])
                changed_page = root / (variant + ".html")
                data = page.render_snapshot(review, original.previews, "zh")
                changed_page.write_bytes(data)
                with self.assertRaisesRegex(ValueError, "handoff differences|component inventory|route inventory"):
                    Snapshot(changed_page, sha256(data).hexdigest())

    def test_source_error_survives_agreement(self):
        run, = self.attempts("stock")
        self.assertEqual((run["source_verdict"], run["findings"]), ("PASS", []))
        check, = run["checks"]
        self.assertEqual(check["reply"], "linked")
        self.assertTrue(all(x is None for x in check["provenance"].values()))
        self.assertEqual(run["rules"][0]["left"]["adopted"], "1")
        self.assertEqual(run["rules"][0]["left"]["binding"], "linked")
        file, = [r for r in run["records"] if r["name"] == "checks/retry/orders.sqlite3"]
        original = (self.out / self.review["files"][file["file"]]["path"]).resolve()
        db = sqlite3.connect(original.as_uri() + "?mode=ro&immutable=1", uri=True)
        self.addCleanup(db.close)
        self.assertEqual(db.execute("select count(*) from orders").fetchone()[0], 2)
        self.assertEqual([r["decision"] for r in run["records"] if r.get("role") == "delivery_decision"], ["hold"])
        self.assertNotIn("published", run)

    def test_missing_selection_cannot_borrow_same_task_registration(self):
        root, attempt = self.variant()
        (attempt / "selection.json").unlink()
        view = self.rebuild(root)
        self.assertEqual(len(view["components"]), 18)
        trace = query(view, self.version)
        self.assertEqual(len(trace["registrations"]), 1)
        self.assertFalse(trace["runs"])
        self.assertEqual(trace["unresolved"][0]["reason"], "version_unknown")

    def test_missing_original_retains_prior_reference_and_no_inferred_rerun(self):
        root, attempt = self.variant()
        (attempt / "checks/retry/orders.sqlite3").unlink()
        (attempt / "checks/retry/process/process.json").unlink()
        use, = query(self.rebuild(root), self.version)["runs"]
        self.assertCountEqual([raw["status"] for raw in use["originals"]], ["absent", "retained"])
        self.assertEqual(use["execution"], "unobserved")
        self.assertIn("ATTEMPT_FILES_MISMATCH", use["issues"])
        self.assertEqual(use["verdict"], "PASS")

    def test_same_path_different_bytes_and_unknown_denominator(self):
        root, attempt = self.variant()
        pack = root / "store/stock/authorities/0001/retry/pack/check.py"
        pack.write_bytes(pack.read_bytes() + b"\n")
        (attempt / "contract.json").unlink()
        (root / "store/stock/contracts/0001.json").unlink()
        view = self.rebuild(root)
        self.assertEqual(self.attempts("stock", view)[0]["coverage"], "unknown")
        self.assertFalse(view["reverse"]["versions"])
        self.assertTrue(all(v["reason"] == "scope_unknown" for v in view["reverse"]["unresolved"]))
        other, _ = self.variant()
        altered = other / "store/stock/authorities/0001/retry/pack/check.py"
        altered.write_bytes(pack.read_bytes())
        current, = query(self.rebuild(other), self.version)["runs"]
        self.assertEqual(current["archive"], "different")

    def test_wrong_reply_and_duplicate_decisions_never_resolve_by_order(self):
        root, attempt = self.variant()
        foreign = next((self.base / "confirm/attempts").glob("*/checks/retry/response.json"))
        shutil.copyfile(foreign, attempt / "checks/retry/response.json")
        path = attempt / "acceptance/acceptance-report.json"
        doc = read(path)
        idx = next(i for i, r in enumerate(doc["rule_results"]) if r["id"] == "obligation-one-orders")
        doc["rule_results"].append(doc["rule_results"][idx])
        next(r for r in doc["rule_results"] if r["id"] == "complete-retry")["right"]["value"] = "PARTIAL"
        doc["rule_results"].reverse()
        path.write_text(json_values.dumps(doc), encoding="utf-8")
        run, = self.attempts("stock", self.rebuild(root))
        self.assertEqual(run["coverage"], "partial")
        self.assertEqual(run["checks"][0]["reply"], "unverified")
        coverage, request, attempt = run["checks"][0]["evidence_rules"]
        self.assertIsNone(coverage["status"])
        self.assertIsNone(coverage["pointer"])
        self.assertEqual(coverage["expected"], '"COMPLETE"')
        self.assertEqual((request["status"], attempt["status"]), ("PASS", "PASS"))
        self.assertEqual(attempt["pointer"], "/rule_results/3")
        self.assertIsNone(run["rules"][0]["left"]["reported"])
        self.assertIsNone(run["rules"][0]["status"])
        self.assertEqual(run["rules"][1]["status"], "PASS")

    def test_trace_rejects_partial_digest_or_conflicting_projections(self):
        altered = deepcopy(self.review)
        altered["reverse"]["versions"][0]["uses"].pop()
        for data, sha, options in ((altered, self.version, {}), (self.review, "1234", {}),
                                   (self.review, self.version, {"pointer": "/facts/foo"}),
                                   (self.review, self.version, {"pointer": "/facts/~bad", "equals": []})):
            with self.assertRaises(ValueError):
                query(data, sha, **options)
        for lang in ["zh", "en"]:
            out = StringIO()
            with redirect_stdout(out):
                code = main(["trace", "--lang", lang, "--index", str(self.out / "review.json"),
                             "--version-sha256", self.version, "--field", "/facts/orders", "--equals", "1"])
            self.assertEqual(code, 0, out.getvalue())
            result = json.loads(out.getvalue())
            self.assertEqual(len(result["runs"]), 5)
            self.assertNotIn("delivery_eligible", result)
            out = StringIO()
            with redirect_stdout(out):
                code = main(["trace", "--human", "--lang", lang, "--index", str(self.out / "review.json"),
                             "--version-sha256", "1234"])
            self.assertEqual(code, 1)
            self.assertIn("64 位小写" if lang == "zh" else "64 lowercase", out.getvalue())
            self.assertNotIn("delivery_eligible", out.getvalue())

    def test_exact_numbers_pointers_and_distinct_missing_states(self):
        data = json_values.loads('{"~a/":[null,0,false,1.0,1.0000000000000001,10000000000000000,10000000000000001]}')
        values = [show(field(data, "/~0a~1/" + str(i))) for i in range(8)]
        self.assertEqual(values, ["null", "0", "false", "1.0", "1.0000000000000001",
                                  "10000000000000000", "10000000000000001", None])
        self.assertIs(field(data, "/~0a~1/00"), NO_VALUE)

    def test_two_versions_and_two_operands_survive_reversed_operand_order(self):
        root = self.home / "versions"
        product = DEMO["prepare"](root)
        for task in ("before", "after"):
            # A minimal byte change keeps the check ID and the observed business values constant.
            if task == "after":
                with (root / "checker/check.py").open("ab") as f:
                    f.write(b"\n# another build\n")
            contract = DEMO["profile"](root, "orders", "normal")["contract"]
            other = deepcopy(contract["checks"][0])
            other["id"] = "second"
            contract["checks"].append(other)
            contract["obligations"].append(dict(
                id="pair", kind="invariant", statement="Use both independently addressed replies.",
                left=dict(check="second", path="/facts/orders"), operator="eq",
                right=dict(check="retry", path="/facts/notifications")))
            candidate = root / "work" / task
            candidate.mkdir(parents=True)
            shutil.copyfile(DEMO["SAMPLE"] / "submit.py", candidate / "submit.py")
            (candidate / "policy.json").write_text(
                '{"deduplicate_order": false, "deduplicate_message": false}', encoding="utf-8")
            product.create(task, contract, candidate)
            product.verify(task, channels=root / "handoffs")
        build_dossier(product.root, root / "guide", all_tasks(product.root), review=True)
        view = read(root / "guide/review.json")
        versions = view["reverse"]["versions"]
        self.assertEqual(len(versions), 2)
        self.assertEqual(len({v["sha256"] for v in versions}), 2)
        self.assertFalse(view["reverse"]["unresolved"])
        for version in versions:
            trace = query(view, version["sha256"])
            self.assertEqual(len({u["task_id"] for u in trace["registrations"] + trace["runs"]}), 1)
            self.assertEqual(len(trace["runs"]), 2)
            targets = [(u["check_id"], dep["side"], dep["path"], dep["binding"], dep["status"])
                       for u in trace["runs"] for dep in u["dependencies"] if dep["rule_id"] == "pair"]
            self.assertCountEqual(targets, [("second", "left", "/facts/orders", "linked", "PASS"),
                                            ("retry", "right", "/facts/notifications", "linked", "PASS")])
            self.assertEqual({u["execution"] for u in trace["runs"]}, {"recorded"})

    def test_builtin_and_actual_delivery_have_separate_coordinates(self):
        from yanji.examples import demo

        root = self.home / "ledger"
        demo(root)
        build_dossier(root / "host", root / "guide", {"demo": "ledger"}, review=True)
        view = read(root / "guide/review.json")
        first, second = self.attempts("demo", view)
        self.assertEqual([first["source_verdict"], second["source_verdict"]], ["FAIL", "PASS"])
        for node in (first, second):
            for check in node["checks"]:
                self.assertEqual(check["version_kind"], "builtin_bundle")
                self.assertEqual(check["execution"], "observation_only")
                self.assertEqual(check["archive"], "sources_retained")
        delivery, = [n for n in view["nodes"] if n["kind"] == "delivery"]
        self.assertTrue(delivery["published"])
        self.assertEqual(delivery["attempt_id"], second["run_id"])
        self.assertNotEqual(delivery["run_id"], second["run_id"])
        self.assertFalse(any(r.get("role") == "delivery_decision" for r in second["records"]))
        self.assertEqual(delivery["readback"], "NOT_REQUESTED")
        destination = root / "delivery"
        for task, output in (("other", root / "foreign"), ("demo", destination / "nested")):
            with self.assertRaises(ValueError):
                build_dossier(root / "host", output, {"demo": "ledger"}, deliveries=[(task, destination)])
            self.assertFalse(output.exists())

        def observe(name, target):
            out = root / name
            with redirect_stdout(StringIO()):
                result = main(["--store", str(root / "host"), "dossier", "--task", "demo=ledger",
                               "--delivery", "demo", str(target), "--web", "--portable", "--output", str(out)])
            self.assertEqual(result, 0)
            path = out / "index.html"
            s = Snapshot(path, sha256(path.read_bytes()).hexdigest())
            node = s.scope(delivery["id"], "delivery")["scope"]
            self.assertEqual(s.nodes[second["id"]]["source_verdict"], "PASS")
            self.assertEqual(s.nodes[first["id"]]["source_verdict"], "FAIL")
            self.assertIn("selected-destination-readback", s.review["limits"])
            return s, node

        original = signature([root / "host", destination])
        saved, checked = observe("checked", destination)
        self.assertEqual(checked["readback"], "MATCH")
        self.assertEqual(checked["actual_sha256"], second["candidate_sha256"])
        self.assertEqual(checked["actual_receipt_sha256"], sha256((destination / "receipt.json").read_bytes()).hexdigest())
        for attempt, amounts in ((first, ("750", "250")), (second, ("875", "125"))):
            run = saved.nodes[attempt["id"]]
            snapshots = run["checks"][0]["ledger_snapshots"]
            ref, = [r for r in run["records"] if r["name"] == snapshots["concurrent"]]
            fields = saved.previews[ref["file"]]["fields"]
            self.assertEqual(tuple(fields["/after/accounts/" + k] for k in ("payer", "merchant")), amounts)
        other = deepcopy(saved.review)
        first_row = next(n for n in other["nodes"] if n["id"] == first["id"])
        labels = first_row["checks"][0]["ledger_snapshots"]
        labels["concurrent"], labels["normal"] = labels["normal"], labels["concurrent"]
        drifted = root / "repinned-ledger.html"
        data = page.render_snapshot(other, saved.previews, "en")
        drifted.write_bytes(data)
        with self.assertRaisesRegex(ValueError, "Ledger snapshots"):
            Snapshot(drifted, sha256(data).hexdigest())
        self.assertEqual(original, signature([root / "host", destination]))
        unlinked, missed = observe("unrelated", root / "other-export")
        self.assertEqual(missed["readback"], "NOT_REQUESTED")
        self.assertIn("UNMATCHED_DESTINATION", {i["code"] for n in unlinked.nodes.values() for i in n["findings"]})
        changed = root / "receipt-drift"
        receipt = destination / "receipt.json"
        raw = receipt.read_bytes()
        receipt.write_bytes(raw + b" ")
        _, drift = observe(changed.name, destination)
        self.assertEqual(drift["readback"], "CHANGED")
        self.assertEqual(drift["actual_sha256"], checked["actual_sha256"])
        self.assertNotEqual(drift["actual_receipt_sha256"], checked["actual_receipt_sha256"])
        receipt.write_bytes(raw)
        artifact, = [p for p in (destination / "artifact").rglob("*") if p.is_file()]
        artifact.write_bytes(artifact.read_bytes() + b"# changed\n")
        _, altered = observe("file-drift", destination)
        self.assertEqual(altered["readback"], "CHANGED")
        self.assertNotEqual(altered["actual_sha256"], checked["actual_sha256"])
        self.assertEqual(altered["actual_receipt_sha256"], checked["actual_receipt_sha256"])
        self.assertEqual(saved.scope(delivery["id"], "delivery")["scope"], checked)
        saved.nodes[delivery["id"]]["actual_sha256"] = altered["actual_sha256"]
        fake = root / "repinned-delivery.html"
        data = page.render_snapshot(saved.review, saved.previews, "zh")
        fake.write_bytes(data)
        with self.assertRaisesRegex(ValueError, "Destination"):
            Snapshot(fake, sha256(data).hexdigest())

    def test_subset_has_no_other_task_in_its_reverse_lookup(self):
        out = self.home / "subset"
        build_dossier(self.base, out, {"stock": "inventory"}, review=True)
        rows = query(read(out / "review.json"), self.version)
        self.assertEqual(rows["tasks"], ["stock"])
        self.assertEqual([r["task_id"] for r in rows["runs"]], ["stock"])
        self.assertFalse(rows["unresolved"])
        self.assertEqual(query(read(out / "review.json"), "a" * 64)["runs"], [])

    def test_declarations_stay_with_their_build_and_never_establish_independence(self):
        root, _ = self.variant()
        note = read(self.args["checker_notes"][0])
        self.assertEqual(note["version_sha256"], self.version)
        paths = []
        for name, fields in (("declared", note), ("elsewhere", {**note, "author": "other"}),
                             ("stale", {**note, "version_sha256": "f" * 64}),
                             ("wrong-kind", {**note, "version_kind": "builtin_bundle"}),
                             ("truncated", {**note, "version_sha256": self.version[:10]})):
            path = root / (name + ".json")
            path.write_text(json.dumps(fields), encoding="utf-8")
            paths.append(path)
        extra = [root / "absent.json", paths[0]]
        build_dossier(root / "store", root / "review", {"stock": "module"}, checker_notes=paths + extra)
        view = read(root / "review/review.json")
        index = read(root / "review/index.json")
        self.assertEqual(index["review_notes"], 4)
        self.assertIn("Additional [component index](review.json) notes · 4",
                      (root / "review/README.md").read_text(encoding="utf-8"))
        trace = query(view, self.version)
        self.assertEqual([n["statement"]["author"] for n in trace["declarations"]], ["Codex", "other"])
        self.assertEqual(len(view["nodes"][0]["records"]), 5)
        self.assertCountEqual([n["code"] for n in view["nodes"][0]["notes"]],
                              ["CHECKER_NOTE_UNMATCHED"] * 3 + ["CHECKER_NOTE_UNAVAILABLE"])
        self.assertFalse(query(view, "f" * 64)["declarations"])
        run, = self.attempts("stock", view)
        self.assertEqual(run["source_verdict"], "PASS")
        self.assertFalse(any(v is not None for v in run["checks"][0]["provenance"].values()))
        self.assertFalse(any(r.get("origin") == "checker_note" for r in run["records"]))
