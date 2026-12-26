"""Saved dossier layout and byte encoding, independent of report generation."""
import os
from pathlib import Path

from . import json_values

_FOLDERS = {"attempts": "attempts", "agent-runs": "agent_runs", "deliveries": "deliveries"}
_TASK_FILES = {"state.json", "events", "contracts", "revision-proposals", "revision-records", "authorities",
               "control", "expected", "communication", "commits"}


def _relative(path, root):
    return Path(os.path.relpath(path, root)).as_posix()


def _json(value):
    # This encoding is part of saved review identities. Preserve the final newline.
    return (json_values.dumps(value, indent=2) + "\n").encode("utf-8")
