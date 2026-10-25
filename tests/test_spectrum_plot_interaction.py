"""Hardware-free mouse interaction tests using a synthetic displayed spectrum."""

from __future__ import annotations

import numpy as np
from matplotlib.backend_bases import Event, MouseEvent
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

from gui.spectrum_plot_interaction import SpectrumPlotInteraction


def main() -> None:
    figure = Figure(figsize=(6, 4))
    canvas = FigureCanvasAgg(figure)
    axes = figure.add_subplot()
    x = np.array([400., 450., 500., 550., 600.])
    y = np.array([0., 100., 20., np.nan, 80.])
    line, = axes.plot(x, y)
    axes.set(xlim=(390, 610), ylim=(-10, 110))
    points, limits = [], []
    interaction = SpectrumPlotInteraction(axes, line, on_y_limits=limits.append,
                                          on_point=points.append)
    canvas.draw()

    def mouse(name: str, x_pixel: float, y_pixel: float, button=None) -> None:
        canvas.callbacks.process(name, MouseEvent(name, canvas, x_pixel, y_pixel, button=button))

    # Follow the curve vertically at the cursor wavelength, not another peak
    # with similar counts elsewhere in the plot; report an actual sample.
    px, py = axes.transData.transform((499, 90))
    mouse("motion_notify_event", px, py)
    assert points[-1] == (500., 20.)
    assert np.array_equal(interaction.marker.get_offsets(), [[500., 20.]])
    assert interaction.marker.get_visible()

    # The selected sample follows new frames without another mouse event.
    updated = y.copy()
    updated[2] = 35.
    line.set_ydata(updated)
    interaction.refresh_selection()
    assert points[-1] == (500., 35.)
    canvas.draw()  # Rebuilding the blit background preserves selection.
    assert points[-1] == (500., 35.)

    # Invalid and clipped samples are never selected.
    line.set_ydata(np.full_like(y, np.nan))
    interaction.refresh_selection()
    assert points[-1] is None and not interaction.marker.get_visible()
    line.set_ydata(y)
    axes.set_xlim(390, 460)
    canvas.draw()
    px, py = axes.transData.transform((455, 90))
    mouse("motion_notify_event", px, py)
    assert points[-1] == (450., 100.)
    canvas.callbacks.process("figure_leave_event", Event("figure_leave_event", canvas))
    assert points[-1] is None and not interaction.marker.get_visible()

    axes.set_xlim(390, 610)
    canvas.draw()
    box = axes.bbox
    before = axes.get_ylim()
    x_limits = axes.get_xlim()
    axis_x, axis_y = box.x0 - 5, (box.y0 + box.y1) / 2
    mouse("button_press_event", axis_x, axis_y, button=1)
    mouse("motion_notify_event", axis_x, axis_y + box.height / 4, button=1)
    zoomed = axes.get_ylim()
    assert zoomed[1] - zoomed[0] < before[1] - before[0]
    assert axes.get_xlim() == x_limits
    assert limits and limits[-1] == zoomed
    assert np.array_equal(line.get_ydata(), y, equal_nan=True)
    mouse("button_release_event", axis_x, axis_y, button=1)
    mouse("motion_notify_event", axis_x, axis_y - 30)
    assert axes.get_ylim() == zoomed

    # Dragging down expands, and releasing outside the axes ends the gesture.
    mouse("button_press_event", axis_x, axis_y, button=1)
    mouse("motion_notify_event", axis_x, axis_y - box.height / 4, button=1)
    expanded = axes.get_ylim()
    assert expanded[1] - expanded[0] > zoomed[1] - zoomed[0]
    mouse("button_release_event", 0, 0, button=1)
    mouse("motion_notify_event", axis_x, axis_y + 30)
    assert axes.get_ylim() == expanded
    assert len(axes.lines) == 1 and len(axes.collections) == 1

    # Panning preserves spans and freezes both ranges through callbacks.
    x_changes = []
    interaction._on_x_limits = x_changes.append
    interaction.set_pan_enabled(True)
    canvas.draw()
    box = axes.bbox
    cx, cy = (box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2
    before_x, before_y = axes.get_xlim(), axes.get_ylim()
    mouse("button_press_event", cx, cy, button=1)
    mouse("motion_notify_event", cx + box.width / 5, cy + box.height / 5, button=1)
    mouse("button_release_event", cx, cy, button=1)
    assert x_changes and axes.get_xlim()[0] < before_x[0]
    assert axes.get_ylim()[0] < before_y[0]
    assert np.isclose(np.diff(axes.get_xlim()), np.diff(before_x)).all()

    # Log scaling and log panning operate in transformed space and stay positive.
    interaction.set_pan_enabled(False)
    line.set_data([400, 500, 600], [1, 10, 100])
    axes.set(xlim=(390, 610), yscale="log", ylim=(1, 1000))
    canvas.draw()
    box = axes.bbox
    axis_x, axis_y = box.x0 - 5, (box.y0 + box.y1) / 2
    mouse("button_press_event", axis_x, axis_y, button=1)
    mouse("motion_notify_event", axis_x, axis_y + box.height / 4, button=1)
    mouse("button_release_event", axis_x, axis_y, button=1)
    assert 0 < axes.get_ylim()[0] < axes.get_ylim()[1] < 1000
    ratio = axes.get_ylim()[1] / axes.get_ylim()[0]
    cx, cy = (box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2
    mouse("button_press_event", cx, cy, button=2)
    mouse("motion_notify_event", cx, cy + box.height / 5, button=2)
    mouse("button_release_event", cx, cy, button=2)
    assert min(axes.get_ylim()) > 0
    assert np.isclose(axes.get_ylim()[1] / axes.get_ylim()[0], ratio)
    print("SPECTRUM PLOT INTERACTION TEST PASSED")


if __name__ == "__main__":
    main()
