"""Hardware-free backend-selection and health tests for the Ocean driver."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from hardware.devices.spectrometer.ocean_sr import OceanSR


@dataclass
class FakeDescriptor:
    serial_number: str


class FakeSpectrometer:
    def __init__(self, descriptor: FakeDescriptor) -> None:
        self.serial_number = descriptor.serial_number
        self.integration_time_us = 0
        self.closed = False
        self.trigger = 3  # Simulate an external trigger left by another application.
        self.read_error: Exception | None = None
        self.trigger_error: Exception | None = None
        self.model = "SR6"
        self.integration_time_micros_limits = (7200, 5_000_000)
        self.integration_error: Exception | None = None
        self.read_calls = self.wavelength_calls = 0
        self.reuse_buffer = False
        self.buffer = np.zeros(3)

    def trigger_mode(self, mode: int) -> None:
        if self.trigger_error is not None:
            raise self.trigger_error
        self.trigger = mode

    def integration_time_micros(self, value: int) -> None:
        if self.integration_error is not None:
            raise self.integration_error
        assert self.integration_time_micros_limits[0] <= value < self.integration_time_micros_limits[1]
        self.integration_time_us = int(value)

    def wavelengths(self) -> np.ndarray:
        self.wavelength_calls += 1
        return np.asarray([400.0, 500.0, 600.0])

    def intensities(self, **_kwargs) -> np.ndarray:
        self.read_calls += 1
        if self.read_error is not None:
            raise self.read_error
        assert self.trigger == 0, "Acquisition would wait indefinitely for an external trigger."
        if self.reuse_buffer:
            self.buffer[:] = self.read_calls
            return self.buffer
        return np.asarray([10.0, 20.0, 30.0])

    def close(self) -> None:
        self.closed = True


class BackendHarness:
    def __init__(self, serials: dict[str, list[str]]) -> None:
        self.serials = serials
        self.failures: dict[str, Exception] = {}
        self.loads: list[str] = []
        self.shutdowns: list[str] = []
        self.instances: list[FakeSpectrometer] = []
        self.model = "SR6"
        self.limits = (7200, 5_000_000)

    def load(self, backend: str):
        self.loads.append(backend)
        if backend in self.failures:
            raise self.failures[backend]

        def list_devices() -> list[FakeDescriptor]:
            return [FakeDescriptor(serial) for serial in self.serials[backend]]

        def create(descriptor: FakeDescriptor) -> FakeSpectrometer:
            instance = FakeSpectrometer(descriptor)
            instance.model = self.model
            instance.integration_time_micros_limits = self.limits
            self.instances.append(instance)
            return instance

        def shutdown() -> None:
            self.shutdowns.append(backend)

        return create, list_devices, shutdown


def main() -> None:
    py_harness = BackendHarness({"pyseabreeze": ["FAKE-SR"]})
    spectrometer = OceanSR(
        serial="FAKE-SR",
        backend="pyseabreeze",
        seabreeze_loader=py_harness.load,
    )
    spectrometer.connect()
    assert spectrometer.integration_time_limits_ms == (7.2, 4999.999)
    assert spectrometer.info()["model"] == "SR6"
    for invalid in (0, -1, float("nan"), float("inf"), 7.199, 5000):
        try:
            spectrometer.set_integration_time(invalid)
        except ValueError:
            pass
        else:
            raise AssertionError("Invalid exposure was accepted")
        assert spectrometer.integration_time_ms == 10.0
    py_harness.instances[0].integration_error = RuntimeError("synthetic device rejection")
    try:
        spectrometer.set_integration_time(20)
    except RuntimeError:
        pass
    else:
        raise AssertionError("Device rejection was hidden")
    assert spectrometer.integration_time_ms == 10.0
    py_harness.instances[0].integration_error = None
    spectrometer.set_integration_time(4999.999)
    assert py_harness.instances[0].integration_time_us == 4_999_999
    spectrometer.set_integration_time(10)
    assert spectrometer.connected
    assert spectrometer.active_backend == "pyseabreeze"
    assert spectrometer.info()["active_backend"] == "pyseabreeze"
    assert py_harness.instances[0].integration_time_us == 10_000
    assert py_harness.instances[0].trigger == 0
    py_harness.instances[0].trigger_error = RuntimeError("USB device busy")
    try:
        spectrometer.prepare_for_acquisition()
    except RuntimeError as error:
        assert "normal acquisition mode" in str(error)
        assert "USB device busy" in str(error) and "OceanView" in str(error)
    else:
        raise AssertionError("Trigger configuration failure was hidden.")
    py_harness.instances[0].trigger_error = None
    py_harness.instances[0].trigger = 3
    spectrometer.prepare_for_acquisition()
    assert py_harness.instances[0].trigger == 0
    spectrum = spectrometer.acquire(averages=2)
    assert np.array_equal(spectrum.wavelengths, [400.0, 500.0, 600.0])
    assert np.array_equal(spectrum.intensities, [10.0, 20.0, 30.0])
    spectrometer.acquire()
    assert py_harness.instances[0].wavelength_calls == 1
    py_harness.instances[0].read_error = TimeoutError("USB timed out")
    try:
        spectrometer.acquire()
    except RuntimeError as error:
        assert "USB timed out" in str(error) and "OceanView" in str(error)
        assert isinstance(error.__cause__, TimeoutError)
    else:
        raise AssertionError("USB read failure was hidden.")
    py_harness.instances[0].read_error = None
    assert spectrometer.check_connection() is True

    py_harness.serials["pyseabreeze"] = ["OTHER-SR"]
    try:
        spectrometer.check_connection()
    except RuntimeError as error:
        assert "no longer present on USB" in str(error)
        assert "OTHER-SR" in str(error)
    else:  # pragma: no cover
        raise AssertionError("A missing Ocean spectrometer was reported connected.")
    spectrometer.disconnect()
    assert py_harness.instances[0].closed
    assert py_harness.shutdowns == ["pyseabreeze"]

    native_harness = BackendHarness({"cseabreeze": ["NATIVE-SR"]})
    native_harness.model = "OceanFX"
    native_harness.limits = (10, 10_000_000)
    native = OceanSR(
        serial="NATIVE-SR",
        backend="seabreeze",
        seabreeze_loader=native_harness.load,
    )
    native.connect()
    assert native.backend == "cseabreeze"
    assert native.active_backend == "cseabreeze"
    assert native_harness.loads == ["cseabreeze"]
    assert native.model == "OceanFX"
    assert native.integration_time_limits_ms == (0.01, 9999.999)
    native.disconnect()
    assert native_harness.shutdowns == ["cseabreeze"]

    buffered_harness = BackendHarness({"pyseabreeze": ["BUFFER-SR"]})
    buffered = OceanSR(serial="BUFFER-SR", seabreeze_loader=buffered_harness.load)
    buffered.connect()
    vendor = buffered_harness.instances[0]
    vendor.reuse_buffer = True
    assert np.array_equal(buffered.acquire(averages=3).intensities, [2, 2, 2])
    vendor.read_calls = 0
    assert buffered.acquire_interruptible(averages=1000, stop_requested=lambda: vendor.read_calls >= 1) is None
    assert vendor.read_calls == 1
    assert buffered.acquire_interruptible(averages=1000, stop_requested=lambda: True) is None
    assert vendor.read_calls == 1
    buffered.disconnect()

    auto_harness = BackendHarness(
        {
            "pyseabreeze": ["PY-ONLY"],
            "cseabreeze": ["AUTO-SR"],
        }
    )
    automatic = OceanSR(
        serial="AUTO-SR",
        backend="auto",
        seabreeze_loader=auto_harness.load,
    )
    automatic.connect()
    assert automatic.active_backend == "cseabreeze"
    assert auto_harness.loads == ["pyseabreeze", "cseabreeze"]
    assert auto_harness.shutdowns == ["pyseabreeze"]
    automatic.disconnect()
    assert auto_harness.shutdowns == ["pyseabreeze", "cseabreeze"]

    failed_harness = BackendHarness(
        {"pyseabreeze": [], "cseabreeze": ["FALLBACK-SR"]}
    )
    failed_harness.failures["pyseabreeze"] = RuntimeError("backend unavailable")
    fallback = OceanSR(
        serial="FALLBACK-SR",
        backend="auto",
        seabreeze_loader=failed_harness.load,
    )
    fallback.connect()
    assert fallback.active_backend == "cseabreeze"
    fallback.disconnect()

    disconnected = OceanSR(
        serial="FAKE-SR",
        seabreeze_loader=py_harness.load,
    )
    try:
        disconnected.check_connection()
    except RuntimeError as error:
        assert "not connected" in str(error)
    else:  # pragma: no cover
        raise AssertionError("A disconnected Ocean spectrometer passed its health check.")

    try:
        OceanSR(serial="FAKE-SR", backend="not-a-backend")
    except ValueError as error:
        assert "Unsupported SeaBreeze backend" in str(error)
    else:  # pragma: no cover
        raise AssertionError("An invalid SeaBreeze backend was accepted.")

    print("OCEAN SR BACKEND/HEALTH TEST PASSED")


if __name__ == "__main__":
    main()
