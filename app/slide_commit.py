"""Slide-to-confirm control and the delete confirmation dialog.

Ported from React Bits' SlideCommit: a dark pill with a light capsule handle
that the user drags to the far end. Short of the end the handle springs home;
at the end the capsule unfurls into a green done pill with a tick and the
done label, then the dialog confirms. The delete dialog it powers shows the
question text and the slider underneath, with no icon and no Yes/No buttons.
"""

from __future__ import annotations

import sys
import time

from PySide6.QtCore import (
    QEasingCurve,
    QRectF,
    Qt,
    QTimer,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from app.window_shell import HomeTitleBar, window_surface_path

_PAD = 4.0
_SWELL = 1.0
_DIP = 0.026
_DONE_MS = 240
_HOLD_MS = 420
_CONFIRM_MS = _DONE_MS + _HOLD_MS

_TRACK = QColor("#262626")
_INK = QColor("#F5F5F5")
_ON_INK = QColor("#111111")
_OK = QColor("#22C55E")
_ON_OK = QColor("#111111")

# Spring constants from the component (speed 50 → stiffness 580, mass 0.9,
# damping at 62% of critical for a return bounce of 0.38).
_SPRING_K = 644.4   # stiffness / mass
_SPRING_C = 48.0    # damping / mass; near-critical to keep the handle settled


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


class SlideCommit(QWidget):
    """Drag the capsule to the end to commit; release early and it springs back."""

    confirmed = Signal()

    def __init__(
        self,
        label: str = "滑动确认删除",
        done_label: str = "已删除",
        width: int = 280,
        height: int = 56,
        radius: int = 28,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._label = label
        self._done_label = done_label
        self._radius = min(float(radius), height / 2.0)
        self._grip = height - _PAD * 2
        self._inner = width - _PAD * 2
        self._travel = max(1.0, self._inner - self._grip)
        self.setFixedSize(width, height)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAccessibleName(label)

        self._x = 0.0
        self._velocity = 0.0
        self._spring_target = 0.0
        self._held = False
        self._grab: float | None = None
        self._moved = False
        self._phase = "idle"  # idle | done
        self._done_t = 0.0
        self._dip = 1.0
        self._hot = False
        self._swell_t = 0.0
        self._last_tick = 0.0

        font_px = int(_clamp(round(height * 0.25), 13, 17))
        self._font = QFont(self.font())
        self._font.setPixelSize(font_px)
        self._font.setWeight(QFont.Weight.Medium)
        self._done_font = QFont(self._font)
        self._done_font.setWeight(QFont.Weight.DemiBold)
        self._metrics = QFontMetricsF(self._font)

        self._spring_timer = QTimer(self)
        self._spring_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._spring_timer.setInterval(16)
        self._spring_timer.timeout.connect(self._on_spring_tick)

        self._swell_anim = QVariantAnimation(self)
        self._swell_anim.setDuration(140)
        self._swell_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._swell_anim.valueChanged.connect(self._on_swell_value)

        self._done_anim = QVariantAnimation(self)
        self._done_anim.setDuration(_DONE_MS)
        self._done_anim.setStartValue(0.0)
        self._done_anim.setEndValue(1.0)
        self._done_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._done_anim.valueChanged.connect(self._on_done_value)

        self._dip_anim = QVariantAnimation(self)
        self._dip_anim.setDuration(460)
        self._dip_anim.setStartValue(1.0)
        self._dip_anim.setKeyValueAt(0.62, 1.0 - _DIP)
        self._dip_anim.setEndValue(1.0)
        self._dip_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._dip_anim.valueChanged.connect(self._on_dip_value)

        self._confirm_timer = QTimer(self)
        self._confirm_timer.setSingleShot(True)
        self._confirm_timer.timeout.connect(self.confirmed.emit)

    # ---- interaction -----------------------------------------------------

    def mousePressEvent(self, event) -> None:
        if self._phase != "idle" or event.button() != Qt.MouseButton.LeftButton:
            return
        self._spring_timer.stop()
        self._velocity = 0.0
        self._grab = event.position().x() - self._x
        self._held = True
        self._moved = False
        self.setCursor(Qt.CursorShape.ClosedHandCursor)
        self._update_hot(False)
        self.update()

    def mouseMoveEvent(self, event) -> None:
        if not self._held:
            return
        at = event.position().x()
        grab = self._grab if self._grab is not None else at - self._x
        next_x = _clamp(at - grab, 0.0, self._travel)
        if abs(next_x - self._x) > 0.5:
            self._moved = True
        self._x = next_x
        self.update()

    def mouseReleaseEvent(self, event) -> None:
        if not self._held:
            return
        self._held = False
        self._grab = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        if self._x >= self._travel - 1e-6:
            self._commit()
        elif self._moved:
            self._start_spring(0.0)
        self.update()

    def is_done(self) -> bool:
        return self._phase == "done"

    def enterEvent(self, event) -> None:
        self._update_hot(True)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._update_hot(False)
        super().leaveEvent(event)

    # ---- animations ------------------------------------------------------

    def _update_hot(self, hot: bool) -> None:
        if hot == self._hot:
            return
        self._hot = hot
        self._swell_anim.stop()
        self._swell_anim.setStartValue(float(self._swell_t))
        self._swell_anim.setEndValue(1.0 if hot else 0.0)
        self._swell_anim.start()

    def _on_swell_value(self, value) -> None:
        self._swell_t = float(value)
        self.update()

    def _start_spring(self, target: float) -> None:
        self._spring_target = target
        self._last_tick = time.monotonic()
        if not self._spring_timer.isActive():
            self._spring_timer.start()

    def _on_spring_tick(self) -> None:
        now = time.monotonic()
        dt = _clamp(now - self._last_tick, 0.004, 0.032)
        self._last_tick = now
        accel = (
            -_SPRING_K * (self._x - self._spring_target)
            - _SPRING_C * self._velocity
        )
        self._velocity += accel * dt
        self._x += self._velocity * dt
        if (
            abs(self._x - self._spring_target) < 0.3
            and abs(self._velocity) < 8.0
        ):
            self._x = self._spring_target
            self._velocity = 0.0
            self._spring_timer.stop()
        self.update()

    def _commit(self) -> None:
        if self._phase != "idle":
            return
        self._phase = "done"
        self._spring_timer.stop()
        self._x = self._travel
        self._velocity = 0.0
        self._done_anim.start()
        QTimer.singleShot(100, self._dip_anim.start)
        self._confirm_timer.start(_CONFIRM_MS)
        self.update()

    def _on_done_value(self, value) -> None:
        self._done_t = float(value)
        self.update()

    def _on_dip_value(self, value) -> None:
        self._dip = float(value)
        self.update()

    # ---- painting --------------------------------------------------------

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        width = float(self.width())
        height = float(self.height())
        if self._dip != 1.0:
            painter.translate(width / 2.0, height / 2.0)
            painter.scale(self._dip, self._dip)
            painter.translate(-width / 2.0, -height / 2.0)

        # This is the slider's required capsule, not a nested dialog card.
        track = QRectF(0.0, 0.0, width, height)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_TRACK)
        painter.drawRoundedRect(track, self._radius, self._radius)

        # The instruction sits on the track and is wiped by the capsule.
        say = 1.0 - _clamp(self._x / max(1.0, self._travel * 0.55), 0.0, 1.0)
        painter.setOpacity(say)
        painter.setFont(self._font)
        painter.setPen(QColor(245, 245, 245, 115))
        painter.drawText(
            QRectF(_PAD, 0.0, self._inner, height),
            Qt.AlignmentFlag.AlignCenter,
            self._label,
        )
        painter.setOpacity(1.0)

        # The capsule stretches from the left pad to the handle's right edge.
        edge = _clamp(self._x + self._grip, self._grip * 0.55, self._inner)
        capsule = QRectF(_PAD, _PAD, edge, height - _PAD * 2)
        swell = 1.0
        if self._phase == "idle" and not self._held and self._hot:
            swell = 1.0 + (_SWELL - 1.0) * self._swell_t
        if swell != 1.0:
            painter.save()
            painter.translate(capsule.center())
            painter.scale(swell, swell)
            painter.translate(-capsule.center())
        fill = _INK if self._done_t <= 0.0 else _blend(_INK, _OK, self._done_t)
        grip_radius = max(0.0, self._radius - _PAD)
        painter.setBrush(fill)
        painter.drawRoundedRect(capsule, grip_radius, grip_radius)
        if swell != 1.0:
            painter.restore()

        # Handle arrow: rides with the capsule's right end and fades out once
        # the drag is mostly done.
        arrow_alpha = _clamp(
            1.0 - (self._x - self._travel * 0.55) / (self._travel * 0.4),
            0.0,
            1.0,
        ) * (1.0 - self._done_t)
        if arrow_alpha > 0.0:
            self._paint_arrow(
                painter,
                _PAD + self._x + self._grip / 2.0,
                height / 2.0,
                self._grip * 0.30,
                _ON_INK,
                arrow_alpha,
            )

        if self._done_t > 0.0:
            self._paint_done(painter, width, height)

    def _paint_arrow(
        self,
        painter: QPainter,
        cx: float,
        cy: float,
        size: float,
        color: QColor,
        alpha: float,
    ) -> None:
        painter.save()
        painter.setOpacity(alpha)
        pen = QPen(color, max(1.6, size * 0.11))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        half = size * 0.5
        painter.drawLine(cx - half, cy, cx + half, cy)
        painter.drawLine(cx + half * 0.15, cy - half * 0.55, cx + half, cy)
        painter.drawLine(cx + half * 0.15, cy + half * 0.55, cx + half, cy)
        painter.restore()

    def _paint_done(self, painter: QPainter, width: float, height: float) -> None:
        painter.save()
        painter.setOpacity(self._done_t)
        tick_size = max(10.0, self._grip * 0.38)
        text = self._done_label
        metrics = QFontMetricsF(self._done_font)
        text_width = metrics.horizontalAdvance(text)
        gap = 8.0
        total = tick_size + gap + text_width
        left = width / 2.0 - total / 2.0
        centre_y = height / 2.0

        pen = QPen(_ON_OK, max(1.8, tick_size * 0.13))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        check = QPainterPath()
        cx = left + tick_size / 2.0
        check.moveTo(cx - tick_size * 0.26, centre_y + tick_size * 0.02)
        check.lineTo(cx - tick_size * 0.07, centre_y + tick_size * 0.22)
        check.lineTo(cx + tick_size * 0.28, centre_y - tick_size * 0.2)
        painter.drawPath(check)

        painter.setFont(self._done_font)
        painter.setPen(_ON_OK)
        painter.drawText(
            QRectF(left + tick_size + gap, 0.0, text_width, height),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            text,
        )
        painter.restore()


def _blend(a: QColor, b: QColor, t: float) -> QColor:
    return QColor(
        round(a.red() + (b.red() - a.red()) * t),
        round(a.green() + (b.green() - a.green()) * t),
        round(a.blue() + (b.blue() - a.blue()) * t),
    )


class DeleteConfirmDialog(QDialog):
    """Dark modal: question text above, slide-to-delete control below."""

    def __init__(self, file_name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("删除图像")
        self.setModal(True)
        self.setObjectName("deleteConfirmDialog")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setStyleSheet(
            """
            QDialog#deleteConfirmDialog {
                background: transparent;
                border: none;
            }
            QLabel#deleteConfirmText {
                color: #E9ECF2;
                font-size: 14px;
            }
            """
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.titlebar = HomeTitleBar(
            self, title="删除图像", buttons=("close",)
        )
        layout.addWidget(self.titlebar)

        content = QWidget(self)
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(24, 16, 24, 18)
        content_layout.setSpacing(14)

        text = QLabel(f"确定要将“{file_name}”移到回收站吗？")
        text.setObjectName("deleteConfirmText")
        text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        text.setWordWrap(True)
        content_layout.addWidget(text)

        self.commit_slider = SlideCommit(
            label="滑动确认删除",
            done_label="已删除",
            width=280,
            height=56,
            radius=28,
            parent=self,
        )
        self.commit_slider.confirmed.connect(self.accept)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.addStretch(1)
        row.addWidget(self.commit_slider)
        row.addStretch(1)
        content_layout.addLayout(row)
        layout.addWidget(content)

        self.setFixedWidth(360)
        self.adjustSize()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillPath(window_surface_path(self), QColor("#10141B"))
        painter.end()

    def reject(self) -> None:
        # Once the slider has committed, the dialog cannot be cancelled.
        if self.commit_slider.is_done():
            return
        super().reject()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        parent = self.parentWidget()
        if parent is not None:
            host = parent.window()
            frame = self.frameGeometry()
            frame.moveCenter(host.frameGeometry().center())
            self.move(frame.topLeft())
        self._apply_dark_title_bar()

    def _apply_dark_title_bar(self) -> None:
        if sys.platform != "win32":
            return
        try:
            import ctypes

            hwnd = int(self.winId())
            dwmapi = ctypes.windll.dwmapi
            enabled = ctypes.c_int(1)
            dwmapi.DwmSetWindowAttribute(
                hwnd, 20, ctypes.byref(enabled), ctypes.sizeof(enabled)
            )
            caption = ctypes.c_int(0x001B1410)  # COLORREF of #10141B
            text = ctypes.c_int(0x00F2ECE9)
            border = ctypes.c_int(0x0042352B)
            for attribute, value in ((35, caption), (36, text), (34, border)):
                dwmapi.DwmSetWindowAttribute(
                    hwnd, attribute, ctypes.byref(value), ctypes.sizeof(value)
                )
        except Exception:
            pass
