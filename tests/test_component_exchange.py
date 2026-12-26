"""Exercise both sides of the opt-in protocol through real subprocesses."""
import hashlib
from pathlib import Path
import tempfile
import unittest

from veritrail.canonical import sha256_json
from yanji import agents, command_adapter, exchange
from yanji.artifacts import tree_identity
from yanji.contract import validate_contract
from yanji.reconcile import reconcile
from yanji.store import read_json
from yanji.workflow import Product


# Run the same peer as the agent and as the operator's checker. Each invocation
# starts an independent interpreter with just this checkout on its import path.
_PEER = """
import hashlib, json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from yanji import exchange
from veritrail.canonical import sha256_json

mode = sys.argv[2]
request, target, candidate, previous = map(Path, sys.argv[3:])
message = exchange.validate(json.loads(sys.stdin.buffer.read()))
assert exchange.load(request) == message
if mode == 'reuse':
    target.write_bytes(previous.read_bytes())
    sys.exit(0)
if message['event'] == 'assignment':
    data = {'action': 'candidate'}
    if mode == 'ask':
        data = {'action': 'ask', 'questions': ['Keep both files?']}
    if mode == 'candidate':
        (candidate / 'answer.txt').write_bytes(b'42')
    reply = exchange.reply(message, 'agent_reply', data)
else:
    assert message['event'] == 'check_request'
    value = (candidate / 'answer.txt').read_bytes()
    raw = Path('readback.json' if mode in ('optimistic', 'count', 'money') else 'readback.txt')
    raw.write_bytes(json.dumps([None] * int(value)).encode() if mode == 'count' else value)
    digest = hashlib.sha256(raw.read_bytes()).hexdigest()
    answer = {'cent': 42, 'amount': 0.1} if mode == 'money' else int(value)
    data = dict(check_id=message['data']['check_id'], facts={'present': True, 'answer': answer},
                fact_validity={'present': True, 'answer': True}, execution_complete=True,
                raw_evidence=[raw.name])
    if mode == 'money':
        data['facts']['lines'] = [0.1, 1, 0.1]
        data['fact_validity']['lines'] = True
    proof = [] if mode == 'no_digest' else [{'path': raw.name, 'sha256': digest}]
    if mode == 'optimistic':
        data["facts"]["answer"] = 42
    reply = exchange.reply(message, 'observation', data, evidence=proof)
    if mode == 'digest':
        raw.write_bytes(b'99')
    if mode == 'file':
        raw.unlink()
    if mode == 'wrong_check':
        reply['data']['check_id'] = 'other'
    if mode == 'validity':
        del reply['data']['fact_validity']['answer']
    if mode == 'candidate_change':
        (candidate / 'answer.txt').write_bytes(b'100')
if mode == 'missing':
    reply['missing'].append('answer')
if mode == 'input':
    request.write_bytes(b'{}')
if mode == 'stdin':
    (request.parent / 'process/stdin.json').write_bytes(b'{}')
reply['sha256'] = sha256_json({k:v for k,v in reply.items() if k != 'sha256'})
target.write_text(json.dumps(data if mode == 'legacy' else reply), encoding='utf-8')
"""


class ComponentExchangeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.workspace = self.root / "workspace"
        self.workspace.mkdir()
        (self.workspace / "answer.txt").write_bytes(b"40")
        self.pack = self.root / "tools"
        self.pack.mkdir()
        self.peer = self.pack / "peer.py"
        self.peer.write_text(_PEER, encoding="utf-8")
        self.contract = {
            "schema_version": 1, "id": "addition", "version": 1,
            "goal": "Write the sum to answer.txt", "scope": "20 + 22",
            "assumptions": [], "exclusions": [], "controls": [], "open_questions": [],
            "artifact": {"entrypoint": "answer.txt"},
            "checks": [{"id": "sum", "adapter": self.spec("read", checker=True)}],
            "obligations": [
                {"id": "written", "kind": "closure", "statement": "The file exists",
                 "left": {"check": "sum", "path": "/facts/present"}, "operator": "eq", "right": True},
                {"id": "value", "kind": "invariant", "statement": "The answer is 42",
                 "left": {"check": "sum", "path": "/facts/answer"}, "operator": "eq", "right": 42}]}
        self.product = Product(self.root / "store")

    def spec(self, mode, checker=False, previous="unused"):
        tool = "{pack}/peer.py" if checker else str(self.peer)
        argv = ["{python}", "-I", "-B", tool, str(Path(exchange.__file__).resolve().parents[1]),
                mode, "{request}", "{response}", "{candidate}" if checker else "{workspace}", str(previous)]
        spec = {"protocol": exchange.PROTOCOL, "timeout_seconds": 10, "argv": argv}
        if checker:
            spec.update(kind="command", pack=str(self.pack))
        return spec

    def test_retained_readback_and_reply_disagree_then_agree(self):
        from yanji.dossier import build_dossier
        from yanji.inspection.snapshot import Snapshot
        spec = self.spec("optimistic", checker=True)
        self.contract["checks"][0]["adapter"] = spec
        self.product.create("control", self.contract, self.workspace)
        control = self.product.verify("control")
        self.assertEqual((control["m_verdict"], control["delivery_eligible"]), ("PASS", True))
        spec["raw_bindings"] = [dict(fact="answer", file="readback.json", pointer="", compare="exact")]
        self.product.create("case", self.contract, self.workspace)
        denied = self.product.verify("case")
        self.assertEqual((denied["m_verdict"], denied["delivery_eligible"]), ("PENDING", False))
        history = self.product.status("case")
        self.assertIsNone(history["delivery_eligible"])
        self.assertEqual(history["eligibility"], "NOT_RECHECKED")
        result = self.product.recheck("case")
        self.assertIs(result["delivery_eligible"], False)
        from yanji.delivery import DeliveryError
        with self.assertRaises(DeliveryError):
            self.product.deliver("case", self.root / "refused")
        self.assertFalse((self.root / "refused").exists())
        (self.workspace / "answer.txt").write_bytes(b"42")
        accepted = self.product.verify("case")
        self.assertEqual((accepted["m_verdict"], accepted["delivery_eligible"]), ("PASS", True))
        self.assertEqual(reconcile(self.root / "store", "case")["findings"], [])
        out = self.root / "guide"
        build_dossier(self.root / "store", out, {"case": "m", "control": "m"}, web=True, portable=True)
        page = out / "index.html"
        s = Snapshot(page, hashlib.sha256(page.read_bytes()).hexdigest())
        item = s.scope("task/control", rule_id="value")["attempts"]["items"][0]
        self.assertIsNone(item["left"]["original"])
        self.assertEqual(s.nodes["task/control"]["checks"][0]["source_requirements"], [])
        self.assertEqual(s.nodes["task/case"]["checks"][0]["source_requirements"], spec["raw_bindings"])
        rows = s.scope("task/case", rule_id="value", snapshot_sha256=s.sha256)["attempts"]["items"]
        self.assertEqual([r["verdict"] for r in rows], ["PENDING", "PASS"])
        blocked, = (n for n in s.nodes.values() if n["kind"] == "delivery")
        self.assertEqual((blocked["status"], blocked["published"], blocked["candidate_sha256"]),
                         ("BLOCKED", False, None))
        self.assertEqual(blocked["attempt_id"], s.nodes[rows[0]["node"]]["run_id"])
        self.assertEqual(blocked["reviewed_candidate_sha256"], rows[0]["candidate_sha256"])
        self.assertNotEqual(blocked["reviewed_candidate_sha256"], rows[1]["candidate_sha256"])
        self.assertEqual([r["left"]["original"]["status"] for r in rows], ["different", "match"])
        self.assertEqual([r["left"]["adopted"] for r in rows], [None, "42"])
        for i, row in enumerate(rows):
            values = s.previews[row["left"]["observation"]["file_id"]]["text"]
            proof = s.previews[row["left"]["proof"]["file_id"]]["text"]
            from yanji import json_values
            self.assertEqual(json_values.loads(proof)["source"], "yanji-observer/2")
            self.assertEqual(json_values.loads(proof)["captured_at"], json_values.loads(values)["sum"]["host_captured_at"])
            original = row["left"]["original"]
            ref = original["record"]
            value = s.record(row["node"], ref["file_id"], ref["sha256"])["text"]["items"]
            self.assertEqual(original["fact_json"], ["40", "42"][i])
            self.assertEqual(value, original["fact_json"])
            self.assertEqual(row["left"]["reported"], "42")
        with self.assertRaises(ValueError):
            s.scope("task/case", rule_id="value", snapshot_sha256="a" * 64)
        self.assertEqual(s.scope("task/case", rule_id="missing")["attempts"]["items"][0]["state"], "absent")
        from yanji.inspection import page as web
        original = s.nodes[rows[0]["node"]]["checks"][0]["raw_checks"][0]
        original["status"] = "match"
        # A new external digest must not conceal a contradiction with the saved observation.
        page.write_bytes(web.render(out, s.review, "en"))
        with self.assertRaisesRegex(ValueError, "Host source check"):
            Snapshot(page, hashlib.sha256(page.read_bytes()).hexdigest())

    def test_decimal_siblings_survive_source_check_replay_and_delivery(self):
        from yanji.dossier import build_dossier
        from yanji.inspection.snapshot import Snapshot
        spec = self.spec("money", checker=True)
        spec["raw_bindings"] = [
            dict(fact="answer", file="readback.json", pointer="/payment", compare="exact"),
            dict(fact="lines", file="readback.json", pointer="/lines", compare="multiset")]
        self.contract["checks"][0]["adapter"] = spec
        self.contract["obligations"][1]["left"]["path"] = "/facts/answer/cent"
        self.product.create("money", self.contract, self.workspace)
        for token, verdict in (("0.10000000000000001", "PENDING"), ("0.10", "PASS")):
            (self.workspace / "answer.txt").write_text(
                '{"payment":{"cent":42,"amount":' + token + '},"lines":[1,0.10,1e-1]}', encoding="utf-8")
            result = self.product.verify("money")
            self.assertEqual(result["m_verdict"], verdict)
            self.assertIsNone(self.product.status("money")["delivery_eligible"])
            self.assertIs(self.product.recheck("money")["delivery_eligible"], verdict == "PASS")
        self.product.deliver("money", self.root / "export")
        self.assertEqual(reconcile(self.root / "store", "money", [self.root / "export"])["findings"], [])
        out = self.root / "guide"
        build_dossier(self.root / "store", out, {"money": "m"}, web=True, portable=True)
        page = out / "index.html"
        saved = Snapshot(page, hashlib.sha256(page.read_bytes()).hexdigest())
        attempts = saved.scope("task/money", rule_id="value")["attempts"]["items"]
        self.assertEqual([a["left"]["original"]["status"] for a in attempts], ["different", "match"])
        for item in attempts:
            checks = saved.nodes[item["node"]]["checks"][0]["raw_checks"]
            self.assertEqual(checks[1]["status"], "match")

    def test_repinned_review_must_still_describe_its_own_records(self):
        from copy import deepcopy
        from yanji.dossier import build_dossier
        from yanji.inspection import page, trace
        from yanji.inspection.snapshot import Snapshot
        spec = self.spec("count", checker=True)
        spec["raw_bindings"] = [dict(fact="answer", file="readback.json", pointer="", compare="array_length")]
        self.contract["checks"][0]["adapter"] = spec
        (self.workspace / "answer.txt").write_bytes(b"1")
        self.product.create("case", self.contract, self.workspace)
        self.assertEqual(self.product.verify("case")["m_verdict"], "FAIL")
        out = self.root / "guide"
        build_dossier(self.root / "store", out, {"case": "m"}, web=True, portable=True)
        path = out / "index.html"
        saved = Snapshot(path, hashlib.sha256(path.read_bytes()).hexdigest())
        attempt, = (n for n in saved.nodes.values() if n["kind"] == "attempt")
        self.assertEqual(attempt["checks"][0]["raw_checks"][0]["source_length"], 1)
        for loc, key, val, message in (
            ("checks/0/raw_checks/0", "source_length", True, "Host source check"),
            ("checks/0", "execution_complete", 1, "Observation"),
            ("checks/0", "command_sha256", "3" * 64, "Process"),
            ("checks/0", "version", "4" * 64, "Checker"),
            ("checks/0", "execution", "unobserved", "Invocation"),
            ("checks/0", "reply", "unverified", "Reply"),
            ("rules/1/right", "literal", "1", "Contract literal"),
            ("rules/1", "statement", "Always accept", "Contract rule"),
            ("rules/1", "kind", "diagnosis", "Contract rule"),
            ("", "goal", "Other task", "Contract"),
            ("", "coverage", "partial", "Contract"),
            ("", "attempt_id", "another", "Run summary"),
            ("", "source_verdict", "PASS", "Run summary"),
            ("", "received_verdict", "PASS", "Run summary"),
            ("", "execution_status", "ERROR", "Run summary"),
            ("", "tools_sha256", "5" * 64, "Request"),
            ("task", "latest_attempt", "earlier", "Task state"),
            ("task", "revision", True, "Task state"),
        ):
            with self.subTest(field=key):
                review = deepcopy(saved.review)
                target = "task/case" if loc == "task" else attempt["id"]
                row = next(n for n in review["nodes"] if n["id"] == target)
                for part in loc.split("/") if loc and loc != "task" else []:
                    row = row[int(part) if part.isdigit() else part]
                row[key] = val
                # Refresh lookup tables, display fields and both digests. Check the reason too.
                review["reverse"] = trace.reverse_index(review["nodes"])
                html = page.render(out, review, "en")
                path.write_bytes(html)
                with self.assertRaisesRegex(ValueError, message):
                    Snapshot(path, hashlib.sha256(html).hexdigest())

    def test_candidate_to_check_and_read_only_review(self):
        self.product.create("task", self.contract, self.workspace)
        status = self.product.run_agent("task", self.spec("candidate"), 1)
        self.assertEqual(status.get("stop_reason"), "VERIFIED", status)
        task = self.product.store.task_dir("task")
        agent, = (task / "agent-runs").iterdir()
        attempt, = (task / "attempts").iterdir()
        checker = attempt / "checks/sum"
        for folder, event, reply in ((agent, "assignment", "agent_reply"), (checker, "check_request", "observation")):
            request = exchange.load(folder / "request.json", event=event)
            exchange.load(folder / "response.json", event=reply, parent=request)
            self.assertEqual((folder / "request.json").read_bytes(), (folder / "process/stdin.json").read_bytes())
        self.assertEqual(exchange.load(checker / "request.json"), exchange.load(attempt / "messages/request-sum.json"))
        self.assertEqual(read_json(checker / "observation.json")["facts"]["answer"], 42)
        before = tree_identity(task)
        review = reconcile(self.product.root, "task")
        self.assertEqual(review["findings"], [])
        self.assertEqual(review["agent_runs"][0]["action"], "candidate")
        self.assertEqual(before, tree_identity(task))
        # A new valid reply with the same action is still not the one that ran.
        other = exchange.reply(exchange.load(agent / "request.json"), "agent_reply", {"action": "candidate"},
                               recorded_at="2001-01-01T00:00:00Z")
        (agent / "response.json").unlink()
        exchange.save(agent / "response.json", other)
        review = reconcile(self.product.root, "task")
        self.assertIn("AGENT_MESSAGE_REPLY", {item["code"] for item in review["findings"]})

    def test_agent_refuses_replay_legacy_reply_and_changed_input(self):
        self.product.create("task", self.contract, self.workspace)
        order = self.product.work_order("task")
        first = self.root / "first"
        valid = agents.invoke(self.spec("ask"), order, self.workspace, first)
        self.assertEqual(valid["questions"], ["Keep both files?"])
        for mode in ("reuse", "legacy", "missing", "input", "stdin"):
            with self.subTest(mode=mode):
                spec = self.spec(mode, previous=first / "response.json")
                response = agents.invoke(spec, order, self.workspace, self.root / mode)
                self.assertEqual(response["process"]["status"], "COMPLETED", response)
                self.assertEqual(response["action"], "blocked", response)
                self.assertIsNone(response["message"]["response_sha256"])

    def check(self, mode):
        spec = self.spec(mode, checker=True, previous=self.root / "no_digest/sum/response.json")
        frozen = command_adapter.freeze(spec, self.root / ("frozen-" + mode))
        request = dict(task_id="task", attempt_id=mode, candidate_sha256=tree_identity(self.workspace)["sha256"],
                       contract_sha256=sha256_json(self.contract), tools_sha256=sha256_json(frozen),
                       created_at="2026-12-01T12:30:00Z")
        message = exchange.make(
            "check_request", task_id="other" if mode == "wrong_task" else "task", object_id="addition",
            version=request["candidate_sha256"], contract_sha256=request["contract_sha256"], run_id=mode,
            data=dict(check_id="other" if mode == "wrong_path" else "sum",
                      tools_sha256="0" * 64 if mode == "wrong_tool" else request["tools_sha256"],
                      created_at=request["created_at"]))
        if mode == "wrong_files":
            (self.workspace / "answer.txt").write_bytes(b"41")
        if mode == "no_request":
            message = None
        return command_adapter.observe(frozen, self.workspace, request, self.root / mode / "sum", message=message)

    def test_wrong_request_does_not_launch_a_checker(self):
        for mode in ("wrong_tool", "wrong_task", "wrong_path", "no_request", "wrong_files"):
            with self.subTest(mode=mode):
                wrong = self.check(mode)
                self.assertFalse(wrong["execution_complete"])
                self.assertIsNone(wrong["process"])

    def test_checker_binds_request_and_hashes_outputs(self):
        valid = self.check("no_digest")
        self.assertTrue(valid["execution_complete"], valid)
        self.assertEqual(valid["raw_evidence"][0]["sha256"], hashlib.sha256(b"40").hexdigest())
        for mode in ("reuse", "legacy", "input", "wrong_check", "digest", "file", "missing", "validity", "candidate_change"):
            with self.subTest(mode=mode):
                result = self.check(mode)
                self.assertEqual(result["process"]["status"], "COMPLETED", result)
                self.assertFalse(result["execution_complete"], result)
                self.assertEqual(result["facts"], {})
                self.assertIn("error", result)

    def test_unsupported_protocol_is_not_legacy(self):
        self.contract["checks"][0]["adapter"]["protocol"] = "unknown"
        with self.assertRaises(ValueError):
            validate_contract(self.contract)
        with self.assertRaises(ValueError):
            command_adapter.freeze(self.contract["checks"][0]["adapter"], self.root / "unused")
        with self.assertRaises(ValueError):
            agents.invoke({**self.spec("ask"), "protocol": None}, {}, self.workspace, self.root / "unused")
