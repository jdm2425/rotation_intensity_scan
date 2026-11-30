"""Hardware-free transient file-lock and atomic persistence regressions."""

from __future__ import annotations

import csv
import errno
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from data.atomic_io import replace_with_retry
from data.data_loader import load_experiment
from data.data_writer import DataWriter
from gui.campaign_project import CampaignProject
from tests.test_round_trip import create_fake_measurement


def windows_error(code: int, message: str = "synthetic file lock") -> OSError:
    error = PermissionError(errno.EACCES, message)
    error.winerror = code
    return error


class AtomicIOTests(unittest.TestCase):
    def test_transient_windows_errors_preserve_old_target_until_success(self) -> None:
        original_replace = Path.replace
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "state.json"
            source = Path(temporary) / "state.json.tmp"
            target.write_text("old")
            source.write_text("new")
            codes = [5, 32, 33]

            def locked(path, destination):
                self.assertEqual(target.read_text(), "old")
                self.assertEqual(source.read_text(), "new")
                if codes:
                    raise windows_error(codes.pop(0))
                return original_replace(path, destination)

            with self.assertLogs("data.atomic_io", level="WARNING"):
                with patch.object(Path, "replace", locked), patch("data.atomic_io.time.sleep") as sleep:
                    replace_with_retry(source, target)
                    self.assertEqual(sleep.call_count, 3)
            self.assertEqual(target.read_text(), "new")
            self.assertFalse(source.exists())

    def test_persistent_denial_is_bounded_and_keeps_both_files(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "state.json"
            source = Path(temporary) / "state.json.tmp"
            target.write_text("old")
            source.write_text("new")
            error = windows_error(5)
            with self.assertLogs("data.atomic_io", level="WARNING"):
                with patch.object(Path, "replace", side_effect=error) as replace, patch("data.atomic_io.time.sleep") as sleep:
                    with self.assertRaises(PermissionError) as caught:
                        replace_with_retry(source, target)
                    self.assertEqual(replace.call_count, 7)
                    self.assertLessEqual(sum(call.args[0] for call in sleep.call_args_list), 3)
            self.assertIs(caught.exception, error)
            self.assertEqual(caught.exception.winerror, 5)
            self.assertIn("outside OneDrive", str(caught.exception))
            self.assertEqual(target.read_text(), "old")
            self.assertEqual(source.read_text(), "new")

    def test_unrelated_errors_are_not_retried(self) -> None:
        for error in (OSError(errno.ENOSPC, "disk full"), FileNotFoundError("missing"),
                      PermissionError(errno.EACCES, "not a Windows sharing error"), windows_error(112)):
            with self.subTest(error=repr(error)), patch.object(Path, "replace", side_effect=error) as replace:
                with patch("data.atomic_io.time.sleep") as sleep:
                    with self.assertRaises(OSError) as caught:
                        replace_with_retry(Path("temporary"), Path("target"))
                    self.assertIs(caught.exception, error)
                    self.assertEqual(replace.call_count, 1)
                    sleep.assert_not_called()

    def test_run_state_retry_does_not_duplicate_measurements(self) -> None:
        original_replace = Path.replace
        with tempfile.TemporaryDirectory() as temporary:
            failures = [0]
            with DataWriter(output_directory=temporary, experiment_name="Retry") as writer:
                def locked(path, destination):
                    if destination.name == "run_state.json" and failures[0] < 2:
                        self.assertEqual(json.loads(destination.read_text())["measurement_count"], 0)
                        self.assertEqual(json.loads(path.read_text())["measurement_count"], 1)
                        failures[0] += 1
                        raise windows_error(5)
                    return original_replace(path, destination)

                with self.assertLogs("data.atomic_io", level="WARNING"):
                    with patch.object(Path, "replace", locked), patch("data.atomic_io.time.sleep"):
                        writer.save_result(create_fake_measurement(1))
                root = writer.experiment_directory
            self.assertEqual(len(load_experiment(root)), 1)
            self.assertEqual(len(list((root / "spectra").glob("*.npz"))), 1)
            self.assertEqual(json.loads((root / "run_state.json").read_text())["measurement_count"], 1)
            with (root / "measurements.csv").open(newline="") as stream:
                self.assertEqual(len(list(csv.DictReader(stream))), 1)

    def test_exhaustion_preserves_completed_data_and_original_error(self) -> None:
        original_replace = Path.replace
        with tempfile.TemporaryDirectory() as temporary:
            writer = DataWriter(output_directory=temporary, experiment_name="PersistentLock")

            def locked(path, destination):
                if destination.name == "run_state.json" and destination.exists():
                    status = json.loads(path.read_text())["status"]
                    raise windows_error(5, "save lock" if status == "open" else "cleanup lock")
                return original_replace(path, destination)

            with self.assertLogs("data.atomic_io", level="WARNING"):
                with patch.object(Path, "replace", locked), patch("data.atomic_io.time.sleep"):
                    with self.assertRaisesRegex(PermissionError, "save lock"):
                        with writer:
                            writer.save_result(create_fake_measurement(1))
            self.assertIsNone(writer._csv_file)
            self.assertEqual(len(load_experiment(writer.root)), 1)
            self.assertEqual(json.loads((writer.root / "run_state.json").read_text())["measurement_count"], 0)
            self.assertEqual(json.loads((writer.root / "run_state.json.tmp").read_text())["status"], "failed")

    def test_initialisation_failure_closes_csv(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            writer = DataWriter(output_directory=temporary, experiment_name="InitialLock")
            with self.assertLogs("data.atomic_io", level="WARNING"):
                with patch.object(Path, "replace", side_effect=windows_error(5)), patch("data.atomic_io.time.sleep"):
                    with self.assertRaises(PermissionError):
                        with writer:
                            self.fail("Initialisation should not have succeeded")
            self.assertIsNone(writer._csv_file)
            self.assertTrue((writer.root / "run_state.json.tmp").exists())

    def test_npz_retry_keeps_pickle_free_payload_and_previous_target(self) -> None:
        original_replace = Path.replace
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "spectrum.npz"
            np.savez_compressed(target, intensities=np.array([1., 2.]))
            denied = [False]

            def locked(path, destination):
                if not denied[0]:
                    with np.load(target, allow_pickle=False) as old:
                        np.testing.assert_array_equal(old["intensities"], [1, 2])
                    denied[0] = True
                    raise windows_error(32)
                return original_replace(path, destination)

            with self.assertLogs("data.atomic_io", level="WARNING"):
                with patch.object(Path, "replace", locked), patch("data.atomic_io.time.sleep"):
                    DataWriter._write_npz(target, intensities=np.array([3., 4.]))
            with np.load(target, allow_pickle=False) as new:
                np.testing.assert_array_equal(new["intensities"], [3, 4])

    def test_project_manifest_retries_without_losing_previous_json(self) -> None:
        original_replace = Path.replace
        with tempfile.TemporaryDirectory() as temporary:
            project = CampaignProject.create(Path(temporary) / "test.risproject", name="Before")
            project.name = "After"
            denied = [False]

            def locked(path, destination):
                if not denied[0]:
                    self.assertEqual(json.loads(destination.read_text())["name"], "Before")
                    denied[0] = True
                    raise windows_error(5)
                return original_replace(path, destination)

            with self.assertLogs("data.atomic_io", level="WARNING"):
                with patch.object(Path, "replace", locked), patch("data.atomic_io.time.sleep"):
                    project.save()
            self.assertEqual(CampaignProject.load(project.path).name, "After")

    @unittest.skipUnless(os.name == "nt", "Native Windows sharing test")
    def test_native_windows_handle_lock_recovers_after_release(self) -> None:
        import ctypes
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                      ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        kernel.CreateFileW.restype = wintypes.HANDLE
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.CloseHandle.restype = wintypes.BOOL
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "state.json"
            source = Path(temporary) / "state.json.tmp"
            target.write_text("old")
            source.write_text("new")
            # Share read/write, but withhold delete/rename sharing.
            handle = kernel.CreateFileW(str(target), 0x80000000, 3, None, 3, 0x80, None)
            self.assertNotEqual(handle, ctypes.c_void_p(-1).value)
            released = [False]

            def release(_delay):
                self.assertEqual(target.read_text(), "old")
                self.assertTrue(kernel.CloseHandle(handle))
                released[0] = True

            try:
                with self.assertLogs("data.atomic_io", level="WARNING"):
                    with patch("data.atomic_io.time.sleep", side_effect=release) as sleep:
                        replace_with_retry(source, target)
                        sleep.assert_called_once()
                self.assertEqual(target.read_text(), "new")
            finally:
                if not released[0]:
                    kernel.CloseHandle(handle)


if __name__ == "__main__":
    unittest.main()
