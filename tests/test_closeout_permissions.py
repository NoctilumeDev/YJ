"""Actual controlled entry points; existing demonstration tests remain unchanged."""
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import test_product_workflow as fixtures
from yanji import permissions, delivery
from yanji.store import read_json, write_json, StoreError


class ControlledPermissions(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.WorkflowTests()
        self.f.setUp()
        if os.environ.get("YJ_RETAIN_TEST_EVIDENCE"):
            self.f.temp._finalizer.detach()
            print("\nEVIDENCE " + self.id() + " " + str(self.f.root), flush=True)
        else:
            self.addCleanup(self.f.doCleanups)
        f = self.f
        self.source = f.root / "contract.json"
        write_json(self.source, f.contract)
        self.confirmation = f.root / "confirmation.json"
        permissions.confirm(self.source, task_id="task", store=f.product.root, workspace=f.workspace,
                            key_path=f.revision_key, output=self.confirmation)
        f.product.create("task", f.contract, f.workspace, confirmation=self.confirmation, operator_key=f.revision_key)

    def grant(self, operation, **kwargs):
        f = self.f
        path = f.root / (operation + "-" + str(len(list(f.root.glob('*.json')))) + ".json")
        permissions.issue(f.product.store, "task", operation, key_path=f.revision_key, output=path, **kwargs)
        return path

    def verify(self, **kwargs):
        return self.f.product.verify("task", operator_key=self.f.revision_key, **kwargs)

    def test_normal_authorization_is_not_verdict_or_delivery_permission(self):
        f = self.f
        state = f.product.store.load('task')
        state.pop('control_authority')
        with f.product.store.locked('task'), self.assertRaises(StoreError):
            f.product.store.save('task',state)
        with self.assertRaises(permissions.PermissionError):
            self.verify()
        self.assertEqual(f.product.store.load("task")["attempts"], [])
        check = self.grant("verify")
        self.assertEqual(self.verify(permission=check)["m_verdict"], "PASS")
        with self.assertRaises(permissions.PermissionError):
            f.product.deliver("task", f.root / "export", permission=check, operator_key=f.revision_key)
        grant = self.grant("deliver", destination=f.root / "export")
        exported = f.product.deliver("task", f.root / "export", permission=grant, operator_key=f.revision_key)
        self.assertEqual(exported["receipt"]["m_verdict"], "PASS")
        self.assertTrue((f.root / "export/artifact/main.py").exists())

    def test_deny_expired_revoked_and_replay_never_start_checker(self):
        f = self.f
        denied = self.grant("verify", decision="deny")
        expired = self.grant("verify", ttl_seconds=1)
        revoked = self.grant("verify")
        permissions.revoke(f.product.store, "task", revoked, key_path=f.revision_key)
        for grant in (denied, revoked):
            with self.assertRaises(permissions.PermissionError):
                self.verify(permission=grant)
        with patch("yanji.permissions.time.time", return_value=read_json(expired)["expires_at"]):
            with self.assertRaises(permissions.PermissionError):
                self.verify(permission=expired)
        self.assertEqual(f.product.store.load("task")["attempts"], [])
        once = self.grant("verify")
        self.assertEqual(self.verify(permission=once)["m_verdict"], "PASS")
        with self.assertRaises(permissions.PermissionError):
            self.verify(permission=once)
        self.assertEqual(len(f.product.store.load("task")["attempts"]), 1)

    def test_exact_version_and_target_and_bounded_preauthorization(self):
        f = self.f
        exact = self.grant("verify")
        f.repair(broken=True)
        with self.assertRaises(permissions.PermissionError):
            self.verify(permission=exact)
        pre = self.grant("verify", version_scope="task_workspace", max_uses=2)
        self.assertEqual(self.verify(permission=pre)["m_verdict"], "FAIL")
        f.repair()
        self.assertEqual(self.verify(permission=pre)["m_verdict"], "PASS")
        with self.assertRaises(permissions.PermissionError):
            self.verify(permission=pre)
        grant = self.grant("deliver", destination=f.root / "right")
        with self.assertRaises(permissions.PermissionError):
            f.product.deliver("task", f.root / "wrong", permission=grant, operator_key=f.revision_key)
        # Guard lives at the actual exporter as well as the Product facade.
        with self.assertRaises(permissions.PermissionError):
            delivery.export(f.product.store, "task", f.root / "right", f.product._recheck)
        self.assertFalse((f.root / "right").exists())
        from yanji import handoffs
        self.assertEqual(handoffs.review(pre.with_name(pre.name+'.expected.json'))['findings'],[])

    def test_reconciliation_module_absent_does_not_block_controlled_flow(self):
        f = self.f
        grant = self.grant("verify")
        with patch.dict(sys.modules, {"yanji.reconcile": None}):
            self.assertEqual(self.verify(permission=grant)["m_verdict"], "PASS")
            export = self.grant("deliver", destination=f.root / "without-reconciliation")
            result = f.product.deliver("task", f.root / "without-reconciliation",
                                      permission=export, operator_key=f.revision_key)
            self.assertTrue(Path(result["destination"]).is_dir())


if __name__ == "__main__":
    unittest.main()
