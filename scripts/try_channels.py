"""Run a check three ways and retain the two processes' own handoff records."""
from pathlib import Path
import argparse
import json
import sys

# The child gets the same package as the caller, even under an isolated interpreter.
if __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] == "checker":
    sys.path.insert(0, sys.argv[2])

from yanji import exchange
from yanji.recording import checker_record


def checker(directory, candidate, response, mode):
    request = exchange.validate(json.loads(sys.stdin.buffer.read()), event="check_request")
    if mode != "silent":
        checker_record(directory, request)
    value = int((candidate / "answer.txt").read_text(encoding="ascii"))

    def answer(number):
        return exchange.reply(request, "observation", {
            "check_id": "total", "facts": {"present": True, "answer": number},
            "fact_validity": {"present": True, "answer": True},
            "raw_evidence": [], "execution_complete": True})

    original = answer(value)
    if mode != "silent":
        checker_record(directory, request, reply=original)
    # Inject one error between the sender record and the response file.
    exchange.save(response, answer(42) if mode == "replaced" else original)


def create(root, mode):
    from yanji.workflow import Product
    tool, candidate = root / "tool", root / "candidate"
    tool.mkdir(parents=True)
    candidate.mkdir()
    (tool / "check.py").write_bytes(Path(__file__).read_bytes())
    (candidate / "answer.txt").write_bytes(b"41")
    adapter = {"kind": "command", "pack": str(tool), "timeout_seconds": 15,
               "protocol": exchange.PROTOCOL,
               "argv": ["{python}", "-B", "-I", "{pack}/check.py", "checker",
                        str(Path(exchange.__file__).resolve().parents[1]), str(root / "channels"),
                        "{candidate}", "{response}", mode]}
    contract = {"schema_version": 1, "id": "addition", "version": 1,
                "goal": "Write 20 + 22 to answer.txt", "scope": "Only this sum",
                "assumptions": [], "exclusions": [], "controls": [], "open_questions": [],
                "artifact": {"entrypoint": "answer.txt"},
                "checks": [{"id": "total", "adapter": adapter}],
                "obligations": [
                    {"id": "written", "kind": "closure", "statement": "The file exists",
                     "left": {"check": "total", "path": "/facts/present"}, "operator": "eq", "right": True},
                    {"id": "sum", "kind": "invariant", "statement": "The sum is 42",
                     "left": {"check": "total", "path": "/facts/answer"}, "operator": "eq", "right": 42}]}
    product = Product(root / "store")
    product.create(mode, contract, candidate)
    return product


def demo(root):
    from yanji import channels
    from yanji.dossier import build_dossier
    root = root.resolve()
    root.mkdir(parents=True)
    rows = []
    for mode in ("unchanged", "replaced", "silent"):
        product = create(root / mode, mode)
        directory = root / mode / "channels"
        outcome = product.verify(mode, channels=directory)
        pin = outcome["channel_capture"]["plan_sha256"]
        review = channels.review_channels(directory, pins=[pin])
        codes = sorted(issue["code"] for issue in review["findings"])
        rows.append({"task": mode, "verdict": outcome["m_verdict"], "channel_findings": codes,
                     "plan_sha256": pin})
        for lang in ("zh", "en"):
            build_dossier(product.root, directory.parent / lang, {mode: "20 + 22"},
                          channels=directory, pins=[pin], lang=lang)
    (root / "summary.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    return rows


if __name__ == "__main__":
    if sys.argv[1:2] == ["checker"]:
        checker(*map(Path, sys.argv[3:6]), sys.argv[6])
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--output", type=Path, required=True)
        print(json.dumps(demo(parser.parse_args().output), indent=2))
