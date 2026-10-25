# Spectrometer panel review — 2026-10-23

The live Alignment panel was reviewed through the Qt controls, plot interaction,
worker commands, Ocean driver, background handling, and saving paths. The
resulting changes were checked with synthetic spectra and fake vendor APIs.
No physical devices were opened, read, moved, or enumerated.

## Findings and implemented changes

| Finding | Result |
|---|---|
| GUI allowed exposure settings the connected driver could not accept | Connection snapshots now carry the actual model and backend-reported exposure range; the control constrains input and shows that range. |
| A failed exposure command could leave cached metadata claiming the rejected setting | Validation precedes the command; cached exposure is committed only after acceptance and microsecond quantization. |
| An invalid live settings update disconnected a healthy detector | A validation failure is logged and the last valid acquisition settings continue. Invalid startup settings also retain the healthy handle. USB/configuration failures still stop and release it. |
| Pause waited for all requested averages | The Ocean driver checks cancellation between reads and discards incomplete averaged frames. A current USB read still has to finish. |
| Wavelength calibration was requested repeatedly during streaming | Calibration is cached for one instrument session and copied into returned spectra. Reconnection invalidates it. |
| A vendor API reusing its intensity buffer could corrupt software averaging | The accumulator now owns its first array. Tests simulate buffer reuse. |
| A prior instrument's background/display state could survive reconnection | Reconnection clears those buffers and the GUI clears the stale trace/readout. |
| Saving while paused was unavailable or could queue work until the next live run | A separate idle-worker save action now writes the last displayed frame while paused. Files remain pickle-free. |
| No logarithmic display or plot panning | Added Log Y, Pan, and Fit spectrum controls; y-axis dragging and cursor inspection also work on logarithmic views. |

Log Y masks non-positive values only in the plotted trace. It does not replace,
clip, or modify the acquired/saved data. An all-non-positive trace produces an
explanation instead of a misleading curve or invalid logarithmic limits.
Panning freezes both axis ranges across incoming frames. Fit spectrum restores
automatic ranges; the Log Y choice is retained.

## Integration-time limit

The SR6 rating is **7.2 ms–5 s**, according to the
[Ocean Optics SR-series manual](https://www.oceanoptics.com/wp-content/uploads/2025/10/UM-SR-Series_1025.pdf).
The installed SeaBreeze SR6 implementation rejects its upper endpoint, so the
panel accepts **7.2–4999.999 ms**. This is a detector/driver constraint rather
than an arbitrary four-second GUI restriction. No vendor code was patched to
raise the hardware limit.

The UI uses backend-reported limits for each connected model, conservatively
excluding the ambiguous upper endpoint by one microsecond. These values are
library capability data, not a new physical characterization. Averaging can
extend the total observation interval; the result remains an arithmetic mean,
not a longer single exposure or summed counts. Nominal frame exposure displays
integration time multiplied by averaging count, plus unspecified readout time.

## OceanFX and other Ocean spectrometers

The existing serial-based driver uses SeaBreeze's common spectrum interface;
its historical `OceanSR` class name is retained for existing callers. The
panel now offers a persistent driver choice while disconnected:

- Python USB (`pyseabreeze`): retains the configured SR setup's default.
- Native SeaBreeze USB (`cseabreeze`): the intended OceanFX USB route.
- Automatic fallback: tries Python then native.

For OceanFX, disconnect the GUI spectrometer, choose **Native SeaBreeze USB
(OceanFX)**, enter its actual serial in Devices, and connect that device.
Close OceanView before requesting GUI ownership. The detected model and its
accepted exposure range appear in Alignment. Other hardware is not required.
Driver changes are refused while connected or busy.

OceanFX specifies **10 microseconds–10 seconds** and USB/Ethernet interfaces in
the [manufacturer specification](https://www.oceanoptics.com/spectrometer/ocean-fx/).
The [SeaBreeze changelog](https://github.com/ap--/python-seabreeze/blob/main/CHANGELOG.md)
records native OceanFX exposure support and Python OceanFX support over IPv4.
The installed 2.11.0 Python FX definition uses IPv4 transport only; this GUI
does not expose network-address configuration. It does not implement OceanFX
buffered high-speed acquisition or onboard averaging. Standard software-averaged
spectra use the existing canonical Spectrum model.

OceanFX model/range propagation and acquisition were tested with a fake native
backend. Physical OceanFX connection, Windows USB driver compatibility, detector
timing, and actual readout performance remain unverified.

## Verification

**30/30 explicitly selected hardware-free test modules passed.** The complete
record is in `results/gui_logs/spectrometer_review_tests_20261023.json`, including
the initial failure and successful retest of one pre-existing Windows TEMP
short-path/long-path comparison. That assertion now checks folder identity;
analysis implementation was not changed.

The suite includes driver/backend selection, exposure boundary/rejection cases,
buffer ownership, cancellation, background/session isolation, paused saving,
log/non-positive handling, transformed panning/scaling, cursor readouts, GUI
layout, fake hardware interlocks, experiment workflows, persistence round trips,
and offline analysis. The final signed-data log-toggle case was also rerun
successfully with UserWarnings treated as errors.

Hardware-dependent tests (`test_hardware_manager`, `test_ocean_sr`, physical
rotation-stage, shutter, and MFF tests) were deliberately excluded. There is no
claim of real-hardware validation or complete feature parity with OceanView.

## Main files

Launch follow-up: a recursive Qt paint path was subsequently found in the
cursor draw-event handler. It now paints only into the current Agg renderer;
it does not call QtAgg blit from draw_event. The added
`tests.test_gui_plot_repaint` passes on both offscreen and native Windows Qt,
including pending draws inside paintEvent and full GUI startup. The interaction,
fake live-view, widget, and launcher regressions were rerun successfully.

- `gui/main_window.py`: panel controls, capability presentation, log display, reset, and paused-save routing.
- `gui/spectrum_plot_interaction.py`: linear/log scaling and panning, reused cursor marker.
- `gui/hardware_worker.py`, `gui/spectrometer_backend.py`, `gui/simulated_backend.py`, `gui/state.py`: ownership, command handling, capability snapshots, paused saves.
- `hardware/devices/spectrometer/ocean_sr.py`: validated exposures, calibration caching, cancellation, and buffer ownership.
- Relevant fake-driver/Qt/interaction regressions and operator documentation.
