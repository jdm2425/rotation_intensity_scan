# Command Reference

## GUI optical configuration and power cadence

In Scan Setup or Alignment, select one of the three **Optical configuration**
presets. The first two use a rotating power polariser and respectively sample
or downstream-waveplate rotation. The third uses a power waveplate before a
polariser; choose the optic on the second stage separately. Selections are
shared between tabs, remembered in projects, and locked while hardware is busy.
Changing a selector performs no hardware action. Controls/plots use the selected
role names while angles remain physical mount angles.

For the first two presets, use one power setting or a full 360-degree rotation
at every power. Multi-power scans require the displayed polarisation-reference
acknowledgement. The existing waveplate Malus calibration is not used with a
rotating power polariser. No automatic angular correction is applied in analysis.

**Measure incident power** selects either:

- **Once per power setting**: the existing trace is shared across its rotation
  angles and replicate spectra.
- **At every rotation angle**: move to the angle, measure/save power, retract
  and verify the probe, then acquire that angle's replicate spectra. They share
  this angle's trace; each new angle gets a fresh trace. This adds sampling,
  settling and insertion/retraction time per angle, as estimated in preflight.

Per-angle measurement records drift without repeating target-power feedback or
retuning the first-stage optic. A failed/unsafe reading aborts before spectra
and retains prior completed data. Selecting a second-stage linear polariser
requires per-angle power and shows a reminder that the probe must measure after
it. This role's quick-look curve uses achieved power for its intensity axis.
Restart the GUI to load the new controls. All new hardware workflows were
tested with fakes only; operator hardware verification remains outstanding.

## Windows / OneDrive save failures

An error replacing `run_state.json.tmp` with `run_state.json` is a filesystem
publication failure. JSON/NPZ saves and project manifests now make seven bounded
replacement attempts for Windows errors 5/32/33 (2.55 s scheduled waiting),
without repeating acquisition or CSV append. Persistent failures still stop
and report the affected file; existing data and the temporary replacement are
retained. Permanent permissions or an indefinitely held file cannot be fixed
by retrying.

For reliable acquisition, create the campaign project in a writable local folder
outside OneDrive, for example `%USERPROFILE%\LabData`, and copy/sync completed
data afterwards. When a campaign project is open, its location controls the
managed run directories; changing the scan name does not move them out of
OneDrive. Close applications holding the affected files. Restart the GUI before
the next scan to load the revised persistence code. The hardware-free check is
`python -m tests.test_atomic_io`; it never opens any laboratory device.

## Compare intensity scans at different driving wavelengths (offline)

```powershell
.\.venv\Scripts\python.exe -m tools.compare_intensity_scans "C:\path\to\run folders" --use-background
```

Discovers immediate run folders, uses saved driving wavelengths/H5 windows,
and saves all curves on measured-power axes under a new `results/analysis/`
directory. Uses the supplied publication style and exports PNG, vector PDF,
editable SVG, point/replicate CSVs, raw comparisons, window diagnostics and
source/output hashes. `--no-background` explicitly selects raw data instead.
`--window-half-width-nm N` overrides windows around driving wavelength/order;
`--harmonic H7` selects another order; `--sample-angle DEG` selects a shared
angle; `--output NEW_FOLDER` chooses a fresh output directory. Existing outputs
and original run folders are not overwritten. No automatic fit, intensity
conversion or detector-response correction is performed. See
`docs/SCAN_COMPARISON.md` for interpretation and shared-power error bars.

### Live alignment acquisition

Close OceanView before connecting the spectrometer in this GUI. Disconnect it
here before using OceanView. The GUI selects normal/software detector triggering
on connection and each live start; externally triggered acquisition is not an
implemented workflow. On Alignment, **Acquisition readiness** explains why Start
is disabled: only the spectrometer must be connected, and no other operation
can be active. Live view works with other devices disconnected and with the
probe in, out, or unverified. Start never moves the probe or opens the shutter.
Experiment scans still require their configured hardware and verified probe-out.
If a read stalls, Status warns after allowing for exposure time and averages.
Pause waits for the current device call; it cannot interrupt a vendor USB call.
Software averaging can now be cancelled between exposures; a partial average
is discarded. Save displayed spectrum also works after Pause has completed.

The disconnected **Spectrometer driver** selector offers Python USB, Native
SeaBreeze USB, and Automatic fallback. For an OceanFX connected by USB, select
Native SeaBreeze USB, enter its serial under Devices, and connect. Physical
OceanFX compatibility has not yet been tested. Instrument model, accepted
exposure range, and nominal frame exposure are shown in Alignment. The range
comes from the selected backend; SR6 is currently 7.2–4999.999 ms because the
backend excludes the 5-second endpoint. Averaging extends the observation
interval while preserving arithmetic-mean counts.

On the Alignment spectrum, left-drag the y-axis/tick labels upward to zoom in
vertically or downward to zoom out. This turns off vertical autoscaling and
updates the Y minimum/maximum fields, preserving the chosen scale across live
frames. Re-enable **Autoscale vertical axis** to reset the range.

Enable **Pan** and drag within the plot to move both axes, or middle-drag at
any time. Panned ranges persist across live frames. **Fit spectrum** clears
manual limits and fits the displayed spectrum again. **Log Y** selects a
logarithmic intensity axis; it hides non-positive plotted values and explains
when no positive values exist. Acquired/saved data remain unchanged. Switching
between linear and logarithmic mode resets only the vertical view.

Hover over the plot to highlight the nearest visible wavelength sample on the
displayed spectrum (the point directly above/below the cursor). The labels
below the x-axis show `lambda = ... nm` and `counts = ...`, including any active
background subtraction. They update with new frames even if the cursor stays
still, and clear when it leaves the plot. Paused spectra support the same
controls. These display operations do not change acquisition or saved data.

This is the central reference for commands normally used at the experiment.
Update it whenever a runnable command, option, default, or safety behaviour
changes. For the parser's exact current syntax, append `--help` to a command.

PowerShell examples use a backtick at the end of a continued line. There must
be no spaces after the backtick.

## Safety levels

- **Offline:** no hardware connection.
- **Read-only hardware:** connects to a device but does not intentionally move
  it or expose the beam.
- **Hardware motion/acquisition:** can move stages, insert the probe, open the
  shutter, or acquire from physical devices. Keep an operator present.
- `--yes` skips typed confirmation; use it only when the command has already
  been reviewed.
- Shutter state `0` is open and state `1` is closed.
- The Ophir range and a power safety ceiling are different settings. `AUTO`
  chooses a supported meter range; it does not disable experiment safety.

## 0. Campaign GUI

**Offline by default; hardware motion/acquisition after explicit approval.** The GUI
starts in Hardware mode but connects nothing until the operator explicitly
requests it. Simulation mode remains available and uses synthetic device state
and spectra while exercising the real measurement persistence format.

In Experiment Setup, **Internal averages** is the number of sequential detector
exposures per saved spectrum. **Independent spectra per point** is the number
of saved spectra at each angle/intensity point. Both contribute to total
exposure time; the displayed exposure budget shows the multiplication. Live
Run previews the current partial average after each individual exposure
(about 4.5 s at 4500 ms), while the completed spectrum remains saved only after
all internal averages finish. The orange dashed preview does not enter saved
progress, the completed replicate mean, SEM, or harmonic results.

**Predict successive targets from this scan's feedback** defaults on for GUI
scans. Every accepted target still requires fresh measured power. Previous
observations propose bounded local angles, with fresh-endpoint fallback on a
poor model and invalidation after a pause or ten minutes without a successful
target. Disable the option to bracket each target from scratch. The choice is
saved in projects/run configuration; standalone CLI/manual targeting retains
fresh endpoint measurements. Power sampling duration and settling are unchanged.

Hardware GUI run folders also contain **timings.jsonl** with flushed monotonic
phase timings, including failed phases. Nested phases overlap; do not add a
parent duration to its children. Power sampling duration remains recorded in
the raw trace metadata. These diagnostics do not change the experiment format.

Recommended setup and launch (from the repository root):

```powershell
python start_gui.py
```

`start_gui.py` requires Python 3.11 or newer. It creates or repairs `.venv`,
uses pip to satisfy `requirements-gui.txt` and, on Windows,
`requirements-hardware.txt`, runs `pip check`, verifies the GUI import, and
launches `run_gui.py` with the virtual-environment interpreter. This direct use
of the interpreter is equivalent to activation for the launched process, so no
activation command is needed. Useful variants are:

```powershell
python start_gui.py --gui-only
python start_gui.py --check-only
```

`--gui-only` skips physical-device Python packages. On non-Windows systems this
mode is selected automatically because the hardware stack contains Windows-only
drivers. `--check-only` installs/checks dependencies but does not open the GUI.
The script cannot install vendor runtimes (Kinesis, SeaBreeze, PI Software
Suite, or Ophir StarLab); install those separately for the corresponding
physical devices. Preflight imports no hardware driver and connects nothing.

Ophir connections first try pywin32 Dispatch. Creation or `ScanUSB` method
lookup failure enables a comtypes fallback using the installed StarLab 4.00
`COM x64\OphirLMMeasurement.dll`. The fallback calls `StopAllStreams` and
`CloseAll` before discovery, so close StarLab and other Ophir clients first.
`requirements-hardware.txt` includes the required comtypes package; existing
environments can install it through `python start_gui.py --check-only`.
Serial/sensor checks, meter settings, and power safety rules still apply.

Connected-device readbacks update automatically about once per second, both
while idle and during hardware live spectrum viewing. Controller-reported
stage positions and shutter button changes appear in Devices, Alignment, and
the safety heading. Polling is read-only and does not move or reconnect devices.
During live view, updates wait for the current detector frame to finish, so
long integrations can delay them. Live view refuses the next frame if the
probe is no longer verified out. Automated scans/calibrations update at their
existing operation boundaries. The GUI can display only changes reported by
the controllers; moving an optic independently of its motor is not measured.

Every manual rotation/PI move control in Devices and Alignment shows its live
`Current` position beside a `Move to` target. Until edited, the target follows
readback instead of retaining a startup zero. Once edited, the requested target
is preserved while `Current` continues updating. `Use current` copies the latest
valid position and resumes following; only the corresponding Move button
commands motion. Disconnected/unknown positions are identified and cannot be
copied. Scan coordinates, calibration limits, and reviewed targeting branches
are not overwritten by live positions.

The title and banner must say `HARDWARE` at startup. The operating-mode
selector offers `Hardware`. Selecting it does not connect;
`Connect alignment devices` accesses the physical shutter, waveplate/sample
rotation stages, PI stage, Ophir meter, and Ocean SR. Connect-all attempts the
shutter first and then tries every configured device independently. Unavailable
hardware is logged and remains disconnected; successful connections are kept,
so a missing translation stage does not prevent the Ocean SR from connecting.
Connection progress appears immediately in the persistent safety heading and
repeat connection actions are locked until the pass finishes. Establishing a
stage handle does not move it. Every manual move closes and verifies the
shutter before motion. Completion requires live position readback within the
configured tolerance (default `0.05 deg`). A controller connected without its mount will
therefore report a verification failure rather than a completed move. Manual
absolute stage movement and shutter-close
are enabled. Shutter opening is present but remains probe-out interlocked as
described below. These new paths are not yet
hardware-validated. Do not use them without an approved, supervised test.
Probe, power, angle-scan, and bounded closed-loop target-power controls are
enabled.

Hardware-mode controls and logs refer only to physical devices; synthetic
actions are available only after explicitly selecting Simulation. Ocean SR live
view requires only the connected spectrometer. PI, shutter, rotation-stage,
and Ophir connections are optional for live view. Calibration requires waveplate, shutter, PI stage,
and Ophir only.

`Start Ocean SR live view` immediately shows a first-frame waiting message and
logs the request. Acquisition runs at device speed while the plot displays the
newest frame up to ten times per second to keep controls responsive. Integration
time and averaging apply between acquisitions; Pause waits for the current
acquisition to finish. Plotting retains one trace rather than accumulating old
frames. Live failure reasons stay in the status and Devices log. Probe position
does not gate passive live viewing; a real
Ocean configuration/read failure still requires explicit reconnection.

`Open shutter` and `Close shutter` controls are present on both Devices and
Alignment. Close is enabled whenever the shutter is connected. Open proceeds
directly when probe-out is live-verified. If it is unknown or not out, a stopped
operator may use the explicit laser-risk warning to override; override is
refused during live acquisition. Passive live spectra do not require verified
probe-out. Closing during live view is processed between frames.

GUI plots use inward major/minor ticks on all four sides, lighter major grids,
and consistent thin axis borders in both light and dark themes.

The PI stage can be moved to any absolute position within the intersection of
the configured application envelope and controller-reported live limits. Each
move requires confirmation, closes and verifies the shutter first, and verifies
final readback. Settings contains insertion and retraction positions; defaults
come directly from the reviewed `POWER_METER_STAGE` configuration (currently
candidate values `+1 mm` and `-1 mm`). Changing them affects GUI classification
and guarded probe actions but does not expand travel limits.

If PI connection reports axis 1 unreferenced, the GUI retains the controller
and shutter connection, logs `PI REFERENCE REQUIRED`, and automatically offers
the operator-confirmed reference workflow. Approval closes/verifies the
shutter, enables the axis, issues `FRF` to the optical reference switch,
verifies `FRF? = true`, then enables/verifies the servo, logs completion, and
resumes remaining connections. SVO is deliberately not enabled before FRF on
this C-891 workflow.
Cancellation requests a smooth halt. Reference motion never starts without
confirmation. `Reference / home PI stage` exposes the workflow manually.

Devices and Alignment also provide `Home waveplate` and `Home sample`. Each
closes/verifies the shutter, warns about full-path motion, requires approval,
uses the existing stage homing routine, and verifies readback near zero.

`Measure incident power` is enabled in Hardware mode when shutter, PI stage,
and Ophir are connected and live spectra are stopped. It performs the guarded
one-shot probe sequence and saves a pickle-free raw trace under
`results/power_measurements`. Duration, settling, and polling default to 10 s,
3 s, and 0.1 s and are configurable in Settings. The GUI selects `>800` and
fixed `30.0mW` at the default power ceiling or `AUTO` for limits above 30 mW;
invalid/status-flagged samples or a positive raw sample above the configured
experiment power limit reject the mean while preserving the trace.

In Scan Setup, select `Waveplate angle (deg)` to run a guarded real scan. The
GUI requests operator confirmation, closes the shutter for stage moves,
measures and persists one power trace per waveplate block, verifies probe-out
before every illuminated spectrum, saves every independent replicate
immediately, and finishes shutter-closed. A failed power attempt is persisted
before the scan aborts.

`Second rotation stage carries` selects either `Sample mounted on rotation
stage` or `Polarisation half-waveplate mounted on rotation stage`. The same
selection appears on Alignment and is remembered between sessions. Both modes
command the existing second PRM1-Z8 (`sample` stage key); they do not change
serial numbers or motion limits. Entered values are always physical mount
angles in degrees. HWP mode does not silently double angles into optical
polarisation angle. The selection and angle semantics are saved in run config
and every measurement's `rotation` metadata, and live plots/logs use the
selected label.

For `Target power (mW)`, enter the physically reviewed monotonic waveplate
minimum/maximum, direction, tolerance, maximum iterations, and minimum angle
step. An optional `malus_calibration.json` may supply the first candidate only.
With scan feedback prediction enabled, only the first target and fallback paths
require fresh endpoint measurements; later targets may use freshly measured
local candidates. Every feedback trace is persisted, and the PI probe stays
inserted for that bounded feedback block before retracting for spectra. The
revised prediction/preview path is hardware-free tested; physical timing remains
unverified.

The `Settings` tab stores operator preferences between sessions. It currently
contains rotation readback tolerance (`0.001`–`5 deg`, default `0.05 deg`),
detector saturation-warning threshold (default `65535 counts`), probe in/out
positions, power duration/settling/polling, experiment power limit, and PI
velocity. Apply and remember is accepted only while operations are stopped.

- **Experiment power limit:** defaults to 20 mW; accepts a positive limit up to
  3000 mW (the highest verified returned meter range). Every positive raw sample
  is checked, independently of the mean. Target values must fit this ceiling.
  Limits above 30 mW select the meter's `AUTO` range; lower limits use `30.0mW`.
  This configures the GUI workflows; command-line tools retain their own options.
- **PI stage velocity:** defaults to `Keep controller velocity` (zero). A positive
  value sets and verifies VEL, without moving, while the axis is on target.
  The manual range extends to PI's 500 mm/s unloaded rating for V-408.132020;
  the controller may reject a speed above its configured limit. This does not
  establish a safe loaded speed for the mounted probe. The automatic startup
  cap remains separate at 20 mm/s. The remembered value
  also applies on the next connection. Selecting Keep does not restore an older
  velocity; choose an explicit lower value to reduce speed.

Restore Safe Defaults restores 20 mW and Keep controller velocity. Hardware
identity, shutter mapping, motion limits/homing, PI travel limits/driver
tolerance, and meter raw-status filtering remain in reviewed configuration.
Optical-order selection is not implemented: probe sessions and interlocks still
assume shutter before probe, despite the operator-reported reversed layout.

The `Calibration` tab maps a strictly bounded, operator-reviewed waveplate
interval. Hardware execution requires confirmation, uses one persistent probe
insertion, closes the shutter for each waveplate move, saves every raw trace
and the growing CSV, recommends the largest monotonic branch, saves the map and
`malus_calibration.json`, returns the waveplate to its starting angle, and
copies the recommended settings into Scan Setup. The laser-off Simulation mode
exercises the same GUI and output products with deterministic power values.

The Saved Data tab can create or open a `.risproject` campaign file. By default
the new-project dialog starts under `results/`. The JSON manifest and its sibling
`*_data` directory must be moved together; all manifest references are relative,
so the complete pair opens on another PC. The data directory contains separate
`runs`, `calibrations`, and `live_spectra` folders. The last opened project is
reopened on the same PC at startup and its latest run summary is selected.
Project state is saved before acquisition and whenever a run or calibration is
created. Runs with an existing `measurements.csv` are rediscovered if a crash
prevented their manifest update. Each run also snapshots its selected Malus
calibration and records the relative `calibration/malus_calibration.json` path.

The `Live Run` tab displays replicate-mean spectra with SEM bands and integrated
signal curves with SEM error bars, separated by target power or waveplate
angle. It also shows requested/achieved power, population STD, valid/total
power samples, saturation and power-status warnings, elapsed/estimated
remaining time, and the active save directory. `Copy run status` copies these
operator-facing diagnostics to the clipboard.

Scan Setup coordinate definitions can be `Manual list` or `Inclusive range`.
For example, rotation start `0`, stop `360`, step `5` resolves to 73 positions,
including both endpoints. Descending ranges are also supported. Intensity
ranges use the same rule and remain subject to target-power and motion safety
validation.

Enter the driving wavelength, harmonic orders, and a wavelength half-width to
auto-fill harmonic windows. Uncheck auto-update or edit the window field to
override it; syntax is `H5:390:410, H7:275:295`. The live signal selector can
switch between these raw harmonic integrals and the total spectrum. Pause takes
effect at the next shutter-closed boundary and can be resumed; Stop safely ends
the run while retaining completed data.

The `Alignment / Live Spectrum` tab provides continuous synthetic spectra for
reviewing the intended alignment workflow. Connect simulated hardware, open the
tab, and select `Start simulated live view`. Integration time and averaging can
be changed while streaming. Background capture enables subtraction, and
`Save displayed spectrum` writes a pickle-free `.npz` under
`results/live_spectrometer` unless another directory is selected. In Hardware
mode the corresponding controls acquire from the connected Ocean SR; in
Simulation mode they remain synthetic. Hardware live acquisition runs without
an extra delay; the GUI plots only the newest frame at up to 10 updates per
second. The refresh-interval field applies only to Simulation mode.

The same tab contains alignment motion and power controls. In simulation,
`Set target power` adjusts the synthetic waveplate/power state and `Measure
incident power` models closing the shutter, inserting the probe, measuring,
retracting the probe, and finishing shutter-closed. In Hardware mode, manual
`Set target power` uses the reviewed branch, direction, tolerance, iteration
limit, and optional calibration currently entered on Scan Setup. It requires an
operator confirmation, saves every feedback attempt and raw trace in a
timestamped `manual_target_power_*` result directory, and finishes with the
shutter verified closed and probe retracted. Hardware `Measure incident power`
uses the guarded Ophir workflow described above.

On the Devices tab, serial/identity fields can be edited and each simulated
device can be connected or disconnected independently. Disconnect a device
before changing its identity. Choices are remembered between application
sessions, but devices are never connected automatically. The top-right health
light means:

- Grey: no devices connected.
- Amber: only part of the configured stack is connected.
- Green: every configured device is connected.
- Red: a complete connection was lost or a connection attempt failed.

The Devices-tab log records connection requests, completion messages, and
errors. Press `F11` to enter or leave full-screen mode.

## 1. Full target-power rotation scan

**Hardware motion/acquisition.** Connects the complete experiment, targets
measured incident powers, rotates the sample, acquires spectra, and saves data.

```powershell
python run_target_power_scan.py `
    --sample-angles 0 10 20 `
    --target-powers-mw 5 5.5 6 `
    --waveplate-min-deg 75 `
    --waveplate-max-deg 114 `
    --direction increasing `
    --maximum-power-mw 30 `
    --experiment-name MyExperiment
```

Required inputs:

- `--sample-angles`: sample-stage angles in degrees, separated by spaces.
- `--target-powers-mw`: requested powers in mW, separated by spaces.
- `--waveplate-min-deg`, `--waveplate-max-deg`: reviewed endpoints of one
  monotonic optical branch.
- `--direction increasing|decreasing`: power trend as waveplate angle rises.

Optional inputs:

- `--tolerance-mw`: acceptable target error; default `0.2` mW.
- `--maximum-iterations`: feedback iterations after bracketing; default `8`.
- `--minimum-angle-step-deg`: minimum feedback resolution; default `0.02`°.
- `--power-calibration PATH`: Malus calibration used for the first guess only.
- `--maximum-power-mw`: hard raw-sample experiment ceiling; default `20` mW.
  Targets above it are rejected and raw overshoot aborts before spectra.
- `--power-duration-s`: each Ophir trace duration; default `10` s.
- `--power-settle-s`: wait after shutter opening; default `3` s.
- `--integration-time-ms`: spectrometer integration time; default `10` ms.
- `--averages`: spectra averaged internally per acquisition; default `1`.
- `--spectra-per-point`: independent saved spectra per point; default `1`.
  Use more than one for vertical replicate error bars.
- `--output-directory`: output parent; default `results`.
- `--experiment-name`: saved directory prefix.
- `--no-background`: skip the pre-scan shutter-closed background.
- `--yes`: skip typed `RUN` confirmation.

Exact help:

```powershell
python run_target_power_scan.py --help
```

## 2. PowerShell full-scan wrapper

**Hardware motion/acquisition.** This is a convenient editable wrapper around
`run_target_power_scan.py`:

```powershell
.\run_full_power_rotation_scan.ps1
```

Edit these variables near the top of the file:

```powershell
$sampleAngles = 327

$targetPowers = for ($power = 5; $power -le 10; $power += 0.5) {
    $power
}

$waveplateMinimum = 75
$waveplateMaximum = 114
```

PowerShell comparison `-le` means “less than or equal”; its first character is
a lowercase letter L, not the number 1.

Edit the options in the final Python command for tolerance, ceiling,
integration time, averages, replicates, calibration, and experiment name.

## 3. Fixed waveplate-angle scan

**Hardware motion/acquisition.** The maintained fixed-angle entry point is:

```powershell
python run_rotation_intensity.py
```

It currently has no CLI arguments. Edit `sample_angles`, `waveplate_angles`,
and the `ExperimentConfig` construction in that file before use.
`run_rotation_intensity_scan.py` is only a compatibility wrapper.

## 4. Standalone power-probe diagnostic

### Inspect

**Read-only hardware.** Connects shutter, PI stage, and Ophir meter, closes the
shutter, reports identity/state, and does not intentionally move the stage:

```powershell
python -m tools.test_power_probe_hardware inspect
```

Options:

- `--wavelength-option`: exact Ophir option; default `>800`.
- `--range-option`: exact Ophir range; default `AUTO`. For a fixed range use,
  for example, `--range-option "30.0mW"`.

### Measure traces

**Hardware motion/acquisition.** Inserts once, records traces, retracts once:

```powershell
python -m tools.test_power_probe_hardware measure --traces 3
```

Options:

- `--traces`: number of saved traces; default `1`.
- `--duration-s`: trace duration; default `3` s.
- `--initial-settle-s`: first-trace settling; default `5` s.
- `--settle-s`: later-trace settling; default `3` s.
- `--poll-interval-s`: meter polling interval; default `0.1` s.
- `--between-trace-delay-s`: shutter-closed delay; default `0` s.
- `--range-option`: `AUTO` by default; fixed values include `30.0mW` and
  `300mW` when returned by this sensor.
- `--maximum-power-mw`: optional diagnostic warning threshold. It does not
  abort by itself.
- `--abort-above-maximum`: make the diagnostic threshold abort after saving
  the trace.
- `--in-position-mm`, `--out-position-mm`: reviewed position overrides.
- `--output-directory`: trace output parent.

Warn above 20 mW but continue:

```powershell
python -m tools.test_power_probe_hardware measure `
    --traces 3 `
    --maximum-power-mw 20
```

### Move PI stage

**Hardware motion.** Moves to a reviewed absolute position and normally
returns to the starting position:

```powershell
python -m tools.test_power_probe_hardware move --position-mm 0.5
```

- `--leave-at-target`: do not return to the starting position.

Full help:

```powershell
python -m tools.test_power_probe_hardware --help
python -m tools.test_power_probe_hardware measure --help
```

## 5. Map waveplate power

**Hardware motion/acquisition.** Measures power across a reviewed interval,
saves CSV/raw traces/a plot, recommends a monotonic branch, and creates
`malus_calibration.json`. It does not search for mechanical end stops.

```powershell
python -m tools.waveplate_power_control scan `
    --scan-start-deg 70 `
    --scan-stop-deg 115 `
    --step-deg 1 `
    --raw-power-ceiling-mw 30
```

Options:

- `--scan-start-deg`, `--scan-stop-deg`: reviewed scan endpoints.
- `--step-deg`: angular step.
- `--noise-tolerance-mw`: tolerated reversal when finding branches; default
  `0.1` mW.
- `--duration-s`: trace duration; default `3` s.
- `--initial-settle-s`: first trace wait; default `5` s.
- `--settle-s`: later trace wait; default `3` s.
- `--poll-interval-s`: default `0.1` s.
- `--range-option`: default `AUTO`; may be set to `"30.0mW"`, for example.
- `--raw-power-ceiling-mw`: hard raw-sample ceiling; default `50` mW.
- `--output-directory`: output parent.

## 6. Set power within a range

**Hardware motion/acquisition.** Uses bounded feedback and leaves the
waveplate at a measured power inside the requested interval:

```powershell
python -m tools.waveplate_power_control set-range `
    --minimum-power-mw 6.9 `
    --maximum-power-mw 7.2 `
    --waveplate-min-deg 75 `
    --waveplate-max-deg 114 `
    --direction increasing `
    --calibration results\waveplate_power_control\scan_NAME\malus_calibration.json `
    --raw-power-ceiling-mw 30
```

- `--calibration`: optional improved first guess; omit it for the original
  interpolation/bisection method.
- `--maximum-iterations`: default `8`.
- `--minimum-angle-step-deg`: default `0.02`°.
- Acquisition/range/ceiling options are the same as the mapping command.

Full help:

```powershell
python -m tools.waveplate_power_control scan --help
python -m tools.waveplate_power_control set-range --help
```

## 7. Fit an existing waveplate calibration CSV

**Offline.** Creates a calibration JSON without connecting hardware:

```powershell
python -m tools.fit_waveplate_calibration `
    results\waveplate_power_control\scan_NAME\waveplate_power.csv `
    --waveplate-min-deg 75 `
    --waveplate-max-deg 114 `
    --direction increasing `
    --output results\waveplate_power_control\scan_NAME\malus_calibration_75_114.json
```

- `csv_path`: positional path to `waveplate_power.csv`.
- `--output`: optional JSON path; otherwise saves beside the CSV.

## 8. Analyse a saved experiment

**Offline.** Integrates harmonic windows and creates publication-data CSVs and
plots without modifying acquisition data:

```powershell
python -m tools.analyse_experiment `
    results\Experiment_Name `
    --harmonic H5:390:410 `
    --use-background `
    --no-transmission-correction `
    --plot-all `
    --polar
```

Inputs:

- `experiment_directory`: first positional path.
- `--harmonic NAME:MIN_NM:MAX_NM`: repeat for multiple harmonic windows.
- `--use-background [NAME]`: subtract a saved background; default name is
  `pre_scan_dark`.
- `--no-background`: explicitly use no background.
- `--transmission-fraction`: scalar fraction in `(0, 1]`.
- `--transmission-curve`: CSV with wavelength and transmission fraction.
- `--no-transmission-correction`: explicitly use no transmission correction.
- `--sample-angle`: create an input scan at one sample angle; repeatable.
- `--input-coordinate`: one of `waveplate_angle_deg`, `power_mw`,
  `fluence_mj_cm2`, or `intensity_w_cm2`. Default is achieved power when
  complete, otherwise waveplate angle.
- `--input-value`: create a rotation plot at a selected coordinate value;
  repeatable.
- `--input-tolerance`: absolute matching tolerance; default `1e-6`.
- `--waveplate-angle`: legacy angle-selection alias.
- `--signal`: plotted derived quantity. Choices are `integrated_signal`,
  `raw_integrated_signal`, `background_corrected_integral`, `peak_signal`, and
  `raw_peak_signal`.
- `--plot-all`: create all available input and rotation plots.
- `--polar`: also create polar rotation plots.
- `--normalise`: normalise each harmonic series.
- `--save-pdf`: add PDF output; default output is PNG plus exact CSV.
- `--power-decimal-places`: display/filename precision; default `1`. CSV/JSON
  retain full precision.
- `--annotate-corrections` / `--no-annotate-corrections`: toggle figure footer.
- `--output-directory`: choose the analysis output folder.

## 9. Live spectrometer

**Hardware acquisition.** Connects only the Ocean SR and opens a live plot:

```powershell
python -m tools.live_spectrometer
```

CLI inputs:

- `--serial`: spectrometer serial.
- `--backend`: `pyseabreeze`, `cseabreeze`, its `seabreeze` alias, or `auto`.
  The default is `SPECTROMETER.backend` in `hardware/config.py`, currently
  `pyseabreeze` for SR600415. `auto` tries `pyseabreeze` then `cseabreeze`.
- `--integration-time-ms`: initial integration time; default `10` ms.
- `--averages`: default `1`.
- `--output-directory`: save directory used by the `S` key.
- `--refresh-interval`: plot refresh pause; default `0.05` s.
- `--x-min`, `--x-max`, `--y-min`, `--y-max`: initial axes.
- `--saturation-level`: warning threshold; default `65535` counts.

Important keyboard controls are printed in the terminal after startup. `B`
captures/replaces the live background, `G` toggles subtraction, `S` saves, and
the quit key closes the utility cleanly.

## 10. Laser-off target-scan order test

**Hardware motion; optional dark acquisition.** This is a commissioning tool,
not a normal regression test:

```powershell
python -m tools.test_target_power_scan_hardware `
    --laser-off `
    --sample-angles 0 10 `
    --simulated-target-powers-mw 5 7 `
    --waveplate-angles 80 90
```

- `--laser-off`: required operator assertion.
- `--simulated-target-powers-mw`: labels only; no feedback targeting.
- `--waveplate-angles`: one reviewed angle per simulated power.
- `--exercise-optical-paths`: opens the shutter with the laser asserted off to
  acquire dark power traces and spectra.
- `--leave-rotation-stages`: otherwise stages return to starting positions.
- Power duration, settling, spectrometer, range, output, and `--yes` options
  are available; use `--help` for their exact current defaults.

## 11. Custom intensity plotting script

**Offline.** `analysis/plot_harmonic_intensity_data_after_analysis_code.py`
currently has no command-line parser. Edit its input CSV path, beam parameters,
selected signal column, and plotting choices inside the file before running:

```powershell
python analysis\plot_harmonic_intensity_data_after_analysis_code.py
```

## Quick help rule

Before using an unfamiliar command:

```powershell
python -m MODULE_NAME --help
```

For commands with subcommands, put `--help` after the subcommand:

```powershell
python -m tools.test_power_probe_hardware measure --help
python -m tools.waveplate_power_control scan --help
```
