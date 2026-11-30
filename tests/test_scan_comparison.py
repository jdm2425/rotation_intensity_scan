"""Deterministic offline comparison tests; no hardware imports or connections."""

from __future__ import annotations

import csv
from dataclasses import replace
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import matplotlib as mpl
mpl.use("Agg")
import numpy as np

from analysis.measurement import Measurement
from analysis.scan_comparison import analyse_run, comparison_angles, discover_runs, group_results
from data.data_writer import DataWriter
from hardware.devices.spectrometer.spectrum import Spectrum
from plotting.publication_style import apply_publication_style
from tests.test_data_products import make_result
from tools.compare_intensity_scans import run_comparison, sha256


def result(**changes):
    row = make_result(1, sample_angle_deg=0, waveplate_angle_deg=3,
                      power_mw=1.3, target_power_mw=1.5, integrated_signal=10)
    parameters = {"integration_time_ms": 1000, "power_std_mw": 0.2,
                  "power_measurement_id": "shared", "power_measurement_status": "measured", **changes}
    return replace(row, **parameters)


def save_run(parent: Path, driving: float, *, averages: int = 1,
             background_name: str = "pre_scan_dark") -> Path:
    x = np.arange(-3., 4.) + driving / 5
    with DataWriter(output_directory=parent, experiment_name=f"synthetic_{driving:g}") as writer:
        writer.save_metadata(config={"driving_wavelength_nm": driving, "harmonic_windows": [
            {"name": "H5", "wavelength_min_nm": driving / 5 - 2,
             "wavelength_max_nm": driving / 5 + 2}]}, hardware_info={})
        writer.save_background(Spectrum(wavelengths=x.copy(), intensities=np.full(7, 10.),
                                        integration_time_ms=1000, serial="FAKE"), name=background_name)
        for amplitude in (2., 4.):
            spectrum = Spectrum(wavelengths=x.copy(), intensities=10 + amplitude * np.array([0, 0, 1, 2, 1, 0, 0]),
                                integration_time_ms=1000, serial="FAKE", averages=averages)
            measurement = Measurement(timestamp=1, sample_angle_deg=0, waveplate_angle_deg=3,
                                      power_mw=1.3, target_power_mw=1.5, power_std_mw=0.2,
                                      spectrum=spectrum)
            writer.save_result(measurement)
        return writer.experiment_directory.resolve()


class ScanComparisonTests(unittest.TestCase):
    def grouped(self, rows):
        return group_results(tuple(rows), run_id="test", driving_wavelength_nm=2000)

    def test_no_double_averaging_and_shared_power_uncertainty(self):
        a = result(averages=1)
        b = replace(a, measurement_number=2, averages=5, integrated_signal=14)
        points, excluded = self.grouped([a, b])
        point = points[0]
        self.assertEqual(excluded, ())
        self.assertEqual(point.power_mw, 1.3)
        self.assertEqual(point.target_power_mw, 1.5)
        self.assertEqual(point.signal_mean_rate, 12)
        self.assertAlmostEqual(point.signal_sem_rate, 2)
        self.assertEqual(point.power_std_mw, 0.2)
        self.assertEqual(point.n_replicates, 2)
        self.assertEqual(point.n_exposures, 6)

    def test_exposure_duration_normalisation(self):
        a = result()
        b = replace(a, measurement_number=2, integration_time_ms=2000, integrated_signal=20)
        points, _ = self.grouped([a, b])
        self.assertEqual(points[0].signal_mean_rate, 10)
        self.assertEqual(points[0].signal_sem_rate, 0)

    def test_negative_signal_is_retained(self):
        points, _ = self.grouped([result(integrated_signal=-2), result(integrated_signal=-4)])
        self.assertEqual(points[0].signal_mean_rate, -3)

    def test_missing_power_never_uses_target(self):
        for power in (None, float("nan"), 0, -1):
            points, excluded = self.grouped([result(power_mw=power)])
            self.assertEqual(points, ())
            self.assertEqual(excluded[0]["reason"], "missing_or_invalid_achieved_power")

    def test_harmonic_saturation_and_bad_power_excluded_but_global_saturation_retained(self):
        points, excluded = self.grouped([
            result(saturated=True, window_saturated=False),
            result(window_saturated=True), result(power_measurement_status="over_limit"),
        ])
        self.assertEqual(len(points), 1)
        self.assertEqual(points[0].n_replicates, 1)
        self.assertIsNone(points[0].signal_sem_rate)
        self.assertEqual(len(excluded), 2)

    def test_independent_power_attempts_are_not_pooled(self):
        points, _ = self.grouped([result(), result(power_measurement_id="another")])
        self.assertEqual(len(points), 2)
        self.assertTrue(all(point.n_replicates == 1 for point in points))

    def test_inconsistent_power_uncertainty_fails(self):
        with self.assertRaisesRegex(ValueError, "Inconsistent power uncertainty"):
            self.grouped([result(), result(power_std_mw=0.3)])

    def test_moving_windows_and_different_averages(self):
        with tempfile.TemporaryDirectory() as temporary:
            parent = Path(temporary)
            first = analyse_run(save_run(parent, 2000), use_background=True)
            second = analyse_run(save_run(parent, 2100, averages=5), use_background=True)
            self.assertEqual(first.window.wavelength_min_nm, 398)
            self.assertEqual(second.window.wavelength_min_nm, 418)
            self.assertEqual(first.points[0].signal_mean_rate, second.points[0].signal_mean_rate)
            self.assertEqual(comparison_angles((first, second)), (0.,))
            other = replace(second, points=(replace(second.points[0], sample_angle_deg=90),))
            with self.assertRaisesRegex(ValueError, "Sample angles differ"):
                comparison_angles((first, other))

    def test_missing_metadata_and_background_mismatch_are_actionable(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = save_run(Path(temporary), 2000)
            config = root / "config.json"
            data = json.loads(config.read_text())
            data.pop("driving_wavelength_nm")
            config.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, "driving_wavelength_nm"):
                analyse_run(root, use_background=True)

    def test_explicit_window_override(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = save_run(Path(temporary), 2000)
            run = analyse_run(root, use_background=False, window_half_width_nm=1)
            self.assertEqual(run.window.wavelength_min_nm, 399)
            with self.assertRaisesRegex(ValueError, "half-width"):
                analyse_run(root, use_background=False, window_half_width_nm=-1)

    def test_publication_style_exact_settings_and_restoration(self):
        original = mpl.rcParams["font.size"]
        with mpl.rc_context():
            apply_publication_style()
            self.assertEqual(mpl.rcParams["font.size"], 7)
            self.assertEqual(tuple(mpl.rcParams["figure.figsize"]), (3.4, 2.6))
            self.assertEqual(mpl.rcParams["savefig.dpi"], 300)
            self.assertEqual(mpl.rcParams["xtick.direction"], "in")
            self.assertEqual(mpl.rcParams["svg.fonttype"], "none")
        self.assertEqual(mpl.rcParams["font.size"], original)

    def test_end_to_end_files_hashes_no_overwrite_and_originals_unchanged(self):
        with tempfile.TemporaryDirectory() as temporary:
            parent = Path(temporary)
            inputs = parent / "input"
            roots = [save_run(inputs, value, background_name="my_dark") for value in (2000, 2100)]
            originals = {path: sha256(path) for root in roots for path in root.rglob("*") if path.is_file()}
            self.assertEqual(len(discover_runs(inputs)), 2)
            output = run_comparison(inputs, parent / "output", use_background=True, background_name="my_dark")
            with (output / "points.csv").open(newline="") as stream:
                points = list(csv.DictReader(stream))
            self.assertEqual(len(points), 2)
            self.assertEqual({row["power_mw"] for row in points}, {"1.3"})
            self.assertEqual({row["n_replicates"] for row in points}, {"2"})
            recipe = json.loads((output / "analysis_recipe.json").read_text())
            self.assertEqual(recipe["background"]["name"], "my_dark")
            for name, checksum in recipe["outputs_sha256"].items():
                self.assertEqual(sha256(output / name), checksum)
            self.assertEqual((output / "analysis_recipe.sha256").read_text().strip(), sha256(output / "analysis_recipe.json"))
            self.assertTrue((output / "h5_vs_power.pdf").read_bytes().startswith(b"%PDF"))
            self.assertIn("<text", (output / "h5_vs_power.svg").read_text())
            self.assertTrue((output / "spectral_window_checks.pdf").is_file())
            self.assertTrue(all(sha256(path) == value for path, value in originals.items()))
            with self.assertRaisesRegex(ValueError, "already exists"):
                run_comparison(inputs, output, use_background=True)
            with self.assertRaisesRegex(ValueError, "outside the original"):
                run_comparison(roots[0], roots[0] / "analysis", use_background=True)

    def test_changed_input_refused_before_outputs_created(self):
        with tempfile.TemporaryDirectory() as temporary:
            parent = Path(temporary)
            root = save_run(parent / "input", 2000)
            output = parent / "output"
            with patch("tools.compare_intensity_scans.source_checksums", side_effect=[{"x": "a"}, {"x": "b"}]):
                with self.assertRaisesRegex(ValueError, "Input changed"):
                    run_comparison(root, output, use_background=True)
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
