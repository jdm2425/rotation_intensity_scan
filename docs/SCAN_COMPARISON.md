# Comparing harmonic intensity scans

This is an offline workflow. It reads completed experiment folders and never
constructs a hardware manager, connects devices, or changes raw run files.

## One folder, one command

Put the desired run folders directly inside one parent folder. Each run must
contain `measurements.csv`, its spectra, and saved configuration with the driving
wavelength and harmonic window. Then run from the repository root:

```powershell
.\.venv\Scripts\python.exe -m tools.compare_intensity_scans "C:\path\to\scan folders" --use-background
```

The tool discovers immediate child runs, uses each saved H5 window, labels
curves by the saved driving wavelength, and writes a new timestamped directory
under `results/analysis/`. Open its `h5_vs_power.png` or PDF. Both vector PDF and
editable-text SVG are saved alongside the 300-dpi PNG using the supplied Laser
Physics PhD publication style: 3.4 × 2.6 inches, 7-point type, inward ticks on all
four sides, dotted grid and frameless legend.

Choose `--no-background` instead to analyse raw spectra explicitly. With
`--use-background`, the tool saves both the primary dark-subtracted comparison
and a separate raw-signal comparison. A missing/mismatched dark raises an
actionable error rather than silently omitting or scaling the correction.

Other useful options:

```powershell
# Use an explicit new output folder; existing output folders are never overwritten.
.\.venv\Scripts\python.exe -m tools.compare_intensity_scans "C:\path\to\scan folders" --use-background --output results/analysis/my_comparison

# Override saved windows deliberately: centre each one at driving wavelength / 5.
.\.venv\Scripts\python.exe -m tools.compare_intensity_scans "C:\path\to\scan folders" --use-background --window-half-width-nm 20

# Other harmonics or a common selected sample angle.
.\.venv\Scripts\python.exe -m tools.compare_intensity_scans "C:\path\to\scan folders" --use-background --harmonic H7 --sample-angle 45
```

The default is the saved per-run window; no new bandwidth is chosen implicitly.
Different driving wavelengths intentionally use different windows for the same
harmonic order. The tool checks that each saved window contains the expected
harmonic wavelength. Driving wavelength is read from metadata, never guessed
from a directory name. Different sample-angle sets require an explicit common
`--sample-angle`; different rotation-stage roles are rejected.

## What the plot means

- X is **achieved measured power** (`Measurement.power_mw`) in mW. Requested
  setpoints are retained in the CSV but never substituted for measurements.
- Y is the existing trapezoidal harmonic-window integral divided by integration
  duration in seconds: **counts × nm / s**. This permits different exposure
  durations without summing extra counts merely because an exposure is longer.
- Stored spectra already contain the internal arithmetic average. They are
  **not divided by internal averages again**. Saved spectra sharing one power
  acquisition form one plotted mean.
- Vertical error bars show sample SEM across saved replicate spectra. A single
  replicate has no estimated SEM (empty CSV field). These bars do not include
  shared-dark or other systematic uncertainty.
- Horizontal error bars show the recorded meter population STD. Ten spectra
  sharing one power measurement do not reduce that power STD by sqrt(10).
  Independent power acquisitions remain separate points.
- Only saturation inside the chosen harmonic window excludes a spectrum;
  global saturation elsewhere is reported separately. Missing/unsafe achieved
  power also excludes a row. Every exclusion is recorded explicitly.
- Signed background-subtracted values remain signed. The tool does not clip
  negatives, discard them to make a log plot, fit a power law, or normalise each
  curve to its maximum.

This is a preliminary detector-signal comparison. It does not apply filter
transmission, wavelength-dependent detector response, or intensity conversion.
For quantitative comparisons across emitted wavelengths, use verified response
and optical-throughput calibration when available. To change the horizontal
axis to intensity later, establish the focal-spot dimensions and intensity
convention first; do not divide the plotted signal by power as a substitute.

## Outputs and provenance

- `h5_vs_power.png`, `.pdf`, `.svg`: the chosen correction mode.
- `h5_vs_power_raw.*`: raw comparison when dark subtraction was selected.
- `points.csv`: exact plotted group means, SEMs, achieved powers, power STDs,
  IDs, integration windows, replicate and exposure counts.
- `replicates.csv`: full canonical harmonic results, rate conversion and
  inclusion/exclusion information for every saved measurement.
- `excluded_measurements.csv`: explicit exclusion reasons, with a header even
  when no measurements are excluded.
- `spectral_window_checks.pdf`: one two-panel page per run/angle showing raw
  spectra, the selected saved dark, subtracted spectra and the shaded window.
  Interpolation here is for display only; the numerical extraction uses the
  original detector arrays.
- `analysis_summary.md`: readable choices and quality notes.
- `analysis_recipe.json` and `.sha256`: source-file checksums, output checksums,
  per-run windows, corrections, units and software versions.

Multiple sample angles produce separate comparison figures. Analysis refuses
to overwrite an existing output directory or write inside an original run, and
checks source hashes before/after loading to detect a run/copy still changing.

## Existing analysis functionality

`python -m tools.analyse_experiment` remains the maintained single-run command.
It supports named harmonic windows, matching saved backgrounds, scalar or
wavelength-dependent transmission correction, harmonic integrals and peaks,
excitation plots, rotation/polar plots, replicate SEM and exact figure CSVs.
Its correction decisions, warnings and source/figure checksums are saved in
an analysis recipe. Explicit maximum normalisation is available for comparing
curve shapes, independently of converting a power axis to calibrated intensity.

`analysis.data_products` and `plotting.harmonic_plots` provide reusable multi-run
products and plotting APIs. They retain raw replicate rows and default to
rejecting mismatched windows; an explicit mismatch opt-in exists for deliberate
comparisons. The new folder command reuses `analyse_dataset` for all numerical
extraction, and adds metadata-driven windows, rate units, shared-power grouping,
horizontal uncertainty and a simple folder-level entry point.

`analysis/plot_harmonic_intensity_data_after_analysis_code.py` is an older
hand-written prototype with hard-coded paths, a 200 µm focus assumption and a
manual intensity conversion. It is not used by this workflow. Its focal-size
and intensity conventions must be verified before any quantitative reuse.

## Day 5 preliminary check (25 October 2026)

The supplied folder contains four runs: 2800, 2900, 3000 and 3100 nm, each with
50 spectra and five target blocks. Their saved H5 windows are respectively
510–610, 530–630, 550–650 and 570–670 nm. The 2900 nm run has five internal
averages; the others have one. All use 4500 ms integration and the same sample
angle. No harmonic-window clipping was found. Eleven of the twenty grouped
dark-subtracted means are non-positive; inspect the saved-dark/window diagnostic
before interpreting those points as physical yields. Raw comparisons are
provided alongside signed dark-subtracted results.

Hardware-free verification:

```powershell
.\.venv\Scripts\python.exe -m tests.test_scan_comparison
.\.venv\Scripts\python.exe -m tests.test_harmonic_analysis
.\.venv\Scripts\python.exe -m tests.test_data_products
.\.venv\Scripts\python.exe -m tests.test_analysis_reporting
.\.venv\Scripts\python.exe -m tests.test_analysis_cli
.\.venv\Scripts\python.exe -m tests.test_round_trip
```
