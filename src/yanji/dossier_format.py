"""Saved dossier layout and byte encoding, independent of report generation."""
import os
from pathlib import Path

from . import json_values

from .original_index import _FOLDERS, _TASK_FILES


def _relative(path, root):
    return Path(os.path.relpath(path, root)).as_posix()


def _json(value):
    # This encoding is part of saved review identities. Preserve the final newline.
    return (json_values.dumps(value, indent=2) + "\n").encode("utf-8")
