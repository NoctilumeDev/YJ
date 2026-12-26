"""Exercise the storage boundary through real local task and permission consumers."""
import unittest
from unittest.mock import patch

import test_closeout_permissions as fixtures
from yanji import permissions, store
from yanji.reconcile import reconcile
from yanji.workflow import Product


class FormalHistory(unittest.TestCase):
    def setUp(self):
        self.case = fixtures.ControlledPermissions()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.f = self.case.f
        self.root = self.f.product.root
        self.task = self.root / "task"
        self.index = self.task / "commits"
        self.head = self.index / "HEAD"
        self.projection = self.task / "state.json"

    def reopen(self):
        return Product(self.root).store.load("task")

    def link(self, kind):
        for path in sorted(self.index.glob("*.json"), reverse=True):
            event = self.task / "events" / store.read_json(path)["event"]
            if store.read_json(event)["kind"] == kind:
                return path
        self.fail(f"Missing {kind}")

    def as_v11(self):
        # Only the isolated fixture changes format. Preserve every original event.
        self.head.unlink()
        for path in self.index.glob("*.json"):
            link = store.read_json(path)
            self.assertEqual(link.pop("history_version"), 2)
            store.write_json(path, link, replace=True)
        return {p.name: p.read_bytes() for p in self.index.iterdir()}

    def test_denied_delivery_still_owns_its_id_after_index_loss(self):
        destination = self.f.root / "out"
        identifier = "delivery-" + "a" * 32
        with patch("yanji.trace.new_delivery_id", return_value=identifier):
            with self.assertRaises(permissions.PermissionError):
                self.f.product.deliver("task", destination)
            link = self.link("DELIVERY_ID_RESERVED")
            original = self.task / "events" / store.read_json(link)["event"]
            contents = original.read_bytes()
            saved = link.rename(self.f.root / "held")
            with self.assertRaises(store.StoreError):
                Product(self.root).deliver("task", destination)
            self.assertFalse(link.exists())
            self.assertEqual(original.read_bytes(), contents)
            self.assertIn("FORMAL_HISTORY_INCOMPLETE", {v["code"] for v in reconcile(self.root, "task")["findings"]})
            saved.rename(link)
            with self.assertRaises(FileExistsError):
                Product(self.root).deliver("task", destination)
        self.assertFalse(destination.exists())
        rows = store.committed_events(self.task)
        self.assertEqual([r["data"]["delivery_id"] for r in rows if r["kind"] == "DELIVERY_ID_RESERVED"],
                         [identifier])

    def test_unsealed_prefix_cannot_be_adopted_without_its_confirmation(self):
        originals = self.as_v11()
        link = self.link("CONTRACT_CONFIRMATION_CONSUMED")
        held = link.rename(self.f.root / "held")
        with self.assertRaises(store.StoreError):
            self.case.grant("verify")
        self.assertFalse(self.head.exists())
        held.rename(link)
        self.reopen()
        self.assertFalse(self.head.exists())
        with self.assertRaises(permissions.PermissionError):
            self.f.product.deliver("task", self.f.root / "out")
        self.assertEqual(store.read_json(self.head)["legacy_count"], len(originals))
        self.assertEqual({name: (self.index / name).read_bytes() for name in originals}, originals)
        self.reopen()

    def test_losing_a_format_witness_never_enters_single_log_mode(self):
        for path in [self.head, self.index]:
            with self.subTest(name=path.name):
                saved = path.rename(self.f.root / "held")
                with self.assertRaises(store.StoreError):
                    store.committed_events(self.task)
                with self.assertRaises(store.StoreError):
                    self.reopen()
                saved.rename(path)
        tail = self.link("CONTRACT_CONFIRMATION_CONSUMED")
        link = store.read_json(tail)
        link.pop("history_version")
        store.write_json(tail, link, replace=True)
        with self.assertRaises(store.StoreError):
            self.reopen()

    def test_stale_or_foreign_head_cannot_restore_a_use(self):
        grant = self.case.grant("verify", max_uses=2)
        before = self.head.read_bytes()
        self.assertEqual(self.case.verify(permission=grant)["m_verdict"], "PASS")
        good = store.read_json(self.head)
        self.head.write_bytes(before)
        with self.assertRaises(store.StoreError):
            self.case.verify(permission=grant)
        store.write_json(self.head, dict(good, task_id="other"), replace=True)
        with self.assertRaises(store.StoreError):
            self.case.verify(permission=grant)
        self.assertEqual(len(list((self.task / "control/uses").glob("*/*.json"))), 1)
        store.write_json(self.head, good, replace=True)
        self.assertEqual(self.case.verify(permission=grant)["m_verdict"], "PASS")
        with self.assertRaises(permissions.PermissionError):
            self.case.verify(permission=grant)
        self.assertEqual(len(self.reopen()["attempts"]), 2)

    def interrupt_state_write(self, stop_at):
        original = store.write_json

        def cut(path, data, **kwargs):
            if path == stop_at:
                raise OSError("interrupted write")
            original(path, data, **kwargs)

        owner = self.f.product.store
        with owner.locked("task"):
            state = owner.load("task")
            state["status"] = "INTERRUPTED"
            with patch("yanji.store.write_json", side_effect=cut), self.assertRaises(OSError):
                owner.save("task", state)

    def test_link_and_original_without_head_advance_remain_incomplete(self):
        previous = self.head.read_bytes()
        self.interrupt_state_write(self.head)
        self.assertEqual(previous, self.head.read_bytes())
        saved = {p: p.read_bytes() for p in self.index.iterdir()}
        with self.assertRaises(store.StoreError):
            self.reopen()
        with self.assertRaises(store.StoreError):
            self.case.grant("verify")
        self.assertEqual(saved, {p: p.read_bytes() for p in self.index.iterdir()})

    def test_committed_state_survives_stale_and_missing_projection(self):
        self.interrupt_state_write(self.projection)
        self.assertNotEqual(store.read_json(self.projection)["status"], "INTERRUPTED")
        state = self.reopen()
        self.assertEqual(state["status"], "INTERRUPTED")
        self.projection.unlink()
        self.assertEqual(state, self.reopen())
        owner = Product(self.root).store
        with owner.locked("task"):
            owner.save("task", state)
        self.assertEqual(store.read_json(self.projection), state)

    def test_damaged_observations_cannot_veto_old_or_new_formal_history(self):
        self.as_v11()
        owner = self.f.product.store
        with owner.locked("task"):
            owner.append_event("task", "Sample", {})
            owner.append_event("task", "Sample", {})
        middle, tail = sorted((self.task / "events").glob("*.json"))[-2:]
        middle.write_bytes(b"{")
        tail.unlink()
        expected = self.reopen()
        with owner.locked("task"):
            owner.save("task", expected)
        self.assertEqual(self.reopen(), expected)
        self.assertEqual(middle.read_bytes(), b"{")
        self.assertFalse(tail.exists())
