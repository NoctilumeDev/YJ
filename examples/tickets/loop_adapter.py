"""Keep the ticket checker's own input and output. Optional faults are local examples."""
import hashlib
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, sys.argv[2])
from yanji import exchange


def check(candidate, response, channel_dir, mode):
    # Load the sample checker beside this file from the frozen checker pack.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from check import read_request, observe, READBACK, DATABASE
    from yanji.check_channels import checker_record

    question = read_request()
    if mode != "silent":
        checker_record(channel_dir, question)
    facts = observe(candidate)
    valid = {k: v is not None for k, v in facts.items()}
    files = [READBACK, DATABASE]
    evidence = [dict(path=p.name, sha256=hashlib.sha256(p.read_bytes()).hexdigest()) for p in files]

    def respond(values, stamp=None):
        data = dict(check_id=question["data"]["check_id"], facts=values, fact_validity=valid,
                    raw_evidence=[p.name for p in files], execution_complete=all(valid.values()))
        return exchange.reply(question, "observation", data, evidence=evidence, recorded_at=stamp,
                              missing=["facts." + k for k in valid if not valid[k]])

    # The same false statement can originate before the sender writes its
    # record or arrive later. Both leave the real database untouched.
    altered = {**facts, "reserved": 1, "successful_orders": 1} if facts["reserved"] == 2 else facts
    original = respond(altered if mode == "before" else facts)
    if mode != "silent":
        checker_record(channel_dir, question, reply=original)
    if mode == "changed" and facts["reserved"] == 2:
        exchange.save(response, respond(altered, original["recorded_at"]))
    else:
        exchange.save(response, original)


def receive(folder, response):
    """Only relay the current work order and a reply tied to that order's exact file."""
    order = exchange.validate(json.loads(sys.stdin.buffer.read()), event="assignment")
    inbox = folder / order["run_id"]
    inbox.mkdir(parents=True)
    exchange.save(inbox / "order.json", order)
    deadline = time.monotonic() + 540
    while not (inbox / "ready").exists():
        if time.monotonic() > deadline:
            raise TimeoutError("No reply to the current order")
        time.sleep(0.5)
    submission = json.loads((inbox / "submission.json").read_bytes())
    if (submission["order_sha256"] != order["sha256"]
            or submission["file_sha256"] != hashlib.sha256(Path("reserve.py").read_bytes()).hexdigest()):
        raise ValueError("The submitted file or work order changed")
    exchange.save(response, exchange.reply(order, "agent_reply", {"action": "candidate"}))


if __name__ == "__main__":
    if sys.argv[1] == "receive":
        receive(*map(Path, sys.argv[3:]))
    elif sys.argv[1] == "check":
        check(*map(Path, sys.argv[3:6]), sys.argv[6])
    else:
        raise ValueError("Choose receive or check")
