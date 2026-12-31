"""Animated favorite control with a compact five-point star glyph."""

from __future__ import annotations

import math

from PySide6.QtCore import QEasingCurve, Qt, QVariantAnimation
from PySide6.QtGui import (
    QColor,
    QPainter,
    QPainterPath,
    QPen,
    QTransform,
)
from PySide6.QtWidgets import QPushButton

def _star_path() -> QPainterPath:
    path = QPainterPath()
    points = []
    for index in range(10):
        angle = -math.pi / 2 + index * math.pi / 5
        radius = 9.2 if index % 2 == 0 else 4.1
        points.append((12 + math.cos(angle) * radius, 12 + math.sin(angle) * radius))
    path.moveTo(*points[0])
    for point in points[1:]:
        path.lineTo(*point)
    path.closeSubpath()
    return path


_STAR = _star_path()
_STAR_INK = _STAR.boundingRect()

_IDLE_COLOR = QColor("#C3C9D4")
_LIKED_COLOR = QColor("#F5A623")
_DISABLED_COLOR = QColor("#565D6B")

_GLYPH = 16.0
_STROKE = 1.5 * _GLYPH / 24.0  # the component's --ph-stroke
_RUN_MS = 560
_FLIP_AT = 0.4
_DOT = 0.3
_OVERSHOOT = 1.4
_PRSESS_MS = 160
_TINT_MS = 160
_PRESSED_SCALE = 0.97
_HOVER_MIX = 0.45


def _blend(a: QColor, b: QColor, t: float) -> QColor:
    return QColor(
        round(a.red() + (b.red() - a.red()) * t),
        round(a.green() + (b.green() - a.green()) * t),
        round(a.blue() + (b.blue() - a.blue()) * t),
    )


def _back(k: float, overshoot: float) -> float:
    u = k - 1.0
    return 1.0 + (overshoot + 1.0) * u ** 3 + overshoot * u ** 2


def _swell(t: float, overshoot: float) -> float:
    """The component's swellOf(): grow into the flip, rebound past rest."""
    if t <= 0.0:
        return 0.0
    if t < _FLIP_AT:
        return 1.0 - (1.0 - t / _FLIP_AT) ** 3
    return 1.0 - _back((t - _FLIP_AT) / (1.0 - _FLIP_AT), overshoot)


class PulseFavoriteButton(QPushButton):
    """Star that pulses through a like flip when toggled by the mouse."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("ghostIconButton")
        self.setFixedSize(32, 32)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

        self._liked = False
        self._logical = False
        self._hover = 0.0
        self._swell = 0.0
        self._run_t = 0.0
        self._flipped = False
        self._press_scale = 1.0
        self._pointer_click = False
        self._availability = 1.0

        self._hover_anim: QVariantAnimation | None = None
        self._press_anim: QVariantAnimation | None = None
        self._run_anim: QVariantAnimation | None = None

        # Connected before the owner's slot, so the run is under way while the
        # owner toggles its state; `set_liked` then lands silently in the run.
        self.clicked.connect(self._on_clicked)

    # ---- state -----------------------------------------------------------

    def set_liked(self, liked: bool) -> None:
        """External state; changes land without a run, as in the component."""
        self._logical = bool(liked)
        if self._run_anim is not None:
            return
        if self._logical != self._liked:
            self._liked = self._logical
            self.update()

    def is_liked(self) -> bool:
        return self._liked

    def set_availability_progress(self, progress: float) -> None:
        """Blend the star from its disabled ink to its normal ink."""
        self._availability = max(0.0, min(1.0, float(progress)))
        self.update()

    # ---- interaction -----------------------------------------------------

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.isEnabled():
            if self._run_anim is not None:
                # One pulse at a time: presses landing inside the 560 ms run
                # are dropped so rapid clicking cannot pile toggles onto the
                # animation and break its flip.
                event.accept()
                return
            self._pointer_click = True
            self._animate_press(_PRESSED_SCALE)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._animate_press(1.0)
        super().mouseReleaseEvent(event)
        self._pointer_click = False

    def _on_clicked(self) -> None:
        if not self._pointer_click:
            # Keyboard activation lands instantly, like the component's
            # click without a pointer run.
            return
        if self._run_anim is not None:
            return
        self._start_run()

    def leaveEvent(self, event) -> None:
        self._animate_press(1.0)
        self._animate_hover(0.0)
        super().leaveEvent(event)

    def enterEvent(self, event) -> None:
        if self.isEnabled() and not self._liked and self._run_anim is None:
            self._animate_hover(1.0)
        super().enterEvent(event)

    # ---- animations ------------------------------------------------------

    def _animate_hover(self, target: float) -> None:
        if self._hover_anim is not None:
            self._hover_anim.stop()
        anim = QVariantAnimation(self)
        anim.setDuration(_TINT_MS)
        anim.setStartValue(float(self._hover))
        anim.setEndValue(target)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.valueChanged.connect(self._on_hover_value)
        anim.finished.connect(lambda: setattr(self, "_hover_anim", None))
        self._hover_anim = anim
        anim.start()

    def _on_hover_value(self, value) -> None:
        self._hover = float(value)
        self.update()

    def _animate_press(self, target: float) -> None:
        if self._press_anim is not None:
            self._press_anim.stop()
        anim = QVariantAnimation(self)
        anim.setDuration(_PRSESS_MS)
        anim.setStartValue(float(self._press_scale))
        anim.setEndValue(target)
        anim.setEasingCurve(QEasingCurve.Type.OutQuint)
        anim.valueChanged.connect(self._on_press_value)
        anim.finished.connect(lambda: setattr(self, "_press_anim", None))
        self._press_anim = anim
        anim.start()

    def _on_press_value(self, value) -> None:
        self._press_scale = float(value)
        self.update()

    def _start_run(self) -> None:
        self._flipped = False
        self._run_t = 0.0
        self._swell = 0.0
        anim = QVariantAnimation(self)
        anim.setDuration(_RUN_MS)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.Type.Linear)
        anim.valueChanged.connect(self._on_run_value)
        anim.finished.connect(self._on_run_done)
        self._run_anim = anim
        anim.start()

    def _on_run_value(self, value) -> None:
        self._run_t = float(value)
        self._swell = _swell(self._run_t, _OVERSHOOT)
        if not self._flipped and self._run_t >= _FLIP_AT:
            self._flipped = True
            self._liked = self._logical
        self.update()

    def _on_run_done(self) -> None:
        if self._run_anim is not None:
            self._run_anim.deleteLater()
            self._run_anim = None
        self._swell = 0.0
        if self._liked != self._logical:
            self._liked = self._logical
        if self.underMouse() and not self._liked:
            self._animate_hover(1.0)
        self.update()

    # ---- painting --------------------------------------------------------

    def paintEvent(self, event) -> None:
        # Let the QSS style draw the button shell (the existing hover box).
        super().paintEvent(event)

        if self._liked:
            color = _LIKED_COLOR
        else:
            color = _blend(_IDLE_COLOR, _LIKED_COLOR, _HOVER_MIX * self._hover)
        color = _blend(_DISABLED_COLOR, color, self._availability)

        scale = (_GLYPH / 24.0) * (1.0 - (1.0 - _DOT) * self._swell) * self._press_scale
        transform = QTransform()
        transform.translate(self.width() / 2.0, self.height() / 2.0)
        transform.scale(scale, scale)
        transform.translate(-_STAR_INK.center().x(), -_STAR_INK.center().y())
        path = transform.map(_STAR)

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(color, _STROKE)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(color if self._liked else Qt.BrushStyle.NoBrush)
        painter.drawPath(path)
        painter.end()
