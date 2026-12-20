"""T13: retain an actual verify/export run while reconciliation is unavailable."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import traceback
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]
from test_product_workflow import WorkflowTests


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    results = []
    for mode in ("reader_unavailable", "module_unavailable"):
        fixture = WorkflowTests()
        fixture.setUp()
        fixture.temp._finalizer.detach()  # Keep the original run, including the first failure.
        row = {"scenario": "T13", "mode": mode, "originals": str(fixture.root)}
        try:
            fixture.create()
            if mode == "reader_unavailable":
                failure = patch("yanji.reconcile.load_record", side_effect=OSError("T13 reader unavailable"))
            else:
                failure = patch.dict(sys.modules, {"yanji.reconcile": None})
            with failure:
                result = fixture.product.verify("task")
                row["verify"] = result
                fixture.assertEqual(result["m_verdict"], "PASS")
                fixture.assertTrue(result["delivery_eligible"])
                exported = fixture.product.deliver("task", fixture.root / "delivery")
                row["delivery"] = exported
                fixture.assertTrue((fixture.root / "delivery" / "receipt.json").is_file())
            row["check_result"] = "PASS"
        except Exception as error:
            row.update(check_result="FAIL", error=f"{type(error).__name__}: {error}", traceback=traceback.format_exc())
        results.append(row)
    (args.output / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps([{k: row[k] for k in ("scenario", "mode", "originals", "check_result")} for row in results]))
    return int(any(row["check_result"] != "PASS" for row in results))


if __name__ == "__main__":
    raise SystemExit(main())
