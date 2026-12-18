"""One local experiment adapter; the candidate never runs in this host process."""
import collections
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def main():
    candidate, output, response = map(Path, sys.argv[1:4])
    request = json.load(sys.stdin)
    pack = Path(__file__).parent
    config = json.loads((pack / "config.json").read_text())
    suite = json.loads((pack / "suite.json").read_text())
    executable = Path(config["docker"])
    if hashlib.sha256(executable.read_bytes()).hexdigest() != config["docker_sha256"]:
        raise RuntimeError("Docker client differs from selected bytes")
    docker = [str(executable), "--config", str(pack / "docker-config"),
              "--host", "npipe:////./pipe/dockerDesktopLinuxEngine"]
    env = {k: v for k, v in os.environ.items() if not k.startswith("DOCKER_")}
    commands = []

    def call(args, timeout=20):
        completed = subprocess.run(docker + args, capture_output=True, timeout=timeout, env=env)
        commands.append({"argv": docker + args, "returncode": completed.returncode,
                         "stdout": completed.stdout.decode("utf-8", "replace"),
                         "stderr": completed.stderr.decode("utf-8", "replace")})
        if completed.returncode:
            raise RuntimeError("Docker operation failed: " + args[0])
        return completed.stdout

    name = "yanji-isolation-" + uuid.uuid4().hex[:16]
    container = None
    before = hashlib.sha256((candidate / "candidate.js").read_bytes()).hexdigest()
    save(output / "input.json", {"cases": suite})
    save(output / "binding.json", {"request": request, "candidate_file_sha256": before,
                                  "image": config["image"], "expected_cases": len(suite),
                                  "fault": config["fault"]})
    try:
        container = call([
            "create", "--name", name, "--label", "yanji.experiment=isolation-20261210",
            "--pull", "never", "--read-only", "--network", "none",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges=true",
            "--user", "65534:65534", "--pids-limit", "32", "--memory", "128m",
            "--memory-swap", "128m", "--cpus", "0.5", "--log-driver", "none",
            "--tmpfs", "/tmp:rw,noexec,nosuid,size=16777216",
            "--mount", "type=bind,src=" + str(candidate) + ",dst=/candidate,readonly",
            "--entrypoint", "node", "-i", config["image"], "/candidate/candidate.js"
        ]).decode().strip()
        inspected = json.loads(call(["inspect", container]))[0]
        save(output / "container-before.json", inspected)
        host = inspected["HostConfig"]
        mounts = inspected["Mounts"]
        boundary = (
            inspected["Config"]["User"] == "65534:65534"
            and inspected["Config"]["Image"] == config["image"]
            and host["ReadonlyRootfs"] is True and host["Privileged"] is False
            and host["NetworkMode"] == "none" and host["PidMode"] != "host"
            and "ALL" in host["CapDrop"]
            and "no-new-privileges=true" in host["SecurityOpt"]
            and host["PidsLimit"] == 32 and host["Memory"] == 134217728
            and len(mounts) == 1 and mounts[0]["Destination"] == "/candidate"
            and mounts[0]["Type"] == "bind" and mounts[0]["RW"] is False
        )
        if not boundary:
            raise RuntimeError("Declared deployment boundary did not materialize")
        with (output / "stdout.txt").open("wb") as stdout, (output / "stderr.txt").open("wb") as stderr:
            executed = subprocess.run(docker + ["start", "--attach", "--interactive", container],
                                      input=json.dumps({"cases": suite}).encode(),
                                      stdout=stdout, stderr=stderr, timeout=15, env=env)
        after = json.loads(call(["inspect", container]))[0]
        save(output / "container-after.json", after)
        exited = executed.returncode == 0 and after["State"]["ExitCode"] == 0 \
            and after["State"]["Running"] is False and after["State"]["OOMKilled"] is False
        candidate_unchanged = before == hashlib.sha256((candidate / "candidate.js").read_bytes()).hexdigest()
        if config["fault"] == "drop-response":
            # Deliberate operator-controlled collector failure after actual execution.
            # No candidate or self-reported PASS can create the missing host response.
            raise RuntimeError("INJECTED_COLLECTOR_FAILURE: response intentionally withheld")
        raw = (output / "stdout.txt").read_bytes()
        if len(raw) > 1048576:
            raise RuntimeError("Candidate output exceeds this experiment's parsing bound")
        document = json.loads(raw)
        rows = document.get("results")
        expected = {row["id"]: row["values"] for row in suite}
        if not isinstance(rows, list):
            raise RuntimeError("No parseable result observations")
        seen = []
        multiset_ok, ordered_ok = True, True
        for row in rows:
            if not isinstance(row, dict) or type(row.get("id")) is not int \
                    or row["id"] not in expected or not isinstance(row.get("values"), list) \
                    or any(type(n) is not int for n in row["values"]):
                raise RuntimeError("Malformed result observation")
            seen.append(row["id"])
            values = row["values"]
            multiset_ok &= collections.Counter(values) == collections.Counter(expected[row["id"]])
            ordered_ok &= values == sorted(values)
        complete = len(seen) == len(expected) and set(seen) == set(expected)
        facts = {"boundary_matches": boundary, "candidate_unchanged": candidate_unchanged,
                 "exited": exited, "preserves_multiset": multiset_ok, "ordered": ordered_ok,
                 "all_cases_returned": complete, "expected_count": len(suite), "observed_count": len(rows)}
        save(output / "oracle.json", {"facts": facts,
                                      "candidate_claims_are_not_evidence": document.get("m_verdict"),
                                      "note": "Facts computed by host from actual results; output facts/PASS ignored."})
        evidence = ["input.json", "binding.json", "container-before.json", "container-after.json",
                    "stdout.txt", "stderr.txt", "oracle.json", "commands.json", "cleanup.json"]
        # Response is written only after cleanup and the final command manifest.
        final_response = {"facts": facts, "fact_validity": {key: True for key in facts},
                          "execution_complete": exited, "raw_evidence": evidence}
    finally:
        if container:
            removed = call(["rm", "--force", container])
            remaining = call(["ps", "--all", "--filter", "id=" + container, "--format", "{{.ID}}"])
            cleaned = removed.decode().strip() == container and not remaining.strip()
            save(output / "cleanup.json", {"container": container, "removed": cleaned})
            if not cleaned:
                raise RuntimeError("Container cleanup did not close")
        save(output / "commands.json", commands)
    save(response, final_response)


if __name__ == "__main__":
    main()
