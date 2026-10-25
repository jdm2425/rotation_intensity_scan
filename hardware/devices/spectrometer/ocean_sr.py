"""
ocean_sr.py

Driver for the Ocean Insight SR spectrometer.

Supports both python-seabreeze implementations. The configured SR600415 keeps
``pyseabreeze`` as its explicit default; other models may select
``cseabreeze`` (also accepted as ``seabreeze``) or guarded ``auto`` fallback.

Every acquisition returns a universal Spectrum object.
"""

from __future__ import annotations

import logging
from importlib import import_module
import threading
from typing import Any, Callable

import numpy as np

from hardware.devices.spectrometer.spectrum import Spectrum

logger = logging.getLogger(__name__)

_BACKEND_ALIASES = {
    "pyseabreeze": "pyseabreeze",
    "cseabreeze": "cseabreeze",
    "seabreeze": "cseabreeze",
    "auto": "auto",
}
_AUTO_BACKENDS = ("pyseabreeze", "cseabreeze")
SeaBreezeLoader = Callable[
    [str],
    tuple[type[Any], Callable[[], list[Any]], Callable[[], None]],
]


def _normalise_backend(backend: str) -> str:
    value = str(backend).strip().lower()
    try:
        return _BACKEND_ALIASES[value]
    except KeyError as exc:
        choices = ", ".join(sorted(_BACKEND_ALIASES))
        raise ValueError(
            f"Unsupported SeaBreeze backend {backend!r}; choose one of {choices}."
        ) from exc


def _load_seabreeze_backend(
    backend: str,
) -> tuple[type[Any], Callable[[], list[Any]], Callable[[], None]]:
    """Create bindings isolated from the high-level module's backend cache."""

    try:
        backend_module = import_module(f"seabreeze.{backend}")
        spectrometers = import_module("seabreeze.spectrometers")
    except ModuleNotFoundError as exc:
        raise RuntimeError(
            f"SeaBreeze backend {backend!r} is not installed. Install "
            "requirements-hardware.txt before connecting an Ocean spectrometer."
        ) from exc

    try:
        api = backend_module.SeaBreezeAPI()
    except Exception as exc:
        raise RuntimeError(
            f"SeaBreeze backend {backend!r} could not be initialised: {exc}"
        ) from exc

    class BackendSpectrometer(spectrometers.Spectrometer):
        _backend = backend_module

    BackendSpectrometer.__name__ = f"{backend.title()}Spectrometer"
    return BackendSpectrometer, api.list_devices, api.shutdown


def _shutdown_seabreeze_backend(
    shutdown: Callable[[], None] | None,
    backend: str,
) -> None:
    if shutdown is None:
        return
    try:
        shutdown()
    except Exception:
        logger.exception("Failed to shut down SeaBreeze backend %s.", backend)


class OceanSR:
    """
    Ocean Insight SR spectrometer.

    Parameters
    ----------
    serial
        Spectrometer serial number.

    integration_time_ms
        Exposure time.

    backend
        ``pyseabreeze`` for the pure-Python implementation, ``cseabreeze``
        (or its ``seabreeze`` alias) for the native implementation, or
        ``auto`` to try both in that order.

    """

    def __init__(
        self,
        serial: str = "SR600415",
        integration_time_ms: float = 10.0,
        backend: str = "pyseabreeze",
        *,
        seabreeze_loader: SeaBreezeLoader | None = None,
    ):

        self.serial = str(serial)
        self.backend = _normalise_backend(backend)

        self.integration_time_ms = float(
            integration_time_ms
        )

        self._device = None
        self._wavelengths: np.ndarray | None = None
        self._integration_limits_ms: tuple[float, float] | None = None
        self.model = "Ocean spectrometer"
        self._active_backend: str | None = None
        self._list_devices: Callable[[], list[Any]] | None = None
        self._shutdown_backend: Callable[[], None] | None = None
        self._seabreeze_loader = seabreeze_loader or _load_seabreeze_backend

    _backend_lock = threading.RLock()

    # ------------------------------------------------------------------
    # Connection
    # ------------------------------------------------------------------

    @property
    def connected(self) -> bool:

        return self._device is not None

    @property
    def active_backend(self) -> str | None:
        """Backend that owns the current connection, if connected."""

        return self._active_backend

    def connect(self):

        if self.connected:
            return

        candidates = (
            _AUTO_BACKENDS if self.backend == "auto" else (self.backend,)
        )
        failures: list[str] = []
        with self._backend_lock:
            for backend in candidates:
                shutdown_backend: Callable[[], None] | None = None
                try:
                    (
                        spectrometer_class,
                        list_devices,
                        shutdown_backend,
                    ) = self._seabreeze_loader(backend)
                    devices = list(list_devices())
                except Exception as exc:
                    _shutdown_seabreeze_backend(shutdown_backend, backend)
                    failures.append(f"{backend}: {exc}")
                    continue

                serials = [
                    str(device.serial_number)
                    for device in devices
                    if getattr(device, "serial_number", None) is not None
                ]
                logger.info(
                    "SeaBreeze backend %s found %d spectrometer(s): %s",
                    backend,
                    len(serials),
                    ", ".join(serials) or "none",
                )
                descriptor = next(
                    (
                        device
                        for device in devices
                        if str(getattr(device, "serial_number", "")) == self.serial
                    ),
                    None,
                )
                if descriptor is None:
                    found = ", ".join(serials) or "none"
                    failures.append(
                        f"{backend}: serial {self.serial!r} not found (found: {found})"
                    )
                    _shutdown_seabreeze_backend(shutdown_backend, backend)
                    continue

                device = None
                try:
                    device = spectrometer_class(descriptor)
                    self._device = device
                    self._active_backend = backend
                    self._list_devices = list_devices
                    self._shutdown_backend = shutdown_backend
                    self.model = str(getattr(device, "model", "Ocean spectrometer"))
                    limits = getattr(device, "integration_time_micros_limits", None)
                    self._integration_limits_ms = (
                        (int(limits[0]) / 1000.0, (int(limits[1]) - 1) / 1000.0)
                        if limits is not None else None
                    )
                    self._wavelengths = None
                    self.prepare_for_acquisition()
                    self.set_integration_time(self.integration_time_ms)
                except Exception as exc:
                    self._device = None
                    self._active_backend = None
                    self._list_devices = None
                    self._shutdown_backend = None
                    self._integration_limits_ms = None
                    self._wavelengths = None
                    if device is not None:
                        try:
                            device.close()
                        except Exception:
                            logger.exception(
                                "Failed to close Ocean spectrometer after a "
                                "connection error."
                            )
                    _shutdown_seabreeze_backend(shutdown_backend, backend)
                    failures.append(f"{backend}: {exc}")
                    continue

                logger.info(
                    "Connected to Ocean spectrometer %s using %s.",
                    self.serial,
                    backend,
                )
                return

        detail = "; ".join(failures) or "no backend attempts completed"
        raise RuntimeError(
            f"Could not connect to Ocean spectrometer {self.serial!r}. {detail}"
        )

    def info(self):
        """
        Return spectrometer information.
        """

        return {
            "name": "Spectrometer",
            "serial": self.serial,
            "connected": self.connected,
            "integration_time_ms": self.integration_time_ms,
            "configured_backend": self.backend,
            "active_backend": self.active_backend,
            "model": self.model,
            "integration_time_limits_ms": self.integration_time_limits_ms,
        }

    @property
    def integration_time_limits_ms(self) -> tuple[float, float] | None:
        """Backend-reported limits, excluding its ambiguous upper endpoint by 1 us."""

        return self._integration_limits_ms
    def disconnect(self):

        if not self.connected:
            return

        logger.info(
            "Disconnecting spectrometer..."
        )

        try:
            self._device.close()
        finally:
            self._device = None
            self._wavelengths = None
            self._integration_limits_ms = None
            self._active_backend = None
            self._list_devices = None
            shutdown_backend = self._shutdown_backend
            self._shutdown_backend = None
            if shutdown_backend is not None:
                shutdown_backend()

    # ------------------------------------------------------------------
    # Configuration
    # ------------------------------------------------------------------

    def prepare_for_acquisition(self) -> None:
        """Select normal/software acquisition instead of an inherited external trigger.

        SeaBreeze trigger mode 0 is normal mode, including the Ocean SR OBP2
        implementation. This project does not use external detector triggers.
        Reapply on live start as well as connect; another application may have
        changed the instrument configuration before ownership was transferred.
        """

        if not self.connected:
            raise RuntimeError("Spectrometer not connected.")
        try:
            self._device.trigger_mode(0)
        except Exception as exc:
            raise RuntimeError(
                f"Could not select normal acquisition mode for {self.serial}: {exc}. "
                "Close OceanView and any other spectrometer software, then reconnect."
            ) from exc
        logger.info("Ocean spectrometer %s: normal trigger mode selected.", self.serial)

    def set_integration_time(
        self,
        integration_time_ms: float,
    ):
        """
        Set exposure time.
        """

        if not self.connected:

            raise RuntimeError(
                "Spectrometer not connected."
            )

        requested = float(integration_time_ms)
        if not np.isfinite(requested) or requested <= 0:
            raise ValueError("Integration time must be finite and positive.")
        micros = int(round(requested * 1000))
        accepted_ms = micros / 1000.0
        if self.integration_time_limits_ms is not None:
            low, high = self.integration_time_limits_ms
            if not low <= accepted_ms <= high:
                raise ValueError(
                    f"{self.model} accepts {low:g}–{high:g} ms integration time; "
                    f"requested {requested:g} ms. Use averaging for a longer total acquisition."
                )
        elif micros < 1:
            raise ValueError("Integration time must be at least 1 microsecond.")
        self._device.integration_time_micros(micros)
        # Commit only after the device accepted the command.
        self.integration_time_ms = accepted_ms

    # ------------------------------------------------------------------
    # Acquisition
    # ------------------------------------------------------------------

    def acquire(
        self,
        *,
        averages: int = 1,
    ) -> Spectrum:
        """
        Acquire one spectrum.

        Parameters
        ----------
        averages
            Number of spectra to average.
        """

        spectrum = self._acquire(averages=averages, stop_requested=None)
        assert spectrum is not None
        return spectrum

    def acquire_interruptible(
        self, *, averages: int = 1, stop_requested: Callable[[], bool],
    ) -> Spectrum | None:
        """Stop between detector reads; never return a partially averaged frame."""

        return self._acquire(averages=averages, stop_requested=stop_requested)

    def _acquire(
        self, *, averages: int, stop_requested: Callable[[], bool] | None,
        on_progress: Callable[[Spectrum, int, int], None] | None = None,
    ) -> Spectrum | None:
        if not self.connected:

            raise RuntimeError(
                "Spectrometer not connected."
            )
        if stop_requested is not None and stop_requested():
            return None

        averages = max(
            1,
            int(averages),
        )

        if self._wavelengths is None:
            wavelengths = np.asarray(self._device.wavelengths(), dtype=float).copy()
            if wavelengths.ndim != 1 or not wavelengths.size or not np.isfinite(wavelengths).all():
                raise RuntimeError("Spectrometer returned invalid wavelength calibration.")
            wavelengths.setflags(write=False)
            self._wavelengths = wavelengths

        summed = None

        for index in range(averages):
            if stop_requested is not None and stop_requested():
                return None

            try:
                counts = np.asarray(
                    self._device.intensities(
                        correct_dark_counts=False,
                        correct_nonlinearity=False,
                    ),
                    dtype=float,
                )
            except Exception as exc:
                raise RuntimeError(
                    f"Spectrum read failed for {self.serial}: {exc}. "
                    "Close OceanView and any other spectrometer software, then reconnect."
                ) from exc

            if counts.shape != self._wavelengths.shape or not np.isfinite(counts).all():
                raise RuntimeError("Spectrometer returned a mismatched or non-finite intensity array.")

            if summed is None:

                summed = counts.copy()

            else:

                summed += counts

            if on_progress is not None:
                # Own the arrays so preview consumers cannot alter saved data.
                on_progress(Spectrum(
                    wavelengths=self._wavelengths.copy(),
                    intensities=summed / (index + 1),
                    integration_time_ms=self.integration_time_ms,
                    serial=self.serial,
                    averages=index + 1,
                    dark_corrected=False,
                    nonlinearity_corrected=False,
                ), index + 1, averages)

        if stop_requested is not None and stop_requested():
            return None
        intensities = summed / averages

        return Spectrum(
            wavelengths=self._wavelengths.copy(),
            intensities=intensities,
            integration_time_ms=self.integration_time_ms,
            serial=self.serial,
            averages=averages,
            dark_corrected=False,
            nonlinearity_corrected=False,
        )

    # ------------------------------------------------------------------
    # Convenience
    # ------------------------------------------------------------------

    def acquire_with_progress(
        self, *, averages: int = 1,
        on_progress: Callable[[Spectrum, int, int], None],
    ) -> Spectrum:
        """Acquire normally, publishing a partial average after each exposure."""
        spectrum = self._acquire(averages=averages, stop_requested=None, on_progress=on_progress)
        assert spectrum is not None
        return spectrum

    @property
    def pixels(self) -> int:

        if not self.connected:

            raise RuntimeError(
                "Spectrometer not connected."
            )

        return len(
            self._device.wavelengths()
        )

    def check_connection(self) -> bool:
        """Verify that the configured spectrometer is still USB-enumerated."""

        if not self.connected:
            raise RuntimeError("Spectrometer not connected.")
        if self._active_backend is None or self._list_devices is None:
            raise RuntimeError("Spectrometer connection has no active backend.")

        with self._backend_lock:
            detected_serials = {
                str(device.serial_number)
                for device in self._list_devices()
                if getattr(device, "serial_number", None) is not None
            }
        if self.serial not in detected_serials:
            found = ", ".join(sorted(detected_serials)) or "none"
            raise RuntimeError(
                f"Ocean spectrometer {self.serial!r} is no longer present "
                f"on USB (found: {found})."
            )
        return True

    @property
    def wavelength_range(self):

        if not self.connected:

            raise RuntimeError(
                "Spectrometer not connected."
            )

        wl = self._device.wavelengths()

        return (
            float(wl[0]),
            float(wl[-1]),
        )

    # ------------------------------------------------------------------

    def __enter__(self):

        self.connect()

        return self

    def __exit__(
        self,
        exc_type,
        exc,
        tb,
    ):

        self.disconnect()

        return False

    # ------------------------------------------------------------------

    def __repr__(self):

        if self.connected:

            lo, hi = self.wavelength_range

            return (
                f"<OceanSR "
                f"{self.serial} "
                f"{self.active_backend} "
                f"{self.pixels} px "
                f"{lo:.1f}-{hi:.1f} nm>"
            )

        return (
            f"<OceanSR "
            f"{self.serial} "
            f"(disconnected)>"
        )
