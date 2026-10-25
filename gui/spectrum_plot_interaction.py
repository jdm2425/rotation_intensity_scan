"""Mouse interaction for a displayed spectrum; no acquisition or hardware calls."""

from __future__ import annotations

from collections.abc import Callable
import math

import numpy as np
from matplotlib.axes import Axes
from matplotlib.backend_bases import Event, FigureCanvasBase, MouseButton, MouseEvent
from matplotlib.lines import Line2D


class SpectrumPlotInteraction:
    """Scale by dragging the y-axis and inspect actual displayed spectrum points.

    Tracking follows the nearest visible wavelength, with vertical distance as
    a tie-breaker. One scatter marker is reused and blitted when supported so
    mouse motion never queues acquisition work or rebuilds the spectrum plot.
    """

    def __init__(
        self,
        axes: Axes,
        line: Line2D,
        *,
        on_y_limits: Callable[[tuple[float, float]], None],
        on_point: Callable[[tuple[float, float] | None], None],
        on_x_limits: Callable[[tuple[float, float]], None] | None = None,
    ) -> None:
        self.axes = axes
        self.line = line
        self.canvas: FigureCanvasBase = axes.figure.canvas
        self._on_y_limits = on_y_limits
        self._on_point = on_point
        self._on_x_limits = on_x_limits
        self.pan_enabled = False
        self._pan: tuple[float, float, float, float, np.ndarray, np.ndarray] | None = None
        self._cursor: tuple[float, float] | None = None
        self._point: tuple[float, float] | None = None
        self._drag: tuple[float, float, float, float] | None = None
        self._background = None
        self.marker = axes.scatter(
            [], [], s=48, facecolor="#f59e0b", edgecolor="#ffffff",
            linewidth=1.0, zorder=10, visible=False,
            animated=self.canvas.supports_blit, label="_nolegend_",
        )
        self._connections = [
            self.canvas.mpl_connect(name, handler)
            for name, handler in (
                ("button_press_event", self._press),
                ("button_release_event", self._release),
                ("motion_notify_event", self._motion),
                ("axes_leave_event", self._leave),
                ("figure_leave_event", self._leave),
                ("draw_event", self._draw),
            )
        ]

    def _press(self, event: MouseEvent) -> None:
        if not len(self.line.get_xdata()):
            return
        box = self.axes.bbox
        if event.inaxes is self.axes and (
            event.button == MouseButton.MIDDLE
            or (event.button == MouseButton.LEFT and self.pan_enabled)
        ):
            self._pan = (
                event.x, event.y, box.width, box.height,
                self.axes.xaxis.get_transform().transform(self.axes.get_xlim()),
                self.axes.yaxis.get_transform().transform(self.axes.get_ylim()),
            )
            self._cursor = None
            self._select(None)
            return
        if event.button != MouseButton.LEFT:
            return
        padding = 8.0 * self.axes.figure.dpi / 72.0
        axis_box = self.axes.yaxis.get_tightbbox(self.canvas.get_renderer())
        left = axis_box.x0 if axis_box is not None else box.x0 - 50.0
        if not (left - padding <= event.x <= box.x0 + padding
                and box.y0 <= event.y <= box.y1):
            return
        lower, upper = self.axes.yaxis.get_transform().transform(self.axes.get_ylim())
        self._drag = (event.y, lower, upper, max(box.height, 1.0))
        self._cursor = None
        self._select(None)

    def _release(self, event: MouseEvent) -> None:
        self._drag = None
        self._pan = None

    def set_pan_enabled(self, enabled: bool) -> None:
        self.pan_enabled = bool(enabled)
        self._drag = self._pan = None

    def _set_limits(
        self, y_limits: tuple[float, float] | np.ndarray,
        x_limits: tuple[float, float] | np.ndarray | None = None,
    ) -> None:
        with np.errstate(over="ignore", invalid="ignore"):
            y = tuple(float(value) for value in self.axes.yaxis.get_transform().inverted().transform(y_limits))
            x = (tuple(float(value) for value in self.axes.xaxis.get_transform().inverted().transform(x_limits))
                 if x_limits is not None else None)
        if not np.isfinite(y).all() or y[0] == y[1]:
            return
        if self.axes.get_yscale() == "log" and min(y) <= 0:
            return
        if x is not None and (not np.isfinite(x).all() or x[0] == x[1]):
            return
        self.axes.set_ylim(*y)
        self._on_y_limits(y)
        if x is not None:
            self.axes.set_xlim(*x)
            if self._on_x_limits is not None:
                self._on_x_limits(x)
        self._background = None
        self.canvas.draw_idle()

    def _motion(self, event: MouseEvent) -> None:
        if self._pan is not None:
            start_x, start_y, width, height, x, y = self._pan
            dx = (event.x - start_x) * (x[1] - x[0]) / max(width, 1)
            dy = (event.y - start_y) * (y[1] - y[0]) / max(height, 1)
            self._set_limits(y - dy, x - dx)
            return
        if self._drag is not None:
            start, lower, upper, height = self._drag
            factor = math.exp(float(np.clip(2.0 * (start - event.y) / height, -8.0, 8.0)))
            anchor = (0.0 if self.axes.get_yscale() == "linear"
                      and min(lower, upper) <= 0.0 <= max(lower, upper) else lower)
            limits = (anchor + (lower - anchor) * factor,
                      anchor + (upper - anchor) * factor)
            if all(math.isfinite(value) for value in limits) and limits[0] != limits[1]:
                self._set_limits(limits)
            return
        self._cursor = (event.x, event.y) if event.inaxes is self.axes else None
        self.refresh_selection()

    def _leave(self, event: Event) -> None:
        if event.name == "figure_leave_event":
            self._drag = None
            self._pan = None
        self._cursor = None
        self.refresh_selection()

    def refresh_selection(self, *, draw: bool = True) -> None:
        """Refresh against new displayed data, even with a stationary cursor."""

        point = None
        if self._cursor is not None and self.axes.bbox.contains(*self._cursor):
            x = np.asarray(self.line.get_xdata(), dtype=float)
            y = np.asarray(self.line.get_ydata(), dtype=float)
            valid = np.isfinite(x) & np.isfinite(y)
            data = np.column_stack((x[valid], y[valid]))
            if len(data):
                pixels = self.axes.transData.transform(data)
                box = self.axes.bbox
                visible = (np.isfinite(pixels).all(axis=1)
                           & (pixels[:, 0] >= box.x0) & (pixels[:, 0] <= box.x1)
                           & (pixels[:, 1] >= box.y0) & (pixels[:, 1] <= box.y1))
                if visible.any():
                    pixels, data = pixels[visible], data[visible]
                    distance = np.abs(pixels - self._cursor)
                    index = np.lexsort((distance[:, 1], distance[:, 0]))[0]
                    point = (float(data[index, 0]), float(data[index, 1]))
        self._select(point)
        if draw:
            self._render_marker()

    def _select(self, point: tuple[float, float] | None) -> None:
        self.marker.set_visible(point is not None)
        if point is not None:
            self.marker.set_offsets([point])
        if point != self._point:
            self._point = point
            self._on_point(point)

    def _draw(self, event: Event) -> None:
        if self.canvas.supports_blit:
            self._background = self.canvas.copy_from_bbox(self.axes.bbox)
            self.refresh_selection(draw=False)
            # QtAgg can emit draw_event from inside QWidget.paintEvent.
            # Draw into the existing Agg buffer and let that paint finish.
            # Calling blit/repaint here recursively enters Qt painting.
            if self.marker.get_visible():
                self.axes.draw_artist(self.marker)

    def _render_marker(self) -> None:
        if self.canvas.supports_blit and self._background is not None:
            self.canvas.restore_region(self._background)
            if self.marker.get_visible():
                self.axes.draw_artist(self.marker)
            self.canvas.blit(self.axes.bbox)
        else:
            self.canvas.draw_idle()
