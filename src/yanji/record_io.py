"""Read retained records without depending on a report or reconciliation reader."""
from pathlib import Path
import os
import re

from veritrail.canonical import sha256_bytes, sha256_json
from veritrail.errors import VeriTrailError
from veritrail.jsonio import read_stable_bytes

from . import json_values
from .artifacts import checked_path


_ABSENT = object()


def bound_plan(report, plan, *, recorded=_ABSENT, expected=None):
    """Bind a report reference to an existing sealed plan. Never generate a replacement."""
    from veritrail.acceptance_plan import verify_sealed_acceptance_plan
    try:
        verify_sealed_acceptance_plan(plan)
        digest = plan["seal"]["digest"]
        reference = {"kind": plan["plan_kind"], "id": plan["plan_id"],
                     "version": plan["version"], "sha256": digest}
        if (sha256_json(report["plan"]) != sha256_json(reference)
                or sha256_json(report["subject"]) != sha256_json(plan["subject"])
                or (recorded is not _ABSENT and sha256_json(recorded) != sha256_json(plan))
                or (expected is not None and expected != digest)):
            raise ValueError("Acceptance plan reference does not match the sealed plan")
    except (VeriTrailError, KeyError, IndexError, AttributeError, TypeError, RecursionError) as exc:
        raise ValueError("Missing or invalid sealed acceptance plan") from exc
    return plan


def read_bundle_plan(directory, report, *, recorded=_ABSENT, expected=None, evidence=None):
    """Check the original plan and pre-decision evidence without running M or a checker."""
    try:
        directory = checked_path(Path(directory))
        plan = bound_plan(report, load_record(directory / "sealed-acceptance-plan.json", legacy=True),
                          recorded=recorded, expected=expected)
        originals = []
        for item in report["evidence"]:
            name = item["path"]
            if not re.fullmatch(r"evidence/[A-Za-z0-9._-]+\.json", name):
                raise ValueError("Invalid local evidence reference")
            raw = read_stable_bytes(checked_path(directory / name), label=name, max_bytes=32 << 20)
            if sha256_bytes(raw) != item["sha256"]:
                raise ValueError("Evidence digest does not match the report")
            document = json_values.loads(raw, legacy=True)
            if document["metadata"]["veritrail_observation"]["plan_digest"] != plan["seal"]["digest"]:
                raise ValueError("Evidence belongs to a different plan")
            originals.append(document)
        if evidence is not None:
            evidence.extend(originals)
        return plan
    except (OSError, VeriTrailError, KeyError, TypeError, RecursionError) as exc:
        raise ValueError("Missing or invalid acceptance bundle") from exc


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
