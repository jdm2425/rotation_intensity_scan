"""Hardware-free Qt paint regression for startup and cursor-marker drawing."""

from __future__ import annotations

import os
import time
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["ROTATION_GUI_DISABLE_SETTINGS"] = "1"

from PySide6.QtCore import qInstallMessageHandler
from PySide6.QtWidgets import QApplication
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.backend_bases import MouseEvent
from matplotlib.figure import Figure

from gui.main_window import CampaignMainWindow
from gui.spectrum_plot_interaction import SpectrumPlotInteraction


class PaintCheckedCanvas(FigureCanvasQTAgg):
    def __init__(self, figure: Figure) -> None:
        self.paint_depth = 0
        self.draws_inside_paint = 0
        self.blits_inside_paint = 0
        self.cursor_blits = 0
        super().__init__(figure)

    def paintEvent(self, event) -> None:
        self.paint_depth += 1
        try:
            super().paintEvent(event)
        finally:
            self.paint_depth -= 1

    def draw(self) -> None:
        if self.paint_depth:
            self.draws_inside_paint += 1
        super().draw()

    def blit(self, bbox=None) -> None:
        self.cursor_blits += 1
        if self.paint_depth:
            self.blits_inside_paint += 1
        super().blit(bbox)


def main() -> None:
    application = QApplication.instance() or QApplication([])
    messages: list[str] = []
    previous = qInstallMessageHandler(lambda kind, context, message: messages.append(message))
    canvas = PaintCheckedCanvas(Figure(figsize=(6, 4)))
    axes = canvas.figure.add_subplot()
    line, = axes.plot([400., 500., 600.], [1., 10., 3.])
    interaction = SpectrumPlotInteraction(
        axes, line, on_y_limits=lambda value: None, on_point=lambda point: None,
    )
    window = None
    try:
        canvas.show()
        application.processEvents()
        # draw_event must not request a widget paint or queue another draw.
        with patch.object(canvas, "blit", wraps=canvas.blit) as blit, \
                patch.object(canvas, "draw_idle", wraps=canvas.draw_idle) as idle:
            canvas.draw()
            assert blit.call_count == 0 and idle.call_count == 0

        x, y = axes.transData.transform((500., 10.))
        canvas.callbacks.process("motion_notify_event", MouseEvent("motion_notify_event", canvas, x, y))
        assert interaction.marker.get_visible()
        assert canvas.cursor_blits > 0  # Fast updates still work outside paintEvent.
        for width, height in ((700, 500), (900, 600), (620, 420)):
            canvas.resize(width, height)
            application.processEvents()
            # Force pending Agg rendering to happen inside an actual Qt paint,
            # rather than letting the queued timer render it first.
            canvas._draw_pending = True
            canvas.repaint()
            application.processEvents()
        assert canvas.draws_inside_paint > 0
        assert canvas.blits_inside_paint == 0
        assert interaction.marker.get_visible()

        # Also exercise the full, inert application through first show, tab
        # changes, theme changes and resizing. No Connect action is invoked.
        window = CampaignMainWindow()
        window.show()
        for theme in ("light", "dark", "light"):
            window.tabs.setCurrentWidget(window.alignment_page)
            window._set_theme(theme)
            window.resize(1450, 950)
            application.processEvents()
            window.alignment_canvas._draw_pending = True
            window.alignment_canvas.repaint()
            application.processEvents()
        deadline = time.monotonic() + 2.0
        while window._latest_snapshot is None and time.monotonic() < deadline:
            application.processEvents()
            time.sleep(0.002)
        assert window.isVisible() and window._latest_snapshot is not None
        assert not window._latest_snapshot.any_connected
        failures = [message for message in messages if any(fragment in message.lower()
                    for fragment in ("recursive repaint", "paintengine", "painter not active",
                                     "paint device returned", "qpainter::end"))]
        assert not failures, failures
    finally:
        if window is not None:
            window.close()
        canvas.close()
        application.processEvents()
        qInstallMessageHandler(previous)
    print(f"GUI PLOT REPAINT TEST PASSED ({application.platformName()})")


if __name__ == "__main__":
    main()
