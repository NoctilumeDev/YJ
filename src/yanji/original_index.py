"""Task originals shared by the read-only index and explicit report publisher."""
from stat import S_IMODE

from veritrail.canonical import sha256_json
from veritrail.errors import VeriTrailError

from .artifacts import _file_hash, _name, checked_path

_ERRORS = (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, RecursionError, VeriTrailError)
_FOLDERS = {"attempts": "attempts", "agent-runs": "agent_runs", "deliveries": "deliveries"}
_TASK_FILES = {"state.json", "events", "contracts", "revision-proposals", "revision-records", "authorities",
               "control", "expected", "communication", "commits", "checker-reviews", "rechecks"}


def _files(root, issues):
    """Walk only the task's record folders. Never use a path from an event or receipt."""
    def walk(folder):
        for child in sorted(checked_path(folder).iterdir()):
            if folder == root and child.name not in _TASK_FILES and child.name not in _FOLDERS:
                continue
            try:
                _name(child.name)
                path = checked_path(child)
                if path.parent != folder:
                    raise ValueError
                if path.is_dir():
                    yield from walk(path)
                else:
                    yield path, _file_hash(path)[0]
            except _ERRORS:
                issues.append(_omitted(child.relative_to(root).as_posix(), root.name))

    yield from walk(root)


def _omitted(file, task_id):
    return {"code": "DOSSIER_OMITTED", "task_id": task_id, "file": file,
            "zh": "这条路径不安全、无法读取或已变动，未提供链接。",
            "en": "This path was unsafe, unreadable or changed. Its link was omitted."}


def inventory_digest(task, files=None):
    """A report describes the selected task files, including candidate permission bits."""
    try:
        if files is None:
            omitted = []
            files = dict(_files(task, omitted))
            if omitted:
                return None
        return sha256_json({p.relative_to(task).as_posix(): [digest, S_IMODE(p.stat().st_mode)]
                            for p, digest in files.items()})
    except _ERRORS:
        return None
