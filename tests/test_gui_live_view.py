"""Offscreen live alignment regression using fake hardware on the Qt worker."""

from __future__ import annotations

import os
from dataclasses import replace
import threading
import tempfile
from pathlib import Path
import time
import warnings
from unittest.mock import patch

import numpy as np
from matplotlib.backend_bases import Event, MouseEvent

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["ROTATION_GUI_DISABLE_SETTINGS"] = "1"

from PySide6.QtWidgets import QApplication, QMessageBox
from PySide6.QtCore import QSignalBlocker

from gui.main_window import CampaignMainWindow
from gui.spectrometer_backend import SpectrometerCampaignBackend
from tests.test_gui_spectrometer_backend import (
    FakePIStage, FakePowerMeter, FakeShutter, FakeSpectrometer, FakeStage,
)


def main() -> None:
    application = QApplication.instance() or QApplication([])
    window = CampaignMainWindow()
    window.show()

    def wait_until(predicate, message: str, timeout: float = 3.0) -> None:
        deadline = time.monotonic() + timeout
        while not predicate():
            application.processEvents()
            if time.monotonic() >= deadline:
                raise AssertionError(message)
            time.sleep(0.002)

    errors = []
    try:
        wait_until(lambda: window._latest_snapshot is not None, "No initial snapshot")
        # Construction is inert; replace every factory before any Connect action.
        backend = SpectrometerCampaignBackend(
            spectrometer_factory=FakeSpectrometer,
            stage_factory=FakeStage,
            shutter_factory=FakeShutter,
            pi_stage_factory=FakePIStage,
            power_meter_factory=FakePowerMeter,
        )
        window.worker.backend = backend
        window.connect_device_requested.emit("spectrometer", backend.serial)
        wait_until(lambda: backend.connected and window.live_start_button.isEnabled(),
                   "Spectrometer-only connection did not enable live view")
        assert not window._latest_snapshot.all_connected
        assert backend._pi_stage is None and backend._shutter is None
        assert not backend._stages and backend._power_meter is None
        window.tabs.setCurrentWidget(window.alignment_page)
        spectrum_device = backend._spectrometer
        line = window._alignment_line
        render_count = [0]
        redraw = window._redraw_alignment

        def count_redraws() -> None:
            render_count[0] += 1
            redraw()

        window._redraw_alignment = count_redraws
        window.live_start_button.click()
        assert window.live_status.text().startswith("Starting live view")
        assert window.live_stop_button.isEnabled()
        wait_until(lambda: render_count[0] >= 3, "Live plot never started")
        assert spectrum_device.frame > render_count[0]
        assert window._alignment_line is line
        assert len(window.alignment_axes.lines) == 1
        assert window.live_status.text().startswith("Frame ")
        assert any(name == "normal_trigger" for name, _ in spectrum_device.calls)

        window.live_integration_time.setValue(4.0)
        wait_until(lambda: spectrum_device.integration_time_ms == 4.0,
                   "Live settings were not applied")
        window.live_stop_button.click()
        wait_until(lambda: not window._live_running, "Pause did not finish promptly")
        assert not window._live_display_timer.isActive()
        assert backend.connected
        assert window.live_save_button.isEnabled()
        with tempfile.TemporaryDirectory(prefix="paused_spectrum_") as temporary:
            window.live_output.setText(temporary)
            window.live_save_button.click()
            wait_until(lambda: f"Live spectrum saved: {temporary}" in window.device_log.toPlainText(),
                       "Paused spectrum was not saved")
            with np.load(next(Path(temporary).glob("*.npz")), allow_pickle=False) as saved:
                assert np.array_equal(saved["intensities"], window._latest_live_spectrum.intensities)
        assert {owner for _, owner in spectrum_device.calls} == {
            next(owner for name, owner in spectrum_device.calls if name == "connect")
        }
        assert all(owner != threading.get_ident() for _, owner in spectrum_device.calls)

        # Inspect and rescale the displayed data without touching acquisition.
        canvas, axes = window.alignment_canvas, window.alignment_axes
        canvas.draw()
        displayed = window._latest_live_spectrum
        px, py = axes.transData.transform((500., displayed.intensities[1]))
        canvas.callbacks.process("motion_notify_event", MouseEvent("motion_notify_event", canvas, px, py))
        assert window.live_cursor_wavelength.text() == "lambda = 500.000 nm"
        assert window.live_cursor_counts.text() == f"counts = {displayed.intensities[1]:,.3f}"
        frame = displayed.copy()
        frame.intensities = frame.intensities + 1
        window._show_live_spectrum(frame, frame, {"frame": 0})
        assert window.live_cursor_counts.text() == f"counts = {frame.intensities[1]:,.3f}"

        canvas.draw()
        box = axes.bbox
        axis_x, axis_y = box.x0 - 5, (box.y0 + box.y1) / 2
        before = axes.get_ylim()
        for name, y_pixel in (("button_press_event", axis_y),
                              ("motion_notify_event", axis_y + box.height / 4),
                              ("button_release_event", axis_y + box.height / 4)):
            canvas.callbacks.process(name, MouseEvent(name, canvas, axis_x, y_pixel, button=1))
        assert not window.live_autoscale.isChecked()
        assert axes.get_ylim()[1] - axes.get_ylim()[0] < before[1] - before[0]
        scaled_limits = axes.get_ylim()
        assert np.allclose(scaled_limits, [float(window.live_y_min.text()), float(window.live_y_max.text())])
        window._show_live_spectrum(frame, frame, {"frame": 1})
        assert np.allclose(axes.get_ylim(), scaled_limits)
        window.live_autoscale.setChecked(True)
        assert axes.get_ylim()[1] - axes.get_ylim()[0] > scaled_limits[1] - scaled_limits[0]
        canvas.callbacks.process("figure_leave_event", Event("figure_leave_event", canvas))
        assert window.live_cursor_wavelength.text() == "lambda = — nm"
        assert window.live_cursor_counts.text() == "counts = —"

        # Commercial-panel controls preserve raw signed data and manual views.
        signed = frame.copy()
        signed.intensities = np.asarray([-5.0, 0.0, 20.0])
        window._show_live_spectrum(signed, signed, {"frame": 2})
        window.live_log_y.setChecked(True)
        assert axes.get_yscale() == "log"
        assert min(axes.get_ylim()) > 0
        assert np.isnan(window._alignment_line.get_ydata()[:2]).all()
        assert "2 non-positive" in window.live_plot_note.text()
        assert np.array_equal(signed.intensities, [-5, 0, 20])
        canvas.draw()
        box = axes.bbox
        cx, cy = (box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2
        before_x, before_y = axes.get_xlim(), axes.get_ylim()
        window.live_pan.setChecked(True)
        for name, x_pixel, y_pixel in (
            ("button_press_event", cx, cy),
            ("motion_notify_event", cx + box.width / 10, cy + box.height / 10),
            ("button_release_event", cx + box.width / 10, cy + box.height / 10),
        ):
            canvas.callbacks.process(name, MouseEvent(name, canvas, x_pixel, y_pixel, button=1))
        assert not window.live_autoscale.isChecked()
        assert axes.get_xlim()[0] < before_x[0]
        assert axes.get_ylim()[0] < before_y[0]
        panned = (axes.get_xlim(), axes.get_ylim())
        window._show_live_spectrum(signed, signed, {"frame": 3})
        assert np.allclose((axes.get_xlim(), axes.get_ylim()), panned)
        negative = signed.copy()
        negative.intensities = np.asarray([-3.0, 0.0, -1.0])
        window._show_live_spectrum(negative, negative, {"frame": 4})
        assert "No positive counts" in window.live_plot_note.text()
        assert min(axes.get_ylim()) > 0
        window.live_log_y.setChecked(False)
        with QSignalBlocker(window.live_log_y):
            window.live_log_y.setChecked(True)
        with warnings.catch_warnings():
            warnings.simplefilter("error", UserWarning)
            window._set_live_log_y(True)
        assert "No positive counts" in window.live_plot_note.text()
        window.live_pan.setChecked(False)
        window.live_log_y.setChecked(False)
        window._show_live_spectrum(frame, frame, {"frame": 5})
        window.live_fit.click()
        assert window.live_autoscale.isChecked()
        assert not window.live_x_min.text() and not window.live_y_min.text()
        assert axes.get_xlim()[0] < 400 and axes.get_xlim()[1] > 600

        capabilities = replace(window._latest_snapshot, spectrometer_model="SR6",
                               spectrometer_backend="pyseabreeze",
                               spectrometer_integration_limits_ms=(7.2, 4999.999))
        window._show_snapshot(capabilities)
        assert window.live_integration_time.minimum() == 7.2
        assert window.live_integration_time.maximum() == 4999.999
        assert "SR6" in window.live_device_info.text()
        assert not window.live_driver.isEnabled()

        # A burst takes one mailbox slot and causes one redraw of the newest frame.
        spectrum = window._latest_live_spectrum
        before = render_count[0]
        for frame in range(2_000):
            window.worker._store_live_frame(spectrum, spectrum, {"frame": frame})
        assert render_count[0] == before
        window._consume_live_frame()
        assert render_count[0] == before + 1
        assert window.live_status.text().startswith("Frame 2000 ")
        assert window.worker.take_live_frame() is None
        assert window._alignment_line is line

        # A stalled device call leaves Qt responsive and gets a visible warning.
        original_acquire = spectrum_device.acquire
        entered, release = threading.Event(), threading.Event()

        def stalled_acquisition(*, averages: int = 1):
            entered.set()
            if not release.wait(3.0):
                raise RuntimeError("Fake acquisition was not released by its test")
            return original_acquire(averages=averages)

        spectrum_device.acquire = stalled_acquisition
        window.live_start_button.click()
        try:
            wait_until(entered.is_set, "Fake detector never started its read")
            window._live_last_frame_at -= 10.0
            window._consume_live_frame()
            assert "No spectrum received" in window.live_status.text()
            assert "OceanView" in window.live_status.text()
            window.live_stop_button.click()
            assert "Stopping" in window.live_status.text()
        finally:
            release.set()
        wait_until(lambda: not window._live_running, "Stalled stream did not clean up")
        spectrum_device.acquire = original_acquire

        # A genuine acquisition failure releases the Ocean handle and shows its actual error.
        window._show_snapshot(backend.snapshot())

        def fail_acquisition(*, averages: int = 1):
            raise RuntimeError("synthetic Ocean USB read failure")

        spectrum_device.acquire = fail_acquisition
        with patch.object(QMessageBox, "critical", side_effect=lambda *args: errors.append(args[-1])):
            window.live_start_button.click()
            wait_until(lambda: not window._live_running, "Acquisition error did not stop live view")
        assert not backend.connected
        assert "synthetic Ocean USB read failure" in window.live_status.text()
    finally:
        window.worker.request_live_stop()
        wait_until(lambda: not window._live_running, "Live cleanup did not finish")
        window.close()
        application.processEvents()
    print("GUI LIVE VIEW TEST PASSED")


if __name__ == "__main__":
    main()
