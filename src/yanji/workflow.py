"""Run a task from its agreed checks through repair attempts to code export.

This workflow trusts the host, task directory, and selected checking tools.
It does not isolate programs or authenticate arbitrary claims from callers.
"""
from __future__ import annotations

import hashlib
import json
import platform
import re
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

import veritrail
from veritrail.canonical import sha256_json

from . import attempt_messages, command_adapter, delivery, exchange, permissions, revision
from . import recording as handoffs
from .artifacts import checked_path, snapshot_tree, tree_identity, verify_snapshot, _file_hash
from .contract import validate_contract
from .proof import _id, evaluate
from .record_io import read_bundle_plan
from .store import TaskStore, inspect_history, read_json, write_json


def digest_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def observer_for(domain):
    from testlab.harness import observer_for as selected
    return selected(domain)


def __getattr__(name):
    # Preserve the former public module attribute without loading an Agent for
    # commands that only verify or deliver an existing candidate.
    if name == 'agents':
        from importlib import import_module
        return import_module('yanji.agents')
    raise AttributeError(name)


def projected_facts(observed, domain):
    from testlab.harness import projected_facts as project
    return project(observed, domain)


def _attempt_inventory(path, missing):
    """Keep optional copies in the audit inventory when they can be read."""
    files = tree_identity(path, exclude=('host-sources', 'messages/verdict.json'))['files']
    sources = path / 'host-sources'
    if sources.exists():
        archived = handoffs.attempt(missing, 'source inventory', lambda: tree_identity(sources)['files'])
        if archived is not None:
            files.update({'host-sources/' + k:v for k,v in archived.items()})
    verdict = path / 'messages/verdict.json'
    if verdict.exists():
        digest = handoffs.attempt(missing, 'verdict inventory', lambda: _file_hash(verdict)[0])
        if digest is not None:
            files['messages/verdict.json'] = digest
    return dict(sorted(files.items()))


def host_sources() -> dict[str, Path]:
    result = {}
    for name, root in (("yanji", Path(__file__).parent),
                       ("testlab", Path(__file__).parents[1] / "testlab"),
                       ("veritrail", Path(veritrail.__file__).parent)):
        for path in sorted(root.glob("*")):
            if path.suffix in {".py", ".c"}:
                result[name + "/" + path.name] = path
    return result


def verification_sources(contract: dict) -> dict[str, Path]:
    """Code that can determine accepted values, execution authority or export.

    Read-only views and optional journals are retained separately as provenance;
    their version is not a condition of delivery. New decisive modules must be
    added here together with their source-identity regression coverage.
    """
    host = Path(__file__).parent
    names = ("__init__", "agents", "artifacts", "attempt_messages", "command_adapter",
             "contract", "delivery", "exchange", "json_values", "method", "peer", "permissions",
             "processes", "proof", "raw_bindings", "record_io", "recording", "revision", "store", "workflow")
    result = {"yanji/" + name + ".py": host / (name + ".py") for name in names}
    result.update({"veritrail/" + p.name: p for p in sorted(Path(veritrail.__file__).parent.glob("*.py"))})
    tools = Path(__file__).parents[1] / "testlab"
    domains = {c["adapter"]["domain"] for c in contract["checks"] if c["adapter"]["kind"] == "builtin"}
    if domains:
        for name in ("__init__", "harness"):
            result["testlab/" + name + ".py"] = tools / (name + ".py")
    for domain in sorted(domains):
        result["testlab/" + domain + ".py"] = tools / (domain + ".py")
        for name, path in getattr(observer_for(domain), "support_files", lambda: {})().items():
            path = Path(path)
            if Path(name).name != name or path.resolve().parent != tools.resolve():
                raise ValueError("Observer support files must be packaged local files")
            result["testlab/" + name] = path
    return result


def identity(contract: dict, authorities: dict, *, schema_version=2) -> dict:
    if schema_version not in (None, 2):
        raise ValueError("Unsupported verification identity version")
    domains = {c["adapter"]["domain"] for c in contract["checks"]
               if c["adapter"]["kind"] == "builtin"}
    # Unversioned selections keep their original, broader contract. Never
    # silently reinterpret an old approval using the narrower version 2 scope.
    sources = host_sources() if schema_version is None else verification_sources(contract)
    return {
        **({"schema_version": schema_version} if schema_version is not None else {}),
        "sources": {name: digest_file(path) for name, path in sources.items()},
        "python": {"version": platform.python_version(), "binary": digest_file(Path(sys.executable))},
        "platform": sys.platform,
        "domain_tools": {d: getattr(observer_for(d), "identity", lambda: {})() for d in sorted(domains)},
        "authorities": authorities,
    }


def _overlap(left: Path, right: Path) -> bool:
    return left == right or left in right.parents or right in left.parents


class Product:
    def __init__(self, root: Path):
        self.root = checked_path(Path(root), exists=False)
        self.store = TaskStore(self.root)

    def _record_transition(self, task_id, kind, data):
        """The state, answer or signed proposal is already committed by its owner."""
        missing = []
        handoffs.attempt(missing, kind, lambda: self.store.append_event(task_id, kind, data))
        return {"recording_missing": missing} if missing else {}

    def _authority_file(self, task_id: str, revision: int) -> Path:
        return self.store.task_dir(task_id) / "authorities" / f"{revision:04d}" / "selection.json"

    def _freeze_authorities(self, task_id: str, contract: dict, revision: int) -> None:
        selection = self._authority_file(task_id, revision)
        self._freeze_authorities_at(task_id, contract, selection)

    def _freeze_authorities_at(self, task_id: str, contract: dict, selection: Path) -> None:
        selection.parent.mkdir(parents=True, exist_ok=False)
        authorities = {}
        workspace = Path(self.store.load(task_id)["workspace"])
        for check in contract["checks"]:
            adapter = check["adapter"]
            if adapter["kind"] == "command":
                pack = checked_path(Path(adapter["pack"]))
                if _overlap(pack, workspace) or _overlap(pack, self.root):
                    raise ValueError("Verifier pack must be separate from candidate and task store")
                authorities[check["id"]] = command_adapter.freeze(adapter, selection.parent / check["id"])
            else:
                authorities[check["id"]] = adapter
        current = identity(contract, authorities)
        write_json(selection, {"authorities": authorities, "identity": current,
                               "sha256": sha256_json(current)})

    def create(self, task_id: str, contract: dict, workspace: Path, *, revision_key: Path | None = None,
               confirmation=None, operator_key=None) -> dict:
        contract = validate_contract(contract)
        workspace = checked_path(Path(workspace))
        if _overlap(workspace, self.root):
            raise ValueError("Candidate workspace and host task store must be separate trees")
        tree_identity(workspace)
        forbidden = [workspace, self.root] + [Path(c["adapter"]["pack"]) for c in contract["checks"]
                                              if c["adapter"]["kind"] == "command"]
        authority = revision.bind_authority(revision_key, forbidden) if revision_key is not None else None
        confirmed = None
        if confirmation is not None or operator_key is not None:
            if confirmation is None or operator_key is None:
                raise permissions.PermissionError("Supply both confirmation and operator key")
            confirmed = permissions.accept_confirmation(confirmation, contract=contract, task_id=task_id,
                store=self.root, workspace=workspace, key_path=operator_key)
            if revision_key is None:
                authority = revision.bind_authority(operator_key, forbidden)
        with self.store.locked(task_id):
            state = self.store.create(task_id, contract, workspace, revision_authority=authority,
                                      control_required=confirmed is not None)
            try:
                self._freeze_authorities(task_id, contract, state["revision"])
                if confirmed is not None:
                    permissions.bind_confirmation(self.store, task_id, *confirmed, confirmation)
            except Exception:
                state = self.store.load(task_id)
                state["status"] = "BLOCKED"
                self.store.save(task_id, state)
                raise
            note = self._record_transition(task_id, "CONTRACT_SELECTED", {"revision": state["revision"]})
        return {**self.status(task_id), **note}

    def propose_revision(self, task_id: str, contract: dict, ttl_seconds=3600) -> dict:
        contract = validate_contract(contract)
        with self.store.locked(task_id):
            state = self.store.load(task_id)
            if not state.get("revision_authority"):
                raise revision.RevisionError("Legacy task has no frozen operator authority; direct revision is forbidden")
            previous = self.store.current_contract(task_id)
            if contract["id"] != previous["id"] or contract["version"] <= previous["version"]:
                raise ValueError("Revision must keep contract id and increase version")
            proposal_id = "proposal-" + uuid.uuid4().hex
            directory = revision.proposal_directory(self.store, task_id, proposal_id)
            self._freeze_authorities_at(task_id, contract, directory / "selection.json")
            previous_file = self._authority_file(task_id, state["revision"])
            old_selection = read_json(previous_file) if previous_file.exists() else None
            proposal = revision.make_proposal(task_id, state, previous, contract, old_selection,
                                             read_json(directory / "selection.json"), proposal_id, ttl_seconds)
            write_json(directory / "proposal.json", proposal)
            # The returned proposal is signed; a missing timeline copy is
            # reported independently against proposal.json by reconciliation.
            self._record_transition(task_id, "REVISION_PROPOSED", {
                "proposal_id": proposal_id, "proposal_sha256": proposal["proposal_sha256"]})
            return proposal

    def revise(self, task_id: str, proposal_id, authorization=None, key_path=None) -> dict:
        if not isinstance(proposal_id, str) or authorization is None or key_path is None:
            raise revision.RevisionError("Direct revision is forbidden; propose exact changes and supply signed operator authorization")
        with self.store.locked(task_id):
            state = self.store.revise(task_id, proposal_id=proposal_id, authorization=authorization, key_path=key_path)
            note = self._record_transition(task_id, "REVISION_AUTHORIZED", {
                "proposal_id": proposal_id, "revision": state["revision"], "contract_sha256": state["contract_sha256"]})
        return {**self.status(task_id), **note}

    @staticmethod
    def _commitment_status(state: dict) -> dict:
        changes = [{k: v for k, v in item.items() if k != "authorization"}
                   for item in state.get("revision_history", [])]
        return {"completion_scope": "current_frozen_contract_only",
                "original_contract_sha256": state.get("original_contract_sha256"),
                "original_goal": state.get("original_goal"), "authorized_changes": changes,
                "original_commitments_changed": any(
                    c["path"] != "/version" for item in changes for c in item["changes"])}

    def _selected(self, task_id: str) -> tuple[dict, dict, dict]:
        state = self.store.load(task_id)
        contract = validate_contract(self.store.current_contract(task_id))
        if sha256_json(contract) != state["contract_sha256"]:
            raise ValueError("Selected contract record changed")
        selection = read_json(self._authority_file(task_id, state["revision"]))
        if sha256_json(selection["identity"]) != selection["sha256"]:
            raise ValueError("Authority selection record changed")
        if identity(contract, selection["authorities"], schema_version=selection["identity"].get("schema_version")) != selection["identity"]:
            raise ValueError("Host or selected verification tools changed; revise and reverify")
        for check in contract["checks"]:
            if check["adapter"]["kind"] == "command":
                if not command_adapter.verify(selection["authorities"][check["id"]]):
                    raise ValueError("Selected external verification package or executable changed")
        return state, contract, selection

    def verify(self, task_id: str, *, channels=None, permission=None, operator_key=None, assignment_id=None) -> dict:
        with self.store.locked(task_id):
            state, contract, selection = self._selected(task_id)
            if contract["open_questions"] or state.get("questions"):
                raise ValueError("Resolve pending questions before verification; contract questions require revision")
            journal = None
            if channels is not None:
                journal = handoffs.check_journal(channels, contract, self.root, Path(state["workspace"]))
            authorized_candidate = tree_identity(Path(state["workspace"]))["sha256"]
            attempt_id = self.store.attempt_id(state)
            permissions.require(self.store, state, "verify", permission=permission, key_path=operator_key,
                                candidate_sha256=authorized_candidate, attempt_id=attempt_id)
            attempt_id, attempt = self.store.new_attempt(task_id, attempt_id=attempt_id)
            observations = {}
            recording_missing = []
            try:
                snapshot = snapshot_tree(Path(state["workspace"]), attempt / "candidate")
                if snapshot["sha256"] != authorized_candidate:
                    raise ValueError("Candidate changed after execution permission was checked")
                request = {"task_id": task_id, "attempt_id": attempt_id,
                           "created_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                           "candidate_sha256": snapshot["sha256"],
                           "contract_sha256": sha256_json(contract),
                           "tools_sha256": selection["sha256"]}
                if assignment_id is not None:
                    if not isinstance(assignment_id, str) or not re.fullmatch(r"agent-[0-9a-f]{32}", assignment_id):
                        raise ValueError("Invalid assignment ID")
                    agent_input = self.store.task_dir(task_id) / "agent-runs" / assignment_id / "request.json"
                    original_assignment = exchange.load(agent_input, event="assignment")
                    if original_assignment["task_id"] != task_id or original_assignment["contract_sha256"] != request["contract_sha256"]:
                        raise ValueError("Assignment does not match the submitted candidate")
                    request["assignment"] = {"run_id": assignment_id, "sha256": original_assignment["sha256"]}
                write_json(attempt / "request.json", request)
                write_json(attempt / "contract.json", contract)
                write_json(attempt / "selection.json", selection)
                flow = handoffs.verification(self.store, task_id, attempt, request, contract, journal,
                                             state=state)
                # Enumerating extra host archives cannot prevent saving the
                # selected tools. Older selections still require their full set.
                if selection["identity"].get("schema_version") == 2:
                    sources = handoffs.attempt(recording_missing, "host source inventory", host_sources) or {}
                    sources.update(verification_sources(contract))
                else:
                    sources = host_sources()
                if selection["identity"]["sources"].keys() - sources.keys():
                    raise ValueError("Selected tool sources missing during snapshot")
                for name, source in sources.items():
                    decisive = name in selection["identity"]["sources"]
                    target = attempt / ("tool-sources" if decisive else "host-sources") / name
                    def retain():
                        target.parent.mkdir(parents=True, exist_ok=True)
                        data = source.read_bytes()
                        if decisive and hashlib.sha256(data).hexdigest() != selection["identity"]["sources"][name]:
                            raise ValueError("Host source changed during snapshot")
                        target.write_bytes(data)
                    if decisive:
                        retain()
                    else:
                        handoffs.attempt(recording_missing, 'source archive ' + name, retain)
                checks_root = attempt / "checks"
                checks_root.mkdir()
                questions = attempt_messages.begin(attempt, contract, request)
                if flow:
                    flow.emit("sent", "requirements", {"contract": contract}, originals=[attempt / "contract.json"])
                reviews = []

                def advisory(stage, check, observed=None):
                    def run():
                        from .checker_review import review
                        return review(stage, attempt.parent.parent, contract, check, request, selection,
                                      Path(snapshot["root"]), flow, observed)
                    outcome = handoffs.attempt(recording_missing, stage + "/" + check["id"], run)
                    reviews.append(outcome or {"check_id": check["id"], "stage": stage, "status": "UNAVAILABLE"})

                for check in contract["checks"]:
                    check_id, spec = check["id"], check["adapter"]
                    advisory("m1", check)
                    try:
                        if spec["kind"] == "builtin":
                            domain = spec["domain"]
                            observer = observer_for(domain)
                            candidate = Path(snapshot["root"]) / contract["artifact"]["entrypoint"]
                            observed = observer.observe(candidate, checks_root / check_id)
                            projected = projected_facts(observed, domain)
                            original_validity = observed.get("fact_validity")
                            observed["fact_validity"] = {
                                key: (original_validity.get(key) is True if isinstance(original_validity, dict)
                                      else key in projected and type(value) is bool)
                                for key, value in observed["facts"].items()}
                        else:
                            options = ({"message": questions[check_id]}
                                       if spec.get("protocol") == exchange.PROTOCOL else {})
                            if flow:
                                options["handoff"] = flow
                            observed = command_adapter.observe(selection["authorities"][check_id],
                                                               Path(snapshot["root"]), request,
                                                               checks_root / check_id, **options)
                        observations[check_id] = observed
                        if (observed.get("process") or {}).get("status") == "ABORTED":
                            break
                    except KeyboardInterrupt:
                        observations[check_id] = {"facts": {}, "fact_validity": {}, "execution_complete": False,
                                                  "error": "ABORTED"}
                        break
                    except Exception as exc:
                        observations[check_id] = {"facts": {}, "fact_validity": {}, "execution_complete": False,
                                                  "error": f"{type(exc).__name__}: {exc}"}
                    finally:
                        # This clock belongs to the host receiving the result, including an error.
                        if check_id in observations:
                            observations[check_id]["host_captured_at"] = (
                                datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"))
                            advisory("m2", check, observations[check_id])
                write_json(attempt / "observations.json", observations)
                attempt_messages.observed(attempt, observations, questions)
                frozen, received = attempt_messages.inputs(attempt, contract, request, observations)
                result = evaluate(frozen, request, received, attempt / "acceptance", **({"journal": flow} if flow else {}))
                handoffs.attempt(recording_missing, 'verdict message', lambda: attempt_messages.decided(attempt, contract, request))
                write_json(attempt / "result.json", result)
                if flow:
                    flow.available("verdict_report", {"m_verdict": result["m_verdict"], "coverage": result["coverage"]},
                                   originals=[attempt / "acceptance" / "acceptance-report.json", attempt / "result.json"])
                    flow.available("original", {"attempt_id": attempt_id}, originals=[attempt / "request.json",
                        attempt / "contract.json", attempt / "observations.json", attempt / "result.json"])
                receipt = {"message_protocol": exchange.PROTOCOL, "request": request, "candidate": snapshot,
                           "contract_sha256": request["contract_sha256"], "tools_sha256": request["tools_sha256"],
                           "execution_status": result["execution_status"], "m_verdict": result["m_verdict"],
                           "files": _attempt_inventory(attempt, recording_missing),
                           "recording_missing": recording_missing}
                write_json(attempt / "receipt.json", receipt)
                checked = self._recheck(task_id)
                state = self.store.load(task_id)
                state["status"] = ("PASSED" if checked["delivery_eligible"] else
                                   "NEEDS_REPAIR" if checked["m_verdict"] == "FAIL" else "PENDING")
                self.store.save(task_id, state)
                handoffs.attempt(recording_missing, "verification event", lambda: self.store.append_event(
                    task_id, "VERIFIED", {"attempt_id": attempt_id, "m_verdict": checked["m_verdict"],
                                          "delivery_eligible": checked["delivery_eligible"]}))
                if journal:
                    checked["channel_capture"] = flow.summary()
                checked["checker_reviews"] = reviews
                checked["checker_warnings"] = [r for r in reviews if r["status"] != "PASS"]
                if flow:
                    checked["handoffs"] = {**flow.descriptor(), "missing": flow.missing}
                if recording_missing:
                    checked['recording_missing'] = recording_missing
                return checked
            except (Exception, KeyboardInterrupt) as exc:
                state = self.store.load(task_id)
                state["status"] = "PENDING"
                self.store.save(task_id, state)
                self._record_transition(task_id, "ATTEMPT_INTERRUPTED", {"attempt_id": attempt_id,
                                        "error": f"{type(exc).__name__}: {exc}"})
                raise

    def _recheck(self, task_id: str, *, trace=None, replay=None) -> dict:
        """Rerun the checks while the caller holds the task lock; do not trust saved PASS."""
        checked = {"delivery_eligible": False, "m_verdict": "UNAVAILABLE", "reasons": [], "feedback": []}
        try:
            state, contract, selection = self._selected(task_id)
            if contract["open_questions"] or state.get("questions"):
                checked["reasons"].append("UNRESOLVED_QUESTIONS")
            if not state.get("latest_attempt"):
                checked["reasons"].append("NO_CURRENT_ATTEMPT")
                return checked
            attempt = self.store.task_dir(task_id) / "attempts" / state["latest_attempt"]
            receipt = read_json(attempt / "receipt.json")
            optional_files = ('host-sources', 'messages/verdict.json') if selection['identity'].get('schema_version') == 2 else ()
            files = tree_identity(attempt, exclude=optional_files)["files"]
            files.pop("receipt.json", None)
            retained = {k:v for k,v in receipt['files'].items()
                        if not any(k == p or k.startswith(p + '/') for p in optional_files)}
            if files != retained:
                checked["reasons"].append("RETAINED_EVIDENCE_CHANGED_OR_MISSING")
            request = read_json(attempt / "request.json")
            if request != receipt["request"] or request["task_id"] != task_id or request["attempt_id"] != state["latest_attempt"]:
                checked["reasons"].append("ATTEMPT_BINDING_CHANGED")
            snapshot = receipt["candidate"]
            if Path(snapshot["root"]).resolve() != (attempt / "candidate").resolve():
                checked["reasons"].append("CANDIDATE_LOCATION_CHANGED")
            verify_snapshot(snapshot)
            if tree_identity(Path(state["workspace"]))["sha256"] != snapshot["sha256"]:
                checked["reasons"].append("CANDIDATE_CHANGED")
            if request["candidate_sha256"] != snapshot["sha256"]:
                checked["reasons"].append("CANDIDATE_BINDING_CHANGED")
            if read_json(attempt / "contract.json") != contract or request["contract_sha256"] != sha256_json(contract):
                checked["reasons"].append("CONTRACT_CHANGED")
            if read_json(attempt / "selection.json") != selection or request["tools_sha256"] != selection["sha256"]:
                checked["reasons"].append("TOOLS_CHANGED")
            if checked["reasons"]:
                return checked
            observations = read_json(attempt / "observations.json")
            if receipt.get("message_protocol") != exchange.PROTOCOL:
                raise ValueError("Missing attempt message protocol")
            source = read_json(attempt / "acceptance" / "acceptance-report.json")
            recorded = read_json(attempt / "result.json")
            read_bundle_plan(attempt / "acceptance", source, recorded=recorded["plan"])
            try:
                contract, observations = attempt_messages.inputs(
                    attempt, contract, request, observations,
                    source=source,
                    check_verdict_copy=not optional_files)
            except ValueError:
                if observations != {}:
                    raise
                # Retained messages cannot replace absent observations. Replay with
                # zero evidence so M can still show what the empty record supports.
                checked["reasons"].append("OBSERVATIONS_MISSING_OR_INCONSISTENT")
            checked["aborted"] = any(item.get("error") == "ABORTED" or
                                     (item.get("process") or {}).get("status") == "ABORTED"
                                     for item in observations.values())
            # On delivery M writes its report before the host sees the returned value.
            output = trace.capture_source() if trace is not None else replay
            result = evaluate(contract, request, observations, output)
            if sha256_json(result["plan"]) != sha256_json(recorded["plan"]):
                checked["reasons"].append("PROOF_RECORD_CHANGED:plan")
            for key in ("m_verdict", "execution_status", "ledger", "feedback", "method"):
                if result.get(key) != recorded.get(key):
                    checked["reasons"].append("PROOF_RECORD_CHANGED:" + key)
            if result["m_verdict"] != receipt["m_verdict"] or result["execution_status"] != receipt["execution_status"]:
                checked["reasons"].append("RECEIPT_RESULT_CHANGED")
            checked.update(m_verdict=result["m_verdict"], execution_status=result["execution_status"],
                           feedback=result["feedback"], ledger=result["ledger"], candidate=snapshot, request=request,
                           method=result.get("method"))
            if result["m_verdict"] != "PASS":
                checked["reasons"].append("M_" + result["m_verdict"])
            if result["execution_status"] != "COMPLETED":
                checked["reasons"].append("EXECUTION_INCOMPLETE")
            checked["delivery_eligible"] = not checked["reasons"]
        except (Exception,) as exc:
            checked["reasons"].append(f"INVALID_OR_MISSING_RECORD:{type(exc).__name__}:{exc}")
        return checked

    def recheck(self, task_id: str) -> dict:
        """Explicit replay. Retain the new decision away from the original attempt."""
        with self.store.locked(task_id):
            output = self.store.task_dir(task_id) / "rechecks" / uuid.uuid4().hex
            result = self._recheck(task_id, replay=output)
            if output.is_dir():
                result["recheck_report"] = str(output / "acceptance-report.json")
            return result

    def status(self, task_id: str) -> dict:
        """Report committed history. Never use this view to decide a new action."""
        task = self.store.task_dir(task_id)
        view = inspect_history(task)
        state = view.latest
        value = {"task_id": task_id, "history": view.history, "status": state.get("status", "UNKNOWN"),
                 "recorded_status": state.get("status"), "revision": state.get("revision"),
                 "attempts": state.get("attempts", []), "questions": state.get("questions", []),
                 "m_verdict": "UNAVAILABLE", "delivery_eligible": None, "eligibility": "NOT_RECHECKED",
                 "reasons": [], "feedback": [], **self._commitment_status(state)}
        aid = state.get("latest_attempt")
        if not aid:
            value["reasons"].append("NO_CURRENT_ATTEMPT")
            return value
        try:
            if not isinstance(aid, str) or not re.fullmatch(r"attempt-[0-9]{4,}-[0-9a-f]{8}", aid):
                raise ValueError("Invalid attempt identity")
            attempt = task / "attempts" / aid
            receipt = read_json(attempt / "receipt.json")
            request = read_json(attempt / "request.json")
            if (request != receipt["request"] or request["task_id"] != task_id
                    or request["attempt_id"] != aid or request["contract_sha256"] != state["contract_sha256"]):
                raise ValueError("ATTEMPT_BINDING_CHANGED")
            files = receipt["files"]
            for key in ("request.json", "result.json", "acceptance/acceptance-report.json",
                        "acceptance/sealed-acceptance-plan.json"):
                if _file_hash(attempt / key)[0] != files[key]:
                    value["reasons"].append("RETAINED_EVIDENCE_CHANGED_OR_MISSING")
            report = read_json(attempt / "acceptance/acceptance-report.json")
            recorded = read_json(attempt / "result.json")
            plan = read_bundle_plan(attempt / "acceptance", report, recorded=recorded["plan"])
            keys = ("task_id", "attempt_id", "contract_sha256", "candidate_sha256", "tools_sha256")
            if (report["acceptance_id"] != _id("attempt-", aid)
                    or plan["subject"]["version"] != request["candidate_sha256"]
                    or any(spec["coordinates"][k] != request[k] for spec in plan["observation_specs"] for k in keys)):
                value["reasons"].append("PROOF_RECORD_CHANGED:plan")
            if (report["verdict"] != receipt["m_verdict"] or recorded["m_verdict"] != report["verdict"]
                    or not report["execution_status"] == recorded["execution_status"] == receipt["execution_status"]):
                value["reasons"].append("PROOF_RECORD_CHANGED:m_verdict")
            if not value["reasons"]:
                value.update(request=request, m_verdict=report["verdict"], execution_status=report["execution_status"],
                             feedback=recorded["feedback"], ledger=recorded["ledger"], method=recorded.get("method"))
        except (ValueError, OSError, KeyError, TypeError) as exc:
            value["reasons"].append("INVALID_OR_MISSING_RECORD:" + str(exc))
        return value

    def work_order(self, task_id: str) -> dict:
        with self.store.locked(task_id):
            state = self.store.load(task_id)
            return {"schema_version": 1, "task_id": task_id, "revision": state["revision"],
                    "contract": self.store.current_contract(task_id), "workspace": state["workspace"],
                    "answers": state.get("answers", []), "questions": state.get("questions", []),
                    **self._commitment_status(state),
                    "feedback": self.status(task_id),
                    "protocol": {"actions": ["candidate", "ask", "blocked"],
                                 "completion": "Only host verification and delivery may establish completion; candidate action requests verification."}}

    def answer(self, task_id: str, text: str) -> dict:
        if not text.strip():
            raise ValueError("Answer must not be empty")
        with self.store.locked(task_id):
            state = self.store.load(task_id)
            record = {"questions": state.get("questions", []), "answer": text}
            state.setdefault("answers", []).append(record)
            state["questions"] = list(self.store.current_contract(task_id)["open_questions"])
            state["status"] = "NEEDS_INPUT" if state["questions"] else "READY"
            self.store.save(task_id, state)
            note = self._record_transition(task_id, "ANSWER_RECORDED", record)
        return {**self.status(task_id), **note}

    def run_agent(self, task_id: str, spec: dict, max_attempts: int, *, channels=None,
                  work_permission=None, check_permission=None, operator_key=None) -> dict:
        # A task has one active owner. Nested calls reuse the same thread's OS
        # lock; another process cannot revise/verify/export midway through a run.
        with self.store.locked(task_id):
            captures = []
            outcome = self._run_agent_locked(task_id, spec, max_attempts, channels=channels, captures=captures,
                work_permission=work_permission, check_permission=check_permission, operator_key=operator_key)
            if channels is not None:
                outcome["channel_captures"] = captures
            return outcome

    def _run_agent_locked(self, task_id: str, spec: dict, max_attempts: int, *, channels, captures,
                          work_permission=None, check_permission=None, operator_key=None) -> dict:
        if isinstance(max_attempts, bool) or not 1 <= max_attempts <= 100:
            raise ValueError("max_attempts must be between 1 and 100")
        for _ in range(max_attempts):
            order = self.work_order(task_id)
            if order["contract"]["open_questions"] or order["questions"]:
                return {"stop_reason": "NEEDS_INPUT", **self.status(task_id)}
            order["feedback"] = self._recheck(task_id)
            if order["feedback"]["delivery_eligible"]:
                return {"stop_reason": "VERIFIED", **self.status(task_id), **order["feedback"]}
            if channels is not None and not captures:
                # Reject an unusable configuration before the agent edits the workspace.
                # Only verify() starts a journal, once the candidate has an attempt ID.
                handoffs.check_journal(channels, order["contract"], self.root, Path(order["workspace"]))
            directory = self.store.task_dir(task_id) / "agent-runs" / ("agent-" + uuid.uuid4().hex)
            authorization = permissions.require(self.store, self.store.load(task_id), "agent_work",
                permission=work_permission, key_path=operator_key,
                candidate_sha256=tree_identity(Path(order["workspace"]))["sha256"], attempt_id=directory.name)
            flow = None
            if handoffs.uses_current_channels(self.store.load(task_id), order["contract"]):
                flow = handoffs.Journal.begin(self.store.task_dir(task_id) / "communication" / directory.name,
                    self.store.task_dir(task_id) / "expected" / (directory.name + ".json"),
                    handoffs.scope(task_id, order["contract"], directory.name),
                    [("assignment", None), ("claim", None), ("agent_report", None)],
                    basis=handoffs.agent_basis(order, spec), external_applicable=True)
                handoffs.note(self.store, task_id, flow)
            options = {"journal": flow} if flow else {}
            if authorization and authorization["permission"]["version_scope"]["kind"] == "exact":
                options["authorized_candidate"] = authorization["candidate_sha256"]
            from . import agents
            publication = None
            try:
                response = agents.invoke(spec, order, Path(order["workspace"]), directory, **options)
            except agents.WorkspaceReceiptError as exc:
                # The reply is real. Without the publication witness we cannot
                # automatically link the next verification to this work product.
                response = exc.response
                publication = {**exc.receipt, "receipt_saved": False, "error": str(exc.__cause__)}
            with self.store.locked(task_id):
                state = self.store.load(task_id)
                history = {"directory": str(directory), "response": response}
                if publication:
                    history["workspace_publication"] = publication
                missing = []
                handoffs.attempt(missing, "agent response history",
                    lambda: self.store.append_event(task_id, "AGENT_RESPONSE", history))
                if state["revision"] != order["revision"]:
                    return {"stop_reason": "CONTRACT_CHANGED", "delivery_eligible": False}
                if publication and response["action"] == "candidate":
                    state["status"] = "BLOCKED"
                    self.store.save(task_id, state)
                    return {"stop_reason": "WORKSPACE_RECEIPT_MISSING", "delivery_eligible": False,
                            "workspace_publication": publication, "agent_response": response,
                            "recording_missing": missing}
                if response["action"] == "ask":
                    state["questions"] = response["questions"]
                    state["status"] = "NEEDS_INPUT"
                elif response["action"] == "blocked":
                    state["status"] = "BLOCKED"
                self.store.save(task_id, state)
            if response["action"] != "candidate":
                stop = "ABORTED" if (response.get("process") or {}).get("status") == "ABORTED" else response["action"].upper()
                result = {**self.status(task_id), "stop_reason": stop, "aborted": stop == "ABORTED",
                          "agent_response": response}
                if publication:
                    result.update(workspace_publication=publication, delivery_eligible=False)
                if missing:
                    result["recording_missing"] = missing
                return result
            result = self.verify(task_id, channels=channels, permission=check_permission, operator_key=operator_key,
                                 assignment_id=directory.name if flow and spec.get("protocol") == exchange.PROTOCOL else None)
            if channels is not None:
                # A failed recheck can omit the request. The task lock still binds
                # latest_attempt to the verification that just returned.
                attempt_id = result.get("request", {}).get("attempt_id") or self.store.load(task_id)["latest_attempt"]
                captures.append({"attempt_id": attempt_id, **result["channel_capture"]})
            if result.get("aborted"):
                return {"stop_reason": "ABORTED", **self.status(task_id)}
            if result["delivery_eligible"]:
                return {"stop_reason": "VERIFIED", **self.status(task_id), **result}
        return {"stop_reason": "BUDGET_EXHAUSTED", **self.status(task_id), **result}

    def deliver(self, task_id: str, destination: Path, *, permission=None, operator_key=None) -> dict:
        return delivery.export(self.store, task_id, Path(destination), self._recheck, capture_source=True,
                               permission=permission, operator_key=operator_key)
