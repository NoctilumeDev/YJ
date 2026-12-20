"""Read retained records without depending on a report or reconciliation reader."""
from pathlib import Path
import os

from veritrail.errors import VeriTrailError
from veritrail.jsonio import read_stable_bytes

from . import json_values
from .artifacts import checked_path


def load_record(path: Path, *, legacy=False):
    """Preserve exact numbers and the existing strict legacy conversion rules."""
    try:
        raw = read_stable_bytes(checked_path(path), label="record", max_bytes=32 * 1024 * 1024)
        return json_values.loads(raw, legacy=legacy)
    except json_values.PrecisionLoss:
        raise
    except (OSError, ValueError, TypeError, KeyError, RecursionError, VeriTrailError) as exc:
        raise ValueError("Could not safely read this JSON record") from exc


def write_record(path: Path, value):
    """Append a new exact-number original; existing files are never replaced."""
    raw = (json_values.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")
    path = checked_path(Path(path), exists=False)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
