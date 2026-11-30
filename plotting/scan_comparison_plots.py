"""Publication figures for offline wavelength-dependent harmonic comparisons."""

from __future__ import annotations

import matplotlib.pyplot as plt
from matplotlib.axes import Axes
from matplotlib.figure import Figure
import numpy as np

from analysis.scan_comparison import RunComparison
from plotting.publication_style import TWO_PANEL_FIGSIZE


def plot_power_comparison(
    runs: tuple[RunComparison, ...], *, angle: float, raw: bool = False,
) -> tuple[Figure, Axes]:
    """Plot the exact exported point means, SEMs and recorded power STDs."""
    figure, axes = plt.subplots()
    for run in runs:
        points = sorted((point for point in run.points
                         if np.isclose(point.sample_angle_deg, angle, rtol=0, atol=1e-6)),
                        key=lambda point: point.power_mw)
        label = f"{run.driving_wavelength_nm:g} nm"
        if sum(other.driving_wavelength_nm == run.driving_wavelength_nm for other in runs) > 1:
            label += f" ({run.dataset.root.name})"
        axes.errorbar(
            [point.power_mw for point in points],
            [point.raw_signal_mean_rate if raw else point.signal_mean_rate for point in points],
            xerr=[point.power_std_mw if point.power_std_mw is not None else 0 for point in points],
            yerr=[(point.raw_signal_sem_rate if raw else point.signal_sem_rate) or 0 for point in points],
            marker="o", capsize=2, label=label,
        )
    axes.set_xlabel("Measured incident power (mW)")
    corrected = not raw and runs[0].results[0].background_subtracted
    label = ("Dark-subtracted " if corrected else "Raw ") + runs[0].window.name + " signal"
    axes.set_ylabel(label + "\n" + r"(counts nm s$^{-1}$)")
    axes.legend(title="Driving wavelength")
    axes.grid(True)
    axes.ticklabel_format(axis="y", style="sci", scilimits=(-3, 4), useMathText=True)
    figure.tight_layout()
    return figure, axes


def plot_spectral_check(run: RunComparison, *, angle: float, use_background: bool) -> Figure:
    """Show the integration window and power-dependent spectra for visual review.

    Diagnostic curves are interpolated for display only. Quantitative harmonic
    integrals use the original arrays through analyse_dataset.
    """
    figure, axes = plt.subplots(1, 2, figsize=TWO_PANEL_FIGSIZE)
    background = run.dataset.get_background(run.results[0].background_name or "pre_scan_dark") if use_background else None
    first = run.dataset.measurements[0].spectrum
    left = max(float(first.wavelengths[0]), run.window.wavelength_min_nm - 15)
    right = min(float(first.wavelengths[-1]), run.window.wavelength_max_nm + 15)
    x = np.linspace(left, right, 512)
    background_rate = np.zeros_like(x) if background is None else (
        np.interp(x, background.spectrum.wavelengths, background.spectrum.intensities)
        * 1000 / background.spectrum.integration_time_ms
    )
    excluded = {item["measurement_number"] for item in run.excluded}
    for point in run.points:
        if not np.isclose(point.sample_angle_deg, angle, rtol=0, atol=1e-6):
            continue
        rows = [row for row in run.results if row.measurement_number not in excluded
                and row.sample_angle_deg == point.sample_angle_deg
                and row.power_mw == point.power_mw
                and row.target_power_mw == point.target_power_mw
                and row.power_measurement_id == point.power_measurement_id
                and row.power_trace_id == point.power_trace_id]
        spectra = [run.dataset.measurements[row.measurement_number - 1].spectrum for row in rows]
        mean = np.mean([np.interp(x, spectrum.wavelengths, spectrum.intensities)
                        * 1000 / spectrum.integration_time_ms for spectrum in spectra], axis=0)
        axes[0].plot(x, mean, label=f"{point.power_mw:.3g} mW")
        axes[1].plot(x, mean - background_rate, label=f"{point.power_mw:.3g} mW")
    if background is not None:
        axes[0].plot(x, background_rate, "k--", label="Saved dark")
    for axis in axes:
        axis.axvspan(run.window.wavelength_min_nm, run.window.wavelength_max_nm,
                     color="grey", alpha=0.12)
        axis.set_xlabel("Wavelength (nm)")
        axis.set_ylabel(r"Spectral signal (counts s$^{-1}$)")
        axis.grid(True)
        axis.legend()
    axes[0].set_title(f"{run.driving_wavelength_nm:g} nm driving: raw")
    axes[1].set_title("Saved-dark subtraction" if background is not None else "No background subtraction")
    figure.tight_layout()
    return figure
