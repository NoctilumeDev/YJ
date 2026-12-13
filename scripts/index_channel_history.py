"""Index a pinned local VeriTrail tree. Read blobs only, without running its code."""

import argparse
import ast
from collections import Counter
import hashlib
import io
import json
import os
import re
import subprocess
import sys

COMMIT = "227cc93f06d0f02eb00f4651c9168592a1141ff6"
PLUGIN = "plugins/review-attention/"
SOURCE = PLUGIN + "src/veritrail_review/"
CONTEXT = (109, 110, 111, 112, 114, 480, 485, 487, 491, 492)


def group(path):
    if re.fullmatch(r"docs/\d+-r1-.*\.md", path):
        return "r1_documents"
    if re.fullmatch(r"docs/\d+-post-r1-.*\.md", path):
        return "post_r1_documents"
    if path.startswith("docs/post-r1-") and path.endswith(".json"):
        return "post_r1_records"
    if path == "docs/project-state.md" or path.startswith(tuple(f"docs/{n}-" for n in CONTEXT)):
        return "context"
    if path.startswith(("tests/test_review_", "tests/test_post_r1_", PLUGIN + "tests/test_")):
        if path.endswith(".py"):
            return "test_modules"
    if path.startswith((SOURCE, "scripts/post_r1_")) and path.endswith(".py"):
        return "source"
    if path.startswith("schemas/review-") and path.endswith(".json"):
        return "schemas"
    if path.startswith("tests/fixtures/review-"):
        return "fixtures"
    return None


def read_files(repo):
    def git(*args, data=None):
        return subprocess.run(
            ["git", "--no-lazy-fetch", "--no-replace-objects", "-C", repo, *args],
            env={**os.environ, "GIT_ALLOW_PROTOCOL": "", "GIT_TERMINAL_PROMPT": "0"},
            input=data, stdout=subprocess.PIPE, check=True,
        ).stdout

    entries = []
    for item in git("ls-tree", "-rz", COMMIT).split(b"\0"):
        if not item:
            continue
        meta, path = item.decode().split("\t", 1)
        mode, kind, oid = meta.split()
        category = group(path)
        if category:
            if kind != "blob" or mode not in ("100644", "100755"):
                raise ValueError(f"Expected a regular file at {path}")
            entries.append((path, category, oid))
    ids = "".join(oid + "\n" for _, _, oid in entries).encode()
    batch = io.BytesIO(git("cat-file", "--batch", data=ids))
    for path, category, oid in entries:
        actual, kind, size = batch.readline().decode().split()
        body = batch.read(int(size))
        if (actual, kind, len(body), batch.read(1)) != (oid, "blob", int(size), b"\n"):
            raise ValueError(f"Incomplete Git record for {path}")
        yield path, category, oid, body


def definitions(path, body):
    # Preserve each definition, including repeated names and positive controls.
    tree = ast.parse(body, filename=path)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
            yield {"line": node.lineno, "name": node.name}


def fixture_index(body):
    cases = json.loads(body)
    result = {}
    for key in ("cases", "positive_cases", "negative_cases", "falsifiers", "falsifier_ids"):
        if key in cases:
            result[key] = [
                item if isinstance(item, str) else {
                    k: item[k] for k in ("id", "case_id", "obligation", "mutation", "expected") if k in item
                }
                for item in cases[key]
            ]
    return result


def reference_checks(files):
    """Compare the retained reference-method test receipts with their own plan."""
    plan = files["docs/post-r1-oracle-falsifier-qualification-plan-0.1.json"]
    report = files["docs/post-r1-oracle-falsifier-qualification-0.1.json"]
    cases = plan["required_falsifiers"] + plan["critical_mutations"]
    planned = [item["id"] for item in cases]
    receipts = report["suite_receipts"]
    flags = ("mutant_loaded", "target_present", "property_exercised", "causal_rejection", "qualified_kill")
    return {
        "distinct_ids_in_plan_order": bool(planned) and len(planned) == len(set(planned))
        and planned == [row["id"] for row in receipts],
        "each_reason_allowed_by_plan": len(cases) == len(receipts) and all(
            row["reason"] in case["expected_reasons"] for case, row in zip(cases, receipts)
        ),
        "each_receipt_records_all_flags": all(row[key] is True for row in receipts for key in flags),
    }


def index(repo):
    files = {}
    documents = {}
    for path, category, oid, body in read_files(repo):
        row = files[path] = {"group": category, "git_blob": oid, "sha256": hashlib.sha256(body).hexdigest()}
        if category == "test_modules":
            row["definitions"] = sorted(definitions(path, body), key=lambda item: item["line"])
        elif path.endswith("/compatibility-cases.json"):
            row["fixture_index"] = fixture_index(body)
        elif path.startswith(("docs/472-", "docs/489-", "docs/490-")):
            documents[int(path[5:8])] = (path, body.decode().splitlines())
        elif category == "post_r1_records":
            record = json.loads(body)
            for key in ("record_state", "authority_ceiling", "required_falsifiers", "critical_mutations",
                        "qualification_result", "real_execution_matrix", "suite_receipts",
                        "retained_pre_fix_observations", "unresolved_assumptions"):
                if key in record:
                    row[key] = record[key]

    # Exact historical assertions checked against the bytes at COMMIT.
    comparisons = []
    for number, line, path in (
        (472, 75, SOURCE + "_global_review_composition_authority.py"),
        (472, 76, PLUGIN + "tests/test_global_review_composition_authority.py"),
        (489, 58, "docs/post-r1-oracle-falsifier-qualification-plan-0.1.json"),
        (489, 70, "scripts/post_r1_oracle_falsifier_qualification.py"),
        (489, 72, "tests/test_post_r1_oracle_falsifier_qualification.py"),
        (490, 58, "docs/post-r1-expected-knowledge-contract-0.1.json"),
        (490, 60, "docs/post-r1-expected-universe-qualification-0.1.json"),
    ):
        doc, lines = documents[number]
        digest, = re.findall(r"\b[0-9a-f]{64}\b", lines[line - 1])
        comparisons.append({"document": doc, "line": line, "path": path, "recorded_sha256": digest,
                            "matches": digest == files[path]["sha256"]})
    return {
        "commit": COMMIT,
        "repository": "NoctilumeDev/VeriTrail",
        "scope": "Static inventory and selected digest comparisons. No tests executed or approvals inferred.",
        "file_counts": Counter(row["group"] for row in files.values()),
        "test_definition_count": sum(len(row.get("definitions", [])) for row in files.values()),
        "digest_comparisons": comparisons,
        "reference_receipt_comparisons": reference_checks(files),
        "files": files,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, help="Local VeriTrail clone containing " + COMMIT)
    try:
        result = index(parser.parse_args().repo)
    except (subprocess.CalledProcessError, OSError, ValueError, SyntaxError, KeyError, IndexError) as exc:
        parser.error(f"Could not read the pinned VeriTrail files. {exc}")
    json.dump(result, sys.stdout, sort_keys=True, indent=2)
    print()
    matches = all(check["matches"] for check in result["digest_comparisons"])
    return 0 if matches and all(result["reference_receipt_comparisons"].values()) else 1


if __name__ == "__main__":
    sys.exit(main())
