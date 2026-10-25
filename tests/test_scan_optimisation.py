"""Hardware-free scan prediction, preview, failure and timing regressions."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

import numpy as np

from acquisition.acquisition import Acquisition
from acquisition.timing import ScanTimings
from data.data_loader import load_experiment
from experiments.power_targeting import PowerObservation, TargetPowerController
from gui.spectrometer_backend import SpectrometerCampaignBackend
from gui.state import ScanRequest
from hardware.devices.power_meter.models import PowerSample, PowerTrace
from hardware.devices.spectrometer.ocean_sr import OceanSR
from tests.test_acquisition_guard import Shutter
from tests.test_gui_spectrometer_backend import FakePIStage, FakePowerMeter, FakeShutter, FakeStage
from tests.test_ocean_sr_health import BackendHarness


class ScanOptimisationTests(unittest.TestCase):
    def controller(self, measure, *, points=None, valid=None, direction="increasing"):
        return TargetPowerController(
            measure_power_at_angle=measure, waveplate_min_deg=0, waveplate_max_deg=10,
            monotonic_direction=direction, tolerance_mw=0.05, maximum_iterations=10,
            prediction_observations=points or (PowerObservation(0, 10), PowerObservation(10, 20)),
            prediction_valid=valid,
        )

    def test_prediction_requires_one_fresh_measurement(self):
        calls = []
        result = self.controller(lambda angle: calls.append(angle) or 10 + angle).set_target(14)
        self.assertEqual(calls, [4])
        self.assertEqual(result.measurement_count, 1)
        self.assertEqual(result.observations, (PowerObservation(4, 14),))
        self.assertEqual(result.achieved_power_mw, 14)

    def test_drift_rebrackets_and_keeps_all_fresh_observations(self):
        calls = []
        result = self.controller(lambda angle: calls.append(angle) or 11 + angle).set_target(14)
        self.assertEqual(calls[:3], [4, 0, 10])
        self.assertEqual(result.waveplate_angle_deg, 3)
        self.assertEqual(result.measurement_count, len(calls))
        self.assertIn(PowerObservation(4, 15), result.observations)

    def test_small_prediction_error_corrects_locally(self):
        calls = []
        result = self.controller(lambda angle: calls.append(angle) or 10.1 + angle).set_target(14)
        self.assertEqual(len(calls), 2)
        self.assertNotIn(0, calls)
        self.assertNotIn(10, calls)
        self.assertLessEqual(result.absolute_error_mw, 0.05)

    def test_invalidated_prediction_and_bad_models_use_endpoints(self):
        for points in (
            (PowerObservation(-1, 9), PowerObservation(10, 20)),
            (PowerObservation(0, 20), PowerObservation(10, 10)),
            (PowerObservation(0, float("nan")), PowerObservation(10, 20)),
        ):
            calls = []
            self.controller(lambda angle: calls.append(angle) or 10 + angle, points=points).set_target(14)
            self.assertEqual(calls[:2], [0, 10])
        calls = []
        valid = [True]

        def interrupted(angle):
            calls.append(angle)
            valid[0] = False
            return 10 + angle

        self.controller(interrupted, valid=lambda: valid[0]).set_target(14)
        self.assertEqual(calls[:3], [4, 0, 10])

    def test_decreasing_curve_and_no_extrapolation(self):
        calls = []
        result = self.controller(
            lambda angle: calls.append(angle) or 20 - angle,
            points=(PowerObservation(0, 20), PowerObservation(10, 10)), direction="decreasing",
        ).set_target(14)
        self.assertEqual(calls, [6])
        self.assertEqual(result.achieved_power_mw, 14)
        calls.clear()
        self.controller(
            lambda angle: calls.append(angle) or 10 + angle,
            points=(PowerObservation(2, 12), PowerObservation(6, 16)),
        ).set_target(18)
        self.assertEqual(calls[:2], [0, 10])

    def test_measurement_failures_are_never_retried_as_prediction_fallback(self):
        calls = []

        def unsafe(angle):
            calls.append(angle)
            raise RuntimeError("unsafe raw sample")

        with self.assertRaisesRegex(RuntimeError, "unsafe raw sample"):
            self.controller(unsafe).set_target(14)
        self.assertEqual(calls, [4])

    def test_preview_owns_buffers_and_preserves_average_and_exposure_count(self):
        harness = BackendHarness({"pyseabreeze": ["PREVIEW"]})
        ocean = OceanSR(serial="PREVIEW", seabreeze_loader=harness.load)
        ocean.connect()
        try:
            vendor = harness.instances[0]
            vendor.reuse_buffer = True
            previews = []

            def preview(spectrum, completed, total):
                previews.append((spectrum.intensities.copy(), completed, total, spectrum.averages))
                spectrum.intensities[:] = -99
                spectrum.wavelengths[:] = -99

            final = ocean.acquire_with_progress(averages=5, on_progress=preview)
            self.assertEqual(vendor.read_calls, 5)
            self.assertEqual([x[1:] for x in previews], [(i, 5, i) for i in range(1, 6)])
            np.testing.assert_array_equal(previews[0][0], [1, 1, 1])
            np.testing.assert_array_equal(previews[-1][0], [3, 3, 3])
            np.testing.assert_array_equal(final.intensities, [3, 3, 3])
            np.testing.assert_array_equal(final.wavelengths, [400, 500, 600])
            self.assertEqual(final.averages, 5)
        finally:
            ocean.disconnect()

    def test_preview_failure_closes_shutter_and_records_failed_phase(self):
        harness = BackendHarness({"pyseabreeze": ["PREVIEW"]})
        ocean = OceanSR(serial="PREVIEW", seabreeze_loader=harness.load)
        ocean.connect()
        shutter = Shutter()
        try:
            with tempfile.TemporaryDirectory() as temporary:
                path = Path(temporary) / "timings.jsonl"
                timings = ScanTimings(path)
                acquisition = Acquisition(spectrometer=ocean, shutter=shutter,
                                          shutter_open_delay=0, timings=timings)
                try:
                    with self.assertRaisesRegex(RuntimeError, "preview failure"):
                        acquisition.acquire(averages=5, on_progress=lambda *_: (
                            _ for _ in ()).throw(RuntimeError("preview failure")))
                finally:
                    timings.close()
                records = [json.loads(line) for line in path.read_text().splitlines()]
                self.assertTrue(any(r["phase"] == "detector_acquire" and not r["succeeded"] for r in records))
                self.assertTrue(any(r["phase"] == "shutter_close" and r["succeeded"] for r in records))
                self.assertEqual(shutter.state, "closed")
        finally:
            ocean.disconnect()

    def test_diagnostic_write_failure_does_not_mask_original_error(self):
        class FailedFile:
            def write(self, _text):
                raise OSError("synthetic diagnostic disk failure")

            def close(self):
                pass

        with tempfile.TemporaryDirectory() as temporary:
            timings = ScanTimings(Path(temporary) / "timings.jsonl")
            timings.close()
            timings._file = FailedFile()
            with self.assertLogs("acquisition.timing", level="ERROR"):
                with self.assertRaisesRegex(RuntimeError, "original acquisition error"):
                    with timings.measure("failed_phase"):
                        raise RuntimeError("original acquisition error")
            self.assertFalse(timings.enabled)

    def make_backend(self):
        harness = BackendHarness({"pyseabreeze": ["FAKE-SCAN"]})
        positions = {"waveplate": 0.0}

        class Stage(FakeStage):
            def move_to(self, angle):
                super().move_to(angle)
                if "waveplate" in self.name.lower():
                    positions["waveplate"] = float(angle)

        class Meter(FakePowerMeter):
            def acquire_trace(self, duration_s, *, poll_interval_s):
                power = (10 + positions["waveplate"] + getattr(harness, "power_offset", 0)) / 1000
                sample = PowerSample(batch_index=0, index_in_batch=0, raw_value=power,
                                     raw_timestamp=1, raw_status=0, power_w=power,
                                     timestamp_s=1, valid_for_statistics=True)
                return PowerTrace(samples=(sample,), batch_sizes=(1,), requested_duration_s=duration_s,
                                  elapsed_duration_s=duration_s, started_at_unix_s=1,
                                  device_serial=self.controller_serial, sensor_serial="FAKE")

        backend = SpectrometerCampaignBackend(
            spectrometer_factory=lambda serial, ms: OceanSR(
                serial="FAKE-SCAN", integration_time_ms=ms, seabreeze_loader=harness.load),
            stage_factory=Stage, shutter_factory=FakeShutter,
            pi_stage_factory=FakePIStage, power_meter_factory=Meter,
        )
        backend.connect_all(lambda _: None)
        backend.set_operator_settings({"rotation_readback_tolerance_deg": 0.05,
                                       "probe_in_position_mm": 12, "probe_out_position_mm": -12,
                                       "power_measurement_duration_s": 0.01,
                                       "power_settle_time_s": 0, "power_poll_interval_s": 0.01})
        return backend, harness

    def test_scan_prediction_preview_persistence_pause_and_disable(self):
        for reuse, pause, expected_traces in ((True, False, 5), (False, False, 9), (True, True, 9)):
            with self.subTest(reuse=reuse, pause=pause), tempfile.TemporaryDirectory() as temporary:
                backend, harness = self.make_backend()
                request = ScanRequest(
                    sample_angles_deg=(0,), intensity_values=(12, 14, 16),
                    waveplate_min_deg=0, waveplate_max_deg=10, target_tolerance_mw=0.05,
                    spectra_per_point=2, averages=3, acquire_background=False,
                    output_directory=Path(temporary), reuse_power_feedback=reuse,
                )
                previews, saved = [], []

                def publish(measurement, completed, total):
                    saved.append(measurement)
                    if pause and completed % 2 == 0:
                        backend.request_pause(True)
                        backend.request_pause(False)

                try:
                    self.assertTrue(backend.run_scan(
                        request, publish_snapshot=lambda _: None,
                        publish_measurement=publish, publish_log=lambda _: None,
                        publish_preview=previews.append,
                    ))
                    root = next(Path(temporary).iterdir())
                    data = load_experiment(root)
                    self.assertEqual(len(data.power_traces), expected_traces)
                    self.assertEqual(len(data.power_attempts), expected_traces)
                    self.assertEqual(len(data.measurements), 6)
                    self.assertEqual(len(previews), 18)
                    self.assertEqual(harness.instances[0].read_calls, 18)
                    self.assertEqual([m.power_mw for m in saved], [12, 12, 14, 14, 16, 16])
                    self.assertTrue(all(m.spectrum.averages == 3 for m in data))
                    for i in range(0, 6, 2):
                        self.assertEqual(saved[i].power_trace_id, saved[i + 1].power_trace_id)
                    records = [json.loads(line) for line in (root / "timings.jsonl").read_text().splitlines()]
                    self.assertEqual(sum(r["phase"] == "detector_acquire" for r in records), 6)
                    self.assertTrue(all(r["elapsed_s"] >= 0 and r["succeeded"] for r in records))
                    self.assertTrue(backend.snapshot().shutter_closed)
                    self.assertTrue(backend.snapshot().probe_out)
                finally:
                    backend.safe_disconnect(lambda _: None)

    def test_failed_exposure_preserves_previous_spectrum_only(self):
        backend, harness = self.make_backend()
        with tempfile.TemporaryDirectory() as temporary:
            request = ScanRequest(
                sample_angles_deg=(0,), intensity_values=(1,), intensity_mode="waveplate_angle_deg",
                spectra_per_point=3, averages=3, acquire_background=False, output_directory=Path(temporary),
            )
            previews = []

            def preview(frame):
                previews.append(frame)
                if len(previews) == 4:
                    harness.instances[0].read_error = RuntimeError("synthetic USB loss")

            try:
                with self.assertRaisesRegex(RuntimeError, "synthetic USB loss"):
                    backend.run_scan(request, publish_snapshot=lambda _: None,
                                     publish_measurement=lambda *_: None, publish_log=lambda _: None,
                                     publish_preview=preview)
                data = load_experiment(next(Path(temporary).iterdir()))
                self.assertEqual(len(data.measurements), 1)
                self.assertEqual(len(previews), 4)
                self.assertEqual(data.measurements[0].spectrum.averages, 3)
                self.assertTrue(backend.snapshot().shutter_closed)
                self.assertTrue(backend.snapshot().probe_out)
            finally:
                backend.safe_disconnect(lambda _: None)

    def test_expired_feedback_rebrackets(self):
        backend, _ = self.make_backend()
        original_clock = time.monotonic
        offset = [0.0]
        with tempfile.TemporaryDirectory() as temporary:
            request = ScanRequest(sample_angles_deg=(0,), intensity_values=(12, 14),
                                  waveplate_min_deg=0, waveplate_max_deg=10,
                                  acquire_background=False, output_directory=Path(temporary))
            try:
                with patch("gui.spectrometer_backend.time.monotonic", lambda: original_clock() + offset[0]):
                    backend.run_scan(request, publish_snapshot=lambda _: None,
                                     publish_measurement=lambda *_: offset.__setitem__(0, 601),
                                     publish_log=lambda _: None)
                data = load_experiment(next(Path(temporary).iterdir()))
                self.assertEqual(len(data.power_traces), 6)
            finally:
                backend.safe_disconnect(lambda _: None)

    def test_unsafe_predicted_reading_aborts_without_retry_and_is_persisted(self):
        backend, harness = self.make_backend()
        with tempfile.TemporaryDirectory() as temporary:
            request = ScanRequest(sample_angles_deg=(0,), intensity_values=(12, 14),
                                  waveplate_min_deg=0, waveplate_max_deg=10,
                                  acquire_background=False, output_directory=Path(temporary))
            try:
                with self.assertRaisesRegex(RuntimeError, "safety check failed"):
                    backend.run_scan(request, publish_snapshot=lambda _: None,
                                     publish_measurement=lambda *_: setattr(harness, "power_offset", 20),
                                     publish_log=lambda _: None)
                data = load_experiment(next(Path(temporary).iterdir()))
                self.assertEqual(len(data.measurements), 1)
                self.assertEqual(len(data.power_attempts), 4)
                self.assertEqual(len(data.power_traces), 4)
                self.assertEqual(data.power_attempts[-1].status, "over_limit")
                self.assertTrue(backend.snapshot().shutter_closed)
                self.assertTrue(backend.snapshot().probe_out)
            finally:
                backend.safe_disconnect(lambda _: None)

    def test_cancel_keeps_only_completed_averages(self):
        backend, _ = self.make_backend()
        with tempfile.TemporaryDirectory() as temporary:
            request = ScanRequest(sample_angles_deg=(0,), intensity_values=(1,),
                                  intensity_mode="waveplate_angle_deg", averages=3,
                                  spectra_per_point=3, acquire_background=False,
                                  output_directory=Path(temporary))
            try:
                self.assertFalse(backend.run_scan(
                    request, publish_snapshot=lambda _: None, publish_measurement=lambda *_: None,
                    publish_log=lambda _: None, publish_preview=lambda _: backend.request_cancel(),
                ))
                data = load_experiment(next(Path(temporary).iterdir()))
                self.assertEqual(len(data.measurements), 1)
                self.assertEqual(data.measurements[0].spectrum.averages, 3)
                self.assertTrue(backend.snapshot().shutter_closed)
                self.assertTrue(backend.snapshot().probe_out)
            finally:
                backend.safe_disconnect(lambda _: None)


if __name__ == "__main__":
    unittest.main()
