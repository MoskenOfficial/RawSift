"""Compact slider-based zoom control for the image viewer."""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QMouseEvent, QPainter
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSlider, QToolButton, QWidget

_TRACK = QColor(52, 59, 72)
_TRACK_HOVER = QColor(64, 73, 89)
_FILL = QColor("#6D8FF4")
_HANDLE = QColor("#EEF2FA")
_TRACK_HEIGHT = 3.0
_HANDLE_RADIUS = 4.5
_HANDLE_GROW = 1.3
_MARGIN = 8.0


class ZoomSlider(QSlider):
    """Minimal horizontal slider: a thin track and a small round handle.

    The handle rests at 9 px and eases up to about 12 px while the pointer is
    over the control; dragging is handled here so the value follows the
    pointer across the full inset track.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.setObjectName("zoomSlider")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(22)
        self._hover = 0.0
        self._hover_anim = QVariantAnimation(self)
        self._hover_anim.setDuration(130)
        self._hover_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._hover_anim.valueChanged.connect(self._set_hover)

    def _set_hover(self, value) -> None:
        self._hover = float(value)
        self.update()

    def _animate_hover(self, target: float) -> None:
        anim = self._hover_anim
        anim.stop()
        anim.setStartValue(float(self._hover))
        anim.setEndValue(float(target))
        anim.start()

    def enterEvent(self, event) -> None:
        if self.isEnabled():
            self._animate_hover(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._animate_hover(0.0)
        super().leaveEvent(event)

    # ---- geometry --------------------------------------------------------

    def _span(self) -> float:
        return max(1.0, float(self.width()) - _MARGIN * 2.0)

    def _fraction(self) -> float:
        low = self.minimum()
        high = self.maximum()
        span = high - low
        if span <= 0:
            return 0.0
        if low > 0 and high > low:
            # Logarithmic travel keeps low zoom values easy to reach while
            # still spanning the full range up to 1000 %.
            import math

            ratio = max(low, min(high, self.value())) / low
            return math.log(ratio) / math.log(high / low)
        return (self.value() - low) / span

    def _handle_center(self) -> QPointF:
        return QPointF(
            _MARGIN + self._fraction() * self._span(),
            self.height() / 2.0,
        )

    def _value_at(self, x: float) -> int:
        fraction = (float(x) - _MARGIN) / self._span()
        fraction = min(1.0, max(0.0, fraction))
        low = self.minimum()
        high = self.maximum()
        span = high - low
        if low > 0 and high > low:
            import math

            return int(round(low * (high / low) ** fraction))
        return int(round(low + fraction * span))

    # ---- painting --------------------------------------------------------

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if not self.isEnabled():
            painter.setOpacity(0.4)
        centre_y = self.height() / 2.0
        track = QColor(_TRACK)
        if self._hover > 0.0:
            track = _mix(track, _TRACK_HOVER, self._hover)
        radius = _TRACK_HEIGHT / 2.0
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(track)
        painter.drawRoundedRect(
            QRectF(_MARGIN, centre_y - radius, self._span(), _TRACK_HEIGHT),
            radius,
            radius,
        )
        centre = self._handle_center()
        filled = centre.x() - _MARGIN
        if filled > 0.5:
            painter.setBrush(_FILL)
            painter.drawRoundedRect(
                QRectF(_MARGIN, centre_y - radius, filled, _TRACK_HEIGHT),
                radius,
                radius,
            )
        handle_radius = _HANDLE_RADIUS * (1.0 + (_HANDLE_GROW - 1.0) * self._hover)
        painter.setBrush(_HANDLE)
        painter.drawEllipse(centre, handle_radius, handle_radius)

    # ---- interaction -----------------------------------------------------

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton or not self.isEnabled():
            super().mousePressEvent(event)
            return
        self.setSliderDown(True)
        self.setValue(self._value_at(event.position().x()))
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self.isSliderDown():
            self.setValue(self._value_at(event.position().x()))
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.isSliderDown():
            self.setValue(self._value_at(event.position().x()))
            self.setSliderDown(False)
            self.sliderReleased.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)


def _mix(a: QColor, b: QColor, t: float) -> QColor:
    t = min(1.0, max(0.0, t))
    return QColor(
        round(a.red() + (b.red() - a.red()) * t),
        round(a.green() + (b.green() - a.green()) * t),
        round(a.blue() + (b.blue() - a.blue()) * t),
    )


class ZoomStepButton(QToolButton):
    """Zoom +/- button with the same fade hover fill as the bar icons."""

    _FILL = QColor(255, 255, 255, 18)
    _PRESSED = QColor(111, 152, 255, 72)
    _IN_MS = 140
    _OUT_MS = 170

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("zoomStepButton")
        self._hover = 0.0
        self._hover_anim = QVariantAnimation(self)
        self._hover_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._hover_anim.valueChanged.connect(self._on_hover_value)

    def _on_hover_value(self, value) -> None:
        self._hover = float(value)
        self.update()

    def _animate_hover(self, target: float, duration: int) -> None:
        anim = self._hover_anim
        anim.stop()
        anim.setDuration(duration)
        anim.setStartValue(float(self._hover))
        anim.setEndValue(float(target))
        anim.start()

    def enterEvent(self, event) -> None:
        if self.isEnabled():
            self._animate_hover(1.0, self._IN_MS)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._animate_hover(0.0, self._OUT_MS)
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        if self.isDown() or self._hover > 0.001:
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(Qt.PenStyle.NoPen)
            if self.isDown():
                painter.setBrush(self._PRESSED)
            else:
                fill = QColor(self._FILL)
                fill.setAlpha(
                    max(0, min(255, round(self._FILL.alpha() * self._hover)))
                )
                painter.setBrush(fill)
            painter.drawRoundedRect(
                QRectF(0.0, 0.0, float(self.width()), float(self.height())),
                10.0,
                10.0,
            )
            painter.end()
        super().paintEvent(event)


class ZoomControl(QWidget):
    """A small minus / percentage / slider / plus control."""

    value_requested = Signal(int)
    # A single step for the initial press; holding the button hands the
    # continuous zoom to the window until the button is released.
    step_requested = Signal(int)
    hold_started = Signal(int)
    hold_ended = Signal()
    slider_released = Signal()

    _MAX_PERCENT = 1000
    _REPEAT_DELAY_MS = 200
    _REPEAT_INTERVAL_MS = 85

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("zoomControl")
        self.setFixedHeight(28)
        self._hold_slider_sync = False
        self._fit_value = 1
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 0, 4, 0)
        layout.setSpacing(3)

        self.minus_button = ZoomStepButton(self)
        self.minus_button.setText("−")
        self.minus_button.setFixedSize(20, 22)
        layout.addWidget(self.minus_button)

        self.value_label = QLabel("0%", self)
        self.value_label.setObjectName("zoomValueLabel")
        self.value_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.value_label.setFixedWidth(44)
        layout.addWidget(self.value_label)

        self.slider = ZoomSlider(self)
        self.slider.setRange(0, self._MAX_PERCENT)
        self.slider.setSingleStep(1)
        self.slider.setPageStep(10)
        self.slider.setTracking(True)
        self.slider.setFixedWidth(96)
        self.slider.valueChanged.connect(self._value_changed)
        self.slider.sliderReleased.connect(self.slider_released.emit)
        layout.addWidget(self.slider)

        self.plus_button = ZoomStepButton(self)
        self.plus_button.setText("+")
        self.plus_button.setFixedSize(20, 22)
        layout.addWidget(self.plus_button)

        # Press: one step now; after a short delay the button becomes a
        # continuous zoom rocker until it is released.
        self._hold_direction = 0
        self._holding = False
        self._hold_delay = QTimer(self)
        self._hold_delay.setSingleShot(True)
        self._hold_delay.setInterval(self._REPEAT_DELAY_MS)
        self._hold_delay.timeout.connect(self._begin_hold)
        self.minus_button.pressed.connect(lambda: self._begin_step(-1))
        self.plus_button.pressed.connect(lambda: self._begin_step(1))
        for button in (self.minus_button, self.plus_button):
            button.released.connect(self._end_step)

    def _begin_step(self, direction: int) -> None:
        if not self.isEnabled():
            return
        self._hold_direction = direction
        self._holding = False
        self.step_requested.emit(direction)
        self._hold_delay.start()

    def _begin_hold(self) -> None:
        if self._hold_direction and not self._holding and self.isEnabled():
            self._holding = True
            self.hold_started.emit(self._hold_direction)

    def _end_step(self) -> None:
        self._hold_delay.stop()
        if self._holding:
            self._holding = False
            self.hold_ended.emit()
        self._hold_direction = 0

    def value(self) -> int:
        return self.slider.value()

    def set_fit_value(self, value: int) -> None:
        """Map the track's left edge to the current fit-to-window scale."""
        if self.slider.isSliderDown():
            return
        value = max(1, min(self._MAX_PERCENT, int(value)))
        if value == self._fit_value:
            return
        self._fit_value = value
        self.slider.blockSignals(True)
        self.slider.setRange(value, self._MAX_PERCENT)
        self.slider.blockSignals(False)
        self._sync_label()

    def set_value(self, value: float, *, fit: bool = False) -> None:
        # During a pointer drag the handle belongs to the pointer. Do not let
        # an older in-flight animation frame move it backwards.
        if self.slider.isSliderDown() or self._hold_slider_sync:
            return
        value = max(0, min(self._MAX_PERCENT, round(float(value))))
        self.slider.blockSignals(True)
        self.slider.setValue(self._fit_value if fit else max(self._fit_value, value))
        self.slider.blockSignals(False)
        self._sync_label(fit=fit)

    def _sync_label(self, *, fit: bool = False) -> None:
        displayed = self.slider.value()
        self.value_label.setText(
            "0%" if fit or displayed == self._fit_value else f"{displayed}%"
        )

    def set_blank(self) -> None:
        self.value_label.setText("—")

    def hold_slider_until_animation_finishes(self) -> None:
        self._hold_slider_sync = True

    def release_slider_sync(self) -> None:
        self._hold_slider_sync = False

    def _value_changed(self, value: int) -> None:
        at_fit = value <= self._fit_value
        self.value_label.setText("0%" if at_fit else f"{value}%")
        self.value_requested.emit(0 if at_fit else value)
