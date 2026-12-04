"""Standalone PySide6 proof window for Windows 11 DWM Desktop Acrylic.

Run on Windows 11 build 22621+ after installing the project's selected
PySide6 runtime. This is an ordinary window and deliberately does not register
as an AppBar or load the Kairos Bar UI.
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from kairos_bar.core.backdrop import BackdropMode, BackdropPreferences
from kairos_bar.platform.windows.backdrop import apply_system_backdrop


def main() -> int:
    if sys.platform != "win32":
        raise SystemExit("This visual proof requires Windows 11; no window was created.")

    try:
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QColor, QPainter
        from PySide6.QtWidgets import (
            QApplication,
            QLabel,
            QSlider,
            QVBoxLayout,
            QWidget,
        )
    except ImportError as error:
        raise SystemExit("Install the approved PySide6 runtime on Windows to run this proof.") from error

    class AcrylicProbe(QWidget):
        def __init__(self) -> None:
            super().__init__(None, Qt.WindowType.FramelessWindowHint)
            self.setWindowTitle("Kairos Bar — Acrylic probe")
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            self.resize(520, 340)
            self._effective_acrylic = False
            self._tint_alpha = 168

            layout = QVBoxLayout(self)
            layout.setContentsMargins(28, 24, 28, 24)
            layout.setSpacing(14)
            self.status = QLabel("Applying Windows system backdrop…")
            self.status.setStyleSheet("color: white; font-size: 16px; font-weight: 600")
            self.details = QLabel(
                "This standalone window is not an AppBar.\n"
                "The slider changes only the foreground tint opacity; DWM controls Acrylic."
            )
            self.details.setStyleSheet("color: white; font-size: 13px")
            self.opacity_label = QLabel("Tint opacity: 66%")
            self.opacity_label.setStyleSheet("color: white")
            self.opacity = QSlider(Qt.Orientation.Horizontal)
            self.opacity.setRange(0, 100)
            self.opacity.setValue(66)
            self.opacity.valueChanged.connect(self._set_tint)
            layout.addWidget(self.status)
            layout.addWidget(self.details)
            layout.addStretch(1)
            layout.addWidget(self.opacity_label)
            layout.addWidget(self.opacity)

        def showEvent(self, event) -> None:
            super().showEvent(event)
            result = apply_system_backdrop(
                int(self.winId()), BackdropPreferences(requested_mode=BackdropMode.ACRYLIC)
            )
            self._effective_acrylic = result.effective is BackdropMode.ACRYLIC
            if self._effective_acrylic:
                self.status.setText("DWM Acrylic request accepted — verify the visible backdrop")
            else:
                self.status.setText("Opaque fallback — " + result.reason)
            self.update()

        def _set_tint(self, value: int) -> None:
            self._tint_alpha = round(value * 255 / 100)
            self.opacity_label.setText(f"Tint opacity: {value}%")
            self.update()

        def paintEvent(self, event) -> None:
            del event
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            alpha = self._tint_alpha if self._effective_acrylic else 255
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(17, 17, 17, alpha))
            painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 18, 18)

    application = QApplication(sys.argv)
    window = AcrylicProbe()
    window.show()
    return application.exec()


if __name__ == "__main__":
    raise SystemExit(main())
