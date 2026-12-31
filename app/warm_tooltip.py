"""Warm shared tooltip for the toolbar, ported from React Bits' WarmTooltip.

One floating label serves every registered trigger in the group. A cold
hover waits 3 s before the label appears; once a label has been shown,
moving between triggers glides the same label (320 ms, OutCubic) while its
text cross-fades. The label hangs above the trigger, popping up from 0.94
scale through a short fade with a little rotated-square arrow pointing down
at the button. Native tooltips are swallowed for the registered triggers;
their ``toolTip()`` text is reused as the label content.
"""

from __future__ import annotations

import time

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QObject,
    QPoint,
    QPointF,
    QRectF,
    Qt,
    QTimer,
    QVariantAnimation,
)
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath
from PySide6.QtWidgets import QWidget

_DELAY_MS = 3000
_WARM_S = 0.0
_GRACE_MS = 80
_POP_MS = 160
_EXIT_MS = 128
_GLIDE_MS = 320
_MIX_MS = 140
_GAP = 8.0
_MARGIN = 8.0
_PAD_X = 10.0
_PAD_Y = 6.0
_RADIUS = 8.0
_SHADOW = 12
_SCALE_FROM = 0.94
_RISE = 4.0
_ARROW = 5.0

_SURFACE = QColor("#F5F5F5")
_INK = QColor("#18181B")


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


class _TooltipBubble(QWidget):
    """The shared label: light rounded box, arrow and text, painted by hand.

    A top-level tooltip window: the toolbar sits right under the window
    edge, so the label needs to hang above it even when that means resting
    over the title bar area.
    """

    def __init__(self, parent: QWidget) -> None:
        super().__init__(
            None,
            Qt.WindowType.ToolTip
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.hide()

        self._font = QFont(self.font())
        self._font.setPixelSize(12)
        self._font.setWeight(QFont.Weight.Medium)
        self._metrics = QFontMetricsF(self._font)

        self._arrow_x = 0.0
        self._presence = 0.0
        self._scale = 1.0
        self._rise = 0.0
        self._text = ""
        self._old_text = ""
        self._mix = 1.0

    def text_size(self, text: str) -> tuple[float, float]:
        width = self._metrics.horizontalAdvance(text) + _PAD_X * 2.0
        height = max(24.0, self._metrics.height() + _PAD_Y * 2.0)
        return width, height

    def paintEvent(self, event) -> None:
        if self._presence <= 0.001:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setOpacity(_clamp(self._presence, 0.0, 1.0))

        box = QRectF(
            _SHADOW,
            _SHADOW,
            self.width() - _SHADOW * 2,
            self.height() - _SHADOW * 2,
        )
        painter.save()
        origin = QPointF(box.left() + self._arrow_x, box.bottom())
        painter.translate(origin)
        painter.scale(self._scale, self._scale)
        painter.translate(-origin)
        painter.translate(0.0, self._rise)

        # Soft drop shadow.
        painter.setPen(Qt.PenStyle.NoPen)
        for grow, alpha, dy in ((10.0, 14, 5.0), (5.0, 20, 3.0), (1.5, 30, 2.0)):
            painter.setBrush(QColor(0, 0, 0, alpha))
            painter.drawRoundedRect(
                box.adjusted(-grow, -grow + dy, grow, grow + dy),
                _RADIUS + grow,
                _RADIUS + grow,
            )

        # Box, then the little rotated-square arrow on the bottom edge,
        # pointing down at the trigger below.
        painter.setBrush(_SURFACE)
        painter.drawRoundedRect(box, _RADIUS, _RADIUS)
        arrow = QPainterPath()
        cx = box.left() + self._arrow_x
        cy = box.bottom() - 1.0
        arrow.moveTo(cx, cy - _ARROW)
        arrow.lineTo(cx + _ARROW, cy)
        arrow.lineTo(cx, cy + _ARROW)
        arrow.lineTo(cx - _ARROW, cy)
        arrow.closeSubpath()
        painter.drawPath(arrow)

        painter.setFont(self._font)
        painter.setPen(_INK)
        text_rect = box.adjusted(_PAD_X, _PAD_Y, -_PAD_X, -_PAD_Y)
        if self._old_text and self._mix < 1.0:
            painter.setOpacity(_clamp(self._presence, 0.0, 1.0) * (1.0 - self._mix))
            painter.drawText(text_rect, Qt.AlignmentFlag.AlignCenter, self._old_text)
        painter.setOpacity(_clamp(self._presence, 0.0, 1.0) * self._mix)
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignCenter, self._text)
        painter.restore()


class WarmTooltips(QObject):
    """Group controller: delay, warm window, shared gliding label."""

    def __init__(self, window: QWidget) -> None:
        super().__init__(window)
        self._window = window
        window.installEventFilter(self)
        self._bubble = _TooltipBubble(window)
        self._buttons: set[QWidget] = set()
        self._current: QWidget | None = None
        self._armed: QWidget | None = None
        self._warm_until = 0.0
        self._closing = False

        self._delay_timer = QTimer(self)
        self._delay_timer.setSingleShot(True)
        self._delay_timer.timeout.connect(self._open_armed)
        self._grace_timer = QTimer(self)
        self._grace_timer.setSingleShot(True)
        self._grace_timer.timeout.connect(self._grace_over)

        self._presence_anim = QVariantAnimation(self)
        self._presence_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._presence_anim.valueChanged.connect(self._on_presence_value)
        self._presence_anim.finished.connect(self._on_presence_finished)

        self._glide_anim = QVariantAnimation(self)
        self._glide_anim.setDuration(_GLIDE_MS)
        self._glide_anim.setStartValue(0.0)
        self._glide_anim.setEndValue(1.0)
        self._glide_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._glide_anim.valueChanged.connect(self._on_glide_value)
        self._glide_start = (0.0, 0.0, 0.0, 0.0, 0.0)
        self._glide_target = (0.0, 0.0, 0.0, 0.0, 0.0)

        self._mix_anim = QVariantAnimation(self)
        self._mix_anim.setDuration(_MIX_MS)
        self._mix_anim.setStartValue(0.0)
        self._mix_anim.setEndValue(1.0)
        self._mix_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._mix_anim.valueChanged.connect(self._on_mix_value)

    # ---- registration ----------------------------------------------------

    def install(self, button: QWidget) -> None:
        button.installEventFilter(self)
        self._buttons.add(button)

    def reset(self) -> None:
        self._delay_timer.stop()
        self._grace_timer.stop()
        self._presence_anim.stop()
        self._glide_anim.stop()
        self._mix_anim.stop()
        self._current = None
        self._armed = None
        self._closing = False
        self._bubble.hide()

    # ---- events ----------------------------------------------------------

    def eventFilter(self, obj, event) -> bool:
        kind = event.type()
        if obj is self._window:
            if kind in (
                QEvent.Type.Hide,
                QEvent.Type.Move,
                QEvent.Type.WindowDeactivate,
            ):
                self._hide_now()
            return False
        if kind == QEvent.Type.ToolTip:
            # The native tooltip stays silent; this group draws its own.
            return True
        if kind == QEvent.Type.Enter:
            if obj in self._buttons and isinstance(obj, QWidget) and obj.isEnabled():
                self._on_enter(obj)
            return False
        if kind == QEvent.Type.Leave:
            if obj in self._buttons:
                self._on_leave(obj)
            return False
        if kind == QEvent.Type.MouseButtonPress:
            if obj is self._current and self._bubble.isVisible():
                self._grace_timer.start(_GRACE_MS)
            return False
        if kind == QEvent.Type.Hide:
            if obj is self._current:
                self._hide_now()
            return False
        if kind == QEvent.Type.EnabledChange:
            if obj in self._buttons and not obj.isEnabled() and obj is self._current:
                self._hide_now()
            return False
        return super().eventFilter(obj, event)

    def _on_enter(self, button: QWidget) -> None:
        if not button.toolTip().strip():
            return
        self._armed = button
        self._grace_timer.stop()
        if self._bubble.isVisible():
            self._present(button, glide=True)
            return
        if time.monotonic() < self._warm_until:
            self._present(button, glide=False, instant=True)
            return
        self._delay_timer.start(_DELAY_MS)

    def _on_leave(self, button: QWidget) -> None:
        if self._armed is button:
            self._armed = None
            self._delay_timer.stop()
        if self._current is button and self._bubble.isVisible():
            self._grace_timer.start(_GRACE_MS)

    def _open_armed(self) -> None:
        button = self._armed
        self._armed = None
        if button is not None and button.isVisible() and button.isEnabled():
            self._present(button, glide=False, instant=False)

    def _grace_over(self) -> None:
        if self._current is not None:
            self._begin_close()

    # ---- presentation ----------------------------------------------------

    def _text_of(self, button: QWidget) -> str:
        return button.toolTip().strip()

    def _target_of(self, button: QWidget) -> tuple[float, float, float, float, float]:
        text = self._text_of(button)
        width, height = self._bubble.text_size(text)
        pos = button.mapToGlobal(QPoint(0, 0))
        centre_x = pos.x() + button.width() / 2.0
        screen = button.screen() or self._window.screen()
        area = screen.availableGeometry()
        top = max(area.top() + _MARGIN, pos.y() - _GAP - height)
        x = _clamp(
            centre_x - width / 2.0,
            area.left() + _MARGIN,
            max(area.left() + _MARGIN, area.right() - _MARGIN - width),
        )
        arrow = _clamp(centre_x - x, 10.0, width - 10.0)
        return x, top, width, height, arrow

    def _present(self, button: QWidget, *, glide: bool, instant: bool = False) -> None:
        text = self._text_of(button)
        if not text:
            return
        self._delay_timer.stop()
        self._grace_timer.stop()
        target = self._target_of(button)
        bubble = self._bubble
        self._current = button
        self._closing = False

        if glide and bubble.isVisible():
            self._start_glide(target, text)
            if bubble._presence < 0.999:
                self._ramp_presence(1.0, _POP_MS // 2)
            bubble.raise_()
            return

        if bubble.isVisible():
            self._glide_anim.stop()
            self._mix_anim.stop()
        bubble._old_text = ""
        bubble._mix = 1.0
        bubble._text = text
        if instant:
            self._place(*target)
            bubble._presence = 1.0
            bubble._scale = 1.0
            bubble._rise = 0.0
            bubble.show()
            bubble.raise_()
            bubble.update()
            return
        self._place(*target)
        bubble._presence = 0.0
        bubble._scale = _SCALE_FROM
        bubble._rise = _RISE
        bubble.show()
        bubble.raise_()
        self._ramp_presence(1.0, _POP_MS)

    def _place(self, x: float, y: float, width: float, height: float, arrow: float) -> None:
        bubble = self._bubble
        bubble.setGeometry(
            round(x - _SHADOW),
            round(y - _SHADOW),
            round(width + _SHADOW * 2),
            round(height + _SHADOW * 2),
        )
        bubble._arrow_x = arrow

    def _start_glide(self, target, text: str) -> None:
        bubble = self._bubble
        box = QRectF(
            _SHADOW, _SHADOW, bubble.width() - _SHADOW * 2, bubble.height() - _SHADOW * 2
        )
        self._glide_start = (
            float(bubble.x() + _SHADOW),
            float(bubble.y() + _SHADOW),
            box.width(),
            box.height(),
            bubble._arrow_x,
        )
        self._glide_target = target
        bubble._old_text = bubble._text
        bubble._text = text
        bubble._mix = 0.0
        self._mix_anim.stop()
        self._mix_anim.start()
        self._glide_anim.stop()
        self._glide_anim.start()

    def _on_glide_value(self, value) -> None:
        t = float(value)
        sx, sy, sw, sh, sa = self._glide_start
        tx, ty, tw, th, ta = self._glide_target
        self._place(
            sx + (tx - sx) * t,
            sy + (ty - sy) * t,
            sw + (tw - sw) * t,
            sh + (th - sh) * t,
            sa + (ta - sa) * t,
        )
        self._bubble.update()

    def _on_mix_value(self, value) -> None:
        self._bubble._mix = float(value)
        self._bubble.update()

    # ---- presence --------------------------------------------------------

    def _ramp_presence(self, target: float, duration: int) -> None:
        anim = self._presence_anim
        anim.stop()
        anim.setDuration(duration)
        anim.setStartValue(float(self._bubble._presence))
        anim.setEndValue(float(target))
        anim.start()

    def _on_presence_value(self, value) -> None:
        v = float(value)
        self._bubble._presence = v
        self._bubble._scale = _SCALE_FROM + (1.0 - _SCALE_FROM) * v
        self._bubble._rise = _RISE * (1.0 - v)
        self._bubble.update()

    def _on_presence_finished(self) -> None:
        if not self._closing:
            return
        self._bubble._presence = 0.0
        self._bubble.hide()
        self._closing = False

    def _begin_close(self) -> None:
        if not self._bubble.isVisible():
            self._current = None
            return
        self._current = None
        self._closing = True
        self._warm_until = time.monotonic() + _WARM_S
        self._ramp_presence(0.0, _EXIT_MS)

    def _hide_now(self) -> None:
        self._delay_timer.stop()
        self._grace_timer.stop()
        self._presence_anim.stop()
        self._glide_anim.stop()
        self._mix_anim.stop()
        self._current = None
        self._armed = None
        self._closing = False
        self._bubble._presence = 0.0
        self._bubble.hide()
