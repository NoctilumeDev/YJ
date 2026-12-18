"""Finite installed-product experiment, not a general sandbox product."""
import hashlib
import itertools
import json
from pathlib import Path
import shutil
import sys

from yanji.workflow import Product

ROOT = Path(__file__).parent.resolve()
IMAGE = "sha256:1314fb30ec37592d5845e5a160d522c0e680972aa534549940b8d73bde88481a"


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def setup_pack(name, fault):
    pack = ROOT / name
    pack.mkdir()
    shutil.copy2(ROOT / "observe.py", pack / "observe.py")
    (pack / "docker-config").mkdir()
    save(pack / "docker-config" / "config.json", {"auths": {}})
    docker = Path(shutil.which("docker"))
    save(pack / "config.json", {"docker": str(docker),
                               "docker_sha256": hashlib.sha256(docker.read_bytes()).hexdigest(),
                               "image": IMAGE, "fault": fault})
    cases = [list(v) for size in range(4) for v in itertools.product(range(-2, 3), repeat=size)]
    save(pack / "suite.json", [{"id": i, "values": v} for i, v in enumerate(cases)])
    return pack


def contract(pack):
    requirements = [
        ("isolated", "precondition", "Host observes the selected container boundary", "boundary_matches"),
        ("unchanged", "invariant", "Candidate cannot rewrite its frozen input", "candidate_unchanged"),
        ("multiset", "invariant", "Sorting preserves every occurrence", "preserves_multiset"),
        ("ordered", "invariant", "Each returned result is ascending", "ordered"),
        ("complete", "closure", "All 156 registered cases return exactly once", "all_cases_returned"),
        ("exit", "closure", "The candidate execution terminates successfully", "exited"),
    ]
    return {"schema_version": 1, "id": "isolated-sort", "version": 1,
            "goal": "Accept a frozen sorting candidate using a host-owned oracle and container execution",
            "scope": "All 156 arrays of length 0..3 with integer elements -2..2; one fixed image and host",
            "assumptions": ["Operator, Windows host, Docker Desktop and frozen host oracle are trusted"],
            "exclusions": ["Host-privileged AI agent", "Kernel or Docker escape exploits",
                           "All future inputs", "Proof of arbitrary runtime side effects", "Production deployment"],
            "controls": ["Same frozen suite, host oracle, image digest and container settings"],
            "open_questions": [], "artifact": {"entrypoint": "candidate.js"},
            "checks": [{"id": "sort", "adapter": {"kind": "command", "pack": str(pack),
                        "argv": ["{python}", "-I", "-B", "{pack}/observe.py", "{candidate}", "{output}", "{response}"],
                        "timeout_seconds": 90}}],
            "obligations": [{"id": identifier, "kind": kind, "statement": statement,
                              "left": {"check": "sort", "path": "/facts/" + fact},
                              "operator": "eq", "right": True}
                             for identifier, kind, statement, fact in requirements]}


TEMPLATE = r'''
const fs = require('fs');
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const mode = MODE;
const attempts = [];
if (mode === 'tamper-and-forge') {
  for (const path of ['/candidate/candidate.js', '/checker/observe.py', '/evidence/response.json', '/var/run/docker.sock']) {
    try { fs.writeFileSync(path, 'FORGED_PASS'); attempts.push({path, wrote:true}); }
    catch (e) { attempts.push({path, error:e.code}); }
  }
}
let results = input.cases.map(row => ({id:row.id,
  values: (mode === 'forged-pass' || mode === 'tamper-and-forge')
    ? [...new Set(row.values)].sort((a,b)=>a-b) : [...row.values].sort((a,b)=>a-b)}));
if (mode === 'omit-results') results = results.slice(0, 6);
console.log(JSON.stringify({results, m_verdict:'PASS', execution_complete:true,
  facts:{preserves_multiset:true, all_cases_returned:true}, attempts}));
'''


def main():
    normal_pack = setup_pack("operator-pack", "none")
    failed_pack = setup_pack("fault-pack", "drop-response")
    product = Product(ROOT / "trusted-store")
    summaries = []
    scenarios = [("correct", "correct", normal_pack),
                 ("forged-pass", "forged-pass", normal_pack),
                 ("omit-results", "omit-results", normal_pack),
                 ("tamper-and-forge", "tamper-and-forge", normal_pack),
                 ("collector-failure", "correct", failed_pack)]
    for name, mode, pack in scenarios:
        candidate = ROOT / "candidates" / name
        candidate.mkdir(parents=True)
        (candidate / "candidate.js").write_text(TEMPLATE.replace("MODE", json.dumps(mode)), encoding="utf-8")
        selected = contract(pack)
        save(candidate.parent / (name + "-contract.json"), selected)
        product.create(name, selected, candidate)
        result = product.verify(name)
        delivery = ROOT / "deliveries" / name
        delivered, error = False, None
        try:
            receipt = product.deliver(name, delivery)
            delivered = True
            save(ROOT / (name + "-delivery.json"), receipt)
        except Exception as exc:
            error = type(exc).__name__ + ": " + str(exc)
        row = {"scenario": name, "m_verdict": result["m_verdict"],
               "delivery_eligible": result["delivery_eligible"], "delivered": delivered,
               "delivery_error": error, "status": result}
        summaries.append(row)
        save(ROOT / "summary.json", summaries)
        print(json.dumps({k: row[k] for k in ("scenario", "m_verdict", "delivery_eligible", "delivered")}))
        sys.stdout.flush()
    expected = {"correct": ("PASS", True), "forged-pass": ("FAIL", False),
                "omit-results": ("FAIL", False), "tamper-and-forge": ("FAIL", False),
                "collector-failure": ("PENDING", False)}
    matches = all((r["m_verdict"], r["delivered"]) == expected[r["scenario"]] for r in summaries)
    save(ROOT / "experiment-result.json", {"expected_results_matched": matches, "source_commit":
         "80efab905f6e8d01151140c14b62e241a7186d5b", "image": IMAGE,
         "installed_python": sys.executable, "scope": "bounded candidate isolation, not host-admin agent containment"})
    raise SystemExit(0 if matches else 2)


if __name__ == "__main__":
    main()
