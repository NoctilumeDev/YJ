"""Keep the originals selected by a freshly built dossier beside its index."""
from __future__ import annotations

from hashlib import sha256
import os
from pathlib import Path
import stat

from ..artifacts import _name, checked_path


def _copy(source: Path, destination: Path, expected: str) -> str:
    """Stream an ordinary file. A changed source must never receive the old reference."""
    before = source.lstat()
    if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
        raise ValueError("Expected one ordinary original")
    digest = sha256()
    # The copy is for reading. Record source bits separately, never apply them to the copy.
    with source.open("rb") as reader, open(destination, "xb", opener=lambda p, f: os.open(p, f, 0o600)) as writer:
        opened = os.fstat(reader.fileno())
        if not os.path.samestat(before, opened):
            raise ValueError("Original changed while opening")
        while chunk := reader.read(1024 * 1024):
            digest.update(chunk)
            writer.write(chunk)
        final = os.fstat(reader.fileno())
    for item in (final, checked_path(source).lstat()):
        if (not os.path.samestat(before, item) or before.st_size != item.st_size
                or before.st_mtime_ns != item.st_mtime_ns or item.st_nlink != 1
                or before.st_mode != item.st_mode or digest.hexdigest() != expected):
            raise ValueError("Original changed while saving the dossier")
    return f"{stat.S_IMODE(before.st_mode):04o}"


def _links(index):
    # Iterate only references the writer created. Never follow nested paths from user JSON.
    yield from index.get("unassociated_reports", ())
    for module in index["modules"]:
        for task in module["tasks"]:
            for node in [task, *task["runs"]]:
                for entries in node["sections"].values():
                    yield from entries
    journal = index["channels"] or {}
    yield from journal.get("records", ())
    yield from journal.get("unverified", ())


def preserve(output: Path, index: dict, review: dict) -> None:
    """Only called on in-memory records from build_dossier, never on imported JSON."""
    destination = output / "originals"
    destination.mkdir(mode=0o700)
    paths = {}
    modes = {}

    def save(ref):
        key = ref["path"], ref["sha256"]
        if key not in paths:
            source = checked_path(output / key[0])
            if source.is_relative_to(output):
                # Generated reconciliation reports already travel with the dossier.
                if source.is_relative_to(destination):
                    return
                paths[key] = key[0]
            else:
                _name(source.name)
                folder = destination / str(len(paths) + 1)
                checked_path(folder, exists=False).mkdir()
                target = checked_path(folder / source.name, exists=False)
                modes[key] = _copy(source, target, key[1])
                paths[key] = target.relative_to(output).as_posix()
        ref["path"] = paths[key]
        if key in modes:
            ref["source_mode"] = modes[key]

    for info in review["files"].values():
        save(info)
    for ref in _links(index):
        save(ref)
        for attachment in ref.get("attachments", ()):
            save(attachment)
