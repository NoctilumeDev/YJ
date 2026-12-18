"""Real Windows handles and long output names exercise local delivery I/O."""
import ctypes
import os
from pathlib import Path
import tempfile
import threading
import unittest
import shutil

from yanji.artifacts import staging_path
from yanji.examples import demo
from yanji.reconcile import reconcile
from yanji.store import read_json, write_json


@unittest.skipUnless(os.name == "nt", "Windows file sharing and MAX_PATH")
class RuntimeBoundaries(unittest.TestCase):
    def hold(self, path):
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                      wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        kernel.CreateFileW.restype = wintypes.HANDLE
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        # Share reads and writes, but keep replacement locked until CloseHandle.
        handle = kernel.CreateFileW(str(path), 0x80000000, 3, None, 3, 0x80, None)
        if handle == wintypes.HANDLE(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        return lambda: kernel.CloseHandle(handle)

    def test_reader_releases_projection_and_atomic_update_finishes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            write_json(path, {"state": "old"})
            close = self.hold(path)
            timer = threading.Timer(0.2, close)
            timer.start()
            try:
                write_json(path, {"state": "new"}, replace=True)
            finally:
                timer.join()
            self.assertEqual(read_json(path), {"state": "new"})
            self.assertEqual([p.name for p in path.parent.iterdir()], ["state.json"])

    def test_reader_that_keeps_projection_open_preserves_old_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            write_json(path, {"state": "old"})
            close = self.hold(path)
            try:
                with self.assertRaises(PermissionError):
                    write_json(path, {"state": "new"}, replace=True)
                self.assertEqual(read_json(path), {"state": "old"})
            finally:
                close()
            write_json(path, {"state": "new"}, replace=True)
            self.assertEqual(read_json(path), {"state": "new"})
            self.assertEqual([p.name for p in path.parent.iterdir()], ["state.json"])

    def test_long_output_keeps_failure_repair_and_actual_delivery(self):
        tmp = tempfile.mkdtemp()
        try:
            parent = Path(tmp).resolve()
            out = parent / ("x" * (160 - len(str(parent)) - 1))
            result = demo(out)
            self.assertEqual(result["broken"]["m_verdict"], "FAIL")
            self.assertEqual(result["repaired"]["m_verdict"], "PASS")
            receipt = read_json(out / "delivery/receipt.json")
            self.assertEqual(receipt["attempt_id"], result["repaired"]["request"]["attempt_id"])
            self.assertEqual(reconcile(out / "host", "demo", [out / "delivery"])["findings"], [])
        finally:
            shutil.rmtree(staging_path(Path(tmp)))
