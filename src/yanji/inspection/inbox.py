"""Publish immutable local review editions from one explicitly selected task store."""
from __future__ import annotations

from hashlib import sha256
import os
from pathlib import Path
import re
import stat
from tempfile import TemporaryDirectory
from time import sleep
from uuid import uuid4

from veritrail.jsonio import read_stable_bytes

from .. import json_values
from ..artifacts import checked_path, paths_overlap
from ..dossier_format import _FOLDERS, _TASK_FILES
from ..store import TaskStore, write_json
from . import all_tasks
from .bindings import ERRORS, digest
from .snapshot import Snapshot

SCHEMA = "yanji-inbox/1"


class RecordsChanging(ValueError):
    """One scan crossed a writer's change. Keep the current edition and retry."""


class EmptyStore(ValueError):
    """There is an older edition, but no tasks remain at the selected location."""


def _key(store):
    return sha256(os.fsencode(os.path.normcase(store))).hexdigest()


def _read(path, limit=4096):
    return json_values.loads(read_stable_bytes(checked_path(path), label="inbox", max_bytes=limit))


def head(directory: Path):
    directory = checked_path(directory)
    value = _read(directory / "current.json")
    if (not isinstance(value, dict) or set(value) != {"schema_version", "store_key", "edition", "sha256"}
            or value["schema_version"] != SCHEMA or not digest(value["store_key"]) or not digest(value["sha256"])
            or not isinstance(value["edition"], str) or not re.fullmatch("[0-9a-f]{32}", value["edition"])):
        raise ValueError("Invalid inbox pointer")
    return value


def current(directory: Path, expected=None):
    """A trusted inbox selects one edition at launch. Never change a running session's scope."""
    directory = checked_path(directory)
    ref = head(directory)
    if expected is not None and ref["sha256"] != expected:
        raise ValueError("Different inbox edition")
    page = checked_path(directory / "editions" / ref["edition"] / "index.html")
    if not page.is_relative_to(directory):
        raise ValueError("Page outside inbox")
    return Snapshot(page, ref["sha256"])


def _stamp(path, *, task=False):
    """Detect changes cheaply. A stamp is a wake-up hint, never an evidence digest."""
    with os.scandir(path) as entries:
        for child in sorted(entries, key=lambda item: item.name):
            if task and child.name not in _TASK_FILES and child.name not in _FOLDERS:
                continue
            # On Windows, directory enumeration may return stale write times and
            # zero identities immediately after the writer closed a new record.
            s = os.stat(child.path, follow_symlinks=False) if os.name == "nt" else child.stat(follow_symlinks=False)
            if stat.S_ISLNK(s.st_mode) or getattr(s, "st_file_attributes", 0) & 0x400:
                raise ValueError("Linked records are not accepted")
            yield child.path, s.st_ino, s.st_mode, s.st_mtime_ns, s.st_ctime_ns, s.st_size, s.st_nlink
            if stat.S_ISDIR(s.st_mode):
                yield from _stamp(child.path)


class Inbox:
    def __init__(self, store: Path, output: Path, *, channels=None, pins=(), lang="zh",
                 include_checker_source=False):
        self.store = checked_path(store)
        self.directory = checked_path(output, exists=False)
        self.channels = None if channels is None else checked_path(channels)
        if not self.store.is_dir() or paths_overlap(self.directory, self.store):
            raise ValueError("Choose a separate inbox outside the task store")
        if self.channels is not None:
            if (not self.channels.is_dir() or paths_overlap(self.store, self.channels)
                    or paths_overlap(self.directory, self.channels)):
                raise ValueError("Choose a separate journal")
        elif pins:
            raise ValueError("Select a journal for the plan digests")
        self.options = dict(pins=tuple(pins), channels=self.channels, lang=lang,
                            include_checker_source=include_checker_source)
        self.last = None

    def _inputs(self):
        tasks = all_tasks(self.store)
        rows = []
        for task in tasks:
            folder = self.store / task
            state = folder / "state.json"
            if state.exists():
                workspace = _read(state, 32 << 20)["workspace"]
                # Do not open any path from a record. Compare its spelling with the resolved output.
                root = Path(os.path.abspath(workspace))
                if self.directory.is_relative_to(root) or root.is_relative_to(self.directory):
                    raise ValueError("Choose an inbox outside all candidate workspaces")
            rows.extend(_stamp(folder, task=True))
        if self.channels is not None:
            rows.extend(_stamp(checked_path(self.channels)))
        return tasks, rows

    def _publish(self, tasks, before):
        from ..dossier import build_dossier
        inbox = self.directory
        marker = inbox / "current.json"
        owner = _key(self.store)
        if marker.exists() and head(inbox)["store_key"] != owner:
            raise ValueError("This inbox belongs to a different store")
        editions = checked_path(inbox / "editions", exists=False)
        editions.mkdir(exist_ok=True)
        uid = uuid4().hex
        final = checked_path(editions / uid, exists=False)
        with TemporaryDirectory(dir=editions, prefix=".preparing-") as tmp:
            page_dir = Path(tmp) / uid
            index = build_dossier(self.store, page_dir, tasks, portable=True, web=True, **self.options)
            page = page_dir / "index.html"
            checksum = sha256(read_stable_bytes(page, label="inbox page", max_bytes=32 << 20)).hexdigest()
            Snapshot(page, checksum)
            if (any(i["code"] == "DOSSIER_CHANGED" for i in index["findings"])
                    or self._inputs() != (tasks, before)):
                raise RecordsChanging("Records changed while building this edition")
            if not checked_path(page_dir).is_relative_to(editions) or final.parent != editions:
                raise ValueError("Unexpected staging path")
            page_dir.rename(final)
        ref = dict(schema_version=SCHEMA, store_key=owner, edition=uid, sha256=checksum)
        write_json(marker, ref, replace=True)
        return dict(page=str(final / "index.html"), sha256=checksum, tasks=list(tasks),
                    findings=len(index["findings"]), generated_at=index["generated_at"])

    def refresh(self, *, settle=False):
        tasks, before = self._inputs()
        if not tasks:
            if self.last is not None or (self.directory / "current.json").exists():
                raise EmptyStore("No tasks remain in the selected store")
            return None
        if self.last == (tasks, before):
            return None
        if settle:
            # Avoid copying a whole store for each file written during one attempt.
            sleep(0.25)
            if self._inputs() != (tasks, before):
                raise RecordsChanging("Pending task updates")
        # Serialize publishers in the output directory. Keep the task store read-only.
        with TaskStore(self.directory).locked("publish", timeout=0):
            try:
                result = self._publish(tasks, before)
            except RecordsChanging:
                raise
            except ERRORS as exc:
                if self._inputs() != (tasks, before):
                    raise RecordsChanging("Records changed while building this edition") from exc
                raise
        self.last = tasks, before
        return result


def follow(inbox, emit, interval):
    """Retry transient write races. Announce a gap once and announce the next good edition."""
    error = None
    while True:
        try:
            change = inbox.refresh(settle=True)
            if change is not None:
                emit(change)
                error = None
        except ERRORS as exc:
            problem = type(exc).__name__
            if error != problem:
                emit(dict(error=problem, published=False))
            error = problem
        sleep(interval)


def run(args):
    def say(zh, en):
        return zh if args.lang == "zh" else en

    def emit(row):
        if not args.human:
            print(json_values.dumps(row, compact=True), flush=True)
        elif row.get("error") == "RecordsChanging":
            print(say("记录正在更新。保留上一版，稍后自动重试。",
                      "Records are changing. Keeping the last edition and retrying."), flush=True)
        elif row.get("error") == "EmptyStore":
            print(say("当前目录没有任务。入口仍指向上一版，请核对任务目录。",
                      "No tasks here. The pointer still selects the last edition. Check the task store."), flush=True)
        elif "error" in row:
            print(say("本次未发布。请检查目录、权限和原件。", "No edition published. Check paths, permissions and originals."),
                  row["error"], flush=True)
        elif "page" in row:
            n = len(row["tasks"])
            print(say(f"已收录 {n} 个任务。打开卷宗", f"Saved {n} tasks. Open"), row["page"], flush=True)
            print("SHA-256", row["sha256"], flush=True)
        else:
            print(say("等待任务登记。", "Waiting for tasks."), flush=True)

    if not 1 <= args.interval <= 86400:
        raise ValueError(say("间隔应为 1 到 86400 秒。", "Choose an interval from 1 to 86400 seconds."))
    inbox = Inbox(args.store, args.output, channels=args.channels, pins=args.pin, lang=args.lang,
                  include_checker_source=args.include_checker_source)
    if args.once:
        emit(inbox.refresh() or dict(tasks=[], published=False))
    else:
        if args.human:
            print(say("正在跟踪任务，按 Ctrl+C 停止。", "Watching this store. Press Ctrl+C to stop."), flush=True)
        follow(inbox, emit, args.interval)
    return 0
