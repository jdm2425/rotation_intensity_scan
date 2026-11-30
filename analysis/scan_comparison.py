"""Offline comparison of measured-power scans at different driving wavelengths.

Harmonic extraction remains owned by harmonic_analysis. This layer groups its
results by independent power acquisition and converts detector counts to rates.
It never derives achieved power or intensity from a requested target.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import math
import re

import numpy as np

from analysis.harmonic_analysis import HarmonicResult, HarmonicWindow, analyse_dataset
from data.data_loader import load_experiment
from data.experiment_dataset import ExperimentDataset


@dataclass(frozen=True, slots=True)
class ComparisonPoint:
    run_id: str
    driving_wavelength_nm: float
    harmonic: str
    wavelength_min_nm: float
    wavelength_max_nm: float
    sample_angle_deg: float
    target_power_mw: float | None
    power_mw: float
    power_std_mw: float | None
    power_measurement_id: str | None
    power_trace_id: str | None
    signal_mean_rate: float
    signal_std_rate: float | None
    signal_sem_rate: float | None
    raw_signal_mean_rate: float
    raw_signal_sem_rate: float | None
    n_replicates: int
    n_exposures: int


@dataclass(frozen=True, slots=True)
class RunComparison:
    dataset: ExperimentDataset
    driving_wavelength_nm: float
    window: HarmonicWindow
    results: tuple[HarmonicResult, ...]
    points: tuple[ComparisonPoint, ...]
    excluded: tuple[dict, ...]
    warnings: tuple[str, ...]


def discover_runs(folder: Path) -> tuple[Path, ...]:
    """Use one run or immediate child runs, avoiding accidental recursion."""
    folder = folder.expanduser().resolve()
    if not folder.is_dir():
        raise ValueError(f"Input folder does not exist: {folder}")
    if (folder / "measurements.csv").is_file():
        return (folder,)
    runs = tuple(sorted(path for path in folder.iterdir()
                        if path.is_dir() and (path / "measurements.csv").is_file()))
    if not runs:
        raise ValueError(f"No run folders containing measurements.csv found in {folder}")
    return runs


def _finite_positive(value: object) -> bool:
    return isinstance(value, (int, float)) and math.isfinite(value) and value > 0


def _summary(values: list[float]) -> tuple[float, float | None, float | None]:
    mean = float(np.mean(values))
    if len(values) == 1:
        return mean, None, None
    std = float(np.std(values, ddof=1))
    return mean, std, std / math.sqrt(len(values))


def group_results(
    results: tuple[HarmonicResult, ...], *, run_id: str,
    driving_wavelength_nm: float,
) -> tuple[tuple[ComparisonPoint, ...], tuple[dict, ...]]:
    """Group spectra sharing a power acquisition, keeping independent ones apart.

    Horizontal uncertainty is the recorded power population STD, not an SEM
    inferred from the number of spectra which reuse that power measurement.
    """
    groups: dict[tuple, list[HarmonicResult]] = {}
    excluded = []
    for row in results:
        reason = None
        if not _finite_positive(row.power_mw):
            reason = "missing_or_invalid_achieved_power"
        elif row.power_measurement_status not in {None, "measured", "measured_with_invalid_samples"}:
            reason = "unsafe_or_failed_power_measurement"
        elif row.window_saturated:
            reason = "harmonic_window_saturated"
        elif not _finite_positive(row.integration_time_ms):
            reason = "invalid_integration_time"
        elif not math.isfinite(row.integrated_signal) or not math.isfinite(row.raw_integrated_signal):
            reason = "nonfinite_harmonic_signal"
        if reason:
            excluded.append({"measurement_number": row.measurement_number, "reason": reason})
            continue
        identity = row.power_measurement_id or row.power_trace_id
        key = (row.sample_angle_deg, row.target_power_mw, identity, row.power_mw)
        groups.setdefault(key, []).append(row)

    points = []
    for rows in groups.values():
        first = rows[0]
        recorded_std = {row.power_std_mw for row in rows}
        if len(recorded_std) != 1:
            raise ValueError(f"Inconsistent power uncertainty within one acquisition in {run_id}.")
        if first.power_std_mw is not None and (
            not math.isfinite(first.power_std_mw) or first.power_std_mw < 0
        ):
            raise ValueError(f"Invalid recorded power STD in {run_id}.")
        if len({(row.wavelength_min_nm, row.wavelength_max_nm, row.harmonic) for row in rows}) != 1:
            raise ValueError(f"Cannot combine different harmonic windows in one point: {run_id}")
        mean, std, sem = _summary([row.integrated_signal * 1000 / row.integration_time_ms for row in rows])
        raw_mean, _, raw_sem = _summary([
            row.raw_integrated_signal * 1000 / row.integration_time_ms for row in rows
        ])
        points.append(ComparisonPoint(
            run_id=run_id, driving_wavelength_nm=driving_wavelength_nm,
            harmonic=first.harmonic, wavelength_min_nm=first.wavelength_min_nm,
            wavelength_max_nm=first.wavelength_max_nm, sample_angle_deg=first.sample_angle_deg,
            target_power_mw=first.target_power_mw, power_mw=float(first.power_mw),
            power_std_mw=first.power_std_mw, power_measurement_id=first.power_measurement_id,
            power_trace_id=first.power_trace_id, signal_mean_rate=mean,
            signal_std_rate=std, signal_sem_rate=sem, raw_signal_mean_rate=raw_mean,
            raw_signal_sem_rate=raw_sem, n_replicates=len(rows),
            n_exposures=sum(row.averages for row in rows),
        ))
    return tuple(sorted(points, key=lambda p: (p.sample_angle_deg, p.power_mw))), tuple(excluded)


def analyse_run(
    root: Path, *, harmonic: str = "H5", use_background: bool,
    background_name: str = "pre_scan_dark", window_half_width_nm: float | None = None,
) -> RunComparison:
    """Use a run's saved driving wavelength and harmonic window explicitly."""
    harmonic = harmonic.upper().strip()
    match = re.fullmatch(r"H([1-9][0-9]*)", harmonic)
    if match is None:
        raise ValueError("Harmonic must be an order such as H5 or H7.")
    dataset = load_experiment(root)
    driving = dataset.config.get("driving_wavelength_nm")
    if not _finite_positive(driving):
        raise ValueError(f"Run {root.name} has no valid saved driving_wavelength_nm; do not infer it from its filename.")
    if not len(dataset):
        raise ValueError(f"Run contains no completed spectra: {root}")
    expected_center = float(driving) / int(match.group(1))
    if window_half_width_nm is not None:
        if not _finite_positive(window_half_width_nm):
            raise ValueError("Window half-width must be finite and positive.")
        window = HarmonicWindow.from_center(harmonic, center_nm=expected_center,
                                            half_width_nm=window_half_width_nm)
    else:
        windows = [record for record in dataset.config.get("harmonic_windows", [])
                   if str(record.get("name", "")).upper() == harmonic]
        if len(windows) != 1:
            raise ValueError(f"Run {root.name} needs one saved {harmonic} window, or pass --window-half-width-nm.")
        window = HarmonicWindow(harmonic, float(windows[0]["wavelength_min_nm"]),
                                float(windows[0]["wavelength_max_nm"]))
        if not window.wavelength_min_nm <= expected_center <= window.wavelength_max_nm:
            raise ValueError(f"Saved {harmonic} window in {root.name} does not contain {expected_center:g} nm.")
    try:
        background = dataset.get_background(background_name) if use_background else None
    except KeyError as error:
        raise ValueError(f"Missing matching background {background_name!r} in {root.name}; use --no-background deliberately.") from error
    # Existing extraction validates wavelength grids, detector serial,
    # integration time, correction flags, and transmission choices.
    results = tuple(analyse_dataset(dataset, [window], background=background))
    points, excluded = group_results(results, run_id=root.name, driving_wavelength_nm=float(driving))
    if not points:
        raise ValueError(f"No usable measured-power {harmonic} points in {root.name}; check power and window saturation.")
    warnings = []
    optics = dataset.config.get("optics", {})
    if optics.get("input_polarisation_changes_with_power_setting") or optics.get("input_polarisation_changes_with_rotation"):
        warnings.append(
            "This optical configuration changes input polarisation with a power or rotation setting. "
            "Retain both physical mount angles and account for their relative polarisation reference in comparisons."
        )
    negative = sum(point.signal_mean_rate <= 0 for point in points)
    if negative:
        warnings.append(f"{negative} non-positive mean signal(s); signed values retained, no log transform or clipping.")
    if any(row.saturated for row in results):
        warnings.append("Detector saturation occurs somewhere; only saturation inside the harmonic window excludes a row.")
    if excluded:
        warnings.append(f"Excluded {len(excluded)} row(s); see excluded_measurements.csv.")
    if any(row.power_measurement_status == "measured_with_invalid_samples" for row in results):
        warnings.append("Some achieved powers use valid subsets of traces with invalid samples; inspect raw traces.")
    return RunComparison(dataset, float(driving), window, results, points, excluded, tuple(warnings))


def comparison_angles(runs: tuple[RunComparison, ...], selected: float | None = None) -> tuple[float, ...]:
    """Require comparable sample angles instead of silently mixing geometries."""
    if not runs:
        raise ValueError("At least one analysed run is required.")
    if selected is not None and not math.isfinite(selected):
        raise ValueError("Selected sample angle must be finite.")
    angles = (float(selected),) if selected is not None else tuple(sorted({
        point.sample_angle_deg for point in runs[0].points
    }))
    for run in runs:
        available = {point.sample_angle_deg for point in run.points}
        if any(not any(np.isclose(angle, value, rtol=0, atol=1e-6) for value in available)
               for angle in angles) or (selected is None and len(available) != len(angles)):
            raise ValueError(f"Sample angles differ between runs ({run.dataset.root.name}: {sorted(available)}); select a common --sample-angle.")
    return angles
