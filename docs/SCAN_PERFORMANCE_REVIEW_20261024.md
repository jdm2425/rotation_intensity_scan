# Scan performance review — 24 October 2026

This is an offline review of the completed run
`results/SAL/campaign_data/runs/Iris_Rubrene_2900nm_4500ms_20261024_171441_836376`.
No hardware was connected, no scan settings were changed, and the original run
files were only read. This document records the baseline review and proposals.
The subsequent prediction, preview, and timing implementation is described in
`CURRENT_STATE.md`; averaging and power-sampling settings were preserved.

## Measured acquisition budget

The run state records 17:14:41.844310 to 17:42:29.148159: **1,667.304 seconds
(27 min 47 s)**. There are five target powers at one sample angle, but each
target contains ten saved spectra, each averaging five sequential exposures.
There are consequently **50 saved spectra and 250 sample exposures**.

| Contribution | Time | Evidence |
| --- | ---: | --- |
| Sample exposure | 1,125 s / 18 min 45 s | 50 spectra × 5 averages × 4.5 s |
| Closed-shutter background exposure | 22.5 s | One background, also with five averages |
| Power sampling | 220.016 s / 3 min 40 s | Sum of all 22 recorded trace durations |
| Configured power settling | 66 s / 1 min 6 s | 22 traces × 3 s |
| Remaining wall time | 233.788 s / 3 min 54 s | Motion, shutter operations, verification, USB/readout, persistence, and other overhead; not individually timed |
| Total | 1,667.304 s | `run_state.json` |

The exposure budget assumes each configured exposure takes its nominal duration.
It is not an instrument-side timing measurement. The residual therefore also
contains any difference between nominal and actual detector acquisition time.

For consecutive saved measurements within a target, timestamps give a mean
interval of **23.809 s**, median 23.742 s, and range 23.679–24.192 s. Subtracting
22.5 s of configured exposure leaves approximately **1.309 s per interval**.
There is no evidence here of a separate 15-second plot delay. The five sequential
detector reads explain the apparently long wait after a 4.5-second integration.

The detector driver averages all five exposures before returning a `Spectrum`.
The GUI scan publishes that spectrum after saving it, then updates the displayed
mean across completed replicates. It does not publish intermediate exposures.
Relevant code: `hardware/devices/spectrometer/ocean_sr.py::_acquire`,
`gui/spectrometer_backend.py::run_scan`, and
`gui/main_window.py::_show_measurement`.

## Power targeting

| Requested power | Achieved mean | Feedback measurements |
| --- | ---: | ---: |
| 1.5 mW | 1.428540 mW | 5 |
| 2.0 mW | 2.098759 mW | 5 |
| 2.5 mW | 2.482446 mW | 4 |
| 3.0 mW | 3.185755 mW | 4 |
| 3.5 mW | 3.690652 mW | 4 |

Every target starts by measuring 1° and 90° again. The controller deliberately
discards its previous observations to obtain a fresh bracket in case of drift;
the GUI also constructs a new controller for every target. All intermediate
feedback measurements use the same 10-second duration and 3-second settling
delay as the final accepted measurement. The probe is already inserted only
once per target, rather than once per feedback measurement.

**This run did not use Malus-law interpolation.** Its saved
`power_calibration_file` is null. The default controller uses linear interpolation
between the current angle/power bracket, with a midpoint fallback for repeated
candidates. For example, the first candidate is exactly reproduced by:

```text
1° + (1.5 − 0.02) / (4.86345 − 0.02) × (90° − 1°) = 28.1955°
```

Optional Malus calibration already exists. Its model is
`P(angle) = c + a*cos(4*angle) + b*sin(4*angle)` with angles converted to radians.
However, the present controller still measures both endpoints before using
that calibration to propose a candidate. Loading a calibration alone therefore
does not eliminate repeated endpoint measurements. A model must be checked
against the actual optical response and its verified monotonic branch before
being trusted to propose angles.

The ten endpoint traces account for at least 130 seconds of sampling and
settling, excluding travel and shutter overhead. Eight are repeated endpoints
after the first target, accounting for at least 104 seconds. Avoiding those
repeats and unnecessary large moves is a worthwhile improvement, but exposure
remains the largest contribution to this run.

## Recommendations, in priority order

1. **Make the acquisition budget explicit in the GUI.** Show exposure per
   saved spectrum, exposures per target, expected time to the next update,
   and separate progress for feedback and spectra. Add monotonic phase timings
   around motion, shutter/verification, settling, meter sampling, detector reads,
   and persistence to account for the residual overhead on future runs.
   These changes need no reduction in scientific data or safety checks.

2. **Choose the averaging budget deliberately.** The experiment fields are
   `Internal averages` and `Independent spectra per point`. With the current
   settings they multiply to 50 exposures per target. Keeping ten independent
   spectra and reducing internal averages from five to one would remove
   900 seconds of sample exposure and 18 seconds of background exposure.
   If other costs stayed unchanged, this run would take approximately
   **12 min 29 s**, with updates around 5–6 seconds. This is a projection,
   not a measured faster run; total exposure and statistical precision would
   decrease. Retaining all 250 exposures retains an 18 min 45 s sample-exposure
   floor. A faster preview can instead show partial averages after each exposure
   without changing the final saved average, but does not shorten the scan.

3. **Implement bounded prediction followed by fresh feedback.** Carry actual
   verified angle/power observations forward within a scan, use a local
   interpolation or validated calibration to propose the next angle, and measure
   that candidate afresh. Correct locally if necessary. Fall back to the current
   full-bracket procedure when predictions disagree with new readings, targets
   are unsupported, convergence fails, or the model is invalidated by a pause,
   hardware reconnection, manual intervention, or configuration change.
   Previous data guide proposals; they never substitute for achieved power.
   Retain branch bounds, measured final power, raw traces, power-ceiling/status
   checks, verified shutter closure before motion, and verified probe retraction
   before spectra. Test drift, nonlinearity, fallback, cancellation, unsafe
   samples, and persistence using fakes before any approved hardware test.

4. **Only then consider separate coarse and final power windows.** Shorter
   coarse measurements followed by a full final verification could save time,
   but this run does not establish that short windows are accurate. In the
   first 90° trace, the first 30 samples average 4.469 mW and the last 30 average
   5.073 mW. Other traces also change during sampling. This could include sensor
   response, source drift, or stream behaviour; the data alone do not identify
   the cause. Do not simply reduce every measurement to 1–2 seconds or remove
   settling. Validate response and stream freshness first. Retain all raw
   samples and existing statistics; any new stability criterion needs explicit
   design and verified device timing information. The comparison above uses
   sample order, without assuming units for vendor timestamps.

5. **Profile small overheads before changing motion or shutter behaviour.**
   The code commands the same sample angle again for each target and performs
   several safety readbacks. A live-position check could avoid a redundant
   move when already within the existing tolerance. Do not remove interlocks,
   increase motion limits, or keep the beam open across operations merely to
   chase the roughly 1.3-second per-spectrum residual.

## Saturation check

All 50 saved spectra contain values at 65,535 counts, with 91–400 clipped pixels
per spectrum. **None of those clipped pixels lie in the configured H5 window
(530–630 nm).** The background does not clip. This warrants checking which
spectral regions matter before changing integration time: shortening exposure
may improve both speed and usable dynamic range, but also reduces the signal
collected in H5. Internal averaging does not recover already clipped exposures.

## Verification and scope

Read `config.json`, `run_state.json`, `measurements.csv`,
`power_attempts.json`, `power_measurements.json`, all 50 spectrum archives,
the background archive, and all 22 raw power archives. NumPy archives were
loaded with `allow_pickle=False`. No original data were rewritten.

These hardware-free regression modules passed using the project venv:

```powershell
.\.venv\Scripts\python.exe -m tests.test_ocean_sr_health
.\.venv\Scripts\python.exe -m tests.test_target_power_experiment_workflow
```

These tests use injected fake devices. They verify existing averaging/backend
and targeting/persistence behaviour; they do not validate the proposed fast
controller or a shorter physical sensor acquisition. No hardware tests were run.
