"""Compare a folder of saved intensity scans without connecting hardware.

Example:
    python -m tools.compare_intensity_scans "C:\\path\\to\\runs" --use-background
"""

from __future__ import annotations

import argparse
import csv
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import platform

import numpy as np

from analysis.harmonic_analysis import ANALYSIS_FORMAT_VERSION
from analysis.scan_comparison import analyse_run, comparison_angles, discover_runs


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def source_checksums(root: Path) -> dict[str, str]:
    paths = [path for path in root.iterdir() if path.is_file() and path.suffix in {".csv", ".json"}]
    for name in ("spectra", "backgrounds", "power_measurements"):
        paths.extend((root / name).glob("*.npz"))
    return {path.relative_to(root).as_posix(): sha256(path) for path in sorted(paths)}


def write_csv(path: Path, rows: list[dict], fields: list[str]) -> None:
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def run_comparison(
    folder: Path, output: Path, *, use_background: bool, harmonic: str = "H5",
    background_name: str = "pre_scan_dark", window_half_width_nm: float | None = None,
    sample_angle: float | None = None,
) -> Path:
    """Validate all inputs, then create a new reproducible analysis directory."""
    output = output.expanduser().resolve()
    if output.exists():
        raise ValueError(f"Output already exists; choose a new directory to preserve earlier analysis: {output}")
    paths = discover_runs(folder)
    if any(output == path or path in output.parents for path in paths):
        raise ValueError("Choose an output folder outside the original run directories.")
    checksums = {path: source_checksums(path) for path in paths}
    runs = tuple(sorted((analyse_run(
        path, harmonic=harmonic, use_background=use_background,
        background_name=background_name, window_half_width_nm=window_half_width_nm,
    ) for path in paths), key=lambda run: (run.driving_wavelength_nm, run.dataset.root.name)))
    roles = {run.dataset.config.get("rotation_target", "sample") for run in runs}
    if len(roles) > 1:
        raise ValueError("Runs use different rotation-stage roles; compare like sample geometries separately.")
    angles = comparison_angles(runs, sample_angle)
    for path in paths:
        if source_checksums(path) != checksums[path]:
            raise ValueError(f"Input changed while reading {path}; wait for the scan/copy to finish.")

    import matplotlib as mpl
    mpl.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages
    from plotting.publication_style import apply_publication_style
    from plotting.scan_comparison_plots import plot_power_comparison, plot_spectral_check

    output.mkdir(parents=True, exist_ok=False)
    points = [asdict(point) for run in runs for point in run.points
              if any(np.isclose(point.sample_angle_deg, angle, rtol=0, atol=1e-6) for angle in angles)]
    write_csv(output / "points.csv", points, list(points[0]))
    replicates, excluded = [], []
    for run in runs:
        reasons = {item["measurement_number"]: item["reason"] for item in run.excluded}
        for row in run.results:
            reason = reasons.get(row.measurement_number, "")
            if not reason and not any(np.isclose(row.sample_angle_deg, angle, rtol=0, atol=1e-6) for angle in angles):
                reason = "sample_angle_not_selected"
            record = {"run_id": run.dataset.root.name, "driving_wavelength_nm": run.driving_wavelength_nm,
                      **row.as_dict(), "used_in_plot": not bool(reason), "exclusion_reason": reason,
                      "signal_rate": row.integrated_signal * 1000 / row.integration_time_ms
                      if row.integration_time_ms > 0 else None}
            replicates.append(record)
            if reason:
                excluded.append({"run_id": run.dataset.root.name,
                                 "measurement_number": row.measurement_number, "reason": reason})
    write_csv(output / "replicates.csv", replicates, list(replicates[0]))
    write_csv(output / "excluded_measurements.csv", excluded, ["run_id", "measurement_number", "reason"])

    with mpl.rc_context():
        apply_publication_style()
        for angle in angles:
            suffix = "" if len(angles) == 1 else f"_angle_{angle:g}"
            for raw in ((False, True) if use_background else (False,)):
                name = harmonic.lower() + "_vs_power" + ("_raw" if raw else "") + suffix
                figure, _ = plot_power_comparison(runs, angle=angle, raw=raw)
                try:
                    for extension in ("png", "pdf", "svg"):
                        figure.savefig(output / f"{name}.{extension}")
                finally:
                    plt.close(figure)
        with PdfPages(output / "spectral_window_checks.pdf") as document:
            for run in runs:
                for angle in angles:
                    figure = plot_spectral_check(run, angle=angle, use_background=use_background)
                    try:
                        document.savefig(figure)
                    finally:
                        plt.close(figure)

    notes = [
        "Horizontal axis: achieved measured power; requested setpoints are never substituted.",
        "Signal: trapezoidal harmonic integral divided by exposure duration in seconds (counts nm/s).",
        "Stored spectra are already arithmetic averages; do not divide by internal averages or replicate count again.",
        "Vertical bars: sample SEM across independent saved spectra, excluding shared-background/systematic uncertainty.",
        "Horizontal bars: recorded power population STD, without division by sqrt(number of spectra).",
        "Independent power acquisitions remain separate points even when their targets are equal.",
        "Background-subtracted negative values are preserved; no maximum normalisation, log clipping, or automatic fit.",
        "No filter-transmission or wavelength-dependent detector-response correction: this is a detector-signal proxy for yield.",
        "No intensity/fluence conversion: use calibrated spot size and the appropriate temporal/beam conventions later.",
        "The spectral-window diagnostic interpolates curves for display only; numerical integrals use original detector arrays.",
    ]
    report = [f"# {harmonic.upper()} signal versus measured power", "",
              f"Background subtraction: {'saved ' + background_name if use_background else 'explicitly disabled'}.", "",
              "| Driving wavelength | Harmonic window | Saved spectra | Internal averages | Source |",
              "| --- | --- | ---: | --- | --- |"]
    run_records = []
    for run in runs:
        root = run.dataset.root
        report.append(f"| {run.driving_wavelength_nm:g} nm | {run.window.wavelength_min_nm:g}–"
                      f"{run.window.wavelength_max_nm:g} nm | {len(run.results)} | "
                      f"{', '.join(str(n) for n in sorted({row.averages for row in run.results}))} | {root.name} |")
        run_records.append({"source_experiment": str(root), "driving_wavelength_nm": run.driving_wavelength_nm,
                            "optics": run.dataset.config.get("optics", {}),
                            "window": asdict(run.window), "measurements": len(run.results),
                            "plotted_groups": sum(point["run_id"] == root.name for point in points),
                            "warnings": list(run.warnings), "source_sha256": checksums[root]})
    report += ["", "## Interpretation", ""] + [f"- {note}" for note in notes]
    report += ["", "## Input checks", ""]
    for run in runs:
        report += [f"- {run.driving_wavelength_nm:g} nm: {warning}" for warning in run.warnings]
    report += ["", "## Outputs", "",
               "- Main comparison: `h5_vs_power.png/pdf/svg` (or the chosen harmonic).",
               "- Raw-signal comparison: `h5_vs_power_raw.png/pdf/svg` when background subtraction is enabled.",
               "- `points.csv`: exact grouped means and error bars plotted; full precision retained.",
               "- `replicates.csv`: all extracted measurements and explicit inclusion/exclusion reasons.",
               "- `spectral_window_checks.pdf`: raw/dark-subtracted spectra and shaded integration windows.",
               "- `analysis_recipe.json`: source hashes, corrections, units, grouping and software versions.",
               "", "Original run files were read only. A non-positive value is not replaced or clipped."]
    (output / "analysis_summary.md").write_text("\n".join(report) + "\n", encoding="utf-8")
    recipe = {
        "comparison_format_version": 1, "analysis_format_version": ANALYSIS_FORMAT_VERSION,
        "created_utc": datetime.now(timezone.utc).isoformat(), "entry_point": "tools.compare_intensity_scans",
        "harmonic": harmonic.upper(), "sample_angles_deg": list(angles),
        "window_mode": "saved_per_run" if window_half_width_nm is None else "driving_wavelength_over_order",
        "window_half_width_nm": window_half_width_nm,
        "background": {"applied": use_background, "name": background_name if use_background else None},
        "transmission_correction": {"applied": False}, "detector_response_correction": {"applied": False},
        "intensity_conversion": {"applied": False}, "normalisation_by_maximum": False,
        "signal_unit": "counts*nm/s", "x_coordinate": "power_mw", "notes": notes, "runs": run_records,
        "software": {"python": platform.python_version(), "numpy": np.__version__, "matplotlib": mpl.__version__},
        "outputs_sha256": {path.name: sha256(path) for path in sorted(output.iterdir()) if path.is_file()},
    }
    recipe_path = output / "analysis_recipe.json"
    recipe_path.write_text(json.dumps(recipe, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    (output / "analysis_recipe.sha256").write_text(sha256(recipe_path) + "\n", encoding="ascii")
    return output


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Compare saved harmonic intensity scans across driving wavelengths; no hardware.")
    parser.add_argument("folder", type=Path, help="Folder containing runs, or one run folder.")
    parser.add_argument("--harmonic", default="H5", help="Harmonic order (default H5).")
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument("--use-background", action="store_true", help="Subtract matching saved dark spectra.")
    choice.add_argument("--no-background", action="store_true", help="Explicitly compare raw spectra.")
    parser.add_argument("--background-name", default="pre_scan_dark")
    parser.add_argument("--window-half-width-nm", type=float, help="Override saved windows around driving wavelength/harmonic order.")
    parser.add_argument("--sample-angle", type=float, help="Select a common sample angle if runs contain different angle sets.")
    parser.add_argument("--output", type=Path, help="New output directory (default results/analysis/comparison_<timestamp>).")
    args = parser.parse_args(argv)
    output = args.output or Path("results") / "analysis" / ("comparison_" + datetime.now().strftime("%Y%m%d_%H%M%S_%f"))
    try:
        result = run_comparison(args.folder, output, use_background=args.use_background,
                                harmonic=args.harmonic, background_name=args.background_name,
                                window_half_width_nm=args.window_half_width_nm, sample_angle=args.sample_angle)
    except (ValueError, KeyError, OSError) as error:
        parser.exit(2, f"Analysis failed: {error}\n")
    print(f"Analysis saved to: {result}")
    print("Open analysis_summary.md for settings, quality checks and output files.")


if __name__ == "__main__":
    main()
