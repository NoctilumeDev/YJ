"""Read one existing component-review fixture, then remove only its process record."""
from hashlib import sha256
import json
from pathlib import Path
from runpy import run_path
import shutil
import sys

from yanji import json_values
from yanji.dossier import build_dossier
from yanji.inspection.trace import query


def require(condition, detail):
    if not condition:
        raise AssertionError(detail)


def inventory(root):
    return {str(p.relative_to(root)): [sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns]
            for p in root.rglob("*") if p.is_file()}


def save(path, value):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def main():
    source, root = [Path(v).resolve() for v in sys.argv[1:3]]
    root.mkdir(parents=True, exist_ok=False)
    fixture = source / "scripts/try_dossier.py"
    args = run_path(str(fixture))["example"](root / "fixture")
    task = root / "selected/stock"
    shutil.copytree(Path(args["store"]) / "stock", task)
    attempt, = (task / "attempts").iterdir()
    original = attempt / "checks/retry/orders.sqlite3"
    process = attempt / "checks/retry/process/process.json"
    require(original.is_file() and process.is_file(), "Fixture records missing")
    initial = inventory(task)
    original_sha = sha256(original.read_bytes()).hexdigest()
    version = None

    def review(label):
        nonlocal version
        before = inventory(task)
        output = root / label
        build_dossier(task.parent, output, {"stock": "review"}, review=True)
        view = json_values.loads((output / "review.json").read_bytes())
        if version is None:
            version = view["reverse"]["versions"][0]["sha256"]
        rows = query(view, version)["runs"]
        require(len(rows) == 1, rows)
        use, = rows
        require(inventory(task) == before, "Readback changed original records")
        summary = dict(case=label, execution=use["execution"], verdict=use["verdict"],
                       originals=[item["status"] for item in use["originals"]],
                       issues=use["issues"], unchanged_sources=True)
        save(root / (label + ".json"), summary)
        print(json.dumps(summary, ensure_ascii=False), flush=True)
        return use

    normal = review("normal")
    require(normal["execution"] == "recorded", normal)
    require(normal["verdict"] == "PASS", normal)
    require(all(item["status"] == "retained" for item in normal["originals"]), normal)
    held = root / "held-process.json"
    process.rename(held)
    missing = review("missing_process_record")
    require(missing["execution"] == "unobserved", missing)
    require(missing["verdict"] == normal["verdict"], missing)
    require("ATTEMPT_FILES_MISMATCH" in missing["issues"], missing)
    require(all(item["status"] == "retained" for item in missing["originals"]), missing)
    require(sha256(original.read_bytes()).hexdigest() == original_sha, "The database changed")
    expected = dict(initial)
    removed = expected.pop(str(process.relative_to(task)))
    require(inventory(task) == expected, "More than the single process record changed")
    require(sha256(held.read_bytes()).hexdigest() == removed[0], "Held original changed")
    require(not process.exists(), "A process record was recreated")
    result = dict(completed=2, fixture=str(fixture), fixture_sha256=sha256(fixture.read_bytes()).hexdigest(),
                  python=sys.executable, product_file=sys.modules["yanji.dossier"].__file__,
                  script_sha256=sha256(Path(__file__).read_bytes()).hexdigest(),
                  removed_file=str(process.relative_to(task)), removed_sha256=removed[0],
                  held_file=str(held), original_database_sha256=original_sha,
                  unchanged_other_files=len(expected), normal_execution=normal["execution"],
                  missing_execution=missing["execution"], verdict_preserved=missing["verdict"],
                  no_new_execution_record=True)
    save(root / "result.json", result)
    print(json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
