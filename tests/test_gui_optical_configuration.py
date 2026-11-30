"""Offscreen optical-configuration GUI checks; no laboratory device is opened."""

from __future__ import annotations

from dataclasses import replace
import os
import time
import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["ROTATION_GUI_DISABLE_SETTINGS"] = "1"

from PySide6.QtWidgets import QApplication

from gui.main_window import CampaignMainWindow
from analysis.measurement import Measurement
from hardware.devices.spectrometer.spectrum import Spectrum


def main() -> None:
    application = QApplication.instance() or QApplication([])
    window = CampaignMainWindow()
    window.show()
    commands = []
    window.move_stage_requested.connect(lambda *args: commands.append(args))
    try:
        deadline = time.monotonic() + 3
        while window._latest_snapshot is None:
            application.processEvents()
            assert time.monotonic() < deadline
        assert window.optical_configuration.count() == 3
        assert window._request_from_form().power_control_optic == "waveplate_before_polariser"
        window.optical_configuration.setCurrentIndex(window.optical_configuration.findData("polariser_sample"))
        assert window._rotation_target_mode == "sample"
        assert window.alignment_optical_configuration.currentData() == "polariser_sample"
        assert "Changing power changes" in window.alignment_optical_configuration_note.text()
        assert "360-degree" in window.preflight_text.toPlainText()
        assert "Power polariser" in window.devices_waveplate_target_label.text()
        assert not window.power_calibration.isEnabled()
        assert "rotating power polariser" in window.calibration_summary.text()
        window.intensity_values.setText("5")
        assert window._request_from_form().power_control_optic == "linear_polariser"

        window.alignment_optical_configuration.setCurrentIndex(
            window.alignment_optical_configuration.findData("polariser_polarisation"))
        assert window.optical_configuration.currentData() == "polariser_polarisation"
        assert window._rotation_target_mode == "polarization_half_waveplate"
        assert window.devices_sample_move.text() == "Move Polarisation HWP"
        window.intensity_values.setText("5 7")
        window.sample_angles.setText("0 90 180 270 360")
        assert "Acknowledge" in window.preflight_text.toPlainText()
        window.polarisation_changes_ack.setChecked(True)
        request = window._request_from_form()
        assert request.full_rotation_scan
        assert request.optics_metadata["input_polarisation_changes_with_power_setting"]
        settings = window._project_scan_settings()
        window._set_optical_configuration("waveplate_power")
        window._apply_project_scan_settings(settings)
        assert window._power_control_optic == "linear_polariser"
        assert window.polarisation_changes_ack.isChecked()
        assert window.optical_configuration.currentData() == "polariser_polarisation"

        window._set_optical_configuration("waveplate_power")
        window.rotation_target.setCurrentIndex(window.rotation_target.findData("linear_polariser"))
        assert window._power_control_optic == "waveplate_before_polariser"
        assert window.power_calibration.isEnabled()
        assert window.power_measurement_cadence.currentData() == "per_rotation_point"
        assert "probe must measure after" in window.optical_configuration_note.text()
        assert "Polariser mount angle" in window.scan_form.labelForField(window.sample_angles).text()
        assert window._request_from_form().rotation_target == "linear_polariser"
        assert "every rotation angle" in window.preflight_text.toPlainText()
        window._active_scan_request = window._request_from_form()
        for index, (angle, power) in enumerate(((0, 5), (90, 2.5)), start=1):
            spectrum = Spectrum(wavelengths=np.array([400., 500., 600.]),
                                intensities=np.array([1., 2., 3.]), integration_time_ms=10, serial="FAKE")
            measurement = Measurement(timestamp=1, waveplate_angle_deg=3, sample_angle_deg=angle,
                                      target_power_mw=5, power_mw=power, spectrum=spectrum)
            measurement.compute_statistics()
            window._show_measurement(measurement, index, 10)
        window._render_pending_dashboard()
        assert window.scan_axes.get_xlabel() == "Achieved power (mW)"
        assert any("Target setting 5 mW" in item.get_text() for item in window.scan_axes.get_legend().get_texts())

        original = window._latest_snapshot
        window._show_snapshot(replace(original, busy=True))
        assert not window.optical_configuration.isEnabled()
        assert not window.alignment_rotation_target.isEnabled()
        window._set_optical_configuration("polariser_sample")
        assert window._power_control_optic == "waveplate_before_polariser"
        window._show_snapshot(original)
        window._apply_project_scan_settings({"rotation_target": "sample"})
        assert window._request_from_form().power_control_optic == "waveplate_before_polariser"
        assert window.power_measurement_cadence.currentData() == "per_intensity"
        assert not commands
        application.processEvents()
    finally:
        window.close()
        application.processEvents()
    print("GUI OPTICAL CONFIGURATION TEST PASSED")


if __name__ == "__main__":
    main()
