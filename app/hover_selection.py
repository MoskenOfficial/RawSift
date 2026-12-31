"""Animated hover feedback shared by the toolbar-style buttons.

Two flavours, with the same timing (140 ms fade in, 170 ms fade out,
OutCubic):

``HoverSelection``
    One rounded selection box per container. It fades in under the hovered
    button, glides between neighbouring buttons as the pointer crosses the
    group, and fades out when the pointer leaves. The buttons themselves
    keep a transparent background (the ``groupHover`` QSS property), so the
    selection is the only hover fill.

``HoverFadeButton``
    For buttons that own their surface (a painted background instead of a
    transparent one). The button animates its own background colour between
    its rest and hover colours, including the fade back on leave.
"""

from __future__ import annotations

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QObject,
    QPoint,
    QRectF,
    Qt,
    QTimer,
    QVariantAnimation,
)
from PySide6.QtGui import QColor, QPainter, QPainterPath
from PySide6.QtWidgets import QPushButton, QWidget

_FILL = QColor(255, 255, 255, 18)
_RADIUS = 12.0
_IN_MS = 140
_MOVE_MS = 280
_OUT_MS = 170
_GRACE_MS = 60
_SCALE_FROM = 0.92


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _mix_color(a: QColor, b: QColor, t: float) -> QColor:
    return QColor(
        round(a.red() + (b.red() - a.red()) * t),
        round(a.green() + (b.green() - a.green()) * t),
        round(a.blue() + (b.blue() - a.blue()) * t),
        round(a.alpha() + (b.alpha() - a.alpha()) * t),
    )


class _HoverGlow(QWidget):
    """The shared hover selection: a rounded box painted under the buttons."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self._color = QColor(_FILL)
        self._presence = 0.0
        self._scale = 1.0
        # Active capsules are excluded from the hover glow so the stationary
        # pressed/open highlight never gets double-painted or dragged along.
        self._exclusion_rects: list[QRectF] = []
        self.hide()

    def paintEvent(self, event) -> None:
        if self._presence <= 0.001:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setOpacity(_clamp(self._presence, 0.0, 1.0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._color)
        rect = QRectF(self.rect())
        centre = rect.center()
        rect.setWidth(max(1.0, rect.width() * self._scale))
        rect.setHeight(max(1.0, rect.height() * self._scale))
        rect.moveCenter(centre)
        radius = _RADIUS * self._scale
        shape = QPainterPath()
        shape.addRoundedRect(rect, radius, radius)
        for raw_rect in self._exclusion_rects:
            exclusion = QPainterPath()
            exclusion_rect = QRectF(raw_rect)
            exclusion_rect.translate(-self.x(), -self.y())
            exclusion_radius = min(_RADIUS, exclusion_rect.height() / 2.0)
            exclusion.addRoundedRect(
                exclusion_rect, exclusion_radius, exclusion_radius
            )
            shape = shape.subtracted(exclusion)
        painter.drawPath(shape)


class HoverSelection(QObject):
    """The group hover box for one container of transparent-backed buttons."""

    def __init__(self, container: QWidget, fill=None) -> None:
        super().__init__(container)
        self._container = container
        self._glow = _HoverGlow(container)
        self._fill = QColor(_FILL) if fill is None else QColor(fill)
        self._glow._color = QColor(self._fill)
        self._glow.lower()
        self._buttons: set[QWidget] = set()
        self._move_animated = True
        self._magnetic_buttons: tuple[QWidget, ...] = ()
        self._target: QWidget | None = None
        self._capsule_group = None
        self._start = QRectF()
        self._end = QRectF()
        self._color_from = QColor(_FILL)
        self._color_to = QColor(_FILL)

        self._grace_timer = QTimer(self)
        self._grace_timer.setSingleShot(True)
        self._grace_timer.timeout.connect(self._grace_over)

        self._move_anim = QVariantAnimation(self)
        self._move_anim.setDuration(_MOVE_MS)
        self._move_anim.setStartValue(0.0)
        self._move_anim.setEndValue(1.0)
        self._move_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._move_anim.valueChanged.connect(self._on_move_value)
        self._move_anim.finished.connect(self._on_move_finished)

        self._presence_anim = QVariantAnimation(self)
        self._presence_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._presence_anim.valueChanged.connect(self._on_presence_value)
        self._presence_anim.finished.connect(self._on_presence_finished)

        container.installEventFilter(self)

    def install(self, button: QWidget) -> None:
        button.installEventFilter(self)
        self._buttons.add(button)
        # The QSS hover background steps aside; the group draws its own.
        button.setProperty("groupHover", True)
        button.style().unpolish(button)
        button.style().polish(button)

    def set_magnetic_buttons(self, buttons: tuple[QWidget, ...]) -> None:
        """Merge a hovered panel control into a neighboring active capsule."""
        self._magnetic_buttons = buttons

    def set_active_capsules(self, group) -> None:
        """Remember the active capsule painter to mask open buttons."""
        self._capsule_group = group

    def set_move_animated(self, animated: bool) -> None:
        """Disable the sliding transition between separate buttons."""
        self._move_animated = bool(animated)
        if not self._move_animated and self._target is not None:
            self._move_anim.stop()
            self._place(self._rect_of(self._target))

    def _active_run_rects(self) -> list[QRectF]:
        buttons = None
        if self._capsule_group is not None:
            buttons = getattr(self._capsule_group, "_buttons", None)
        if not buttons:
            buttons = self._magnetic_buttons
        rects: list[QRectF] = []
        run: list[QRectF] = []
        for button in buttons:
            if button.property("active") is True:
                run.append(self._rect_of(button))
            elif run:
                rect = run[0]
                for item in run[1:]:
                    rect = rect.united(item)
                rects.append(rect)
                run = []
        if run:
            rect = run[0]
            for item in run[1:]:
                rect = rect.united(item)
            rects.append(rect)
        return rects

    def _refresh_exclusions(self) -> None:
        self._glow._exclusion_rects = self._active_run_rects()
        self._glow.update()

    def reset(self) -> None:
        self._grace_timer.stop()
        self._move_anim.stop()
        self._presence_anim.stop()
        self._target = None
        self._glow._exclusion_rects = []
        self._glow.hide()

    # ---- events ----------------------------------------------------------

    def eventFilter(self, obj, event) -> bool:
        kind = event.type()
        if obj is self._container:
            if kind == QEvent.Type.Resize:
                self._refresh_exclusions()
                if self._target is not None and self._glow.isVisible():
                    # Relayout moves the buttons under the resting selection.
                    self._move_anim.stop()
                    self._place(self._rect_of(self._target))
            return False
        if obj not in self._buttons:
            return False
        if kind == QEvent.Type.Enter:
            if isinstance(obj, QWidget) and obj.isEnabled():
                # Keep the hover glow warmed even while the button is active:
                # the active capsule masks it, so toggling the active state
                # off reveals the identical fill without a blink.
                self._enter(obj)
        elif kind == QEvent.Type.Leave:
            self._leave(obj)
        elif kind == QEvent.Type.Hide:
            if obj is self._target:
                self._target = None
                self._fade_out()
        elif kind == QEvent.Type.EnabledChange:
            if not obj.isEnabled() and obj is self._target:
                self._target = None
                self._fade_out()
        elif kind == QEvent.Type.DynamicPropertyChange:
            self._refresh_exclusions()
            if (
                obj is self._target
                and obj.isEnabled()
                and obj.property("active") is not True
            ):
                self._enter(obj)
        return False

    # ---- animation -------------------------------------------------------

    def _rect_of(self, button: QWidget) -> QRectF:
        top_left = button.mapTo(self._container, QPoint(0, 0))
        return QRectF(
            float(top_left.x()),
            float(top_left.y()),
            float(button.width()),
            float(button.height()),
        )

    def _enter(self, button: QWidget) -> None:
        self._grace_timer.stop()
        self._refresh_exclusions()
        source = self._rect_of(button)
        target = QRectF(source)
        same = self._target is button
        self._target = button

        if not self._glow.isVisible():
            self._place(source)
            self._glow._presence = 0.0
            self._glow._scale = _SCALE_FROM
            self._glow._color = QColor(self._fill)
            self._glow.show()
            self._ramp(1.0, _IN_MS)
            return

        if same and self._glow.geometry() == target.toRect():
            if self._glow._presence < 0.999:
                self._ramp(1.0, _IN_MS)
            return

        if not self._move_animated:
            self._move_anim.stop()
            self._place(target)
            self._color_from = QColor(self._fill)
            self._color_to = QColor(self._fill)
            self._glow._color = QColor(self._fill)
            if self._glow._presence < 0.999:
                self._ramp(1.0, _IN_MS)
            else:
                self._glow.update()
            return

        self._start = QRectF(self._glow.geometry())
        self._end = target
        self._color_from = QColor(self._glow._color)
        self._color_to = QColor(self._fill)
        self._move_anim.stop()
        self._move_anim.start()
        if self._glow._presence < 0.999:
            self._ramp(1.0, _IN_MS)

    def _leave(self, button: QWidget) -> None:
        if self._target is not button:
            return
        # A short grace lets the box glide straight to a neighbouring button
        # instead of blinking out between two icons.
        self._target = None
        self._grace_timer.start(_GRACE_MS)

    def _grace_over(self) -> None:
        if self._target is not None:
            return
        self._fade_out()

    def _fade_out(self) -> None:
        self._grace_timer.stop()
        self._move_anim.stop()
        if not self._glow.isVisible():
            return
        self._ramp(0.0, _OUT_MS)

    def _place(self, rect: QRectF) -> None:
        self._glow.setGeometry(
            round(rect.x()),
            round(rect.y()),
            max(1, round(rect.width())),
            max(1, round(rect.height())),
        )

    def _ramp(self, target: float, duration: int) -> None:
        anim = self._presence_anim
        anim.stop()
        anim.setDuration(duration)
        anim.setStartValue(float(self._glow._presence))
        anim.setEndValue(float(target))
        anim.start()

    def _on_presence_value(self, value) -> None:
        v = float(value)
        self._glow._presence = v
        self._glow._scale = _SCALE_FROM + (1.0 - _SCALE_FROM) * v
        self._glow.update()

    def _on_presence_finished(self) -> None:
        if self._target is None:
            self._glow.hide()
            self._glow._exclusion_rects = []

    def _on_move_value(self, value) -> None:
        t = float(value)
        s, e = self._start, self._end
        self._place(
            QRectF(
                s.x() + (e.x() - s.x()) * t,
                s.y() + (e.y() - s.y()) * t,
                s.width() + (e.width() - s.width()) * t,
                s.height() + (e.height() - s.height()) * t,
            )
        )
        self._glow._color = _mix_color(self._color_from, self._color_to, t)
        self._glow.update()

    def _on_move_finished(self) -> None:
        if self._target is None:
            return
        self._place(self._end)


class HoverFadeButton(QPushButton):
    """A button that fades its own background to the hover colour and back."""

    def __init__(
        self,
        *args,
        base=None,
        hover=None,
        radius: float = 12.0,
        pressed=None,
        disabled=None,
        **kwargs,
    ) -> None:
        super().__init__(*args, **kwargs)
        self._base = QColor(base) if base is not None else None
        self._hover = QColor(hover) if hover is not None else None
        self._radius = float(radius)
        self._pressed = QColor(pressed) if pressed is not None else None
        self._disabled = QColor(disabled) if disabled is not None else None
        self._hover_progress = 0.0

        self._hover_anim = QVariantAnimation(self)
        self._hover_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._hover_anim.valueChanged.connect(self._on_hover_value)

        # The QSS background steps aside; the button paints it itself.
        self.setProperty("glowFade", True)
        self.style().unpolish(self)
        self.style().polish(self)

    # ---- interaction -----------------------------------------------------

    def enterEvent(self, event) -> None:
        if self.isEnabled():
            self._animate_hover(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._animate_hover(0.0)
        super().leaveEvent(event)

    def _animate_hover(self, target: float) -> None:
        anim = self._hover_anim
        anim.stop()
        anim.setDuration(_IN_MS if target > self._hover_progress else _OUT_MS)
        anim.setStartValue(float(self._hover_progress))
        anim.setEndValue(float(target))
        anim.start()

    def _on_hover_value(self, value) -> None:
        self._hover_progress = float(value)
        self.update()

    # ---- painting --------------------------------------------------------

    def _fill_color(self) -> QColor | None:
        if not self.isEnabled():
            return self._disabled
        if self._pressed is not None and self.isDown():
            return self._pressed
        if self._hover is None:
            return self._base
        if self._base is None:
            color = QColor(self._hover)
            color.setAlphaF(_clamp(self._hover_progress, 0.0, 1.0))
            return color
        return _mix_color(self._base, self._hover, self._hover_progress)

    def paintEvent(self, event) -> None:
        color = self._fill_color()
        if color is not None:
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            rect = QRectF(self.rect())
            painter.drawRoundedRect(rect, self._radius, self._radius)
            painter.end()
        super().paintEvent(event)
