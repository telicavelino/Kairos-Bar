"""Minimal PySide6 rendering/animation adapter for Kai's shared domain state."""

from __future__ import annotations

import math
import random
import time
from typing import Callable

from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPolygonF
from PySide6.QtCore import QPointF, QRectF
from PySide6.QtWidgets import QSizePolicy, QWidget

from kairos_bar.core.kai_expression_priority import (
    KAI_UTILITY_PRIORITIES,
    KaiExpressionPriority,
)
from kairos_bar.core.kai_state import (
    EYE_SHAPES,
    KaiConfig,
    KaiState,
    _lerp,
    _lerp_shape,
    compute_scaled_metrics,
)


KAI_GREEN = QColor("#1DB954")


class KaiQtAnimator(QObject):
    """Qt-timer adapter preserving Kai's existing expression transitions."""

    FRAME_INTERVAL_MS = 16
    LERP_SPEED = 0.22
    STARTLE_LERP_SPEED = 0.38
    UTILITY_PRIORITIES = dict(KAI_UTILITY_PRIORITIES)

    def __init__(
        self,
        state: KaiState,
        on_redraw: Callable[[], None],
        on_utility_override: Callable[[str, bool], None] | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.state = state
        self._on_redraw = on_redraw
        self._on_utility_override = on_utility_override
        self._utility_tokens: set[str] = set()
        self._expression_priority = KaiExpressionPriority()
        self._shape_lerp_speed = self.LERP_SPEED
        self._blink_phase = 0
        self._running = False

        self._frame_timer = QTimer(self)
        self._frame_timer.setInterval(self.FRAME_INTERVAL_MS)
        self._frame_timer.timeout.connect(self._on_frame)
        self._blink_timer = QTimer(self)
        self._blink_timer.setSingleShot(True)
        self._blink_timer.timeout.connect(self._start_blink)
        self._expiry_timer = QTimer(self)
        self._expiry_timer.setSingleShot(True)
        self._expiry_timer.timeout.connect(self._expire_utility_visuals)

    @property
    def running(self) -> bool:
        return self._running

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._schedule_next_blink()
        if self._has_visual_transition():
            self._ensure_frame_loop()
        self._schedule_utility_expiry()

    def stop(self) -> None:
        self._running = False
        self._frame_timer.stop()
        self._blink_timer.stop()
        self._expiry_timer.stop()
        self._blink_phase = 0
        self.state.tilt = 0.0
        self.state.vertical_offset = 0.0
        had_visuals = self._expression_priority.active
        self._expression_priority.clear()
        if had_visuals:
            self.state.mouth_target = 0.0
            self.state.set_expression("neutral")
            self._shape_lerp_speed = self.LERP_SPEED
        for token in tuple(self._utility_tokens):
            self._set_utility_override(token, False)
        self._on_redraw()

    def _set_utility_override(self, token: str, active: bool) -> None:
        was_active = token in self._utility_tokens
        if active:
            self._utility_tokens.add(token)
        else:
            self._utility_tokens.discard(token)
        if was_active != active and self._on_utility_override is not None:
            self._on_utility_override(token, active)

    def has_utility_priority_at_least(self, priority: int) -> bool:
        return self._expression_priority.has_priority_at_least(priority)

    def show_neural_expression(self, expression: str) -> bool:
        if self._utility_tokens:
            return False
        expression = expression if expression in EYE_SHAPES else "neutral"
        changed = expression != self.state.expression or self.state.mouth_target != 0.0
        if not changed:
            return False
        self.state.set_expression(expression)
        self.state.mouth_target = 0.0
        self._shape_lerp_speed = (
            self.STARTLE_LERP_SPEED if expression == "surprised" else self.LERP_SPEED
        )
        self._ensure_frame_loop()
        return True

    def set_behavior_expression(
        self,
        token: str,
        expression: str,
        priority: int,
        duration_ms: int | None = None,
        *,
        mouth_target: float = 0.0,
    ) -> None:
        if expression not in EYE_SHAPES or not token:
            return
        self._set_utility_visual(
            token,
            expression,
            max(0, int(priority)),
            mouth_target=mouth_target,
            duration_ms=duration_ms,
        )

    def release_behavior_expression(self, token: str) -> None:
        self._remove_utility_visual(token)

    def trigger_expression(self, expression: str, duration_ms: int | None = None) -> None:
        self.set_behavior_expression(
            "temporary",
            expression,
            self.UTILITY_PRIORITIES["temporary"],
            duration_ms,
        )

    def begin_file_processing(self) -> None:
        self._set_utility_visual(
            "processing",
            "interacting",
            self.UTILITY_PRIORITIES["processing"],
            mouth_target=0.0,
            duration_ms=None,
        )
        self._remove_utility_visual("completion")
        self._remove_utility_visual("rejected")

    def end_file_processing(self) -> None:
        self._remove_utility_visual("processing")

    def start_drag_hover(self) -> None:
        self._set_utility_visual(
            "drag",
            "drag_hover",
            self.UTILITY_PRIORITIES["drag"],
            mouth_target=1.0,
            duration_ms=None,
        )
        self._remove_utility_visual("temporary")

    def end_drag_hover(self) -> None:
        self._remove_utility_visual("drag")

    def close_mouth(self) -> None:
        """Close the mouth without changing Kai's current eye expression."""
        self.state.mouth_target = 0.0
        self._ensure_frame_loop()

    def trigger_rejected(self, duration_ms: int = 1200) -> None:
        self._set_utility_visual(
            "rejected",
            "rejected",
            self.UTILITY_PRIORITIES["rejected"],
            mouth_target=0.0,
            duration_ms=duration_ms,
        )

    def trigger_mouth_test(self, open_duration_ms: int = 1200) -> None:
        self._set_utility_visual(
            "completion",
            "interacting",
            self.UTILITY_PRIORITIES["completion"],
            mouth_target=1.0,
            duration_ms=open_duration_ms,
        )

    def _set_utility_visual(
        self,
        token: str,
        expression: str,
        priority: int,
        *,
        mouth_target: float,
        duration_ms: int | None,
    ) -> None:
        expires_at = (
            time.monotonic() + max(1, int(duration_ms)) / 1000.0
            if duration_ms is not None and self._running
            else None
        )
        self._expression_priority.set(
            token,
            expression,
            priority,
            mouth_target=mouth_target,
            expires_at=expires_at,
        )
        self._set_utility_override(token, True)
        self._render_highest_utility()
        self._schedule_utility_expiry()

    def _remove_utility_visual(self, token: str, *, schedule: bool = True) -> None:
        if not self._expression_priority.remove(token):
            return
        if self._expression_priority.active:
            self._render_highest_utility()
        else:
            self.state.mouth_target = 0.0
            self.state.set_expression("neutral")
            self._shape_lerp_speed = self.LERP_SPEED
            self._ensure_frame_loop()
        self._set_utility_override(token, False)
        if schedule:
            self._schedule_utility_expiry()

    def _render_highest_utility(self) -> None:
        visual = self._expression_priority.current
        if visual is None:
            return
        if self.state.expression != visual.expression:
            self.state.set_expression(visual.expression)
        if self.state.mouth_target != visual.mouth_target:
            self.state.mouth_target = visual.mouth_target
        self._shape_lerp_speed = self.LERP_SPEED
        self._ensure_frame_loop()

    def _schedule_utility_expiry(self) -> None:
        self._expiry_timer.stop()
        if not self._running:
            return
        expires_at = self._expression_priority.next_expiry
        if expires_at is None:
            return
        delay_ms = max(1, round((expires_at - time.monotonic()) * 1000.0))
        self._expiry_timer.start(delay_ms)

    def _expire_utility_visuals(self) -> None:
        for token in self._expression_priority.expired_tokens(time.monotonic()):
            self._remove_utility_visual(token, schedule=False)
        self._schedule_utility_expiry()

    def _schedule_next_blink(self) -> None:
        if self._running and not self._blink_timer.isActive():
            self._blink_timer.start(random.randint(2400, 5200))

    def _start_blink(self) -> None:
        if not self._running:
            return
        if self.state.expression != "rejected":
            self._blink_phase = 1
            self._ensure_frame_loop()
        else:
            self._schedule_next_blink()

    def _ensure_frame_loop(self) -> None:
        if self._running and not self._frame_timer.isActive():
            self._frame_timer.start()

    def _has_visual_transition(self) -> bool:
        return (
            self.state.current_shape != self.state.target_shape
            or abs(self.state.mouth_open - self.state.mouth_target) > 0.005
        )

    def _on_frame(self) -> None:
        if not self._running:
            self._frame_timer.stop()
            return
        active = False
        if self._blink_phase == 1:
            self.state.blink_open = max(0.08, self.state.blink_open - 0.24)
            active = True
            if self.state.blink_open <= 0.09:
                self._blink_phase = 2
        elif self._blink_phase == 2:
            self.state.blink_open = min(1.0, self.state.blink_open + 0.20)
            active = True
            if self.state.blink_open >= 0.99:
                self.state.blink_open = 1.0
                self._blink_phase = 0
                self._schedule_next_blink()

        next_shape = _lerp_shape(
            self.state.current_shape,
            self.state.target_shape,
            self._shape_lerp_speed,
        )
        for key, value in next_shape.items():
            if abs(value - self.state.target_shape[key]) > 0.005:
                active = True
            else:
                next_shape[key] = self.state.target_shape[key]
        self.state.current_shape = next_shape

        if abs(self.state.mouth_open - self.state.mouth_target) > 0.005:
            self.state.mouth_open = _lerp(
                self.state.mouth_open,
                self.state.mouth_target,
                self.LERP_SPEED,
            )
            active = True
        else:
            self.state.mouth_open = self.state.mouth_target

        self.state.tilt = _lerp(self.state.tilt, 0.0, 0.18)
        if abs(self.state.tilt) > 0.001:
            active = True
        else:
            self.state.tilt = 0.0
        self.state.vertical_offset = _lerp(self.state.vertical_offset, 0.0, 0.2)
        if abs(self.state.vertical_offset) > 0.03:
            active = True
        else:
            self.state.vertical_offset = 0.0

        self._on_redraw()
        if not active:
            self._frame_timer.stop()


class KaiCanvas(QWidget):
    """Minimal QPainter view using the shared KaiState and expression shapes."""

    def __init__(
        self,
        state: KaiState,
        config: KaiConfig,
        on_poke: Callable[[], None],
        parent: QWidget | None = None,
        on_petting: Callable[[bool], None] | None = None,
        on_drag_move: Callable[[float], None] | None = None,
        on_drag_end: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.state = state
        self.config = config
        self._on_poke = on_poke
        self._on_petting = on_petting
        self._on_drag_move = on_drag_move
        self._on_drag_end = on_drag_end
        self._press_position = None
        self._drag_started = False
        self.setMouseTracking(True)
        self.setMinimumSize(150, 90)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_position = event.position().toPoint()
            self._drag_started = False
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if (
            self._press_position is not None
            and event.buttons() & Qt.MouseButton.LeftButton
        ):
            distance = (event.position().toPoint() - self._press_position).manhattanLength()
            if distance >= 7:
                self._drag_started = True
                if self._on_drag_move is not None:
                    self._on_drag_move(float(event.globalPosition().x()))
            event.accept()
            return
        if self._on_petting is not None:
            self._on_petting(True)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._press_position is not None:
            was_drag = self._drag_started
            self._press_position = None
            self._drag_started = False
            if was_drag:
                if self._on_drag_end is not None:
                    self._on_drag_end()
            else:
                self._on_poke()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def leaveEvent(self, event) -> None:
        if self._on_petting is not None:
            self._on_petting(False)
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        del event
        width = self.width()
        height = self.height()
        if width <= 0 or height <= 0:
            return

        base_size, eye_gap = compute_scaled_metrics(width, height, self.config)
        center_x = width / 2.0
        eye_center_dist = base_size + eye_gap
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.translate(center_x, height / 2.0 + self.state.vertical_offset)
        painter.rotate(math.degrees(self.state.tilt))
        painter.translate(-center_x, -height / 2.0)

        mouth_shift = self.state.mouth_open * (base_size * 0.18)
        center_y = (height / 2.0) - mouth_shift
        shape = self.state.current_shape
        eye_w = base_size * shape["w_ratio"]
        eye_h = max(2.0, base_size * shape["h_ratio"] * self.state.blink_open)
        eye_y_center = center_y + shape["dy"] * base_size
        corner_radius = min(eye_w, eye_h) * 0.26
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(KAI_GREEN)

        for side in (-1.0, 1.0):
            cx = center_x + side * eye_center_dist / 2.0
            x = cx - eye_w / 2.0
            y = eye_y_center - eye_h / 2.0
            eye_path = QPainterPath()
            eye_path.addRoundedRect(QRectF(x, y, eye_w, eye_h), corner_radius, corner_radius)
            if self.state.blink_open > 0.5 and (
                shape["inner"] > 0.01 or shape["outer"] > 0.01
            ):
                painter.save()
                painter.setClipPath(eye_path)
                inner_x = cx - side * eye_w / 2.0
                outer_x = cx + side * eye_w / 2.0
                polygon = QPolygonF(
                    [
                        QPointF(inner_x - side * 2.0, y + shape["inner"] * eye_h),
                        QPointF(outer_x + side * 2.0, y + shape["outer"] * eye_h),
                        QPointF(outer_x + side * 2.0, y + eye_h + 2.0),
                        QPointF(inner_x - side * 2.0, y + eye_h + 2.0),
                    ]
                )
                painter.drawPolygon(polygon)
                painter.restore()
            else:
                painter.drawPath(eye_path)

        if self.state.mouth_open > 0.01:
            mouth_w = base_size * (0.62 + 0.34 * self.state.mouth_open)
            mouth_h = max(2.0, base_size * 0.54 * self.state.mouth_open)
            mouth_path = QPainterPath()
            mouth_path.addRoundedRect(
                QRectF(
                    center_x - mouth_w / 2.0,
                    center_y + base_size * 0.52 - mouth_h / 2.0,
                    mouth_w,
                    mouth_h,
                ),
                min(mouth_w, mouth_h) * 0.35,
                min(mouth_w, mouth_h) * 0.35,
            )
            painter.drawPath(mouth_path)
        painter.end()
