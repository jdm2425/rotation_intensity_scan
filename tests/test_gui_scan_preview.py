"""Offscreen preview ordering and display tests; no hardware is connected."""

from __future__ import annotations

from dataclasses import replace
import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["ROTATION_GUI_DISABLE_SETTINGS"] = "1"

import numpy as np
from PySide6.QtWidgets import QApplication

from analysis.measurement import Measurement
from gui.main_window import CampaignMainWindow
from gui.state import ScanPreview, ScanRequest
from hardware.devices.spectrometer.spectrum import Spectrum


def main() -> None:
    application = QApplication.instance() or QApplication([])
    window = CampaignMainWindow()
    window.show()
    try:
        window.integration_time.setValue(4500)
        window.averages.setValue(5)
        window.spectra_per_point.setValue(10)
        window._update_preflight()
        assert "22.5 s per saved spectrum" in window.exposure_budget.text()
        assert "225 s per point" in window.exposure_budget.text()
        window.reuse_power_feedback.setChecked(False)
        assert not window._request_from_form().reuse_power_feedback
        settings = window._project_scan_settings()
        window.reuse_power_feedback.setChecked(True)
        window._apply_project_scan_settings(settings)
        assert not window.reuse_power_feedback.isChecked()

        request = ScanRequest(sample_angles_deg=(0,), intensity_values=(2,),
                              spectra_per_point=2, averages=5)
        window._active_scan_request = request
        window._scan_started_monotonic = time.monotonic()
        window._scan_running = True
        window.progress.setRange(0, 2)
        window.progress.setValue(0)
        spectrum = Spectrum(wavelengths=np.array([400., 500., 600.]),
                            intensities=np.array([1., 2., 3.]),
                            integration_time_ms=4500, serial="FAKE", averages=1)
        frame = ScanPreview(spectrum=spectrum, series_value=2, sample_angle_deg=0,
                            replicate_index=1, averages_completed=1, averages_total=5,
                            completed_spectra=0, total_spectra=2)
        # Keep only the newest frame; no measurements or progress are invented.
        for count in range(1, 5):
            window.worker._store_scan_preview(replace(frame, averages_completed=count))
        window._consume_scan_preview()
        assert "exposure 4/5" in window.run_status.text()
        assert window.progress.value() == 0
        assert window._run_groups == {}
        assert window.worker.take_scan_preview() is None
        assert "preview" in window.spectrum_axes.lines[0].get_label()
        np.testing.assert_array_equal(window.spectrum_axes.lines[0].get_ydata(), [1, 2, 3])

        measurement = Measurement(timestamp=time.time(), waveplate_angle_deg=3,
                                  sample_angle_deg=0, power_mw=2, target_power_mw=2,
                                  spectrum=replace(spectrum, averages=5))
        window._show_measurement(measurement, 1, 2)
        window._render_pending_dashboard()
        assert window.progress.value() == 1
        assert len(window._run_groups[(2., 0.)]) == 1
        assert window._latest_scan_preview is None
        # A final partial frame may arrive after the completed measurement.
        window.worker._store_scan_preview(replace(frame, averages_completed=5))
        window._consume_scan_preview()
        assert window._latest_scan_preview is None
        assert "Mean of 1 replicate" in window.spectrum_axes.lines[0].get_label()

        next_frame = replace(frame, replicate_index=2, completed_spectra=1)
        window._show_scan_preview(next_frame)
        assert len(window.spectrum_axes.lines) == 2
        assert "Saved mean" in window.spectrum_axes.lines[0].get_label()
        assert "preview" in window.spectrum_axes.lines[1].get_label()
        window._render_pending_dashboard()
        assert "preview" in window.spectrum_axes.lines[1].get_label()
        assert len(window._run_groups[(2., 0.)]) == 1

        # Failure/cancellation clears the provisional trace and restores saved data.
        window._scan_finished(False)
        assert window._latest_scan_preview is None
        assert not window._scan_preview_timer.isActive()
        assert len(window.spectrum_axes.lines) == 1
        assert "Mean of 1 replicate" in window.spectrum_axes.lines[0].get_label()
        assert len(window._run_groups[(2., 0.)]) == 1
        application.processEvents()
    finally:
        window._scan_running = False
        window._scan_preview_timer.stop()
        window.close()
        application.processEvents()
    print("GUI SCAN PREVIEW TEST PASSED")


if __name__ == "__main__":
    main()
