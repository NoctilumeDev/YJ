"""Exercise the versioned sources without downloading or overwriting the large research archive."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import subprocess
import sys

HERE = Path(__file__).resolve().parent


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def read(name):
    return json.loads((HERE / name).read_bytes())


def run(script, *args, code=0):
    cmd = [sys.executable, "-I", "-B", "-S", "-X", "utf8", str(HERE / script), *map(str, args)]
    result = subprocess.run(cmd, capture_output=True, timeout=90)
    require(result.returncode == code, (str(script), result.returncode, result.stderr[-400:]))
    return json.loads(result.stdout)


def check(root):
    pins = read("baseline.json")["files"]
    require(len(pins) == 17, "baseline inventory")
    for path, expected in pins.items():
        require(sha256((HERE / path).read_bytes()).hexdigest() == expected, path)
    require(run("precision_review.py") == read("precision-checked.json"), "precision")
    require(run("distinguish.py", HERE / "label-example.json", "--require-separation", code=2)
            == read("label-checked.json"), "meaning of a label")
    participant = run("solve_review.py")
    require(participant["single_field_deletions"] == 52
            and participant["malformed_or_unbound_papers"] == 13, "missing and invalid inputs")
    editions = []
    for seed in ("edition-A", "edition-B", "3007"):
        folder = root / seed
        run("make_paper.py", folder, seed)
        grade = folder / "grader" / "score_questions.py"
        answer = root / (seed + ".json")
        run("solve.py", folder / "paper.zip", answer)
        result = run(grade, answer)
        require(result["qualified"] and result["credited"] == 82, seed)
        tests = run(grade, "--controls")
        require(len(tests) == 9 and {k for k, v in tests.items() if v["qualified"]} == {"permuted"},
                "reject invalid answers, permit reordering")
        if editions:
            wrong = run(grade, root / "edition-A.json", code=2)
            require(not wrong["qualified"] and wrong["credited"] == 0, "cross-edition answer")
        editions.append({"edition": seed, "credited": result["credited"], "grader_controls": len(tests) - 1})
    return {"baseline_files": len(pins), "questions": 82, "editions": editions,
            "participant": participant, "answers_rejected_across_editions": 2}


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        print(json.dumps(check(Path(tmp)), indent=2))
