"""Qt helpers for local symbolic icons and Kairos Bar interaction feedback."""

from __future__ import annotations

from importlib.resources import files

from PySide6.QtCore import QByteArray, QEasingCurve, QPropertyAnimation, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QGraphicsOpacityEffect, QPushButton


ICON_IDLE = "#FFFFFF"
ICON_HOVER = "#1ED760"


def symbolic_icon(
    filename: str, *, size: int = 48,
    idle_color: str = ICON_IDLE, hover_color: str = ICON_HOVER,
) -> QIcon:
    """Render a local Lucide SVG into white/green states for Qt icon modes."""
    source = files("kairos_bar").joinpath(
        "assets/icons/hicolor/scalable/actions", filename
    ).read_bytes()
    icon = QIcon()
    for color, mode in (
        (idle_color, QIcon.Mode.Normal),
        (hover_color, QIcon.Mode.Active),
        (hover_color, QIcon.Mode.Selected),
    ):
        svg = source.replace(b"currentColor", color.encode("ascii"))
        renderer = QSvgRenderer(QByteArray(svg))
        if not renderer.isValid():
            continue
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        renderer.render(painter)
        painter.end()
        icon.addPixmap(pixmap, mode, QIcon.State.Off)
    return icon


def install_press_feedback(button: QPushButton) -> None:
    """Apply the dock's brief 76% press dip and 90ms ease-out recovery."""
    effect = QGraphicsOpacityEffect(button)
    effect.setOpacity(1.0)
    button.setGraphicsEffect(effect)
    animation = QPropertyAnimation(effect, b"opacity", button)
    animation.setDuration(90)
    animation.setEasingCurve(QEasingCurve.Type.OutCubic)

    def animate(target: float) -> None:
        animation.stop()
        animation.setStartValue(effect.opacity())
        animation.setEndValue(target)
        animation.start()

    button.pressed.connect(lambda: animate(0.76))
    button.released.connect(lambda: animate(1.0))


def color_swatch_icon(hex_color: str, border_color: str = "#3B403B", size: int = 16) -> QIcon:
    """Create a crisp rounded color swatch icon for color history items."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setBrush(QColor(hex_color))
    painter.setPen(QPen(QColor(border_color), 1.0))
    painter.drawRoundedRect(1, 1, size - 2, size - 2, 4, 4)
    painter.end()
    return QIcon(pixmap)
