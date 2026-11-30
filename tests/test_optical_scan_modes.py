"""Hardware-free optical-role and per-rotation-point power regressions."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import tempfile
import unittest

from data.data_loader import load_experiment
from analysis.scan_comparison import analyse_run
from gui.simulated_backend import SimulatedCampaignBackend
from gui.spectrometer_backend import SpectrometerCampaignBackend
from gui.state import ScanRequest, TargetPowerRequest
from hardware.devices.power_meter.models import PowerSample, PowerTrace
from tests.test_gui_spectrometer_backend import FakePIStage, FakePowerMeter, FakeShutter, FakeSpectrometer, FakeStage


class OpticalScanModeTests(unittest.TestCase):
    def test_polariser_power_requires_single_setting_or_full_rotation_acknowledgement(self):
        base = ScanRequest(sample_angles_deg=(0, 90, 180), intensity_values=(2,),
                           power_control_optic="linear_polariser")
        self.assertTrue(base.optics_metadata["input_polarisation_changes_with_power_setting"])
        with self.assertRaisesRegex(ValueError, "360-degree"):
            replace(base, intensity_values=(2, 3))
        with self.assertRaisesRegex(ValueError, "Acknowledge"):
            replace(base, intensity_values=(2, 3), sample_angles_deg=(0, 90, 180, 270, 360))
        accepted = replace(base, intensity_values=(2, 3), sample_angles_deg=(0, 90, 180, 270, 360),
                           polarisation_changes_acknowledged=True)
        self.assertTrue(accepted.full_rotation_scan)
        self.assertEqual(accepted.optics_metadata["angle_semantics"], "physical_mount_angle_deg")

    def test_waveplate_calibration_not_reused_for_polariser(self):
        with self.assertRaisesRegex(ValueError, "waveplate Malus calibration"):
            ScanRequest(sample_angles_deg=(0,), intensity_values=(2,), power_control_optic="linear_polariser",
                        power_calibration_path=Path("old_waveplate.json"))
        with self.assertRaisesRegex(ValueError, "waveplate Malus calibration"):
            TargetPowerRequest(target_power_mw=2, waveplate_min_deg=0, waveplate_max_deg=10,
                               power_control_optic="linear_polariser", power_calibration_path=Path("old.json"))

    def test_second_stage_polariser_requires_per_angle_power(self):
        with self.assertRaisesRegex(ValueError, "at every rotation angle"):
            ScanRequest(sample_angles_deg=(0, 90), intensity_values=(2,), rotation_target="linear_polariser")
        request = ScanRequest(sample_angles_deg=(0, 90), intensity_values=(2,), rotation_target="linear_polariser",
                              power_measurement_cadence="per_rotation_point")
        self.assertEqual(request.rotation_angle_label, "Polariser mount angle")
        self.assertTrue(request.optics_metadata["input_polarisation_changes_with_rotation"])

    def make_backend(self, *, unsafe_angle=None):
        devices, events = {}, []

        class Stage(FakeStage):
            def __init__(self, serial, name, maximum_velocity):
                super().__init__(serial, name, maximum_velocity)
                devices["waveplate" if "waveplate" in name.lower() else "sample"] = self

            def move_to(self, angle):
                assert devices["shutter"].is_closed
                events.append(("move", "waveplate" if self is devices["waveplate"] else "sample", angle))
                super().move_to(angle)

        class Shutter(FakeShutter):
            def __init__(self, serial, name):
                super().__init__(serial, name)
                devices["shutter"] = self

        class PI(FakePIStage):
            def __init__(self, serial):
                super().__init__(serial)
                devices["pi"] = self

            def move_absolute_mm(self, position):
                assert devices["shutter"].is_closed
                events.append(("probe", position))
                super().move_absolute_mm(position)

        class Spectrometer(FakeSpectrometer):
            def acquire(self, *, averages=1):
                assert devices["pi"].position_mm == -12
                assert not devices["shutter"].is_closed
                events.append(("spectrum", devices["sample"].position))
                return super().acquire(averages=averages)

        class Meter(FakePowerMeter):
            def acquire_trace(self, duration_s, *, poll_interval_s):
                assert devices["pi"].position_mm == 12
                assert not devices["shutter"].is_closed
                angle = devices["sample"].position
                events.append(("power", angle))
                power = (10 + devices["waveplate"].position + angle * 0.001) / 1000
                if unsafe_angle is not None and angle >= unsafe_angle:
                    power = 0.1
                sample = PowerSample(batch_index=0, index_in_batch=0, raw_value=power,
                                     raw_timestamp=1, raw_status=0, power_w=power,
                                     timestamp_s=1, valid_for_statistics=True)
                return PowerTrace(samples=(sample,), batch_sizes=(1,), requested_duration_s=duration_s,
                                  elapsed_duration_s=duration_s, started_at_unix_s=1,
                                  device_serial="FAKE", sensor_serial="FAKE")

        backend = SpectrometerCampaignBackend(spectrometer_factory=Spectrometer, stage_factory=Stage,
                                              shutter_factory=Shutter, pi_stage_factory=PI, power_meter_factory=Meter)
        backend.connect_all(lambda _: None)
        backend.set_operator_settings({"rotation_readback_tolerance_deg": 0.05,
                                       "probe_in_position_mm": 12, "probe_out_position_mm": -12,
                                       "power_measurement_duration_s": 0.01, "power_settle_time_s": 0,
                                       "power_poll_interval_s": 0.01})
        return backend, events

    def test_per_angle_measurement_after_motion_and_before_replicates(self):
        backend, events = self.make_backend()
        with tempfile.TemporaryDirectory() as temporary:
            request = ScanRequest(sample_angles_deg=(0, 90, 180), intensity_values=(2,),
                                  intensity_mode="waveplate_angle_deg", spectra_per_point=2,
                                  acquire_background=False, output_directory=Path(temporary),
                                  power_control_optic="linear_polariser", power_measurement_cadence="per_rotation_point")
            try:
                self.assertTrue(backend.run_scan(request, publish_snapshot=lambda _: None,
                                                 publish_measurement=lambda *_: None, publish_log=lambda _: None))
                dataset = load_experiment(next(Path(temporary).iterdir()))
                self.assertEqual(len(dataset), 6)
                self.assertEqual(len(dataset.power_traces), 3)
                self.assertEqual(len(dataset.power_attempts), 3)
                self.assertEqual([event for event in events if event[0] == "power"], [("power", 0), ("power", 90), ("power", 180)])
                for angle in (0, 90, 180):
                    self.assertLess(events.index(("move", "sample", angle)), events.index(("power", angle)))
                    self.assertLess(events.index(("power", angle)), events.index(("spectrum", angle)))
                for index in (0, 2, 4):
                    first, second = dataset[index:index + 2]
                    self.assertEqual(first.power_trace_id, second.power_trace_id)
                    self.assertAlmostEqual(first.power_mw, 12 + first.sample_angle_deg * 0.001)
                    self.assertEqual(first.metadata["power_measurement_cadence"], "per_rotation_point")
                    self.assertEqual(first.metadata["power_control"]["optic"], "linear_polariser")
                self.assertEqual(len({row.power_trace_id for row in dataset}), 3)
                self.assertTrue(all(attempt.cadence == "per_rotation_point" for attempt in dataset.power_attempts))
                self.assertTrue(backend.snapshot().probe_out)
                self.assertTrue(backend.snapshot().shutter_closed)
            finally:
                backend.safe_disconnect(lambda _: None)

    def test_target_is_set_once_then_measured_without_retuning(self):
        backend, events = self.make_backend()
        with tempfile.TemporaryDirectory() as temporary:
            request = ScanRequest(sample_angles_deg=(0, 30, 60), intensity_values=(12,),
                                  waveplate_min_deg=0, waveplate_max_deg=10, target_tolerance_mw=0.01,
                                  acquire_background=False, output_directory=Path(temporary),
                                  power_measurement_cadence="per_rotation_point")
            try:
                backend.run_scan(request, publish_snapshot=lambda _: None,
                                 publish_measurement=lambda *_: None, publish_log=lambda _: None)
                data = load_experiment(next(Path(temporary).iterdir()))
                self.assertEqual(len([event for event in events if event[:2] == ("move", "waveplate")]), 3)
                self.assertEqual(len(data.power_traces), 6)  # Three feedback plus three angle measurements.
                self.assertTrue(all(row.target_power_mw == 12 for row in data))
                self.assertTrue(all(row.waveplate_angle_deg == 2 for row in data))
                self.assertAlmostEqual(data[-1].power_mw, 12.06)
            finally:
                backend.safe_disconnect(lambda _: None)

    def test_unsafe_point_aborts_before_spectrum_and_preserves_previous_point(self):
        backend, events = self.make_backend(unsafe_angle=90)
        with tempfile.TemporaryDirectory() as temporary:
            request = ScanRequest(sample_angles_deg=(0, 90, 180), intensity_values=(2,),
                                  intensity_mode="waveplate_angle_deg", spectra_per_point=2,
                                  acquire_background=False, output_directory=Path(temporary),
                                  power_measurement_cadence="per_rotation_point")
            try:
                with self.assertRaisesRegex(RuntimeError, "safety check failed"):
                    backend.run_scan(request, publish_snapshot=lambda _: None,
                                     publish_measurement=lambda *_: None, publish_log=lambda _: None)
                data = load_experiment(next(Path(temporary).iterdir()))
                self.assertEqual(len(data), 2)
                self.assertEqual(data.power_attempts[-1].status, "over_limit")
                self.assertEqual(data.power_attempts[-1].metadata["rotation_angle_deg"], 90)
                self.assertNotIn(("spectrum", 90), events)
                self.assertTrue(backend.snapshot().probe_out)
                self.assertTrue(backend.snapshot().shutter_closed)
            finally:
                backend.safe_disconnect(lambda _: None)

    def test_cancel_does_not_start_next_angle_or_power_measurement(self):
        backend, events = self.make_backend()
        with tempfile.TemporaryDirectory() as temporary:
            request = ScanRequest(sample_angles_deg=(0, 90), intensity_values=(2,),
                                  intensity_mode="waveplate_angle_deg", acquire_background=False,
                                  power_measurement_cadence="per_rotation_point", output_directory=Path(temporary))
            try:
                self.assertFalse(backend.run_scan(request, publish_snapshot=lambda _: None,
                                                  publish_measurement=lambda *_: backend.request_cancel(), publish_log=lambda _: None))
                self.assertNotIn(("move", "sample", 90), events)
                self.assertNotIn(("power", 90), events)
            finally:
                backend.safe_disconnect(lambda _: None)

    def test_simulation_persists_point_power_and_optics(self):
        backend = SimulatedCampaignBackend()
        backend.connect_all(lambda _: None)
        with tempfile.TemporaryDirectory() as temporary:
            request = ScanRequest(sample_angles_deg=(0, 45, 90), intensity_values=(10,),
                                  intensity_mode="waveplate_angle_deg", rotation_target="linear_polariser",
                                  power_measurement_cadence="per_rotation_point", spectra_per_point=2,
                                  acquire_background=False, output_directory=Path(temporary))
            backend.run_scan(request, publish_snapshot=lambda _: None,
                             publish_measurement=lambda *_: None, publish_log=lambda _: None)
            data = load_experiment(next(Path(temporary).iterdir()))
            self.assertEqual(len(data.power_attempts), 3)
            self.assertEqual(len(data.power_traces), 3)
            self.assertGreater(data[0].power_mw, data[-1].power_mw)
            self.assertEqual(data.config["rotation_target"], "linear_polariser")
            self.assertTrue(data[-1].metadata["optics"]["input_polarisation_changes_with_rotation"])
            analysed = analyse_run(data.root, use_background=False, window_half_width_nm=10)
            self.assertTrue(any("polarisation" in warning for warning in analysed.warnings))


if __name__ == "__main__":
    unittest.main()
