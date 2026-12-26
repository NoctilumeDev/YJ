"""Read agent replies through a command interface; the host checks the result."""
from __future__ import annotations

import json
import os
from pathlib import Path
from uuid import uuid4

from veritrail.canonical import sha256_json
from veritrail.errors import VeriTrailError
from veritrail.jsonio import read_stable_bytes
from veritrail.atomic_publish import publish_staged_directory

from . import exchange, processes
from . import recording as handoffs
from .processes import verify_command_input
from .artifacts import checked_path, snapshot_tree, tree_identity


def agent_reply(request: dict, response: dict) -> dict:
    exchange.validate(response, event="agent_reply", parent=request)
    if response["data"]["action"] == "candidate" and response["missing"]:
        raise ValueError("Resolve missing information before submitting a candidate")
    return response["data"]


class WorkspaceReceiptError(OSError):
    """A completed publication must not be retried as an unstarted command."""

    def __init__(self, receipt):
        self.receipt = receipt
        super().__init__("Workspace operation finished, but its publication receipt could not be saved")


def invoke(spec: dict, request: dict, workspace: Path, output_dir: Path, *, journal=None,
           authorized_candidate=None) -> dict:
    if authorized_candidate is None:
        return _invoke(spec, request, workspace, output_dir, journal=journal)
    # Exact-version work starts from captured bytes, not a later read of the
    # mutable source directory. This is a local copy, not a sandbox claim.
    workspace, output = checked_path(Path(workspace)), Path(output_dir).absolute()
    task = output.parent.parent
    initial = snapshot_tree(workspace, task / "agent-inputs" / output.name)
    if initial["sha256"] != authorized_candidate:
        raise ValueError("Candidate changed after execution permission was checked")
    working = snapshot_tree(Path(initial["root"]), task / "agent-workspaces" / output.name)
    order = {**request, "source_workspace": str(workspace), "workspace": working["root"],
             "authorized_candidate": initial}
    response = _invoke(spec, order, Path(working["root"]), output, journal=journal)
    if response["process"]["status"] == "COMPLETED":
        try:
            _publish_workspace(Path(working["root"]), workspace, initial["sha256"], output)
        except WorkspaceReceiptError as exc:
            exc.response = response
            raise
    return response


def _publish_workspace(working, workspace, initial_sha256, output):
    """Keep concurrent source edits and retain the pre-work version on publication."""
    receipt = {"source": str(workspace), "working": str(working), "initial_sha256": initial_sha256}
    try:
        if tree_identity(workspace)["sha256"] != initial_sha256:
            raise ValueError("Candidate changed outside the authorized Agent run; working copy retained")
        final = tree_identity(working)["sha256"]
        receipt["result_sha256"] = final
        if final == initial_sha256:
            receipt["status"] = "UNCHANGED"
        else:
            # Stage on the source volume. All resolved destinations are siblings
            # of the explicitly selected workspace; no recursive deletion occurs.
            token = uuid4().hex
            stage = checked_path(workspace.with_name(".yanji-result-" + token), exists=False)
            backup = checked_path(workspace.with_name(".yanji-before-" + token), exists=False)
            if stage.parent != workspace.parent or backup.parent != workspace.parent:
                raise ValueError("Workspace publication escaped its parent")
            snapshot_tree(working, stage)
            receipt.update(staging=str(stage), previous=str(backup))
            os.rename(workspace, backup)
            try:
                if tree_identity(backup)["sha256"] != initial_sha256:
                    raise ValueError("Candidate changed before publishing Agent edits")
                publish_staged_directory(stage, workspace)
            except BaseException:
                if not workspace.exists():
                    os.rename(backup, workspace)
                raise
            receipt["status"] = "APPLIED"
    except Exception as exc:
        receipt.update(status="NOT_APPLIED", error=str(exc))
        try:
            processes.write_json(output / "workspace-publication.json", receipt)
        except (OSError, ValueError) as failure:
            raise exc from failure
        raise
    try:
        processes.write_json(output / "workspace-publication.json", receipt)
    except (OSError, ValueError) as exc:
        raise WorkspaceReceiptError(receipt) from exc


def _invoke(spec: dict, request: dict, workspace: Path, output_dir: Path, *, journal=None) -> dict:
    argv = processes.validate_argv(spec.get("argv"))
    timeout = processes.validate_timeout(spec.get("timeout_seconds"))
    workspace = Path(workspace).resolve(strict=True)
    if not workspace.is_dir():
        raise ValueError("workspace must be a directory")
    output = Path(output_dir).absolute()
    use_messages = "protocol" in spec
    if use_messages:
        if spec["protocol"] != exchange.PROTOCOL:
            raise ValueError("Unsupported agent protocol")
        if request.get("workspace") != str(workspace):
            raise ValueError("The order must refer to the agent's workspace")
        request = exchange.make(
            "assignment", task_id=request["task_id"], object_id=request["contract"]["id"], version=None,
            contract_sha256=sha256_json(request["contract"]), run_id=output.name, data={"order": request})
    output.mkdir(parents=True, exist_ok=False)
    output = output.resolve(strict=True)
    request_path, response_path = output / "request.json", output / "response.json"
    processes.write_json(request_path, request)
    command = processes.expand_argv(argv, {"python": processes.base_python(),
                                         "request": str(request_path), "response": str(response_path),
                                         "workspace": str(workspace),
                                         "handoff_plan": str(journal.expected) if journal else ""})
    process = processes.run(command, workspace, request, timeout, output / "process",
                            on_started=(lambda: journal.emit("sent", "assignment", request)) if journal else None)
    result = {"action": "blocked", "reason": "agent command did not complete", "process": process}
    if use_messages:
        result["message"] = {"protocol": exchange.PROTOCOL, "request_sha256": request["sha256"],
                             "response_sha256": None}
    if process["status"] != "COMPLETED":
        result["reason"] = f"agent command {process['status']}: {process.get('reason', '')}"
        return result
    try:
        response = processes.read_json_object(response_path)
        if journal:
            journal.emit("received", "claim", response)
            journal.emit("read", "claim", response, originals=[response_path])
            # A direct link to what the Agent wrote, without treating it as acceptance.
            journal.emit("available", "agent_report", response, originals=[response_path])
        if use_messages:
            verify_command_input(output, request)
            data = agent_reply(request, response)
            if journal:
                journal.emit("adopted", "claim", {"dispatch_action": data["action"], "response": response}, originals=[response_path])
            result["message"]["response_sha256"] = response["sha256"]
            return {**data, "process": process, "message": result["message"]}
        action = response.get("action")
        if action == "candidate":
            if set(response) != {"action"}:
                raise ValueError("candidate response only declares action; workspace is host-owned")
            data = {"action": action}
        elif action == "ask":
            questions = response.get("questions")
            if set(response) != {"action", "questions"} or not isinstance(questions, list) or not questions \
                    or any(not isinstance(q, str) or not q.strip() for q in questions):
                raise ValueError("ask requires nonempty questions")
            data = {"action": action, "questions": questions}
        elif action == "blocked":
            reason = response.get("reason")
            if set(response) != {"action", "reason"} or not isinstance(reason, str) or not reason.strip():
                raise ValueError("blocked requires a nonempty reason")
            data = {"action": action, "reason": reason}
        else:
            raise ValueError("unsupported agent action; self-declared done is not acceptance")
        if journal:
            journal.emit("adopted", "claim", {"dispatch_action": action, "response": response},
                         originals=[response_path])
        return {**data, "process": process}
    except (OSError, ValueError, TypeError, RecursionError, VeriTrailError) as exc:
        result["reason"] = "invalid or missing agent response: " + str(exc)
        return result
