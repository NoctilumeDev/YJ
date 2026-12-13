"""Rebuild a dossier when ZIP extraction changes a candidate file's permissions."""
import os
from pathlib import Path
import shutil
import stat
import tempfile
import unittest
from zipfile import ZipFile

from yanji.artifacts import tree_identity
from yanji.dossier import build_dossier
from yanji.examples import sample
from yanji.store import read_json
from yanji.workflow import Product


@unittest.skipUnless(os.name == "posix", "Requires POSIX file permissions")
class DossierModeTests(unittest.TestCase):
    def test_same_bytes_with_different_permissions_change_the_candidate_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            example = sample("ledger", root / "example")
            contract = read_json(Path(example["contract"]))
            workspace = Path(example["workspace"])
            entry = contract["artifact"]["entrypoint"]
            shutil.copyfile(example["repair"], workspace / entry)
            (workspace / entry).chmod(0o666)
            product = Product(root / "original")
            product.create("demo", contract, workspace)
            result = product.verify("demo")
            self.assertEqual(result["m_verdict"], "PASS")
            attempt = result["request"]["attempt_id"]
            candidate = Path("demo") / "attempts" / attempt / "candidate"
            original = tree_identity(product.root)

            def review(store, name):
                index = build_dossier(store, root / name, {"demo": "ledger"})
                run, = index["modules"][0]["tasks"][0]["runs"]
                self.assertEqual((run["run_id"], run["source_verdict"]), (attempt, "PASS"))
                self.assertEqual(run["candidate_sha256"], result["request"]["candidate_sha256"])
                return index["findings"]

            self.assertEqual(review(product.root, "before"), [])
            archive = root / "store.zip"
            with ZipFile(archive, "x") as bundle:
                for path in product.root.rglob("*"):
                    bundle.write(path, path.relative_to(product.root))
            extracted = root / "extracted"
            with ZipFile(archive) as bundle:
                info = bundle.getinfo((candidate / entry).as_posix())
                recorded = stat.S_IMODE(info.external_attr >> 16)
                self.assertEqual(recorded, 0o666)
                bundle.extractall(extracted)

            # Model a 0644 extraction regardless of the test runner's umask.
            copied = extracted / candidate / entry
            copied.chmod(0o644)
            self.assertEqual(stat.S_IMODE(copied.stat().st_mode), 0o644)
            self.assertEqual(tree_identity(extracted)["files"], original["files"])
            issue, = review(extracted, "after")
            self.assertEqual(issue["code"], "ATTEMPT_CANDIDATE_MISMATCH")
            self.assertEqual(issue["file"], f"attempts/{attempt}/candidate")

            restored = shutil.copytree(extracted, root / "restored")
            (restored / candidate / entry).chmod(recorded)
            self.assertEqual(review(restored, "rechecked"), [])

            changed = shutil.copytree(restored, root / "changed")
            altered = changed / candidate / entry
            with altered.open("r+b") as stream:
                first = stream.read(1)
                stream.seek(0)
                stream.write(bytes([first[0] ^ 1]))
            self.assertEqual(stat.S_IMODE(altered.stat().st_mode), recorded)
            self.assertNotEqual(altered.read_bytes(), copied.read_bytes())
            findings = review(changed, "different-content")
            self.assertCountEqual([(issue["code"], issue["file"]) for issue in findings], [
                ("ATTEMPT_CANDIDATE_MISMATCH", f"attempts/{attempt}/candidate"),
                ("ATTEMPT_FILES_MISMATCH", f"attempts/{attempt}/candidate/{entry}"),
            ])
            self.assertEqual(tree_identity(restored), dict(original, root=str(restored)))
            self.assertEqual(stat.S_IMODE(copied.stat().st_mode), 0o644)
            self.assertEqual(tree_identity(product.root), original)
