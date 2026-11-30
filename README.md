# Rotation Intensity Scan

For an offline comparison of intensity scans at different driving wavelengths:

```powershell
.\.venv\Scripts\python.exe -m tools.compare_intensity_scans "C:\path\to\run folders" --use-background
```

This discovers the runs, uses their saved H5 windows and achieved powers, and
saves publication-style comparisons, CSV data and diagnostics under
`results/analysis/`. Choose `--no-background` for an explicit raw comparison.
See [the comparison guide](docs/SCAN_COMPARISON.md) for units, error bars and
future calibrated-intensity analysis.

Python control and acquisition software for rotation- and intensity-dependent
optical spectroscopy.

The project coordinates:

- A Thorlabs PRM1-Z8 waveplate rotation stage.
- A Thorlabs PRM1-Z8 sample rotation stage.
- A Thorlabs MFF beam shutter.
- A PI C-891 / V-408 translation stage carrying an Ophir power sensor.
- An Ophir Juno power meter.
- An Ocean Insight Ocean SR spectrometer.

## Safety

This repository controls physical laboratory hardware.

The verified shutter mapping is:

```text
state 0 = beam open
state 1 = beam closed
```

The optical order documented for this setup is:

```text
laser -> waveplate -> polariser -> shutter -> power meter -> sample
```

The shutter is upstream of the retractable power probe. Probe motion is allowed
only after shutter closure has been commanded and verified. Sample spectra are
refused unless the PI stage reports the configured probe-out position.

Before a hardware run:

1. Confirm all serial numbers in `hardware/config.py`.
2. Close StarLab and PIMikroMove so Python can own the devices.
3. Confirm rotation-stage and PI-stage travel is mechanically unobstructed.
4. Verify the configured PI probe in/out positions physically.
5. Use a reviewed monotonic waveplate interval for target-power feedback.
6. Keep an operator present.

## Experiment modes

### Fixed waveplate-angle scan

The maintained angle-controlled entry point is:

```powershell
python run_rotation_intensity.py
```

The scan is intensity-major: one waveplate setting is prepared, its incident
power can be measured, then all requested sample angles are scanned.

### Closed-loop target-power scan

The target-power entry point is:

```powershell
python run_target_power_scan.py --help
```

You supply sample angles, requested powers in mW, and one physically reviewed
monotonic waveplate branch. For each requested power the software:

1. Closes the shutter.
2. Inserts the PI-mounted power sensor once.
3. Measures fresh powers at the two branch endpoints.
4. Uses bounded interpolation/bisection to adjust the waveplate.
5. Keeps the probe inserted during all feedback traces.
6. Closes the shutter during every waveplate move.
7. Retracts and verifies the probe once when the target is reached.
8. Acquires all sample-angle spectra at the final waveplate position.

Requested and achieved power are saved separately as `target_power_mw` and
`power_mw`. The final waveplate position and every intermediate raw power trace
are also retained.

Example syntax, using placeholder physical values:

```powershell
python run_target_power_scan.py `
    --sample-angles -30 -20 -10 0 10 20 30 `
    --target-powers-mw 2 5 10 `
    --waveplate-min-deg 0 `
    --waveplate-max-deg 10 `
    --direction increasing `
    --tolerance-mw 0.2 `
    --maximum-power-mw 20 `
    --experiment-name sample_power_rotation_scan
```

Do not use the example branch until it has been measured and verified on the
real apparatus. See `docs/TARGET_POWER_SCAN.md`.

## Standalone PI/Ophir hardware test

The following utility connects only the beam shutter, PI insertion stage, and
Ophir meter. It does not connect either rotation stage or the spectrometer.

```powershell
python -m tools.test_power_probe_hardware --help
```

Inspect identities and current PI state without movement:

```powershell
python -m tools.test_power_probe_hardware inspect
```

Move to a reviewed absolute position and return automatically:

```powershell
python -m tools.test_power_probe_hardware move --position-mm 0.5
```

Acquire three traces while keeping the probe inserted, then retract once:

```powershell
python -m tools.test_power_probe_hardware measure `
    --traces 3 `
    --duration-s 3 `
    --settle-s 3 `
    --initial-settle-s 5
```

This standalone diagnostic uses the Ophir `AUTO` range by default and has no
power abort threshold by default, so all requested traces are saved. To print
a warning above 20 mW while continuing:

```powershell
python -m tools.test_power_probe_hardware measure `
    --traces 3 `
    --maximum-power-mw 20
```

Add `--abort-above-maximum` only when an aborting diagnostic threshold is
deliberately wanted. This diagnostic behavior does not weaken experiment
safety: experiment and target-power scans still abort before a spectrum when
any positive raw sample exceeds their `--maximum-power-mw` ceiling.

The tool prints its exact actions and requires `RUN` before connecting.
Standalone trace CSV and JSON files are saved under
`results/power_probe_hardware_tests/`.

The longer initial settling period is deliberate: it separates first-exposure
and first-stream startup from the normal per-trace settling period. All traces
are still saved; no low or otherwise inconvenient reading is discarded.

## Waveplate power-control commissioning

Map power over an operator-reviewed angular interval and print the largest
contiguous monotonic optical branch:

```powershell
python -m tools.waveplate_power_control scan `
    --scan-start-deg 60 `
    --scan-stop-deg 85 `
    --step-deg 1
```

This identifies optical control limits for `waveplate_min_deg`,
`waveplate_max_deg`, and `monotonic_direction`. It does not discover mechanical
stage end stops and will not move outside the supplied interval. The waveplate
returns to its starting angle after a successful mapping scan. The output
directory contains `waveplate_power_map.png`, with the selected monotonic
branch shaded and its minimum/maximum waveplate angles marked. If the scan
contains multiple local minima and maxima, the tool evaluates the intervening
contiguous branches and recommends the one with the largest measured power
span (using point count as the tie-breaker).

After reviewing that saved mapping, set power inside a requested range:

```powershell
python -m tools.waveplate_power_control set-range `
    --minimum-power-mw 4.8 `
    --maximum-power-mw 5.2 `
    --waveplate-min-deg 66 `
    --waveplate-max-deg 83 `
    --direction increasing
```

Both commands close and verify the shutter before every waveplate or probe
move, enforce the raw-sample power ceiling, save every feedback trace, retract
the probe, and finish with the shutter closed.

Power-meter range and power safety ceiling are separate. The standalone
diagnostic, waveplate-control tool, and experiment configuration default to
the verified Ophir `AUTO` range. Target-power experiments still reject targets
above `--maximum-power-mw` and abort before spectra if any positive raw sample
exceeds it; this catches overshoot and drift rather than trusting only the
requested target.

Each successful mapping scan now also saves `malus_calibration.json`. The fit
uses the half-wave-plate form `c0 + c1*cos(4*angle) + c2*sin(4*angle)` on the
recommended monotonic branch. To use it for a target-power scan:

```powershell
python run_target_power_scan.py `
    ... `
    --power-calibration `
    results\waveplate_power_control\scan_20260729_160756\malus_calibration.json
```

The calibration supplies only the first candidate angle. At the start of each
target block, the controller still measures both reviewed branch endpoints.
The higher-power endpoint provides a fresh vertical-offset correction, similar
to translating the empirical calibration curve in Morse et al. (2023), before
the calibrated angle is calculated. Measured feedback and configured bounds
remain authoritative.

## Environment

The project is developed on Windows with PowerShell.

```powershell
.\.venv\Scripts\Activate.ps1
python -c "import sys; print(sys.executable)"
```

Hardware-facing Python packages are listed in `requirements-hardware.txt`.
Vendor runtimes are still required:

- Thorlabs Kinesis.
- Ocean Insight SeaBreeze.
- PI Software Suite / GCS DLL.
- Ophir StarLab with the registered `OphirLMMeasurement` COM server.

## Hardware-free tests

Core regression commands:

```powershell
python -m tests.test_round_trip
python -m tests.test_power_trace_round_trip
python -m tests.test_power_probe
python -m tests.test_power_experiment_workflow
python -m tests.test_target_power_experiment_workflow
python -m tests.test_power_safety_policy
python -m tests.test_acquisition_guard
```

The PI and Ophir driver tests use injected fake vendor APIs and are also
hardware-free:

```powershell
python -m tests.test_pi_linear_stage
python -m tests.test_ophir_power_meter
python -m tests.test_ocean_sr_health
```

The Ocean SR health test injects fake SeaBreeze APIs. It verifies explicit
`pyseabreeze`, explicit `cseabreeze` (also accepted as `seabreeze`), and
`auto` fallback without enumerating USB or connecting hardware.

Do not assume every file under `tests/` is hardware-free. In particular,
`tests.test_hardware_manager`, stage tests, shutter tests, and spectrometer tests
may operate real equipment.

## Data model

The canonical hierarchy is:

```text
ExperimentDataset
└── Measurement
    └── Spectrum
```

`Measurement.spectrum` is a `Spectrum` object, not a NumPy intensity array.
Power data are represented by durable `PowerMeasurementAttempt` and
`PowerTrace` records.

The persistence layer:

- Saves numeric arrays and primitive scalar metadata.
- Loads NumPy archives with `allow_pickle=False`.
- Reconstructs `Spectrum` before `Measurement`.
- Saves each completed power attempt before associated spectrum acquisition.

## Saved experiment layout

```text
results/
└── ExperimentName_YYYYMMDD_HHMMSS_ffffff/
    ├── metadata.json
    ├── config.json
    ├── hardware.json
    ├── backgrounds.json
    ├── backgrounds/
    ├── measurements.csv
    ├── spectra/
    ├── power_attempts.json
    ├── power_measurements.json
    └── power_measurements/
```

New runs also contain an atomic `run_state.json` (`open`, `closed`, or
`failed`). If a Malus-law calibration is used, a validated copy is stored at
`calibration/malus_calibration.json` inside the experiment.

Each spectrum row may include:

- `target_power_mw`
- achieved `power_mw`
- `waveplate_angle_deg`
- `sample_angle_deg`
- power standard deviation and RMS
- trace and attempt identifiers
- raw-status provenance

## Live spectrometer

```powershell
python -m tools.live_spectrometer
```

This utility connects only to the Ocean SR. It supports manual saving, live
integration-time changes, axis controls, and persistent background capture.
Select a model-compatible implementation with `--backend pyseabreeze`,
`--backend cseabreeze`, or `--backend auto`. Without that option it uses
`SPECTROMETER.backend` from `hardware/config.py`; the verified SR600415 default
remains `pyseabreeze`.

## Campaign GUI

The GUI starts in Hardware mode for campaign convenience, but never connects or
reconnects hardware automatically. Simulation remains selectable explicitly.
An explicit mode selector exposes a capability-limited Hardware mode for the
Ocean SR, waveplate/sample rotation stages, and beam shutter. Selecting that
mode is inert; `Connect alignment devices` performs the physical connections,
attempting the shutter first and then every configured device independently.
Unavailable devices do not roll back successful connections or prevent later
devices from being attempted. Connection progress is shown immediately in the
persistent safety heading. Hardware mode supports absolute manual rotation,
guarded probe/power operations, Ocean SR live view, guarded waveplate
calibration, and angle-controlled and bounded closed-loop target-power scans.
The recommended launcher creates or reuses `.venv`, installs any missing GUI
and (on Windows) hardware Python packages, checks the environment, and starts
the GUI with the virtual-environment interpreter:

```powershell
python start_gui.py
```

Use `python start_gui.py --gui-only` for an offline/simulation installation, or
`python start_gui.py --check-only` to prepare and verify the environment without
opening the GUI. Vendor runtimes and drivers (Thorlabs Kinesis, Ocean Insight
SeaBreeze, PI Software Suite, and Ophir StarLab) must still be installed using
their vendor installers. The launcher never connects to hardware; connection
remains an explicit GUI action.

The current interface provides a persistent safety header, simulated connection
and manual-control panels, a continuous Alignment / Live Spectrum workspace,
scan preflight, synthetic scan spectra/progress, incremental format-5 saving,
safe cancellation, and saved-experiment summary loading. Live view requires
only the spectrometer connection, independently of other devices or probe
position; experiment scan interlocks still apply. GUI plots use inward ticks
and subtle grids in both themes. The alignment view
supports live integration-time and averaging changes, background capture and
subtraction, axis limits, autoscaling, pause/resume, and pickle-free manual
spectrum saves, including paused snapshots. A plot toolbar provides Pan,
Log Y, and Fit spectrum. Alignment displays the connected model and accepted
exposure range, with a disconnected-only USB backend selector for other Ocean
models such as OceanFX. See `docs/SPECTROMETER_PANEL_REVIEW.md` for tested
behaviour and the remaining physical compatibility checks.
A prominent banner identifies the active mode.

The Saved Data tab can create or open a portable `.risproject` campaign file.
The manifest uses relative paths only; its sibling `*_data` directory contains
separate `runs/`, `calibrations/`, and `live_spectra/` directories. Scan form
state, the active calibration, and every created run are saved atomically. The
last opened project is reopened at GUI startup on that PC, and its latest run is
loaded into Saved Data. Unindexed run directories with a measurement index are
recovered when the project opens. Move the project file and its sibling data
directory together to open the campaign on another PC. New-project browsing
defaults to `results/`.

Motion and incident-power controls are duplicated intentionally in the
Alignment workspace so initial setup does not require switching tabs. Simulated
waveplate/sample moves, target-power setting, and shutter-interlocked incident
power measurements can be requested while the spectrum is streaming; commands
are executed serially between frames. Buttons reserve their full text width to
avoid clipped operator actions under Windows display scaling.

The Devices tab supports best-effort connect-all/safe-disconnect plus individual
device connect and disconnect actions. Serial/identity fields are editable and
remembered between GUI sessions; the application never reconnects automatically.
A top-right health light is green only when every configured device is
connected, amber during partial initial connection, and red after a connection
loss or connection error. Connection events and actionable errors are mirrored
to a diagnostic log on the Devices tab.

The Settings tab remembers the rotation-stage readback tolerance (default
`0.05 deg`) and detector saturation-warning threshold. Safety-critical hardware
identity, shutter mapping, motion limits/homing, PI driver tolerance, and power-meter
semantics remain locked in reviewed project configuration.

Devices and Alignment both provide shutter Open/Close and arbitrary bounded PI
position controls. Opening is direct when probe-out is verified; a stopped
operator can explicitly accept a laser-risk warning to override unknown/not-out
state. PI moves always close/verify the shutter and verify final position. Probe
insertion/retraction positions are persistent Settings values.

An unreferenced PI axis triggers a logged, operator-confirmed recovery offer.
The application can run optical-switch `FRF`, verify referenced state, and
resume connection. Manual PI reference and rotation-stage Home buttons are
available on both setup tabs; none starts without a path warning and approval.

Hardware mode also owns the Ophir Juno and enables guarded incident-power
measurement. The existing retractable-probe interlock performs the motion and
shutter sequence, while every raw trace is saved under
`results/power_measurements`. The GUI uses `>800` and rejects invalid/status-flagged
samples or a positive raw sample above the Settings experiment power limit
(default 20 mW). Limits above 30 mW use the verified `AUTO` range; lower limits
use `30.0mW`. Settings also supports a persistent, readback-verified PI velocity
override up to PI's 500 mm/s unloaded rating for the V-408.132020, subject to
controller acceptance and readback. The startup cap is separate. Its default keeps the
controller's velocity; applying an override does not command movement.

The Scan Setup tab enables real scans when `Waveplate angle (deg)` is selected.
It measures one guarded power trace per waveplate block, then records every
requested sample angle and independent spectrum replicate. Format-5 metadata,
power attempts/traces, backgrounds, and completed spectra are flushed into one
experiment directory as they are acquired. Cancellation is accepted before the
next intensity block or spectrum, and cleanup leaves the shutter closed.

`Second rotation stage carries` identifies whether the existing second
PRM1-Z8 is moving the sample, a polarisation half-waveplate, or a linear
polariser. Three optical presets in Scan Setup and Alignment distinguish:

1. A rotating linear polariser controlling power, with sample rotation.
2. A rotating linear polariser controlling power, with a downstream
   polarisation waveplate rotating on the second stage.
3. A power waveplate before a polariser, with the second stage's optic selected
   separately (sample, downstream waveplate, or polariser).

The first two require polarised input for angle-based power control. Changing
their power setting changes the polarisation incident on the sample. Use a
single power setting or a full 360-degree rotation at each power; the GUI
requires acknowledgement for the latter comparison. No automatic polarisation
angle conversion/alignment is applied. A rotating second-stage polariser
requires power measurement at every angle, and an intensity scan needs the
probe to measure after that polariser.

`Measure incident power` offers once per power setting (the existing default)
or at every rotation angle, shared by that angle's replicate spectra. The new
option moves to the angle, acquires/persists fresh power with the guarded probe,
retracts/verifies it, then acquires spectra. Targets are set once per power block;
per-angle reads record achieved power without retuning the power optic. Sampling,
settling and probe motion add time at each angle. All raw attempts/traces and
both physical stage angles retain their roles in saved metadata.

The remembered
selection is shared with Alignment, updates controls, preflight, logs, and live
plot labels, and is saved in run and measurement metadata. Angles remain
physical mount angles in both modes; the application does not silently apply a
two-times optical-polarisation conversion.

Selecting `Target power (mW)` exposes the reviewed monotonic branch endpoints,
direction, tolerance, iteration/angle-step bounds, and an optional saved
Malus-law calibration. GUI scans default to predicting successive target angles
from verified feedback in the current scan, then measuring each candidate
afresh. The first target and failed predictions use fresh endpoint measurements;
disable `Predict successive targets from this scan's feedback` to bracket every
target. The probe stays inserted only for its bounded feedback block. Every feedback
attempt and trace is persisted before sample spectra; calibration supplies only
an initial guess and never replaces measured feedback. A validated copy of the
selected calibration is saved inside each run, and `config.json` records its
experiment-relative path rather than a machine-specific absolute path.

Live Run previews each detector exposure even when internal averaging is
enabled. The dashed preview is separate from completed replicate means and does
not add exposures, saved measurements, or harmonic results. The exposure budget
explains how internal averages multiply independent spectra per point.
Hardware GUI runs also save flushed phase diagnostics in `timings.jsonl`.

The Calibration tab can build that file from a reviewed start/stop/step map.
It plots measurements live, saves raw traces and the growing CSV, identifies the
largest monotonic branch, saves an annotated map and Malus fit, restores the
starting waveplate angle, and copies the recommendation into Scan Setup.

During a scan, Live Run groups independent replicates at each coordinate. The
upper plot shows the replicate-mean spectrum with a SEM band; the lower plot
shows mean integrated counts with SEM error bars and a separate curve for each
target power or waveplate angle. The dashboard reports requested/achieved
power, population STD and sample counts, saturation/power-quality warnings,
elapsed and estimated remaining time, and the active experiment directory.

Scan Setup accepts either manual coordinate lists or inclusive start/stop/step
ranges for both sample angle and intensity. Driving wavelength plus harmonic
orders and a half-width auto-generate editable `NAME:MIN:MAX` wavelength
windows. These definitions are saved in run configuration and drive the raw
live quick-look integration; they never crop or replace saved spectra.

Live plotting adapts to the requested scan: varying sample angles produce
rotation curves separated by intensity, varying intensity at one sample angle
produces an excitation curve, and a single coordinate shows replicate
convergence. The operator can switch the displayed harmonic while the run is
active. Pause waits for a shutter-closed safe point; Stop preserves completed
measurements and ends at the next safe point.

## Offline analysis

Independent repeat spectra can be collected at every sample/intensity point by
setting `config.spectrometer.spectra_per_point` (or using
`--spectra-per-point` with the target-power command). Every spectrum is saved
as a separate measurement. Harmonic plots group repeats at the same coordinate
and show their arithmetic mean with standard-error-of-the-mean (SEM) error
bars; the underlying per-spectrum harmonic rows remain in
`harmonic_signals.csv` and the per-figure CSV.

```powershell
python -m tools.analyse_experiment `
    results\ExperimentName_YYYYMMDD_HHMMSS `
    --harmonic H5:390:410 `
    --use-background `
    --no-transmission-correction `
    --plot-all
```

Analysis is separate from acquisition and does not overwrite raw detector data.
When `--input-coordinate` is omitted, analysis now uses achieved `power_mw`
automatically if it is present for every result; otherwise it retains
waveplate-angle plots. Power-selected rotation figure filenames contain the
recorded achieved power, and their titles report achieved power ± the recorded
population standard deviation. Use
`--input-coordinate waveplate_angle_deg` to request the older angle-based
naming and selection explicitly.

Figures are saved as PNG plus their exact CSV data by default. Add `--save-pdf`
to also create PDF copies. Displayed power values and power-based filenames use
one decimal place by default; change this with, for example,
`--power-decimal-places 2`. CSV and JSON values always retain full precision.

## Repository guide

- `AGENTS.md`: coding-agent and hardware-safety instructions.
- `docs/COMMAND_REFERENCE.md`: central operator command and option reference.
- `docs/PROJECT_CONTEXT.md`: scientific purpose and scope.
- `docs/ARCHITECTURE.md`: data flow and interfaces.
- `docs/HARDWARE.md`: verified device identities and hardware notes.
- `docs/CURRENT_STATE.md`: implementation and verification status.
- `docs/DEVELOPMENT_WORKFLOW.md`: testing and change workflow.
- `docs/TARGET_POWER_SCAN.md`: target-power operation and commissioning.
- `docs/TODAY_RUN_CHECKLIST.md`: staged commands for immediate commissioning.

Generated data default to `results/`. Portable GUI projects keep their generated
data in the sibling `*_data` directory chosen with the project file. The Python
`data/` directory remains source code only.
