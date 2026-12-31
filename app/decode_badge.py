"""Floating glass card that previews the RAW decode in the canvas corner.

The card hangs in the top-right of the image canvas, below the photo in
visual hierarchy. Its upper part shows the image itself at its original
aspect ratio (no nested frame around it); the status line sits underneath.
A mosaic-refine scanline loops over the half-resolution RAW render at a
constant speed for as long as decoding takes. When the full decode lands,
one final sweep at the same speed reveals the decoded picture from top to
bottom, the card reports 「就绪」 and fades away.
"""

from __future__ import annotations

import math
import time

from PySide6.QtCore import (
    QEasingCurve,
    QPointF,
    QRectF,
    Qt,
    QTimer,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import QWidget

_LABEL = "RAW 解码中"
_DONE_LABEL = "就绪"
_TEXT_INK = QColor("#E9ECF2")
_SPINNER_INK = QColor(232, 235, 241, 205)

# Card layout: the image sits directly on the glass card, the status line
# (spinner + label) is centred underneath it.
_VIEW_W = 112.0
_VIEW_H = 75.0
_VIEW_RADIUS = 5.0
_LEVELS = (32, 22, 15, 10, 7, 5, 3, 2, 1)
_EDGE = 12.0          # scanline blend band (logical pixels)
_STRIPS = 10
_STAGE_SECONDS = 0.35  # one scanline pass over the full height
_DWELL_MS = 260

_SHADOW_PAD = 14
_CARD_MARGIN = 16
_PAD = 12.0
_STATUS_GAP = 9.0
_STATUS_H = 16.0
_BOTTOM_PAD = 10.0
_MARK = 13.0
_MARK_GAP = 6.0
_CARD_RADIUS = 12.0

_FADE_IN_MS = 140
_FADE_OUT_MS = 200
_SWEEP_PERIOD = 2.2


def _downscale_source(source, target_w: int, target_h: int):
    """Downscale a QImage/QPixmap to the target size, cheaply but cleanly.

    A direct smooth scale from a full-resolution frame costs tens of
    milliseconds and shows up as a hitch; stepping down with a fast scale
    first keeps the work small while the final smooth pass removes the
    nearest-neighbour noise.
    """
    target_w = max(1, target_w)
    target_h = max(1, target_h)
    if source.width() <= target_w * 4 and source.height() <= target_h * 4:
        return source.scaled(
            target_w,
            target_h,
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
    mid = source.scaled(
        target_w * 4,
        target_h * 4,
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.FastTransformation,
    )
    return mid.scaled(
        target_w,
        target_h,
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )


class DecodeBadge(QWidget):
    """Glass card: RAW scan image + spinner + status line underneath."""

    ready = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("decodeBadge")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        self._font = QFont(self.font())
        self._font.setPixelSize(12)
        self._font.setWeight(QFont.Weight.DemiBold)
        metrics = QFontMetricsF(self._font)
        self._text_column = max(
            metrics.horizontalAdvance(_LABEL),
            metrics.horizontalAdvance(_DONE_LABEL),
        )
        card_width = _VIEW_W + _PAD * 2
        card_height = _PAD + _VIEW_H + _STATUS_GAP + _STATUS_H + _BOTTOM_PAD
        self._card = QRectF(_SHADOW_PAD, _SHADOW_PAD, card_width, card_height)
        self._view = QRectF(
            self._card.left() + _PAD,
            self._card.top() + _PAD,
            _VIEW_W,
            _VIEW_H,
        )
        self._status = QRectF(
            self._card.left() + _PAD,
            self._view.bottom() + _STATUS_GAP,
            _VIEW_W,
            _STATUS_H,
        )
        self.setFixedSize(
            int(card_width + _SHADOW_PAD * 2),
            int(card_height + _SHADOW_PAD * 2 + 4),
        )

        self._phase = "idle"  # idle | working | sweeping | ready
        self._closing = False
        self._opacity = 0.0
        self._progress = 0.0
        self._freeze = 0.0
        self._sweep = 0.0
        self._started = 0.0
        self._last_tick = 0.0

        self._seed = QImage()
        self._base = QImage()  # seed downscaled once; source for every level
        self._media = QRectF()  # contained image rect (original aspect ratio)
        self._levels: list[QImage | None] = []
        self._final_mini = QPixmap()

        self._fade: QVariantAnimation | None = None
        self._sweep_anim: QVariantAnimation | None = None
        self._dwell_timer: QTimer | None = None

        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._on_tick)
        self.hide()

    # ---- lifecycle -------------------------------------------------------

    def is_running(self) -> bool:
        return (
            self.isVisible()
            and not self._closing
            and self._phase in ("working", "sweeping", "ready")
        )

    def show_badge(self) -> None:
        """Show the card and (re)start the working stage."""
        self.anchor()
        self._stop_motion()
        self._closing = False
        self._phase = "working"
        self._progress = 0.0
        self._freeze = 0.0
        self._sweep = 0.0
        self._seed = QImage()
        self._base = QImage()
        self._media = QRectF()
        self._levels = []
        self._final_mini = QPixmap()
        self._started = time.monotonic()
        self._last_tick = 0.0
        self.show()
        self.raise_()
        self._timer.start()
        self._animate_opacity(1.0, _FADE_IN_MS)

    def set_seed(self, image: QImage) -> None:
        """Feed the half-resolution RAW render used by the mini scan."""
        if not self.is_running() or self._phase != "working" or image.isNull():
            return
        if (
            not self._seed.isNull()
            and image.width() * image.height()
            <= self._seed.width() * self._seed.height()
        ):
            return
        self._seed = image
        self._build_levels()
        self.update()

    def complete(self, final: QPixmap | QImage) -> None:
        """Full decode landed: sweep the decoded picture in from the top."""
        if (
            not self.isVisible()
            or self._closing
            or self._phase in ("sweeping", "ready", "idle")
        ):
            return
        if isinstance(final, QImage):
            final = QPixmap.fromImage(final)
        if self._seed.isNull() or not self._levels:
            self._media = self._fit_media(final.width(), final.height())
            self._levels = []
        self._final_mini = self._make_final_mini(final)
        self._freeze = self._progress
        self._phase = "sweeping"
        self._sweep = 0.0

        # Same scanline speed as the working passes: one full-height pass
        # takes _STAGE_SECONDS.
        height = max(1.0, self._media.height())
        duration = int(round(_STAGE_SECONDS * (height + _EDGE) / height * 1000.0))
        duration = max(280, min(600, duration))
        anim = QVariantAnimation(self)
        anim.setDuration(duration)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.Type.Linear)
        anim.valueChanged.connect(self._on_sweep_value)
        anim.finished.connect(self._on_sweep_done)
        self._sweep_anim = anim
        anim.start()
        if not self._timer.isActive():
            self._timer.start()
        self.update()

    def hide_badge(self) -> None:
        """Fade the card out (already hidden/closed is a no-op)."""
        if not self.isVisible():
            return
        self._closing = True
        self._stop_motion()
        self._animate_opacity(0.0, _FADE_OUT_MS)

    def anchor(self) -> None:
        parent = self.parentWidget()
        if parent is None:
            return
        self.move(
            parent.width() - self.width() - _CARD_MARGIN + _SHADOW_PAD,
            _CARD_MARGIN - _SHADOW_PAD,
        )

    # ---- internals -------------------------------------------------------

    def _stop_motion(self) -> None:
        self._timer.stop()
        for anim in (self._sweep_anim,):
            if anim is not None:
                anim.stop()
        self._sweep_anim = None
        if self._dwell_timer is not None:
            self._dwell_timer.stop()
            self._dwell_timer = None

    def _fit_media(self, image_w: int, image_h: int) -> QRectF:
        """Place the image inside the view at its original aspect ratio."""
        view = self._view
        if image_w <= 0 or image_h <= 0:
            return QRectF()
        scale = min(view.width() / image_w, view.height() / image_h)
        width = image_w * scale
        height = image_h * scale
        return QRectF(
            view.left() + (view.width() - width) / 2.0,
            view.top() + (view.height() - height) / 2.0,
            width,
            height,
        )

    def _pixel_ratio(self) -> float:
        return max(1.0, float(self.devicePixelRatioF()))

    def _make_final_mini(self, final: QPixmap) -> QPixmap:
        """Small copy of the decoded frame at screen pixel density."""
        media = self._media
        if media.isEmpty():
            return QPixmap()
        ratio = self._pixel_ratio()
        target_w = max(1, round(media.width() * ratio))
        target_h = max(1, round(media.height() * ratio))
        # Once the half-resolution RAW render is available it is visually
        # identical at this size and far cheaper to scale than the full frame.
        source = self._seed if not self._seed.isNull() else final
        scaled = _downscale_source(source, target_w, target_h)
        if isinstance(scaled, QImage):
            return QPixmap.fromImage(scaled)
        return scaled

    def _build_levels(self) -> None:
        seed = self._seed
        if seed.isNull():
            self._levels = []
            self._base = QImage()
            self._media = QRectF()
            return
        self._media = self._fit_media(seed.width(), seed.height())
        media_w, media_h = self._media.width(), self._media.height()
        if media_w < 2 or media_h < 2:
            self._levels = []
            self._base = QImage()
            return
        ratio = self._pixel_ratio()
        base_w = max(1, round(media_w * ratio))
        base_h = max(1, round(media_h * ratio))
        # One downscale of the half-resolution render, then the pyramid
        # levels are tiny scalings of that base (no per-frame big draws).
        self._base = _downscale_source(seed, base_w, base_h)
        levels: list[QImage | None] = []
        for block in _LEVELS:
            if block <= 1:
                levels.append(None)
                continue
            small = self._base.scaled(
                max(1, round(base_w / block)),
                max(1, round(base_h / block)),
                Qt.AspectRatioMode.IgnoreAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            levels.append(small)
        self._levels = levels

    # ---- animation -------------------------------------------------------

    def _animate_opacity(self, target: float, duration: int) -> None:
        if self._fade is not None:
            self._fade.stop()
        anim = QVariantAnimation(self)
        anim.setDuration(duration)
        anim.setStartValue(float(self._opacity))
        anim.setEndValue(target)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.valueChanged.connect(self._on_fade_value)
        anim.finished.connect(self._on_fade_done)
        self._fade = anim
        anim.start()

    def _on_fade_value(self, value) -> None:
        self._opacity = float(value)
        self.update()

    def _on_fade_done(self) -> None:
        self._fade = None
        if self._opacity <= 0.001:
            self._stop_motion()
            self._phase = "idle"
            self.hide()

    def _on_tick(self) -> None:
        now = time.monotonic()
        elapsed = now - self._last_tick if self._last_tick else 0.016
        self._last_tick = now
        if self._phase == "working":
            # Constant scanline speed; pass after pass until the decode lands.
            steps = len(_LEVELS) - 1
            rate = 1.0 / (steps * _STAGE_SECONDS)
            self._progress = (self._progress + rate * min(0.05, elapsed)) % 1.0
        if self._phase in ("working", "sweeping"):
            self.update()

    def _on_sweep_value(self, value) -> None:
        self._sweep = float(value)
        self.update()

    def _on_sweep_done(self) -> None:
        if self._phase != "sweeping":
            return
        self._phase = "ready"
        self._sweep = 1.0
        self._timer.stop()
        self.update()
        self.ready.emit()
        self._dwell_timer = QTimer(self)
        self._dwell_timer.setSingleShot(True)
        self._dwell_timer.timeout.connect(self._dwell_finished)
        self._dwell_timer.start(_DWELL_MS)

    def _dwell_finished(self) -> None:
        if self._phase != "ready":
            return
        self._animate_opacity(0.0, _FADE_OUT_MS)

    # ---- painting --------------------------------------------------------

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setOpacity(max(0.0, min(1.0, self._opacity)))
        card = self._card

        # Soft shadow.
        for grow, alpha in ((6.0, 14), (4.0, 20), (2.0, 26)):
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(0, 0, 0, alpha))
            painter.drawRoundedRect(
                card.adjusted(-grow, -grow + 3.0, grow, grow + 3.0),
                _CARD_RADIUS + grow,
                _CARD_RADIUS + grow,
            )

        # Glass body.
        body = QLinearGradient(card.topLeft(), card.bottomLeft())
        body.setColorAt(0.0, QColor(22, 27, 36, 206))
        body.setColorAt(1.0, QColor(12, 16, 22, 216))
        painter.setBrush(body)
        painter.setPen(QPen(QColor(255, 255, 255, 22), 1.0))
        painter.drawRoundedRect(
            card.adjusted(0.5, 0.5, -0.5, -0.5), _CARD_RADIUS, _CARD_RADIUS
        )

        # Glass highlight along the top edge.
        sheen = QLinearGradient(
            QPointF(card.left(), card.top()),
            QPointF(card.left(), card.top() + card.height() * 0.6),
        )
        sheen.setColorAt(0.0, QColor(255, 255, 255, 22))
        sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(sheen)
        painter.drawRoundedRect(
            card.adjusted(1.0, 1.0, -1.0, -1.0),
            _CARD_RADIUS - 1.0,
            _CARD_RADIUS - 1.0,
        )

        self._paint_media(painter)
        self._paint_status(painter)

    def _paint_media(self, painter: QPainter) -> None:
        if self._phase == "working" and (
            self._seed.isNull() or not self._levels or self._media.isEmpty()
        ):
            painter.save()
            clip = QPainterPath()
            clip.addRoundedRect(self._view, 6.0, 6.0)
            painter.setClipPath(clip)
            self._paint_idle_band(painter)
            painter.restore()
            return

        media = self._media
        if media.isEmpty():
            return
        painter.save()
        clip = QPainterPath()
        clip.addRoundedRect(media, _VIEW_RADIUS, _VIEW_RADIUS)
        painter.setClipPath(clip)

        if self._phase == "working":
            self._paint_mosaic(painter, self._progress, glint=True)
        elif self._phase == "sweeping":
            if not self._seed.isNull() and self._levels:
                self._paint_mosaic(painter, self._freeze, glint=False)
            self._paint_final_sweep(painter)
        elif self._phase == "ready" and not self._final_mini.isNull():
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            painter.drawPixmap(
                media, self._final_mini, QRectF(self._final_mini.rect())
            )
        painter.restore()

    def _paint_idle_band(self, painter: QPainter) -> None:
        view = self._view
        phase = ((time.monotonic() - self._started) % _SWEEP_PERIOD) / _SWEEP_PERIOD
        x = view.width() * (1.3 - 2.6 * phase)
        band = QLinearGradient(
            QPointF(view.left() + x - view.width() * 0.25, view.top()),
            QPointF(view.left() + x + view.width() * 0.25, view.bottom()),
        )
        band.setColorAt(0.0, QColor(255, 255, 255, 0))
        band.setColorAt(0.5, QColor(255, 255, 255, 16))
        band.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.fillRect(view, band)

    def _paint_mosaic(
        self, painter: QPainter, progress: float, *, glint: bool
    ) -> None:
        media = self._media
        if media.isEmpty():
            return
        height = media.height()
        steps = len(_LEVELS) - 1
        level = min(1.0, max(0.0, progress)) * steps
        index = min(steps, int(math.floor(level + 1e-6)))
        fraction = level - index

        self._paint_region(painter, index, 0.0, height, 1.0)
        if index >= steps or fraction <= 0.0:
            return

        front = fraction * (height + _EDGE) - _EDGE / 2.0
        solid_top = max(0.0, math.floor(front - _EDGE / 2.0))
        if solid_top > 0.0:
            self._paint_region(painter, index + 1, 0.0, solid_top, 1.0)

        strip_height = _EDGE / _STRIPS
        for strip in range(_STRIPS):
            y0 = front - _EDGE / 2.0 + strip * strip_height
            top = max(0.0, y0)
            bottom = min(height, y0 + strip_height)
            if bottom <= top:
                continue
            t = 1.0 - (strip + 0.5) / _STRIPS
            ramp = t * t * (3.0 - 2.0 * t)
            self._paint_region(painter, index + 1, top, bottom, ramp)

        if glint and 0.0 < front < height:
            self._paint_glint(painter, media.top() + front)

    def _paint_final_sweep(self, painter: QPainter) -> None:
        if self._final_mini.isNull() or self._media.isEmpty():
            return
        media = self._media
        height = media.height()
        # Always sweep the full height from above the top edge, so the last
        # pass reveals the decoded picture in one continuous motion.
        front = self._sweep * (height + _EDGE) - _EDGE / 2.0

        solid_top = max(0.0, min(height, math.floor(front - _EDGE / 2.0)))
        if solid_top > 0.0:
            self._paint_final_region(painter, 0.0, solid_top, 1.0)

        strip_height = _EDGE / _STRIPS
        for strip in range(_STRIPS):
            y0 = front - _EDGE / 2.0 + strip * strip_height
            top = max(0.0, y0)
            bottom = min(height, y0 + strip_height)
            if bottom <= top:
                continue
            t = 1.0 - (strip + 0.5) / _STRIPS
            ramp = t * t * (3.0 - 2.0 * t)
            self._paint_final_region(painter, top, bottom, ramp)

        if 0.0 < front < height:
            self._paint_glint(painter, media.top() + front)

    def _paint_glint(self, painter: QPainter, y: float) -> None:
        media = self._media
        if media.isEmpty():
            return
        gradient = QLinearGradient(media.left(), 0.0, media.right(), 0.0)
        for at, strength in (
            (0.0, 0.0),
            (0.08, 0.1),
            (0.2, 0.7),
            (0.32, 1.0),
            (0.68, 1.0),
            (0.8, 0.7),
            (0.92, 0.1),
            (1.0, 0.0),
        ):
            gradient.setColorAt(at, QColor(255, 255, 255, int(255 * strength)))
        painter.setOpacity(self._opacity * 0.18)
        painter.fillRect(
            QRectF(media.left(), y - 1.0, media.width(), 2.0), gradient
        )
        painter.setOpacity(self._opacity * 0.4)
        painter.fillRect(
            QRectF(media.left(), y - 0.5, media.width(), 1.0), gradient
        )
        painter.setOpacity(self._opacity)

    def _paint_final_region(
        self, painter: QPainter, y0: float, y1: float, alpha: float
    ) -> None:
        media = self._media
        if (
            self._final_mini.isNull()
            or media.isEmpty()
            or y1 <= y0
            or alpha <= 0.0
        ):
            return
        height = media.height()
        painter.setOpacity(self._opacity * alpha)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        source_y0 = (y0 / height) * self._final_mini.height()
        source_y1 = (y1 / height) * self._final_mini.height()
        painter.drawPixmap(
            QRectF(media.left(), media.top() + y0, media.width(), y1 - y0),
            self._final_mini,
            QRectF(0.0, source_y0, float(self._final_mini.width()), source_y1 - source_y0),
        )
        painter.setOpacity(self._opacity)

    def _paint_region(
        self, painter: QPainter, index: int, y0: float, y1: float, alpha: float
    ) -> None:
        media = self._media
        if alpha <= 0.0 or y1 <= y0 or media.isEmpty():
            return
        height = media.height()
        painter.setOpacity(self._opacity * alpha)

        if _LEVELS[index] <= 1:
            base = self._base
            if base.isNull():
                return
            source_y0 = (y0 / height) * base.height()
            source_y1 = (y1 / height) * base.height()
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            painter.drawImage(
                QRectF(media.left(), media.top() + y0, media.width(), y1 - y0),
                base,
                QRectF(0.0, source_y0, float(base.width()), source_y1 - source_y0),
            )
            return

        small = self._levels[index]
        if small is None:
            return
        small_height = float(small.height())
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        painter.drawImage(
            QRectF(media.left(), media.top() + y0, media.width(), y1 - y0),
            small,
            QRectF(
                0.0,
                y0 / height * small_height,
                float(small.width()),
                (y1 - y0) / height * small_height,
            ),
        )

    def _paint_status(self, painter: QPainter) -> None:
        painter.setOpacity(max(0.0, min(1.0, self._opacity)))
        done = self._phase == "ready"
        label = _DONE_LABEL if done else _LABEL
        row = self._status
        row_width = _MARK + _MARK_GAP + self._text_column
        left = row.center().x() - row_width / 2.0
        centre_x = left + _MARK / 2.0
        centre_y = row.center().y()

        if done:
            check = QPainterPath()
            check.moveTo(centre_x - 4.2, centre_y + 0.1)
            check.lineTo(centre_x - 1.1, centre_y + 3.1)
            check.lineTo(centre_x + 4.4, centre_y - 3.1)
            pen = QPen(_TEXT_INK, 1.7)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(check)
        else:
            angle = (time.monotonic() * 1000.0 / 1100.0) % 1.0
            pen = QPen(_SPINNER_INK, 1.6)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawArc(
                QRectF(centre_x - 5.5, centre_y - 5.5, 11.0, 11.0),
                int(-angle * 360.0 * 16.0),
                int(-270.0 * 16.0),
            )

        painter.setPen(_TEXT_INK)
        painter.setFont(self._font)
        painter.drawText(
            QRectF(
                left + _MARK + _MARK_GAP,
                row.top(),
                self._text_column,
                row.height(),
            ),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            label,
        )
