"""Exercise two automatic editions, two real MCP sessions and one local SQLite export."""
from __future__ import annotations

import argparse
import asyncio
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

from mcp import Client, StdioServerParameters

from yanji.delivery import DeliveryError
from yanji.dossier import build_dossier
from yanji.examples import sample
from yanji.inspection.snapshot import Snapshot
from yanji.reconcile import save_report
from yanji.workflow import Product


def require(condition, what):
    if not condition:
        raise RuntimeError(str(what))


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


async def wait_for(box, process, tasks, verdicts, deliveries):
    """Read the public pointer exactly as a local client would, including during writes."""
    deadline = time.monotonic() + 150
    seen = None
    while time.monotonic() < deadline:
        require(process.poll() is None, "watch stopped")
        if (box / "current.json").exists():
            ref = read(box / "current.json")
            if ref != seen:
                seen = ref
                folder = box / "editions" / ref["edition"]
                guide = read(folder / "review.json")
                require(digest(folder / "index.html") == ref["sha256"], "page digest")
                runs = [r for r in guide["nodes"] if r["kind"] == "attempt"]
                exports = [r for r in guide["nodes"] if r["kind"] == "delivery"]
                if (guide["selected_tasks"] == tasks and len(exports) == deliveries
                        and [r["source_verdict"] for r in runs] == verdicts):
                    for f in guide["files"].values():
                        path = (folder / f["path"]).resolve(strict=True)
                        require(path.is_relative_to(folder) and digest(path) == f["sha256"], f["path"])
                    return ref["sha256"]
        await asyncio.sleep(0.25)
    raise TimeoutError("No complete edition. See watch.log in the output directory.")


async def inspect(client, node="task/transfer", **kwargs):
    reply = await client.call_tool("inspect_scope", dict(node=node, **kwargs))
    require(not reply.is_error, node)
    return json.loads(reply.content[0].text)


async def exercise(root):
    root.mkdir(parents=True, exist_ok=False)
    store, box = root / "tasks", root / "inbox"
    example = sample("ledger", root / "source")
    product = Product(store)
    workspace = Path(example["workspace"])
    contract = read(Path(example["contract"]))
    rule = contract["obligations"][0]["id"]
    command = [sys.executable, "-I", "-B", "-X", "utf8", "-m"]
    server = StdioServerParameters(command=command[0], args=command[1:] + ["yanji.mcp", "--inbox", str(box)])
    watch = command + ["yanji", "--store", str(store), "watch", "--output", str(box), "--interval", "1"]
    with (root / "watch.log").open("xb") as log:
        child = subprocess.Popen(watch, stdout=log, stderr=subprocess.STDOUT)
        try:
            product.create("transfer", contract, workspace)
            first = product.verify("transfer")
            require(first["m_verdict"] == "FAIL" and not first["delivery_eligible"], "initial verdict")
            try:
                product.deliver("transfer", root / "denied")
            except DeliveryError:
                require(not (root / "denied").exists(), "unexpected output")
            else:
                raise RuntimeError("Broken program passed the export check")
            a = await wait_for(box, child, ["transfer"], ["FAIL"], 1)
            async with Client(server) as old:
                initial = await inspect(old, rule_id=rule)
                require(initial["snapshot_sha256"] == a and initial["inbox"] == "pinned", "first edition")
                run, = initial["attempts"]["items"]
                require(run["verdict"] == "FAIL" and run["node"].endswith("/" + first["request"]["attempt_id"]),
                        "first attempt")
                shutil.copyfile(example["repair"], workspace / contract["artifact"]["entrypoint"])
                second = product.verify("transfer")
                require(second["m_verdict"] == "PASS" and second["delivery_eligible"], "second verdict")
                destination = root / "export"
                export = product.deliver("transfer", destination)
                receipt = read(destination / "receipt.json")
                files = {p.relative_to(destination / "artifact").as_posix(): digest(p)
                         for p in (destination / "artifact").rglob("*") if p.is_file()}
                require(files and files == receipt["candidate"]["files"], "exported bytes")
                require(receipt["attempt_id"] == second["request"]["attempt_id"]
                        and receipt["candidate"]["sha256"] == second["request"]["candidate_sha256"]
                        and receipt["contract_sha256"] == first["request"]["contract_sha256"]
                        and digest(destination / "receipt.json") == export["receipt_sha256"], "receipt")
                report = root / "report"
                review = save_report(store, "transfer", report, [destination])
                require(not review["findings"], "delivery readback")
                guide = root / "checked"
                build_dossier(store, guide, {"transfer": "Sample"}, web=True, portable=True,
                              reports=[report / "reconciliation.json"], deliveries=[("transfer", destination)])
                page = guide / "index.html"
                saved = Snapshot(page, digest(page))
                published, = [n for n in saved.nodes.values() if n["kind"] == "delivery" and n["published"]]
                checked = saved.scope(published["id"], "delivery")["scope"]
                require(checked["readback"] == "MATCH" and checked["actual_sha256"] == receipt["candidate"]["sha256"]
                        and checked["actual_receipt_sha256"] == digest(destination / "receipt.json"),
                        "destination in the dossier")
                product.create("planned", contract, workspace)
                b = await wait_for(box, child, ["planned", "transfer"], ["FAIL", "PASS"], 2)
                require(a != b, "unchanged edition")
                require(await inspect(old, rule_id=rule) == dict(initial, inbox="reconnect_for_new_edition"),
                        "live session switched editions")
                async with Client(server) as new:
                    latest = await inspect(new, rule_id=rule)
                    require(latest["snapshot_sha256"] == b and latest["inbox"] == "pinned", "second edition")
                    previous, current = latest["attempts"]["items"]
                    require(previous["node"] == run["node"] and previous["verdict"] == "FAIL"
                            and current["node"].endswith("/" + receipt["attempt_id"])
                            and current["verdict"] == "PASS", "attempt history")
                    planned = await inspect(new, node="task/planned", rule_id=rule)
                    require(planned["attempts"]["total"] == 0, "unexpected attempt for new task")
                    for field in ("snapshot_sha256", "review_sha256"):
                        wrong = await new.call_tool("inspect_scope", {"node": run["node"], field: initial[field]})
                        require(wrong.is_error, field)
        finally:
            if child.poll() is None:
                child.terminate()
            child.wait(timeout=20)
    return {"attempts": ["FAIL", "PASS"], "saved_editions": [a, b], "delivery_readback": files,
            "first_export_blocked": True, "registered_only": "planned", "stale_citations_rejected": 2}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Keep the demo in a new directory")
    args = parser.parse_args()
    if args.output:
        result = asyncio.run(exercise(args.output.resolve()))
    else:
        with tempfile.TemporaryDirectory() as temp:
            result = asyncio.run(exercise(Path(temp).resolve() / "smoke"))
    print(json.dumps(result, indent=2))
