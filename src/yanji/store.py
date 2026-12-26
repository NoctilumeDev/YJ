"""Lock task updates, preserve saved contracts, and check the history for changes."""
from __future__ import annotations

from contextlib import contextmanager
import copy
from dataclasses import dataclass
from datetime import datetime, timezone
import errno
import os
from pathlib import Path
import re
import threading
import time
import uuid

from veritrail.atomic_publish import (WINDOWS_RENAME_ATTEMPTS, WINDOWS_RENAME_RETRY_SECONDS,
                                     WINDOWS_RETRYABLE_RENAME_ERRORS)
from veritrail.canonical import canonical_json_bytes, sha256_json
from yanji import json_values
from yanji.artifacts import checked_path, paths_overlap, staging_path, tree_identity


class StoreError(ValueError):
    pass


json_sha256 = sha256_json
_THREAD_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()
_HELD = threading.local()

# Committed state and consumed authority are prerequisites for future actions.
# The chronological log also contains observations (including optional sidecars).
# A reader can audit that whole log without making it an execution prerequisite.
_FORMAL = frozenset({"_STATE_COMMITTED", "CONTRACT_CONFIRMATION_CONSUMED",
                     "PERMISSION_CONSUMED", "DELIVERY_ID_RESERVED"})
_EVENT_FILE = re.compile(r"([0-9]{8,})-[0-9a-f]{32}\.json")


def _head(task: Path, links: list[dict], legacy: int) -> dict:
    """The last atomic publication binds the complete ordered set and its old prefix."""
    return {"schema_version": "yanji-history/2", "task_id": task.name,
            "count": len(links), "links_sha256": sha256_json(links),
            "legacy_count": legacy, "legacy_sha256": sha256_json(links[:legacy])}


def _check_legacy_links(task: Path, links: list[dict] | None) -> None:
    # Split histories predating HEAD have a second witness in each formal original.
    # A readable orphan disproves completeness. Observations need not be present
    # or parseable, and cannot supply a missing commit.
    indexed = {link["event"] for link in links or ()}
    for path in checked_path(task / "events").iterdir():
        if path.name in indexed or not _EVENT_FILE.fullmatch(path.name):
            continue
        try:
            event = read_json(path)
        except (OSError, ValueError, RecursionError):
            continue
        if (isinstance(event, dict) and isinstance(event.get("kind"), str)
                and event["kind"] in _FORMAL and (links is not None or "commit" in event)):
            raise StoreError("A formal event has no matching commit")


def _read_history(task: Path) -> tuple[list[dict], list[dict], int] | None:
    index = checked_path(task / "commits", exists=False)
    try:
        entries = list(index.iterdir())
    except FileNotFoundError:
        _check_legacy_links(task, None)
        return None
    paths = sorted(p for p in entries if p.name.endswith(".json"))
    rows, links, legacy = _checked_links(task, paths, read_json)
    head = index / "HEAD"
    if legacy == len(links):
        if head in entries:
            raise StoreError("A sealed history has lost its versioned commits")
        _check_legacy_links(task, links)
    elif head not in entries or sha256_json(read_json(head)) != sha256_json(_head(task, links, legacy)):
        raise StoreError("Formal history does not match the last committed set")
    return rows, links, legacy


def _checked_links(task, paths, read):
    """Validate exactly the supplied set. Control always supplies every slot."""
    rows, links, ids = [], [], set()
    previous, last, legacy = None, 0, 0
    for number, path in enumerate(paths, 1):
        link = read(path)
        if (path.name != f"{number:08d}.json" or not isinstance(link, dict)
                or link.get("task_id") != task.name or "previous" not in link
                or link["previous"] != previous or not isinstance(link.get("event"), str)
                or not _EVENT_FILE.fullmatch(link["event"])):
            raise StoreError("Formal commit chain is incomplete or inconsistent")
        if "history_version" not in link and legacy == len(links):
            legacy += 1
        elif type(link.get("history_version")) is not int or link["history_version"] != 2:
            raise StoreError("Formal commit format changed within the sealed history")
        event = read(task / "events" / link["event"])
        if (not isinstance(event, dict) or not isinstance(event.get("kind"), str)
                or event["kind"] not in _FORMAL or not isinstance(event.get("data"), dict)
                or type(event.get("schema_version")) is not int or event["schema_version"] != 1
                or type(event.get("commit")) is not int or event["commit"] != number
                or type(event.get("sequence")) is not int or event["sequence"] <= last
                or not isinstance(event.get("id"), str) or event["id"] in ids
                or link["event"] != f"{event['sequence']:08d}-{event['id']}.json"
                or link.get("sha256") != sha256_json(event)):
            raise StoreError("Formal event is missing, reordered or inconsistent")
        if event["kind"] == "_STATE_COMMITTED":
            state = event["data"].get("state")
            if not isinstance(state, dict) or state.get("id") != task.name:
                raise StoreError("Committed task identity does not match the history")
        previous, last = link["sha256"], event["sequence"]
        ids.add(event["id"])
        links.append(link)
        rows.append(event)
    return rows, links, legacy


def committed_events(task: Path) -> list[dict] | None:
    """Read only the authoritative chain. None identifies a legacy single log."""
    history = _read_history(task)
    return history[0] if history is not None else None


def state_summary(state):
    return {k: state.get(k) for k in ("status", "revision", "latest_attempt", "contract_sha256")}


@dataclass
class HistoryView:
    """Read-only evidence for status and reports. Never used to authorize an action."""
    events: dict[str, dict]
    latest: dict
    history: dict

    @property
    def started(self):
        starts = {}
        for event in self.events.values():
            if event["kind"] == "_STATE_COMMITTED":
                state = event["data"]["state"]
                attempts = state.get("attempts")
                if isinstance(attempts, list):
                    for name in attempts:
                        if isinstance(name, str):
                            starts.setdefault(name, state)
        return starts


def published_links(task, paths, head, read):
    """A reader can verify the published set while a later slot awaits publication."""
    count = head.get("count") if isinstance(head, dict) else None
    if type(count) is not int or not 0 < count <= len(paths):
        raise StoreError("The published commit count is unavailable")
    rows, links, legacy = _checked_links(task, paths[:count], read)
    if legacy == count or sha256_json(head) != sha256_json(_head(task, links, legacy)):
        raise StoreError("Formal history does not match the last committed set")
    return rows, links


def inspect_history(task: Path, *, timeline=None) -> HistoryView:
    """Keep observations readable, including those outside the published formal set."""
    task = Path(task)
    history = dict(status="UNKNOWN", complete=False, projection="UNKNOWN", uncommitted=[], observed=[])
    errors = (OSError, ValueError, TypeError, KeyError, RecursionError)
    events = {}
    try:
        if timeline is None:
            timeline = {}
            for path in sorted(checked_path(task / "events").glob("*.json")):
                try:
                    timeline[path.name] = read_json(path)
                except errors:
                    timeline[path.name] = {}
        events = {name: row for name, row in timeline.items()
                  if isinstance(row, dict) and isinstance(row.get("kind"), str)
                  and isinstance(row.get("data"), dict)}
        index = checked_path(task / "commits", exists=False)
        head_path = checked_path(index / "HEAD", exists=False)
        if head_path.exists():
            head = read_json(head_path)
            paths = sorted(index.glob("*.json"))
            rows, links = published_links(task, paths, head, read_json)
            history["head_sha256"] = sha256_json(head)
            tail = paths[len(rows):]
        else:
            chain = _read_history(task)
            tail = []
            if chain is None:
                # Single-log tasks predate the formal index and require an intact timeline.
                rows, links, previous = [], [], None
                for i, (name, event) in enumerate(timeline.items(), 1):
                    if (name not in events or "commit" in event or type(event.get("sequence")) is not int
                            or event["sequence"] != i or type(event.get("schema_version")) is not int
                            or event["schema_version"] != 1 or event["previous_sha256"] != previous
                            or name != f"{i:08d}-{event.get('id')}.json"):
                        raise StoreError("Incomplete single-log history")
                    previous = sha256_json(event)
                    if event["kind"] in _FORMAL:
                        rows.append(event)
                        links.append({"event": name})
            else:
                rows, links, _ = chain
        known = {link["event"] for link in links}
        if any(sha256_json(events[link["event"]]) != sha256_json(row) for link, row in zip(links, rows)):
            raise StoreError("History changed during inspection")
        states = [(link["event"], row["data"]["state"]) for link, row in zip(links, rows)
                  if row["kind"] == "_STATE_COMMITTED"]
        if not states or any(not isinstance(s, dict) or s.get("id") != task.name for _, s in states):
            raise StoreError("No verified task state")
        last, latest = states[-1]
        history.update(status="COMMITTED", count=len(rows), state_file="events/" + last,
                       state_sha256=sha256_json(latest))
    except errors:
        latest, known, tail = {}, set(), []

    retained = {}
    for name, event in events.items():
        if name in known or (event["kind"] not in _FORMAL and "commit" not in event):
            retained[name] = event
            continue
        item = dict(file="events/" + name, kind=event["kind"], commit=event.get("commit"))
        state = event["data"].get("state")
        if event["kind"] == "_STATE_COMMITTED" and isinstance(state, dict):
            item["state"] = state_summary(state)
        # Only a verified pointer establishes which later events were not published.
        outside = ("head_sha256" in history and latest and type(item["commit"]) is int
                   and item["commit"] > history["count"])
        history["uncommitted" if outside else "observed"].append(item)
    if tail:
        history["unpublished_slots"] = ["commits/" + p.name for p in tail]
    history["complete"] = bool(latest and not tail and not history["observed"] and not history["uncommitted"])
    try:
        projection = read_json(task / "state.json")
        if latest and isinstance(projection, dict):
            history["projection"] = "MATCH" if sha256_json(projection) == history["state_sha256"] else "STALE"
    except errors:
        pass
    return HistoryView(retained, latest, history)


def read_json(path: Path):
    return json_values.loads(checked_path(path).read_bytes(), legacy=True)


def write_json(path: Path, value, *, replace: bool = False) -> None:
    path = checked_path(path, exists=False)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = staging_path(path.parent / (".pending-" + uuid.uuid4().hex))
    raw = canonical_json_bytes(value) + b"\n"
    try:
        with temporary.open("xb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        if replace:
            # A Windows reader may briefly hold the old projection open. Retry
            # only the atomic swap, never the state commit or the whole attempt.
            for attempt in range(WINDOWS_RENAME_ATTEMPTS):
                checked_path(path, exists=False)
                try:
                    os.replace(temporary, path)
                    break
                except OSError as exc:
                    if (os.name != "nt" or attempt + 1 == WINDOWS_RENAME_ATTEMPTS
                            or getattr(exc, "winerror", None) not in WINDOWS_RETRYABLE_RENAME_ERRORS):
                        raise
                    time.sleep(WINDOWS_RENAME_RETRY_SECONDS)
        else:
            # Unlike POSIX rename, creating this hard link fails if the target
            # already exists. Remove only our temporary file name.
            os.link(temporary, path)
            # A live reader can still have the staging name open on Windows.
            # Only retry removing that name. The record is already committed.
            for attempt in range(WINDOWS_RENAME_ATTEMPTS):
                try:
                    temporary.unlink()
                    break
                except OSError as exc:
                    if (os.name != "nt" or attempt + 1 == WINDOWS_RENAME_ATTEMPTS
                            or getattr(exc, "winerror", None) not in WINDOWS_RETRYABLE_RENAME_ERRORS):
                        raise
                    time.sleep(WINDOWS_RENAME_RETRY_SECONDS)
        if os.name != "nt":
            directory_fd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
    finally:
        if temporary.exists():
            temporary.unlink()


def _task_id(value: str) -> str:
    if not isinstance(value, str) or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", value) is None:
        raise StoreError("Task ID must be 1–64 letters, digits, underscores or hyphens")
    return value


class TaskStore:
    def __init__(self, root: Path):
        self.root = checked_path(root, exists=False)
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / ".locks").mkdir(exist_ok=True)
        checked_path(self.root / ".locks")

    def task_dir(self, task_id: str) -> Path:
        return checked_path(self.root / _task_id(task_id), exists=False)

    @contextmanager
    def locked(self, task_id: str, *, timeout: float = 30):
        path = checked_path(self.root / ".locks" / (_task_id(task_id) + ".lock"), exists=False)
        key = os.path.normcase(str(path))
        with _LOCKS_GUARD:
            thread_lock = _THREAD_LOCKS.setdefault(key, threading.RLock())
        if not thread_lock.acquire(timeout=timeout):
            raise TimeoutError("Task is busy in another local thread")
        depths = getattr(_HELD, "depths", {})
        _HELD.depths = depths
        if key in depths:
            depths[key] += 1
            try:
                yield
            finally:
                depths[key] -= 1
                thread_lock.release()
            return
        stream = None
        acquired = False
        try:
            stream = path.open("a+b")
            if stream.seek(0, os.SEEK_END) == 0:
                stream.write(b"\0"); stream.flush()
            deadline = time.monotonic() + timeout
            while True:
                stream.seek(0)
                try:
                    if os.name == "nt":
                        import msvcrt
                        msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    acquired = True
                    break
                except OSError as exc:
                    if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                        raise
                    if time.monotonic() >= deadline:
                        raise TimeoutError("Task is busy in another process") from exc
                    time.sleep(0.02)
            depths[key] = 1
            yield
        finally:
            depths.pop(key, None)
            try:
                if acquired and stream is not None:
                    stream.seek(0)
                    if os.name == "nt":
                        import msvcrt
                        msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
            finally:
                try:
                    if stream is not None:
                        stream.close()
                finally:
                    thread_lock.release()

    def _events(self, task_id: str) -> list[dict]:
        directory = checked_path(self.task_dir(task_id) / "events")
        result, previous = [], None
        for path in sorted(directory.glob("*.json")):
            value = read_json(path)
            sequence = len(result) + 1
            if (value.get("schema_version") != 1 or value.get("sequence") != sequence
                    or value.get("previous_sha256") != previous
                    or path.name != f"{sequence:08d}-{value.get('id')}.json"):
                raise StoreError("Task history is missing, reordered or inconsistent")
            result.append(value)
            previous = sha256_json(value)
        return result

    def authority_events(self, task_id: str) -> list[dict]:
        events = committed_events(self.task_dir(task_id))
        if events is None:
            # Old histories have no independent commitment for the formal subset.
            events = self._events(task_id)
            if any("commit" in row for row in events):
                raise StoreError("Formal commit directory is missing")
        return events

    def _append(self, task_id: str, kind: str, data: dict) -> dict:
        task = self.task_dir(task_id)
        directory = checked_path(task / "events")
        separate = (task / "commits").exists()
        if separate:
            # Maintain the original timeline for readers. Never overwrite a damaged
            # observation, fill a gap, or use its contents to restore control state.
            last = max(((int(m[1]), p) for p in directory.glob("*.json")
                        if (m := _EVENT_FILE.fullmatch(p.name))), default=(0, None))
            sequence, tail = last
            try:
                previous = sha256_json(read_json(tail)) if tail else None
            except (OSError, ValueError, RecursionError):
                previous = None  # The break remains visible to chronological readers.
        else:
            events = self.authority_events(task_id)
            sequence = len(events)
            previous = sha256_json(events[-1]) if events else None
        event = {"schema_version": 1, "sequence": sequence + 1, "id": uuid.uuid4().hex,
                 "previous_sha256": previous,
                 "kind": kind, "data": copy.deepcopy(data),
                 "created_at": datetime.now(timezone.utc).isoformat()}
        name = f"{event['sequence']:08d}-{event['id']}.json"
        if separate and kind in _FORMAL:
            history = _read_history(task)
            if history is None:
                raise StoreError("Formal commit directory is missing")
            chain, links, legacy = history
            number = event["commit"] = len(chain) + 1
            link = {"history_version": 2, "task_id": task_id, "event": name,
                    "sha256": sha256_json(event), "previous": links[-1]["sha256"] if links else None}
            # Under the task lock, reserve the slot and preserve both originals.
            # Only the final swap commits them. A cut before it leaves detectable
            # evidence, even on the first upgrade of an unsealed task.
            write_json(task / "commits" / f"{number:08d}.json", link)
            write_json(directory / name, event)
            write_json(task / "commits" / "HEAD", _head(task, links + [link], legacy), replace=True)
            return event
        write_json(directory / name, event)
        return event

    def append_event(self, task_id: str, kind: str, data: dict) -> dict:
        if not isinstance(kind, str) or re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]{0,99}", kind) is None:
            raise StoreError("Invalid or reserved history event kind")
        return self._append(task_id, kind, data)

    def _validate(self, task_id: str, state: dict) -> None:
        if state.get("schema_version") != 1 or state.get("id") != task_id or type(state.get("revision")) is not int or state["revision"] < 1:
            raise StoreError("Malformed task state")
        contract = read_json(self.task_dir(task_id) / "contracts" / f"{state['revision']:04d}.json")
        if sha256_json(contract) != state.get("contract_sha256"):
            raise StoreError("Frozen contract bytes disagree with task state")
        attempts = state.get("attempts")
        if not isinstance(attempts, list) or any(not isinstance(value, str) for value in attempts) or len(set(attempts)) != len(attempts):
            raise StoreError("Malformed attempt history")
        if state.get("latest_attempt") != (attempts[-1] if attempts else None):
            raise StoreError("Latest attempt does not match append-only attempt history")
        for attempt in attempts:
            if not isinstance(attempt, str) or re.fullmatch(r"attempt-[0-9]{4,}-[0-9a-f]{8}", attempt) is None:
                raise StoreError("Invalid attempt identity")
            checked_path(self.task_dir(task_id) / "attempts" / attempt)
        if not isinstance(state.get("questions"), list) or not isinstance(state.get("answers"), list):
            raise StoreError("Questions and answers must be lists")
        if not isinstance(state.get("workspace"), str) or not Path(state["workspace"]).is_absolute():
            raise StoreError("Task workspace must be an absolute path")

    def _commit(self, task_id: str, state: dict) -> dict:
        self._validate(task_id, state)
        self._append(task_id, "_STATE_COMMITTED", {"state": state})
        write_json(self.task_dir(task_id) / "state.json", state, replace=True)
        return copy.deepcopy(state)

    def create(self, task_id: str, contract: dict, workspace: Path, *, revision_authority=None, control_required=False) -> dict:
        task_id = _task_id(task_id)
        workspace = checked_path(workspace)
        if paths_overlap(workspace, self.root):
            raise StoreError("Workspace and task storage must not contain one another")
        tree_identity(workspace)
        questions = contract.get("open_questions", [])
        if not isinstance(questions, list):
            raise StoreError("contract.open_questions must be a list")
        directory = self.task_dir(task_id)
        directory.mkdir()
        for name in ("contracts", "events", "attempts", "commits"):
            (directory / name).mkdir()
        write_json(directory / "contracts" / "0001.json", contract)
        state = {"schema_version": 1, "id": task_id, "revision": 1,
                 "contract_sha256": sha256_json(contract), "workspace": str(workspace),
                 "attempts": [], "latest_attempt": None, "status": "NEEDS_INPUT" if questions else "READY",
                 "questions": copy.deepcopy(questions), "answers": [],
                 "revision_authority": copy.deepcopy(revision_authority),
                 "original_contract_sha256": sha256_json(contract), "original_goal": contract.get("goal"),
                 "revision_history": [], "applied_revision_proposals": []}
        if control_required:
            state['control_required'] = True
        return self._commit(task_id, state)

    def load(self, task_id: str) -> dict:
        task_id = _task_id(task_id)
        states = [event["data"]["state"] for event in self.authority_events(task_id)
                  if event["kind"] == "_STATE_COMMITTED"]
        if not states:
            raise StoreError("Task creation has no committed state")
        projection_path = self.task_dir(task_id) / "state.json"
        if projection_path.exists():
            projection = read_json(projection_path)
            if sha256_json(projection) not in {sha256_json(value) for value in states}:
                raise StoreError("Mutable state projection does not match any committed history")
        latest = copy.deepcopy(states[-1])
        for state in states:
            self._validate(task_id, state)
        return latest

    def save(self, task_id: str, state: dict) -> dict:
        previous = self.load(task_id)
        for field in ("id", "revision", "contract_sha256", "workspace", "revision_authority",
                      "original_contract_sha256", "original_goal", "revision_history", "applied_revision_proposals",
                      "control_authority", "control_required"):
            if state.get(field) != previous.get(field):
                raise StoreError(f"Use the dedicated operation to change {field}")
        for field in ("attempts", "answers"):
            if state.get(field, [])[:len(previous[field])] != previous[field]:
                raise StoreError(f"Cannot erase existing {field}")
        return self._commit(task_id, state)

    def current_contract(self, task_id: str) -> dict:
        state = self.load(task_id)
        return read_json(self.task_dir(task_id) / "contracts" / f"{state['revision']:04d}.json")

    def revise(self, task_id: str, contract=None, *, proposal_id=None, authorization=None, key_path=None) -> dict:
        with self.locked(task_id):
            return self._revise_locked(task_id, contract, proposal_id=proposal_id,
                                       authorization=authorization, key_path=key_path)

    def _revise_locked(self, task_id: str, contract=None, *, proposal_id=None, authorization=None, key_path=None) -> dict:
        from .revision import RevisionError, validate_application
        if contract is not None or proposal_id is None or authorization is None or key_path is None:
            raise RevisionError("Direct revision is forbidden; propose exact changes and supply signed operator authorization")
        proposal, record = validate_application(self, task_id, proposal_id, authorization, key_path)
        contract = proposal["contract"]
        state = self.load(task_id)
        questions = contract.get("open_questions", [])
        if not isinstance(questions, list):
            raise StoreError("contract.open_questions must be a list")
        revisions = [int(path.stem) for path in (self.task_dir(task_id) / "contracts").glob("*.json") if path.stem.isdigit()]
        revision = max(revisions, default=0) + 1
        write_json(self.task_dir(task_id) / "contracts" / f"{revision:04d}.json", contract)
        selection = self.task_dir(task_id) / "authorities" / f"{revision:04d}" / "selection.json"
        write_json(selection, proposal["selection"])
        record["revision"] = revision
        write_json(self.task_dir(task_id) / "revision-records" / f"{revision:04d}.json", record)
        state.update(revision=revision, contract_sha256=sha256_json(contract),
                     status="NEEDS_INPUT" if questions else "READY", questions=copy.deepcopy(questions))
        state.setdefault("revision_history", []).append(record)
        state.setdefault("applied_revision_proposals", []).append(proposal_id)
        state.pop("delivery", None)
        return self._commit(task_id, state)

    @staticmethod
    def attempt_id(state: dict) -> str:
        return f"attempt-{len(state['attempts']) + 1:04d}-{uuid.uuid4().hex[:8]}"

    def new_attempt(self, task_id: str, *, attempt_id=None) -> tuple[str, Path]:
        state = self.load(task_id)
        if state["questions"]:
            raise StoreError("Open questions must be resolved before starting an attempt")
        attempt = attempt_id or self.attempt_id(state)
        if not re.fullmatch(rf"attempt-{len(state['attempts']) + 1:04d}-[a-f0-9]{{8}}", attempt):
            raise StoreError("Invalid next attempt identity")
        path = self.task_dir(task_id) / "attempts" / attempt
        path.mkdir()
        state["attempts"].append(attempt)
        state.update(latest_attempt=attempt, status="RUNNING")
        state.pop("delivery", None)
        self._commit(task_id, state)
        return attempt, path
