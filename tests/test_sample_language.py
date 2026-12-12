"""Only new packaged samples use the English contract templates."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from yanji import examples, method_examples
from yanji.contract import validate_contract
from yanji.human import render_file, render_report
from yanji.sample_text import EN_TEXT, ZH_TEXT
from yanji.store import read_json


class SampleLanguageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_new_examples_and_old_templates_give_the_same_reports(self):
        self.assertEqual(len(ZH_TEXT), len(EN_TEXT))
        for domain in ("ledger", "distributed", "compiler", "operating_system"):
            with self.subTest(domain=domain):
                original = Path(examples.__file__).parent / "data" / domain / "contract.json"
                saved = original.read_bytes()
                old = json.loads(saved)
                info = examples.sample(domain, self.root / domain)
                new = validate_contract(read_json(Path(info["contract"])))
                self.assertEqual(info["scope"], EN_TEXT[old["scope"]])
                self.assertEqual(new["goal"], EN_TEXT[old["goal"]])
                self.assertNotRegex(json.dumps(new, ensure_ascii=False), r"[\u4e00-\u9fff]")
                restored = deepcopy(new)
                for field in ("scope", "goal"):
                    restored[field] = ZH_TEXT[new[field]]
                for field in ("assumptions", "exclusions", "controls"):
                    restored[field] = [ZH_TEXT[value] for value in new[field]]
                for rule in restored["obligations"]:
                    rule["statement"] = ZH_TEXT[rule["statement"]]
                self.assertEqual(restored, old)
                for language in ("zh", "en"):
                    self.assertEqual(render_report(new, language=language), render_report(old, language=language))
                self.assertEqual(original.read_bytes(), saved)

    def test_method_contract_keeps_paths_and_conditions(self):
        info = method_examples.sample(self.root / "本机试验")
        contract = validate_contract(read_json(Path(info["contract"])))
        self.assertEqual(info["scope"], contract["scope"])
        # Windows can supply TEMP under an 8.3 alias. The sample records the resolved path.
        expected = (self.root / "本机试验" / "observer").resolve(strict=True)
        self.assertEqual(Path(contract["checks"][0]["adapter"]["pack"]), expected)
        self.assertEqual(contract["experiments"][0]["intervention"]["after"], 2)
        self.assertEqual(contract["diagnoses"][0]["hypotheses"][0]["statement"],
                         EN_TEXT["这个程序每收到一次相同请求，就会再入账一次。"])
        self.assertIn("同一个 SQLite 程序", render_report(contract, language="zh"))
        self.assertIn("Run two rounds", render_report(contract, language="en"))
        no_paths = deepcopy(contract)
        del no_paths["checks"][0]["adapter"]["pack"]
        self.assertNotRegex(json.dumps(no_paths, ensure_ascii=False), r"[\u4e00-\u9fff]")

    def test_new_demo_note_is_in_english(self):
        # Only exercise the summary writer. The real SQLite runs have separate tests.
        with patch("yanji.workflow.Product") as product:
            product.return_value.verify.side_effect = lambda task: {"delivery_eligible": task == "normal"}
            result = method_examples.demo(self.root / "method")
        self.assertIn("diagnosis", result["note"])
        self.assertNotRegex(result["note"], r"[\u4e00-\u9fff]")
        self.assertEqual(read_json(self.root / "method/summary.json")["note"], result["note"])

    def test_custom_requirements_stay_verbatim_and_files_do_not_change(self):
        path = Path(examples.sample("ledger", self.root / "new")["contract"])
        user = read_json(path)
        user["goal"] = "客户要求只检查 12 月 31 日的订单"
        user["scope"] += " Include the last minute."
        path.write_text(json.dumps(user, ensure_ascii=False), encoding="utf-8")
        saved = path.read_bytes()
        for lang in ("zh", "en"):
            report = render_file(path, language=lang)
            self.assertIn(user["goal"], report)
            self.assertIn(user["scope"], report)
        self.assertEqual(path.read_bytes(), saved)
        with self.assertRaises(FileExistsError):
            examples.sample("ledger", path.parent)
        self.assertEqual(path.read_bytes(), saved)
