"""Hardware-free tests for the capability-limited Ocean SR GUI backend."""

from __future__ import annotations

import tempfile
import json
from dataclasses import replace
import threading
import time
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import patch

import numpy as np

from gui.spectrometer_backend import SpectrometerCampaignBackend
from gui.state import (
    CalibrationRequest,
    LiveViewRequest,
    ScanRequest,
    TargetPowerRequest,
)
from data.data_loader import load_experiment
from hardware.devices.spectrometer.spectrum import Spectrum
from hardware.devices.spectrometer.ocean_sr import OceanSR
from tests.test_ocean_sr_health import BackendHarness
from hardware.devices.power_meter.models import PowerSample, PowerTrace


class FakeSpectrometer:
    def __init__(self, serial: str, integration_time_ms: float) -> None:
        self.serial = serial
        self.integration_time_ms = integration_time_ms
        self.connected = False
        self.calls: list[tuple[str, int]] = []
        self.frame = 0

    def connect(self) -> None:
        self.calls.append(("connect", threading.get_ident()))
        self.connected = True

    def disconnect(self) -> None:
        self.calls.append(("disconnect", threading.get_ident()))
        self.connected = False

    def set_integration_time(self, integration_time_ms: float) -> None:
        self.calls.append(("configure", threading.get_ident()))
        self.integration_time_ms = integration_time_ms

    def prepare_for_acquisition(self) -> None:
        self.calls.append(("normal_trigger", threading.get_ident()))

    def acquire(self, *, averages: int = 1) -> Spectrum:
        self.calls.append(("acquire", threading.get_ident()))
        time.sleep(0.002)
        self.frame += 1
        return Spectrum(
            wavelengths=np.array([400.0, 500.0, 600.0]),
            intensities=np.array([1.0, 2.0, 3.0]) + self.frame,
            integration_time_ms=self.integration_time_ms,
            serial=self.serial,
            averages=averages,
        )


class FakeStage:
    def __init__(self, serial: str, name: str, maximum_velocity: float | None) -> None:
        self.serial, self.name = serial, name
        self.connected = False
        self.position = 0.0
        self.calls = []
    def connect(self): self.connected = True; self.calls.append("connect")
    def disconnect(self): self.connected = False; self.calls.append("disconnect")
    def move_to(self, angle): self.position = float(angle); self.calls.append("move")
    def stop(self): self.calls.append("stop")
    def home(self): self.position = 0.0; self.calls.append("home")


class FakeShutter:
    def __init__(self, serial: str, name: str) -> None:
        self.serial, self.name = serial, name
        self.connected = False
        self.is_closed = False
        self.calls = []
    def connect(self): self.connected = True; self.calls.append("connect")
    @property
    def is_open(self): return not self.is_closed
    def close(self): self.is_closed = True; self.calls.append("close")
    def open(self): self.is_closed = False; self.calls.append("open")
    def disconnect(self): self.connected = False; self.calls.append("disconnect")


class FakePIStage:
    def __init__(self, serial: str) -> None:
        self.serial = serial
        self.connected = False
        self.position_mm = -12.0
        self.calls = []
        self.referenced = True
    def connect(self): self.connected = True; self.calls.append("connect")
    def disconnect(self): self.connected = False; self.calls.append("disconnect")
    def prepare_for_closed_loop(self): self.calls.append("prepare")
    def refresh_snapshot(self):
        return SimpleNamespace(referenced=self.referenced)
    def reference_to_switch(self, **kwargs):
        self.referenced = True
        self.calls.append("reference")
        return self.refresh_snapshot()
    def move_absolute_mm(self, target): self.position_mm = float(target); self.calls.append("move")
    def halt(self): self.calls.append("halt")
    def set_velocity_mm_s(self, value):
        self.calls.append(("velocity", value))
        return value


class FakePowerMeter:
    def __init__(self, serial: str) -> None:
        self.controller_serial = serial
        self.connected = False
    def connect(self): self.connected = True
    def disconnect(self): self.connected = False
    def info(self): return {"range_option": "30.0mW", "wavelength_option": ">800"}
    def acquire_trace(self, duration_s, *, poll_interval_s):
        sample = PowerSample(
            batch_index=0, index_in_batch=0, raw_value=0.005,
            raw_timestamp=1.0, raw_status=0, power_w=0.005,
            timestamp_s=1.0, valid_for_statistics=True,
        )
        return PowerTrace(
            samples=(sample,), batch_sizes=(1,), requested_duration_s=duration_s,
            elapsed_duration_s=duration_s, started_at_unix_s=1.0,
            device_serial=self.controller_serial, sensor_serial="FAKE-SENSOR",
            wavelength_option=">800", range_option="30.0mW",
        )


def test_manual_readback_idle_and_live() -> None:
    """Physical-control changes reach snapshots without software motion calls."""

    backend = SpectrometerCampaignBackend(
        spectrometer_factory=FakeSpectrometer,
        stage_factory=FakeStage,
        shutter_factory=FakeShutter,
        pi_stage_factory=FakePIStage,
        power_meter_factory=FakePowerMeter,
    )
    backend.connect_all(lambda snapshot: None)
    waveplate = backend._stages["waveplate"]
    sample = backend._stages["sample"]
    shutter = backend._shutter
    probe = backend._pi_stage
    calls_before = [list(device.calls) for device in (waveplate, sample, shutter, probe)]
    waveplate.position = 12.5
    sample.position = -3.0
    shutter.is_closed = False
    snapshot, losses = backend.poll_idle_health()
    assert not losses
    values = {device.key: device.value for device in snapshot.devices}
    assert values["waveplate"] == "12.5000 deg"
    assert values["sample"] == "-3.0000 deg"
    assert values["shutter"] == "OPEN"
    assert snapshot.shutter_closed is False
    backend._shutter = SimpleNamespace(connected=True, is_closed=False, is_open=False)
    try:
        unknown = backend.snapshot()
        assert unknown.shutter_closed is None
        assert next(d.value for d in unknown.devices if d.key == "shutter") == "--"
    finally:
        backend._shutter = shutter

    snapshots, logs = [], []
    clock = [0.0]
    frames = [0]

    def receive_frame(raw, displayed, metadata) -> None:
        frames[0] += 1
        if frames[0] == 1:
            waveplate.position = 28.0
            sample.position = 6.5
            shutter.is_closed = True
        if frames[0] == 4:
            backend.request_live_stop()
        clock[0] += 1.0

    try:
        with patch("gui.spectrometer_backend.time.monotonic", side_effect=lambda: clock[0]):
            backend.run_live_view(
                LiveViewRequest(integration_time_ms=2.0, averages=1),
                publish_snapshot=snapshots.append,
                publish_spectrum=receive_frame,
                publish_log=logs.append,
            )
        changed = [s for s in snapshots if s.busy and s.shutter_closed is True]
        assert len(changed) == 1  # Repeated identical readbacks emit no update.
        values = {device.key: device.value for device in changed[0].devices}
        assert values["waveplate"] == "28.0000 deg"
        assert values["sample"] == "6.5000 deg"
        assert values["shutter"] == "CLOSED"
        assert frames[0] == 4
        assert not backend.busy
        assert calls_before == [device.calls for device in (waveplate, sample, shutter, probe)]
        assert not any("CONNECTION LOST" in message for message in logs)

        # Probe insertion is displayed but does not stop passive live acquisition.
        frames[0] = 0

        def insert_probe(raw, displayed, metadata) -> None:
            frames[0] += 1
            probe.position_mm = backend.probe_in_position_mm
            if frames[0] == 3:
                backend.request_live_stop()

        backend.run_live_view(
            LiveViewRequest(integration_time_ms=2.0, averages=1),
            publish_snapshot=snapshots.append,
            publish_spectrum=insert_probe,
            publish_log=logs.append,
        )
        assert frames[0] == 3
        assert snapshots[-1].probe_out is False
        assert not backend.busy
        assert backend.connected
        assert calls_before == [device.calls for device in (waveplate, sample, shutter, probe)]
    finally:
        backend.safe_disconnect(lambda snapshot: None)


def test_live_requires_only_spectrometer() -> None:
    class BrokenShutter:
        connected = True

        @property
        def is_closed(self):
            raise RuntimeError("synthetic shutter communication failure")

        def check_connection(self):
            raise RuntimeError("synthetic shutter communication failure")

        def disconnect(self):
            self.connected = False

    class BrokenProbe:
        connected = True

        @property
        def position_mm(self):
            raise RuntimeError("synthetic PI communication failure")

        def check_connection(self):
            raise RuntimeError("synthetic PI communication failure")

        def disconnect(self):
            self.connected = False

    def unexpected_hardware(*args, **kwargs):
        raise AssertionError("Live view must not connect other devices")

    backend = SpectrometerCampaignBackend(
        spectrometer_factory=FakeSpectrometer, stage_factory=unexpected_hardware,
        shutter_factory=unexpected_hardware, pi_stage_factory=unexpected_hardware,
        power_meter_factory=unexpected_hardware,
    )
    backend.connect_device("spectrometer", "FAKE-SR", lambda snapshot: None)
    frames, snapshots = [], []

    def receive(raw, displayed, metadata) -> None:
        frames.append(raw)
        if len(frames) == 3:
            backend.request_live_stop()

    try:
        for probe in (None, BrokenProbe()):
            backend._pi_stage = probe
            backend._shutter = BrokenShutter() if probe else None
            frames.clear()
            backend.run_live_view(
                LiveViewRequest(), publish_snapshot=snapshots.append,
                publish_spectrum=receive, publish_log=lambda message: None,
            )
            assert len(frames) == 3
        assert snapshots[-1].probe_out is None
        assert not snapshots[-1].all_connected
        assert backend.connected and not backend.busy
        try:
            backend._require_probe_out_for_acquisition()
        except RuntimeError:
            pass
        else:
            raise AssertionError("Experiment acquisition lost its probe-out guard")
        backend.disconnect_device("spectrometer", lambda snapshot: None)
        try:
            backend.run_live_view(
                LiveViewRequest(), publish_snapshot=snapshots.append,
                publish_spectrum=receive, publish_log=lambda message: None,
            )
        except RuntimeError:
            pass
        else:
            raise AssertionError("Live acquisition started without a spectrometer")
    finally:
        backend.safe_disconnect(lambda snapshot: None)


def test_configurable_power_limit_and_velocity() -> None:
    class Meter(FakePowerMeter):
        power_w = 0.05
        range_name = "30.0mW"

        def set_fixed_range(self, value):
            self.range_name = value

        def acquire_trace(self, duration_s, *, poll_interval_s):
            trace = super().acquire_trace(duration_s, poll_interval_s=poll_interval_s)
            sample = replace(trace.samples[0], raw_value=self.power_w, power_w=self.power_w)
            return replace(trace, samples=(sample,), range_option=self.range_name)

    backend = SpectrometerCampaignBackend(
        spectrometer_factory=FakeSpectrometer, stage_factory=FakeStage,
        shutter_factory=FakeShutter, pi_stage_factory=FakePIStage, power_meter_factory=Meter,
    )
    backend.connect_all(lambda snapshot: None)
    settings = {
        "rotation_readback_tolerance_deg": 0.05,
        "probe_in_position_mm": backend.probe_in_position_mm,
        "probe_out_position_mm": backend.probe_out_position_mm,
        "power_measurement_duration_s": 0.01, "power_settle_time_s": 0.0,
        "power_poll_interval_s": 0.1, "maximum_power_mw": 80.0, "pi_velocity_mm_s": 2.0,
    }
    backend.set_operator_settings(settings)
    assert backend.maximum_power_mw == 80.0
    assert backend._power_meter.range_name == "AUTO"
    assert backend.power_range_name == "AUTO"
    assert ("velocity", 2.0) in backend._pi_stage.calls
    backend.set_operator_settings(dict(settings, pi_velocity_mm_s=500.0))
    assert backend.pi_velocity_mm_s == 500.0
    assert ("velocity", 500.0) in backend._pi_stage.calls
    for invalid in (-1, 500.1, float("nan"), float("inf")):
        calls_before = list(backend._pi_stage.calls)
        try:
            backend.set_operator_settings(dict(settings, pi_velocity_mm_s=invalid))
        except ValueError:
            pass
        else:
            raise AssertionError("PI velocity outside the manufacturer rating was accepted.")
        assert backend._pi_stage.calls == calls_before
        assert backend.pi_velocity_mm_s == 500.0
    assert "move" not in backend._pi_stage.calls
    backend.busy = True
    try:
        backend.set_operator_settings(settings)
    except RuntimeError:
        pass
    else:
        raise AssertionError("Settings changed during an active operation.")
    finally:
        backend.busy = False
    for invalid in (0, -1, float("nan"), float("inf"), 3000.1):
        try:
            backend.set_operator_settings(dict(settings, maximum_power_mw=invalid))
        except ValueError:
            pass
        else:
            raise AssertionError("Invalid power limit was accepted.")
    assert backend.maximum_power_mw == 80.0
    TargetPowerRequest(target_power_mw=50.0, waveplate_min_deg=0.0,
                       waveplate_max_deg=10.0, maximum_power_mw=80.0)
    try:
        TargetPowerRequest(target_power_mw=81.0, waveplate_min_deg=0.0,
                           waveplate_max_deg=10.0, maximum_power_mw=80.0)
    except ValueError:
        pass
    else:
        raise AssertionError("Target above the configured limit was accepted.")
    try:
        with tempfile.TemporaryDirectory(prefix="gui_power_limit_") as temporary:
            output = Path(temporary)
            backend.power_trace_directory = output / "manual_traces"
            assert backend.measure_power(lambda snapshot: None) == 50.0
            request = ScanRequest(
                sample_angles_deg=(0.0,), intensity_values=(0.0,),
                intensity_mode="waveplate_angle_deg", acquire_background=False,
                maximum_power_mw=80.0, output_directory=output, experiment_name="above_20",
            )
            backend.run_scan(request, publish_snapshot=lambda s: None,
                             publish_measurement=lambda *args: None, publish_log=lambda m: None)
            run = next(output.glob("above_20_*"))
            dataset = load_experiment(run)
            assert dataset.measurements[0].power_mw == 50.0
            assert dataset.power_attempts[0].maximum_allowed_power_mw == 80.0
            assert json.loads((run / "config.json").read_text())["maximum_allowed_power_mw"] == 80.0
            backend._power_meter.power_w = 0.081
            try:
                backend.run_scan(replace(request, experiment_name="over_limit"),
                                 publish_snapshot=lambda s: None,
                                 publish_measurement=lambda *args: None, publish_log=lambda m: None)
            except RuntimeError as error:
                assert "80 mW" in str(error)
            else:
                raise AssertionError("Raw overshoot did not abort the scan.")
            failed = load_experiment(next(output.glob("over_limit_*")))
            assert not failed.measurements
            assert failed.power_attempts[0].maximum_allowed_power_mw == 80.0
            assert failed.power_attempts[0].status == "over_limit"
    finally:
        backend.safe_disconnect(lambda snapshot: None)


def test_live_settings_and_model_capabilities() -> None:
    harness = BackendHarness({"cseabreeze": ["FAKE-FX"]})
    harness.model, harness.limits = "OceanFX", (10, 10_000_000)
    backend = SpectrometerCampaignBackend(spectrometer_factory=lambda serial, time_ms: OceanSR(
        serial=serial, integration_time_ms=time_ms, backend="cseabreeze", seabreeze_loader=harness.load,
    ))
    backend.set_spectrometer_backend("cseabreeze")
    backend._background = object()  # A previous instrument's background must not survive reconnect.
    backend.connect_device("spectrometer", "FAKE-FX", lambda snapshot: None)
    assert backend._background is None
    snapshot = backend.snapshot()
    assert snapshot.spectrometer_model == "OceanFX"
    assert snapshot.spectrometer_backend == "cseabreeze"
    assert snapshot.spectrometer_integration_limits_ms == (0.01, 9999.999)
    try:
        backend.set_spectrometer_backend("pyseabreeze")
    except RuntimeError:
        pass
    else:
        raise AssertionError("Driver changed while a spectrometer was connected")
    frames, logs = [], []

    def receive(raw, displayed, metadata):
        frames.append(raw)
        if len(frames) == 1:
            backend.queue_live_settings(integration_time_ms=10_000, averages=1)
        elif len(frames) == 2:
            backend.queue_live_settings(integration_time_ms=20, averages=2)
        else:
            backend.request_live_stop()

    try:
        backend.run_live_view(LiveViewRequest(), publish_snapshot=lambda snapshot: None,
                              publish_spectrum=receive, publish_log=logs.append)
        assert [frame.integration_time_ms for frame in frames] == [10, 10, 20]
        assert frames[-1].averages == 2
        assert any("settings rejected" in message for message in logs)
        assert backend.connected
        try:
            backend.run_live_view(LiveViewRequest(integration_time_ms=10_000),
                                  publish_snapshot=lambda snapshot: None,
                                  publish_spectrum=receive, publish_log=logs.append)
        except ValueError:
            pass
        else:
            raise AssertionError("Invalid startup exposure was accepted")
        assert backend.connected and not backend.busy
    finally:
        backend.safe_disconnect(lambda snapshot: None)


def main() -> None:
    test_live_settings_and_model_capabilities()
    test_live_requires_only_spectrometer()
    test_configurable_power_limit_and_velocity()
    test_manual_readback_idle_and_live()
    created: list[FakeSpectrometer] = []

    def factory(serial: str, integration_time_ms: float) -> FakeSpectrometer:
        device = FakeSpectrometer(serial, integration_time_ms)
        created.append(device)
        return device

    backend = SpectrometerCampaignBackend(
        spectrometer_factory=factory,
        stage_factory=FakeStage,
        shutter_factory=FakeShutter,
        pi_stage_factory=FakePIStage,
        power_meter_factory=FakePowerMeter,
        default_serial="FAKE-SR",
    )
    initial = backend.snapshot()
    assert not initial.simulation
    assert {device.key for device in initial.devices if device.available} == {
        "waveplate", "sample", "shutter", "spectrometer", "power_meter_stage",
        "power_meter",
    }
    assert not initial.all_connected

    snapshots = []
    spectra = []
    logs = []
    errors = []
    with tempfile.TemporaryDirectory(prefix="gui_ocean_fake_") as temporary:
        output = Path(temporary)

        def exercise() -> None:
            try:
                backend.connect_all(
                    snapshots.append, serials={"spectrometer": "FAKE-SR-2"}
                )
                backend.power_trace_directory = output
                backend.set_operator_settings({
                    "rotation_readback_tolerance_deg": 0.05,
                    "saturation_warning_counts": 65_535.0,
                    "probe_in_position_mm": 12.0,
                    "probe_out_position_mm": -12.0,
                    "power_measurement_duration_s": 1.0,
                    "power_settle_time_s": 0.0,
                    "power_poll_interval_s": 0.1,
                })
                assert backend.measure_power(snapshots.append) == 5.0
                assert snapshots[-1].probe_out is True
                backend.move_stage("sample", 12.5, snapshots.append)
                backend.move_probe_absolute(5.0, snapshots.append)
                assert snapshots[-1].probe_out is False
                try:
                    backend.open_shutter(snapshots.append)
                except RuntimeError as error:
                    assert "not live-verified out" in str(error)
                else:  # pragma: no cover
                    raise AssertionError("Unverified shutter opening was not interlocked.")
                backend.open_shutter(
                    snapshots.append, allow_unverified_probe=True
                )
                assert snapshots[-1].shutter_closed is False
                backend.move_probe_absolute(-12.0, snapshots.append)
                assert snapshots[-1].probe_out is True
                backend.run_live_view(
                    LiveViewRequest(
                        integration_time_ms=2.0,
                        averages=2,
                        refresh_interval_s=0.01,
                    ),
                    publish_snapshot=snapshots.append,
                    publish_spectrum=lambda raw, displayed, metadata: spectra.append(
                        (raw, displayed, metadata)
                    ),
                    publish_log=logs.append,
                )
                backend.safe_disconnect(snapshots.append)
            except Exception as error:  # pragma: no cover - diagnostic capture
                errors.append(error)

        worker = threading.Thread(target=exercise)
        worker.start()
        deadline = time.monotonic() + 2.0
        while len(spectra) < 2 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert len(spectra) >= 2
        backend.queue_live_settings(integration_time_ms=4.0, averages=3)
        backend.queue_live_background_capture()
        backend.queue_live_save(output)
        deadline = time.monotonic() + 2.0
        while not list(output.glob("live_spectrum_*.npz")) and time.monotonic() < deadline:
            time.sleep(0.01)
        backend.request_live_stop()
        worker.join(timeout=2.0)
        assert not worker.is_alive()
        assert not errors
        saved = next(output.glob("*.npz"))
        power_saved = next(output.glob("power_trace_*.npz"))
        with np.load(power_saved, allow_pickle=False) as archive:
            assert archive["power_w"].tolist() == [0.005]
            assert archive["valid_for_statistics"].tolist() == [True]
            assert archive["range_option"].item() == "30.0mW"
        live_saved = next(path for path in output.glob("live_spectrum_*.npz"))
        with np.load(live_saved, allow_pickle=False) as archive:
            assert archive["simulation"].item() is False
            assert archive["serial"].item() == "FAKE-SR-2"

    assert snapshots[-1].any_connected is False
    call_threads = {thread_id for _, thread_id in created[0].calls}
    assert len(call_threads) == 1
    assert any(name == "acquire" for name, _ in created[0].calls)
    assert any("background" in message.lower() for message in logs)
    assert snapshots[-1].shutter_closed is None

    stuck_backend = SpectrometerCampaignBackend(
        spectrometer_factory=factory,
        stage_factory=FakeStage,
        shutter_factory=FakeShutter,
        pi_stage_factory=FakePIStage,
        power_meter_factory=FakePowerMeter,
    )
    stuck_backend.connect_device("shutter", "FAKE-SHUTTER", snapshots.append)
    stuck_backend.connect_device("sample", "FAKE-SAMPLE", snapshots.append)
    stuck_backend._stages["sample"].move_to = lambda angle: None
    stuck_backend.set_operator_settings(
        {
            "rotation_readback_tolerance_deg": 0.125,
            "saturation_warning_counts": 60_000.0,
            "probe_in_position_mm": 12.0,
            "probe_out_position_mm": -12.0,
            "power_measurement_duration_s": 1.0,
            "power_settle_time_s": 0.0,
            "power_poll_interval_s": 0.1,
        }
    )
    try:
        stuck_backend.move_stage("sample", 20.0, snapshots.append)
    except RuntimeError as error:
        assert "requested 20.0000" in str(error)
        assert "live position readback is 0.0000" in str(error)
        assert "mount is connected" in str(error)
        assert "Tolerance is 0.125 deg" in str(error)
    else:  # pragma: no cover
        raise AssertionError("A false completed move was accepted.")
    stuck_backend.safe_disconnect(snapshots.append)

    class HealthStage(FakeStage):
        def __init__(self, *args):
            super().__init__(*args)
            self.healthy = True

        def check_connection(self):
            if not self.healthy:
                raise RuntimeError("simulated USB removal")
            _ = self.position
            return True

    class HealthSpectrometer(FakeSpectrometer):
        def __init__(self, *args):
            super().__init__(*args)
            self.healthy = True

        def check_connection(self):
            if not self.healthy:
                raise RuntimeError("simulated spectrometer USB removal")
            return True

    class HealthPowerMeter(FakePowerMeter):
        def __init__(self, *args):
            super().__init__(*args)
            self.healthy = True

        def check_connection(self):
            if not self.healthy:
                raise RuntimeError("simulated power-meter USB removal")
            return True

    health_spectrometers = []

    def health_spectrometer_factory(serial, integration_time_ms):
        device = HealthSpectrometer(serial, integration_time_ms)
        health_spectrometers.append(device)
        return device

    health_backend = SpectrometerCampaignBackend(
        spectrometer_factory=health_spectrometer_factory,
        stage_factory=HealthStage,
        shutter_factory=FakeShutter,
        pi_stage_factory=FakePIStage,
        power_meter_factory=HealthPowerMeter,
    )
    health_backend.connect_all(snapshots.append)
    health_backend._stages["sample"].healthy = False
    health_snapshot, health_losses = health_backend.poll_idle_health()
    assert any("sample: simulated USB removal" in loss for loss in health_losses)
    assert not health_snapshot.all_connected
    assert "sample" not in health_backend._stages
    assert "move" not in health_backend._stages["waveplate"].calls

    health_spectrometers[0].healthy = False
    health_snapshot, health_losses = health_backend.poll_idle_health()
    assert any(
        "spectrometer: simulated spectrometer USB removal" in loss
        for loss in health_losses
    )
    assert health_backend._spectrometer is None
    assert next(
        device for device in health_snapshot.devices if device.key == "spectrometer"
    ).connection.value == "disconnected"

    assert health_backend._power_meter is not None
    health_backend._power_meter.healthy = False
    health_snapshot, health_losses = health_backend.poll_idle_health()
    assert any(
        "power_meter: simulated power-meter USB removal" in loss
        for loss in health_losses
    )
    assert health_backend._power_meter is None
    assert next(
        device for device in health_snapshot.devices if device.key == "power_meter"
    ).connection.value == "disconnected"
    health_backend.safe_disconnect(snapshots.append)

    class MissingPIStage(FakePIStage):
        def connect(self):
            raise RuntimeError("simulated translation stage absent")

    partial_backend = SpectrometerCampaignBackend(
        spectrometer_factory=factory,
        stage_factory=FakeStage,
        shutter_factory=FakeShutter,
        pi_stage_factory=MissingPIStage,
        power_meter_factory=FakePowerMeter,
    )
    partial_report = partial_backend.connect_all(snapshots.append)
    assert any(
        key == "power_meter_stage" and "translation stage absent" in message
        for key, message in partial_report["failures"]
    )
    assert partial_backend.snapshot().any_connected
    assert partial_backend.connected
    assert not partial_backend.snapshot().all_connected
    assert "power_meter_stage" not in {
        device.key
        for device in partial_backend.snapshot().devices
        if device.connection.value == "connected"
    }
    partial_backend.safe_disconnect(snapshots.append)

    scan_backend = SpectrometerCampaignBackend(
        spectrometer_factory=factory,
        stage_factory=FakeStage,
        shutter_factory=FakeShutter,
        pi_stage_factory=FakePIStage,
        power_meter_factory=FakePowerMeter,
    )
    scan_backend.connect_all(snapshots.append)
    scan_backend.set_operator_settings({
        "rotation_readback_tolerance_deg": 0.05,
        "saturation_warning_counts": 65_535.0,
        "probe_in_position_mm": 12.0,
        "probe_out_position_mm": -12.0,
        "power_measurement_duration_s": 0.01,
        "power_settle_time_s": 0.0,
        "power_poll_interval_s": 0.01,
    })
    with tempfile.TemporaryDirectory(prefix="gui_hardware_scan_fake_") as temporary:
        output = Path(temporary)
        published = []
        completed = scan_backend.run_scan(
            ScanRequest(
                sample_angles_deg=(0.0, 10.0),
                intensity_values=(2.0,),
                rotation_target="polarization_half_waveplate",
                intensity_mode="waveplate_angle_deg",
                spectra_per_point=2,
                integration_time_ms=3.0,
                averages=1,
                output_directory=output,
                experiment_name="fake_hardware_scan",
            ),
            publish_snapshot=snapshots.append,
            publish_measurement=lambda measurement, done, total: published.append(
                (measurement, done, total)
            ),
            publish_log=logs.append,
        )
        assert completed is True
        assert len(published) == 4
        experiment = next(output.glob("fake_hardware_scan_*"))
        dataset = load_experiment(experiment)
        assert len(dataset.measurements) == 4
        assert len(dataset.power_attempts) == 1
        assert len(dataset.power_traces) == 1
        assert all(item.power_mw == 5.0 for item in dataset.measurements)
        assert dataset.config["rotation_target"] == "polarization_half_waveplate"
        assert dataset.config["rotation_stage_key"] == "sample"
        assert all(
            item.metadata["rotation"]["target"]
            == "polarization_half_waveplate"
            for item in dataset.measurements
        )
        assert any(
            "Moving polarisation half-waveplate mount" in message
            for message in logs
        )
        assert scan_backend.snapshot().shutter_closed is True
        assert scan_backend.snapshot().probe_out is True
    scan_backend.safe_disconnect(snapshots.append)

    disconnect_backend = SpectrometerCampaignBackend(
        spectrometer_factory=factory,
        stage_factory=FakeStage,
        shutter_factory=FakeShutter,
        pi_stage_factory=FakePIStage,
        power_meter_factory=FakePowerMeter,
    )
    disconnect_backend.connect_all(snapshots.append)
    disconnect_backend.set_operator_settings({
        "rotation_readback_tolerance_deg": 0.05,
        "saturation_warning_counts": 65_535.0,
        "probe_in_position_mm": 12.0,
        "probe_out_position_mm": -12.0,
        "power_measurement_duration_s": 0.01,
        "power_settle_time_s": 0.0,
        "power_poll_interval_s": 0.01,
    })
    disconnect_spectrometer = disconnect_backend._spectrometer
    original_acquire = disconnect_spectrometer.acquire

    def acquire_then_disconnect(*, averages=1):
        spectrum = original_acquire(averages=averages)
        disconnect_spectrometer.connected = False
        return spectrum

    disconnect_spectrometer.acquire = acquire_then_disconnect
    with tempfile.TemporaryDirectory(prefix="gui_disconnect_scan_fake_") as temporary:
        output = Path(temporary)
        published = []
        try:
            disconnect_backend.run_scan(
                ScanRequest(
                    sample_angles_deg=(0.0,),
                    intensity_values=(2.0,),
                    intensity_mode="waveplate_angle_deg",
                    spectra_per_point=2,
                    acquire_background=False,
                    output_directory=output,
                    experiment_name="fake_disconnect_scan",
                ),
                publish_snapshot=snapshots.append,
                publish_measurement=lambda measurement, done, total: published.append(
                    (measurement, done, total)
                ),
                publish_log=logs.append,
            )
        except RuntimeError as error:
            assert "connection lost during scan" in str(error)
            assert "spectrometer" in str(error)
        else:  # pragma: no cover
            raise AssertionError("A lost spectrometer connection did not abort the scan.")
        assert len(published) == 1
        dataset = load_experiment(next(output.glob("fake_disconnect_scan_*")))
        assert len(dataset.measurements) == 1
        assert disconnect_backend.snapshot().shutter_closed is True
    disconnect_backend.safe_disconnect(snapshots.append)

    positions = {"Waveplate": 0.0}

    class TargetStage(FakeStage):
        def move_to(self, angle):
            super().move_to(angle)
            if "waveplate" in self.name.lower():
                positions["Waveplate"] = float(angle)

    class TargetPowerMeter(FakePowerMeter):
        def acquire_trace(self, duration_s, *, poll_interval_s):
            power_w = (10.0 + positions["Waveplate"]) / 1000.0
            sample = PowerSample(
                batch_index=0, index_in_batch=0, raw_value=power_w,
                raw_timestamp=1.0, raw_status=0, power_w=power_w,
                timestamp_s=1.0, valid_for_statistics=True,
            )
            return PowerTrace(
                samples=(sample,), batch_sizes=(1,), requested_duration_s=duration_s,
                elapsed_duration_s=duration_s, started_at_unix_s=1.0,
                device_serial=self.controller_serial, sensor_serial="FAKE-SENSOR",
                wavelength_option=">800", range_option="30.0mW",
            )

    target_backend = SpectrometerCampaignBackend(
        spectrometer_factory=factory,
        stage_factory=TargetStage,
        shutter_factory=FakeShutter,
        pi_stage_factory=FakePIStage,
        power_meter_factory=TargetPowerMeter,
    )
    target_backend.connect_all(snapshots.append)
    target_backend.set_operator_settings({
        "rotation_readback_tolerance_deg": 0.05,
        "saturation_warning_counts": 65_535.0,
        "probe_in_position_mm": 12.0,
        "probe_out_position_mm": -12.0,
        "power_measurement_duration_s": 0.01,
        "power_settle_time_s": 0.0,
        "power_poll_interval_s": 0.01,
    })
    with tempfile.TemporaryDirectory(prefix="gui_target_scan_fake_") as temporary:
        output = Path(temporary)
        published_manual_runs = []
        manual_power = target_backend.set_power(
            TargetPowerRequest(
                target_power_mw=12.0,
                waveplate_min_deg=0.0,
                waveplate_max_deg=10.0,
                monotonic_direction="increasing",
                target_tolerance_mw=0.01,
                output_directory=output,
            ),
            snapshots.append,
            publish_log=logs.append,
            publish_run_directory=published_manual_runs.append,
        )
        assert manual_power == 12.0
        manual_run = next(output.glob("manual_target_power_*"))
        assert published_manual_runs == [str(manual_run.resolve())]
        manual_dataset = load_experiment(manual_run)
        assert len(manual_dataset.measurements) == 0
        assert len(manual_dataset.power_attempts) == 3
        assert len(manual_dataset.power_traces) == 3
        assert target_backend.snapshot().probe_out is True
        assert target_backend.snapshot().shutter_closed is True

        assert target_backend.run_scan(
            ScanRequest(
                sample_angles_deg=(0.0,), intensity_values=(13.0,),
                intensity_mode="target_power_mw", spectra_per_point=1,
                acquire_background=False, output_directory=output,
                experiment_name="fake_target_scan", waveplate_min_deg=0.0,
                waveplate_max_deg=10.0, monotonic_direction="increasing",
                target_tolerance_mw=0.01,
            ),
            publish_snapshot=snapshots.append,
            publish_measurement=lambda *args: None,
            publish_log=logs.append,
        )
        dataset = load_experiment(next(output.glob("fake_target_scan_*")))
        assert len(dataset.measurements) == 1
        assert dataset.measurements[0].target_power_mw == 13.0
        assert dataset.measurements[0].power_mw == 13.0
        assert dataset.measurements[0].waveplate_angle_deg == 3.0
        assert len(dataset.power_attempts) == 3
        assert len(dataset.power_traces) == 3
        assert target_backend.snapshot().probe_out is True
        assert target_backend.snapshot().shutter_closed is True

        calibration_points = []
        calibration_result = target_backend.run_calibration(
            CalibrationRequest(
                start_deg=0.0, stop_deg=10.0, step_deg=5.0,
                output_directory=output / "calibrations",
            ),
            publish_snapshot=snapshots.append,
            publish_point=lambda *point: calibration_points.append(point),
            publish_log=logs.append,
        )
        assert len(calibration_points) == 3
        assert calibration_result["direction"] == "increasing"
        assert Path(calibration_result["calibration_path"]).is_file()
        assert target_backend.snapshot().probe_out is True
        assert target_backend.snapshot().shutter_closed is True
    target_backend.safe_disconnect(snapshots.append)

    print("GUI SPECTROMETER BACKEND TEST PASSED")


if __name__ == "__main__":
    main()
