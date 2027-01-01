"""In-window workspace comparing a RAW image with its JPEG twin."""

from __future__ import annotations

from pathlib import Path
import math

import numpy as np
from PySide6.QtCore import (
    QEasingCurve,
    QPoint,
    QPointF,
    QRectF,
    QSize,
    QSizeF,
    Qt,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QIcon,
    QImage,
    QMouseEvent,
    QPainter,
    QPixmap,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app import icons
from app.hover_selection import HoverSelection
from app.warm_tooltip import WarmTooltips
from app.window_shell import clip_painter_to_window
from core.exif_reader import (
    format_shutter,
    read_exif_summary,
    white_balance_label,
)
from models.image_data import LoadedImage
from workers.image_load_worker import ImageLoadWorker


# Keep active threads alive if the user closes the compare workspace mid-decode.
_ACTIVE_COMPARE_WORKERS: set[ImageLoadWorker] = set()


def frost_bar_patch(pixmap: QPixmap, dpr: float) -> QPixmap:
    """Gaussian-blur a bar-sized continuation patch; fully transparent glass.

    The narrow strip is blurred at a reduced resolution with a separable
    Gaussian kernel (no tint, alpha stays pure), so the picture behind shows
    through softly while the cost stays tiny even at 1000 % zoom.
    """
    width = max(1, pixmap.width())
    height = max(1, pixmap.height())
    image = pixmap.toImage().convertToFormat(
        QImage.Format.Format_ARGB32_Premultiplied
    )
    factor = max(6, int(round(width / 160)))
    small_w = max(1, round(width / factor))
    small_h = max(2, round(height / factor))
    small = image.scaled(
        small_w,
        small_h,
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
    stride = small.bytesPerLine()
    arr = np.frombuffer(bytes(small.constBits()), dtype=np.uint8)
    arr = arr[: stride * small_h].reshape(small_h, stride)[:, : small_w * 4]
    arr = arr.reshape(small_h, small_w, 4).astype(np.float32)
    # Stronger frosted-glass softening (roughly doubled blur radius).
    sigma = 3.2
    radius = max(1, int(math.ceil(sigma * 3.0)))
    xs = np.arange(-radius, radius + 1, dtype=np.float32)
    kernel = np.exp(-(xs * xs) / (2.0 * sigma * sigma))
    kernel /= kernel.sum()
    planes = [(0, 0), (0, 0), (0, 0)]
    for axis in (0, 1):
        pad = list(planes)
        pad[axis] = (radius, radius)
        padded = np.pad(arr, pad, mode="edge")
        out = np.zeros_like(arr)
        for index, weight in enumerate(kernel):
            if axis == 0:
                out += padded[index : index + small_h] * weight
            else:
                out += padded[:, index : index + small_w] * weight
        arr = out
    bytes_ = np.clip(arr, 0, 255).astype(np.uint8).tobytes()
    blurred_small = QImage(
        bytes_,
        small_w,
        small_h,
        small_w * 4,
        QImage.Format.Format_ARGB32_Premultiplied,
    ).copy()
    frosted = blurred_small.scaled(
        width,
        height,
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
    out = QPixmap.fromImage(frosted)
    out.setDevicePixelRatio(dpr)
    return out


class _ImageCanvas(QWidget):
    """Draws one image on the window surface with its own zoom and pan.

    Each pane zooms and pans independently: the wheel scales around the
    pointer, dragging moves the zoomed picture and a double click returns to
    the fitted view. No scrollbars are involved.
    """

    view_changed = Signal()

    _MAX_ZOOM = 10.0
    _WHEEL_FACTOR = 1.15
    _ZOOM_MS = 150

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(90, 70)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self._image = QImage()
        self._numpy_owner: np.ndarray | None = None
        self._message = "正在读取…"
        self._zoom = 1.0
        self._offset = QPointF(0.0, 0.0)
        self._dragging = False
        self._last_drag = None
        self._anim: QVariantAnimation | None = None
        self._z_from = 1.0
        self._z_to = 1.0
        self._o_from = QPointF()
        self._o_to = QPointF()

    # ---- content ---------------------------------------------------------

    @property
    def has_image(self) -> bool:
        return not self._image.isNull()

    def set_image(self, loaded: LoadedImage) -> None:
        self._numpy_owner = loaded.rgb
        if loaded.raster_image is not None and not loaded.raster_image.isNull():
            self._image = loaded.raster_image
        elif loaded.rgb is not None and loaded.rgb.ndim == 3:
            rgb = loaded.rgb
            self._image = QImage(
                rgb.data,
                int(rgb.shape[1]),
                int(rgb.shape[0]),
                int(rgb.strides[0]),
                QImage.Format.Format_RGB888,
            )
        else:
            self._image = QImage()
        self._message = "无法显示此图像" if self._image.isNull() else ""
        self._clamp_offset()
        self.update()
        self.view_changed.emit()

    def set_preview(self, image: QImage) -> None:
        if not image.isNull():
            self._numpy_owner = None
            self._image = image
            self._message = ""
            self._clamp_offset()
            self.update()
            self.view_changed.emit()

    def set_message(self, message: str) -> None:
        self._image = QImage()
        self._numpy_owner = None
        self._message = message
        self._stop_animation()
        self._zoom = 1.0
        self._offset = QPointF(0.0, 0.0)
        self._z_to = 1.0
        self._o_to = QPointF(0.0, 0.0)
        self.update()
        self.view_changed.emit()

    def reset_view(self, *, animate: bool = False) -> None:
        if animate and (self._zoom > 1.0001 or not self._offset.isNull()):
            self._animate_zoom(1.0, QPointF(0.0, 0.0))
            return
        self._stop_animation()
        self._zoom = 1.0
        self._offset = QPointF(0.0, 0.0)
        self._z_to = 1.0
        self._o_to = QPointF(0.0, 0.0)
        self.update()
        self.view_changed.emit()

    # ---- geometry --------------------------------------------------------

    def _fit_size(self) -> QSizeF:
        """Fit the picture to the pane width (keeps aspect; tall pictures pan)."""
        if self._image.isNull() or self.width() <= 0 or self.height() <= 0:
            return QSizeF(0.0, 0.0)
        scale = self.width() / float(self._image.width())
        return QSizeF(float(self.width()), self._image.height() * scale)

    def _target_rect(self, zoom: float, offset: QPointF) -> QRectF:
        fit = self._fit_size()
        width = fit.width() * zoom
        height = fit.height() * zoom
        centre_x = self.width() / 2.0 + offset.x()
        centre_y = self.height() / 2.0 + offset.y()
        return QRectF(centre_x - width / 2.0, centre_y - height / 2.0, width, height)

    def _clamp_offset(self, zoom: float | None = None, offset: QPointF | None = None) -> QPointF:
        zoom = self._zoom if zoom is None else zoom
        offset = self._offset if offset is None else offset
        fit = self._fit_size()
        if fit.isEmpty():
            return QPointF(0.0, 0.0)
        max_x = max(0.0, (fit.width() * zoom - self.width()) / 2.0)
        max_y = max(0.0, (fit.height() * zoom - self.height()) / 2.0)
        return QPointF(
            max(-max_x, min(max_x, offset.x())),
            max(-max_y, min(max_y, offset.y())),
        )

    # ---- zoom ------------------------------------------------------------

    def _stop_animation(self) -> None:
        if self._anim is not None:
            self._anim.stop()
            self._anim = None

    def _animate_zoom(self, zoom: float, offset: QPointF) -> None:
        self._stop_animation()
        zoom = max(1.0, min(self._MAX_ZOOM, zoom))
        offset = self._clamp_offset(zoom, offset)
        _z_from, _o_from = self._zoom, QPointF(self._offset)
        self._z_to = zoom
        self._o_to = QPointF(offset)
        anim = QVariantAnimation(self)
        anim.setDuration(self._ZOOM_MS)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        def on_value(value) -> None:
            t = float(value)
            zoom_now = _z_from * (zoom / _z_from) ** t if _z_from > 0 else zoom
            self._zoom = zoom_now
            self._offset = QPointF(
                _o_from.x() + (offset.x() - _o_from.x()) * t,
                _o_from.y() + (offset.y() - _o_from.y()) * t,
            )
            self.update()
            self.view_changed.emit()

        anim.valueChanged.connect(on_value)
        anim.finished.connect(lambda: setattr(self, "_anim", None))
        self._anim = anim
        anim.start()

    def wheelEvent(self, event: QWheelEvent) -> None:
        delta = event.angleDelta().y()
        if delta == 0 or self._image.isNull():
            super().wheelEvent(event)
            return
        steps = delta / 120.0
        # An animation still in flight counts from its target, so rapid wheel
        # ticks accumulate instead of each one restarting from mid-glide.
        if self._anim is not None:
            z_base = self._z_to
            o_base = self._o_to
        else:
            z_base = self._zoom
            o_base = self._offset
        z_to = z_base * (self._WHEEL_FACTOR ** steps)
        z_to = max(1.0, min(self._MAX_ZOOM, z_to))
        if abs(z_to - z_base) < 1e-4:
            event.accept()
            return
        fit = self._fit_size()
        if fit.isEmpty():
            event.accept()
            return
        if z_to <= 1.0 + 1e-6:
            offset_to = QPointF(0.0, 0.0)
        else:
            # Keep the image point under the pointer stationary.
            rc = event.position() - QPointF(self.width() / 2.0, self.height() / 2.0)
            qx = (rc.x() - o_base.x()) / (fit.width() * z_base)
            qy = (rc.y() - o_base.y()) / (fit.height() * z_base)
            offset_to = QPointF(
                rc.x() - qx * fit.width() * z_to,
                rc.y() - qy * fit.height() * z_to,
            )
        self._animate_zoom(z_to, offset_to)
        event.accept()

    # ---- pan -------------------------------------------------------------

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and not self._image.isNull():
            self._dragging = True
            self._last_drag = event.globalPosition().toPoint()
            self._stop_animation()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._dragging and self._last_drag is not None:
            current = event.globalPosition().toPoint()
            delta = current - self._last_drag
            self._last_drag = current
            if not delta.isNull():
                moved = self._clamp_offset(
                    self._zoom,
                    self._offset + QPointF(delta.x(), delta.y()),
                )
                if moved != self._offset:
                    self._offset = moved
                    self.update()
                    self.view_changed.emit()
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            self._last_drag = None
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and not self._image.isNull():
            self.reset_view(animate=True)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._offset = self._clamp_offset()
        self.view_changed.emit()

    # ---- painting --------------------------------------------------------

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        if self._image.isNull():
            if self._message:
                font = painter.font()
                font.setPixelSize(12)
                painter.setFont(font)
                painter.setPen(QColor("#A6ADB8"))
                painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self._message)
            return
        target = self._target_rect(self._zoom, self._offset)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        clip_painter_to_window(painter, self)
        painter.drawImage(target, self._image, QRectF(self._image.rect()))



class CompareWorkspace(QWidget):
    """In-window workspace comparing a RAW image with its JPEG twin.

    Two panes sit flush side by side (RAW on the left, JPEG on the right)
    under the single viewer's compact 34 px top bar, which carries both file
    names and the shared histogram / information toggles. Each pane zooms and
    pans on its own; the sync-zoom button links both panes so they zoom and
    pan together. No scrollbars are involved.
    """

    close_requested = Signal()
    raw_changed = Signal(object)
    histogram_requested = Signal()
    info_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("compareWorkspace")
        self.setStyleSheet(
            "QWidget#compareWorkspace { background: transparent; }"
        )
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Same compact top bar as the single viewer: 34 px tall, 20 px rails,
        # 32 px ghost buttons; no frame or margins around the two pictures.
        self.toolbar = QFrame(self)
        self.toolbar.setObjectName("compareToolbar")
        self.toolbar.setFixedHeight(34)
        self.toolbar.setStyleSheet(
            "QFrame#compareToolbar { background: transparent; border: none; }"
        )
        bar = QHBoxLayout(self.toolbar)
        bar.setContentsMargins(8, 1, 8, 1)
        bar.setSpacing(0)
        self.pair_name_label = QLabel("", self.toolbar)
        self.pair_name_label.setObjectName("compareToolbarTitle")
        self.pair_name_label.setStyleSheet(
            "color:#F2F4F8; font-size:12px; font-weight:600;"
        )
        bar.addWidget(self.pair_name_label)
        self.diff_label = QLabel("", self.toolbar)
        self.diff_label.setObjectName("compareDiffLabel")
        self.diff_label.setStyleSheet(
            "color:#7E8695; font-size:11px; padding-left:14px;"
        )
        bar.addWidget(self.diff_label)
        bar.addStretch(1)
        self.pair_sync_button = self._icon_button(
            "viewer_sync_zoom", "同步缩放"
        )
        self.pair_hist_button = self._icon_button("viewer_histogram", "直方图")
        self.pair_info_button = self._icon_button("viewer_info", "图像信息")
        self.pair_sync_button.clicked.connect(self._toggle_sync_zoom)
        self.pair_hist_button.clicked.connect(self.histogram_requested.emit)
        self.pair_info_button.clicked.connect(self.info_requested.emit)
        bar.addWidget(self.pair_sync_button)
        bar.addWidget(self.pair_hist_button)
        bar.addWidget(self.pair_info_button)
        self._bar_hover = HoverSelection(self.toolbar)
        button_route = (
            self.pair_sync_button,
            self.pair_hist_button,
            self.pair_info_button,
        )
        for button in button_route:
            self._bar_hover.install(button)
        self._bar_hover.set_magnetic_buttons(button_route)
        root.addWidget(self.toolbar)

        # Glass continuation behind the top bar (same effect and animation as
        # the single viewer's toolbar): when a zoomed picture extends under
        # the bar, the bar shows the picture continuing behind it and fades
        # in; each pane's continuation is clipped to its own half.
        self._glass = QWidget(self.toolbar)
        self._glass.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._glass.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._glass.hide()
        self._glass_label = QLabel(self._glass)
        self._glass_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._glass_label.setScaledContents(True)
        self._glass_label.setStyleSheet("background: transparent; border: none;")
        self._glass_effect = QGraphicsOpacityEffect(self._glass)
        self._glass_effect.setOpacity(0.0)
        self._glass.setGraphicsEffect(self._glass_effect)
        self._glass_visible = False
        self._glass_pixmap: QPixmap | None = None
        self._glass_cache_key = None
        self._glass_anim: QVariantAnimation | None = None
        self._glass.lower()

        self.body = QWidget(self)
        self.body.setObjectName("compareBody")
        self.body.setStyleSheet("QWidget#compareBody { background: transparent; }")
        # Thin, identical left / middle / right borders around the two
        # pictures plus an 8 px bottom rail so the rounded bottom edge keeps
        # its outline (matches the grid workspace and the toolbar's 8 px rail).
        body_layout = QHBoxLayout(self.body)
        body_layout.setContentsMargins(8, 0, 8, 8)
        body_layout.setSpacing(8)
        self._canvases = [_ImageCanvas(self.body), _ImageCanvas(self.body)]
        for index, canvas in enumerate(self._canvases):
            canvas.view_changed.connect(
                lambda index=index: self._on_canvas_view_changed(index)
            )
            body_layout.addWidget(canvas, 1)
        root.addWidget(self.body, 1)

        # Same active/open capsule language as the single viewer's top bar.
        from app.main_window import ActiveCapsuleGroup

        self._bar_capsules = ActiveCapsuleGroup(self.toolbar, button_route)
        self._bar_hover.set_active_capsules(self._bar_capsules)
        self._glass.lower()
        self._tooltips = WarmTooltips(self)
        for button in button_route:
            self._tooltips.install(button)
        self._sync_zoom = False
        self._syncing = False
        self._last_canvas_index = 0
        self._paths: list[Path] = []
        self._loaded_by_path: dict[str, LoadedImage] = {}
        self._raw_key: str | None = None
        self._queued: list[tuple[int, Path]] = []
        self._worker: ImageLoadWorker | None = None
        self._closed = False
        self._last_raw_token: tuple | None = None

    @staticmethod
    def _icon_button(icon_name: str, tooltip: str) -> QPushButton:
        button = QPushButton()
        button.setObjectName("viewerIconButton")
        button.setIcon(QIcon(icons.icon_pixmap(icon_name, "#C7CDD7", 15)))
        button.setIconSize(QSize(15, 15))
        button.setFixedSize(32, 32)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setToolTip(tooltip)
        return button

    @staticmethod
    def _key(path: Path) -> str:
        return str(Path(path).resolve()).casefold()

    # ---- content ---------------------------------------------------------

    def set_pair(
        self,
        raw_path: Path,
        jpeg_path: Path,
        loaded_by_path: dict[str, LoadedImage] | None = None,
    ) -> None:
        """Show RAW on the left and its JPEG twin on the right."""
        self._closed = False
        self._paths = [Path(raw_path), Path(jpeg_path)]
        self._raw_key = self._key(self._paths[0])
        self._loaded_by_path = {
            self._key(Path(key)): value
            for key, value in (loaded_by_path or {}).items()
        }
        self._last_raw_token = None
        self._syncing = True
        try:
            self._set_sync_state(False)
            self._last_canvas_index = 0
        finally:
            self._syncing = False
        raw, jpeg = self._paths
        self.pair_name_label.setText(f"{raw.name}  /  {jpeg.name}")
        self.pair_name_label.setToolTip(f"{raw}\n{jpeg}")
        self._update_diff_hint(raw, jpeg)
        self._reset_glass()
        for index, path in enumerate(self._paths):
            canvas = self._canvases[index]
            canvas.reset_view()
            loaded = self._loaded_by_path.get(self._key(path))
            if loaded is not None:
                canvas.set_image(loaded)
            else:
                canvas.set_message("正在读取…")
        self._queued = [
            (index, path)
            for index, path in enumerate(self._paths)
            if self._key(path) not in self._loaded_by_path
        ]
        self._start_next()
        self._emit_raw(force=True)
        self._refresh_glass()

    def raw_loaded(self) -> LoadedImage | None:
        """The RAW image: the shared right-side cards always describe it."""
        if self._raw_key is None:
            return None
        return self._loaded_by_path.get(self._raw_key)

    def _set_sync_state(self, enabled: bool) -> None:
        self._sync_zoom = bool(enabled)
        button = self.pair_sync_button
        button.setProperty("active", self._sync_zoom)
        button.style().unpolish(button)
        button.style().polish(button)

    def _mirror_view(self, source_index: int) -> None:
        if len(self._canvases) < 2:
            return
        source = self._canvases[source_index]
        target = self._canvases[1 - source_index]
        if not target.has_image:
            return
        target._stop_animation()
        target._zoom = source._zoom
        target._z_to = source._zoom
        target._offset = target._clamp_offset(source._zoom, source._offset)
        target._o_to = QPointF(target._offset)
        target.update()

    def _toggle_sync_zoom(self) -> None:
        enabled = not self._sync_zoom
        self._syncing = True
        try:
            self._set_sync_state(enabled)
            if enabled:
                self._mirror_view(self._last_canvas_index)
        finally:
            self._syncing = False
        self._refresh_glass()

    def _on_canvas_view_changed(self, index: int) -> None:
        if self._syncing:
            self._refresh_glass()
            return
        self._last_canvas_index = index
        if self._sync_zoom:
            self._syncing = True
            try:
                self._mirror_view(index)
            finally:
                self._syncing = False
        self._refresh_glass()

    def _update_diff_hint(self, raw_path: Path, jpeg_path: Path) -> None:
        """EXIF-only exposure compensation / white-balance status of the pair."""
        raw = read_exif_summary(raw_path)
        jpeg = read_exif_summary(jpeg_path)
        bias_raw = raw.exposure_bias if raw is not None else None
        bias_jpeg = jpeg.exposure_bias if jpeg is not None else None

        def format_bias(value: float) -> str:
            return "0 EV" if abs(value) < 0.005 else f"{value:+g} EV"

        differs = False
        if bias_raw is None and bias_jpeg is None:
            ev_text = "曝光补偿 —"
        elif bias_raw is not None and bias_jpeg is not None:
            if abs(bias_raw - bias_jpeg) < 0.005:
                ev_text = f"曝光补偿 {format_bias(bias_raw)}"
            else:
                ev_text = (
                    f"曝光补偿 {format_bias(bias_raw)} → "
                    f"{format_bias(bias_jpeg)}"
                )
                differs = True
        else:
            bias = bias_raw if bias_raw is not None else bias_jpeg
            ev_text = f"曝光补偿 {format_bias(bias)}"
        wb_raw = white_balance_label(raw)
        wb_jpeg = white_balance_label(jpeg)
        if wb_raw is None or wb_jpeg is None:
            wb_text = "白平衡 —"
        elif wb_raw == wb_jpeg:
            wb_text = "白平衡 一致"
        else:
            wb_text = f"白平衡 {wb_raw} → {wb_jpeg}"
            differs = True
        self.diff_label.setText(f"{ev_text} · {wb_text}")
        # Highlight exposure-compensation / white-balance differences with the
        # app's home primary-button blue instead of a separate gold accent.
        self.diff_label.setStyleSheet(
            ("color:#4476FB;" if differs else "color:#7E8695;")
            + " font-size:11px; padding-left:14px;"
        )

        def describe(name: str, summary) -> str:
            if summary is None:
                return f"{name}: 未读取到 EXIF"
            parts: list[str] = []
            if summary.exposure_time:
                parts.append(format_shutter(summary.exposure_time))
            if summary.f_number:
                parts.append(f"f/{summary.f_number:g}")
            if summary.iso:
                parts.append(f"ISO {summary.iso:g}")
            if summary.exposure_bias is not None:
                parts.append(f"曝光补偿 {format_bias(summary.exposure_bias)}")
            white_balance = white_balance_label(summary)
            if white_balance:
                parts.append(f"白平衡 {white_balance}")
            return f"{name}: " + (" · ".join(parts) if parts else "未读取到 EXIF")

        self.diff_label.setToolTip(
            describe("RAW", raw) + "\n" + describe("JPEG", jpeg)
        )

    def _emit_raw(self, force: bool = False) -> None:
        loaded = self.raw_loaded()
        token = id(loaded) if loaded is not None else None
        if not force and token == self._last_raw_token:
            return
        self._last_raw_token = token
        self.raw_changed.emit(loaded)

    def _start_next(self) -> None:
        if self._closed or self._worker is not None:
            return
        while self._queued:
            index, path = self._queued.pop(0)
            cached = self._loaded_by_path.get(self._key(path))
            if cached is not None:
                if index < len(self._paths) and self._paths[index] == path:
                    self._canvases[index].set_image(cached)
                self._emit_raw()
                continue
            break
        else:
            return
        worker = ImageLoadWorker(path, QSize(1800, 1400))
        worker.preview_ready.connect(
            lambda filename, image, index=index, expected=path:
            self._on_preview(index, expected, image)
        )
        worker.loaded.connect(
            lambda loaded, index=index, expected=path:
            self._on_loaded(index, expected, loaded)
        )
        worker.failed.connect(
            lambda message, index=index, expected=path:
            self._on_failed(index, expected, message)
        )
        worker.finished.connect(lambda current=worker: self._worker_finished(current))
        self._worker = worker
        _ACTIVE_COMPARE_WORKERS.add(worker)
        worker.start()

    def _on_preview(self, index: int, expected: Path, image: QImage) -> None:
        if self._closed or index >= len(self._paths):
            return
        if self._paths[index] != expected:
            return
        self._canvases[index].set_preview(image)

    def _on_loaded(self, index: int, expected: Path, loaded: LoadedImage) -> None:
        if self._closed:
            return
        self._loaded_by_path[self._key(loaded.path)] = loaded
        if index < len(self._paths) and self._paths[index] == expected:
            self._canvases[index].set_image(loaded)
        self._emit_raw()

    def _on_failed(self, index: int, expected: Path, message: str) -> None:
        if self._closed or index >= len(self._paths):
            return
        if self._paths[index] == expected:
            self._canvases[index].set_message("读取失败：" + message)

    def _worker_finished(self, worker: ImageLoadWorker) -> None:
        _ACTIVE_COMPARE_WORKERS.discard(worker)
        if self._worker is worker:
            self._worker = None
        self._start_next()

    # ---- top bar glass ---------------------------------------------------

    def _reset_glass(self) -> None:
        if self._glass_anim is not None:
            self._glass_anim.stop()
            self._glass_anim.deleteLater()
            self._glass_anim = None
        self._glass_visible = False
        self._glass_pixmap = None
        self._glass_cache_key = None
        self._glass_effect.setOpacity(0.0)
        self._glass_label.clear()
        self._glass.hide()

    def _refresh_glass(self) -> None:
        """Continue the zoomed pictures under the top bar."""
        if (
            self.isHidden()
            or self.toolbar.width() <= 0
            or self.toolbar.height() <= 0
            or not self._paths
        ):
            self._set_glass_pixmap(None)
            return
        bar_origin = self.toolbar.mapTo(self, QPoint(0, 0))
        bar_rect = QRectF(
            bar_origin.x(), bar_origin.y(),
            self.toolbar.width(), self.toolbar.height(),
        )
        pieces = []
        key_parts: list = [bar_rect.x(), bar_rect.y(), bar_rect.width(), bar_rect.height()]
        for canvas in self._canvases:
            if not canvas.isVisible() or not canvas.has_image:
                continue
            target = canvas._target_rect(canvas._zoom, canvas._offset)
            c_origin = canvas.mapTo(self, QPoint(0, 0))
            img_rect = QRectF(
                c_origin.x() + target.x(), c_origin.y() + target.y(),
                target.width(), target.height(),
            )
            key_parts.extend(
                (
                    canvas._image.cacheKey(),
                    round(canvas._zoom, 4),
                    round(canvas._offset.x(), 1),
                    round(canvas._offset.y(), 1),
                    c_origin.x(), c_origin.y(), canvas.width(), canvas.height(),
                )
            )
            inter = img_rect.intersected(bar_rect)
            # Each pane clips its own picture at the canvas widget edges, so
            # the continuation behind the bar must be clipped to the same
            # horizontal span instead of bleeding over the neighbouring pane.
            canvas_left = float(c_origin.x())
            canvas_right = float(c_origin.x() + canvas.width())
            left = max(inter.left(), canvas_left)
            right = min(inter.right(), canvas_right)
            if right - left <= 0.5 or inter.height() <= 0.5:
                continue
            inter = QRectF(left, inter.top(), right - left, inter.height())
            img = canvas._image
            if img_rect.width() <= 0 or img_rect.height() <= 0:
                continue
            sx = (inter.left() - img_rect.left()) / img_rect.width() * img.width()
            sy = (inter.top() - img_rect.top()) / img_rect.height() * img.height()
            sw = inter.width() / img_rect.width() * img.width()
            sh = inter.height() / img_rect.height() * img.height()
            dest = QRectF(
                inter.left() - bar_rect.left(),
                inter.top() - bar_rect.top(),
                inter.width(),
                inter.height(),
            )
            pieces.append((dest, img, QRectF(sx, sy, sw, sh)))
        if not pieces:
            self._set_glass_pixmap(None)
            return
        key = tuple(key_parts)
        if key == self._glass_cache_key and self._glass_pixmap is not None:
            if not self._glass_visible:
                self._set_glass_pixmap(self._glass_pixmap)
            return
        dpr = max(1.0, float(self.devicePixelRatioF()))
        width = max(1, round(self.toolbar.width() * dpr))
        height = max(1, round(self.toolbar.height() * dpr))
        pixmap = QPixmap(width, height)
        pixmap.setDevicePixelRatio(dpr)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        for dest, img, src in pieces:
            painter.drawImage(dest, img, src)
        painter.end()
        pixmap = frost_bar_patch(pixmap, dpr)
        self._glass_cache_key = key
        self._glass_pixmap = pixmap
        self._set_glass_pixmap(pixmap)

    def _set_glass_pixmap(self, pixmap: QPixmap | None) -> None:
        if pixmap is None or pixmap.isNull():
            if not self._glass_visible:
                return
            self._glass_visible = False
            self._glass_cache_key = None
            self._animate_glass(0.0)
            return
        was_visible = self._glass_visible
        self._glass_visible = True
        self._glass.setGeometry(self.toolbar.rect())
        self._glass_label.setGeometry(self._glass.rect())
        self._glass_label.setPixmap(pixmap)
        self._glass.show()
        self._glass.lower()
        if was_visible:
            if self._glass_anim is None:
                self._glass_effect.setOpacity(1.0)
            return
        self._animate_glass(1.0)

    def _animate_glass(self, target: float) -> None:
        if self._glass_anim is not None:
            self._glass_anim.stop()
            self._glass_anim.deleteLater()
            self._glass_anim = None
        anim = QVariantAnimation(self)
        anim.setDuration(150)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.setStartValue(float(self._glass_effect.opacity()))
        anim.setEndValue(float(target))
        anim.valueChanged.connect(self._on_glass_value)
        anim.finished.connect(lambda current=anim: self._on_glass_finished(current))
        self._glass_anim = anim
        anim.start()

    def _on_glass_value(self, value) -> None:
        self._glass_effect.setOpacity(float(value))

    def _on_glass_finished(self, anim) -> None:
        if self._glass_anim is anim:
            self._glass_anim = None
        anim.deleteLater()
        if not self._glass_visible and self._glass_effect.opacity() <= 0.01:
            self._glass.hide()

    # ---- lifecycle -------------------------------------------------------

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._refresh_glass()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._refresh_glass()

    def shutdown(self) -> None:
        self._closed = True
        self._queued.clear()

    def take_loaded(self, path: Path | None) -> LoadedImage | None:
        if path is None:
            return None
        return self._loaded_by_path.get(self._key(path))

    def clear(self) -> None:
        self._paths.clear()
        self._queued.clear()
        self._loaded_by_path.clear()
        self._raw_key = None
        self._last_raw_token = None
        self._syncing = True
        try:
            self._set_sync_state(False)
            self._last_canvas_index = 0
        finally:
            self._syncing = False
        self.pair_name_label.setText("")
        self.diff_label.setText("")
        self.diff_label.setToolTip("")
        self._reset_glass()
        for canvas in self._canvases:
            canvas.set_message("")
