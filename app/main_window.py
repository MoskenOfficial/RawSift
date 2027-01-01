"""Main application window for RAW and common image files."""

import ctypes
import math
import re
import subprocess
import sys
import time
from ctypes import wintypes
from dataclasses import replace
from pathlib import Path

import numpy as np
from PySide6.QtCore import (
    QAbstractAnimation,
    QBuffer,
    QEasingCurve,
    QElapsedTimer,
    QEvent,
    QIODevice,
    QMutex,
    QMutexLocker,
    QObject,
    QRunnable,
    QSettings,
    QThread,
    Qt,
    QTimer,
    QThreadPool,
    QVariantAnimation,
    QWaitCondition,
    QPoint,
    QPointF,
    QRect,
    QRectF,
    QSize,
    QSizeF,
    Signal,
)
from PySide6.QtGui import QAction, QBrush, QColor, QLinearGradient, QRegion, QDragEnterEvent, QDropEvent, QFont, QFontMetricsF, QIcon, QImage, QImageReader, QMouseEvent, QPainter, QPainterPath, QPalette, QPen, QPixmap, QResizeEvent, QShowEvent, QWheelEvent
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGraphicsOpacityEffect,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListView,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QScrollBar,
    QSizePolicy,
    QSpacerItem,
    QStackedWidget,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionSlider,
    QVBoxLayout,
    QWidget,
)

from app import __version__, icons
from app.compare_view import CompareWorkspace, frost_bar_patch
from app.decode_badge import DecodeBadge
from app.grid_view import GridViewerWindow, GridWorkspace
from app.hover_selection import HoverFadeButton, HoverSelection
from app.pulse_favorite import PulseFavoriteButton
from app.zoom_control import ZoomControl
from app.slide_commit import DeleteConfirmDialog
from app.warm_tooltip import WarmTooltips
from app.window_shell import (
    HomeTitleBar,
    SquircleFrame,
    WINDOW_CIRCLE_CORNER_RADIUS,
    WINDOW_CORNER_RADIUS,
    build_resize_grips,
    clip_painter_to_window,
    squircle_path,
    sync_resize_grips,
    window_surface_path,
)
from core.burst_group import group_bursts
from core.exif_reader import read_capture_time
from core.image_loader import (
    decode_heif_image,
    extract_embedded_preview,
    is_supported_image,
    load_image,
    read_raster_preview,
)
from core.sharpness import (
    DEFAULT_SHARPNESS_THRESHOLD,
    SHARPNESS_METHOD_NOTE,
    SharpnessResult,
    analyze_photo_image,
    cached_sharpness,
    is_sharpness_photo,
    score_photo,
)
from models.image_data import (
    HEIF_EXTENSIONS,
    JPEG_EXTENSIONS,
    RASTER_EXTENSIONS,
    RAW_EXTENSIONS,
    ImageMetadata,
    LoadedImage,
)
from workers.image_load_worker import ImageLoadWorker, PairImageLoadWorker


UI_TOKENS = {
    "color": {
        "background": "#0A0C12",
        "panel": "#111520",
        "panel_border": "#1D2430",
        "viewport": "#06080C",
        "viewport_border": "#161B24",
        "text": "#F2F4F8",
        "secondary": "#C3C8D2",
        "metadata": "#B8BEC9",
        "muted": "#8A919D",
        "icon": "#929AA7",
        "icon_bright": "#D9DDE4",
        "accent": "#356DFA",
        "on_accent": "#FFFFFF",
        "accent_hover": "#4A7DFF",
        "accent_pressed": "#2A5BDD",
        "button": "#1A1F29",
        "button_hover": "#242B38",
        "button_pressed": "#151A22",
        "button_disabled": "#141922",
        "button_disabled_text": "#5F6875",
        "pill_bg": "#111722",
        "pill_border": "#222A38",
        "pill_text": "#C7CDD7",
        "line": "#232B38",
        "separator": "#263040",
        "accent_soft_bg": "#182342",
        "accent_soft_border": "#3D64F0",
        "accent_soft_text": "#A9C0FF",
        "file_icon": "#5E8FF0",
        "home_accent": "#356DFA",
        "home_accent_hover": "#4A7DFF",
        "home_accent_pressed": "#2A5BDD",
    },
    "font_size": {
        "title": 26,
        "subtitle": 15,
        "filename": 21,
        "dimensions": 16,
        "metadata": 15,
        "button": 15,
        "status": 14,
        "placeholder": 15,
    },
    "font_weight": {"regular": 400, "medium": 500, "semibold": 600},
    "space": {
        "window_h": 26,
        "window_top": 20,
        "window_bottom": 16,
        "section": 14,
        "compact": 6,
        "card_pad_h": 20,
        "card_pad_v": 14,
        "button_h": 14,
    },
    "radius": {"panel": 14, "button": 10},
    "control_width": {"zoom_label": 64, "actual": 76, "fit": 104},
    "control_height": 40,
}

_CAMERA_BRANDS = (
    ("om digital solutions", "OM SYSTEM"),
    ("olympus", "OLYMPUS"),
    ("fujifilm", "FUJIFILM"),
    ("fuji", "FUJIFILM"),
    ("canon", "Canon"),
    ("nikon", "Nikon"),
    ("sony", "SONY"),
    ("panasonic", "Panasonic"),
    ("lumix", "Panasonic"),
    ("leica", "Leica"),
    ("pentax", "PENTAX"),
    ("ricoh", "RICOH"),
    ("hasselblad", "Hasselblad"),
    ("sigma", "SIGMA"),
)

_FORMAT_BRANDS = {
    ".raf": "FUJIFILM",
    ".cr2": "Canon",
    ".cr3": "Canon",
    ".nef": "Nikon",
    ".arw": "SONY",
    ".rw2": "Panasonic",
    ".orf": "OLYMPUS",
}

# Hold top-level windows opened from the file picker until each window closes.
_OPEN_WINDOWS: dict[int, QMainWindow] = {}
_GRID_WINDOWS: dict[int, GridViewerWindow] = {}


class _SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("wFunc", wintypes.UINT),
        ("pFrom", wintypes.LPCWSTR),
        ("pTo", wintypes.LPCWSTR),
        ("fFlags", ctypes.c_ushort),
        ("fAnyOperationsAborted", wintypes.BOOL),
        ("hNameMappings", ctypes.c_void_p),
        ("lpszProgressTitle", wintypes.LPCWSTR),
    ]


def _move_to_recycle_bin(path: Path) -> bool:
    """Delete a file through the shell so Windows can recycle it."""
    if sys.platform != "win32":
        try:
            path.unlink()
            return True
        except OSError:
            return False
    operation = _SHFILEOPSTRUCTW()
    operation.wFunc = 3  # FO_DELETE
    # A double NUL-terminated source; ctypes adds the final terminator.
    operation.pFrom = str(path) + "\0"
    operation.pTo = None
    # FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI
    operation.fFlags = 0x0040 | 0x0010 | 0x0004 | 0x0400
    result = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(operation))
    return result == 0 and not operation.fAnyOperationsAborted


def _icon_label(name: str, color: str, size: int, parent: QWidget | None = None) -> QLabel:
    """A small label that holds one pre-rendered vector icon."""
    label = QLabel(parent)
    label.setObjectName("iconLabel")
    label.setFixedSize(size, size)
    label.setPixmap(icons.icon_pixmap(name, color, size))
    label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    return label


def _blend_color(start: str, end: str, progress: float) -> str:
    """Interpolate two hex colours; used for the decode-end icon reveal."""
    a = QColor(start)
    b = QColor(end)
    t = max(0.0, min(1.0, float(progress)))
    return QColor(
        round(a.red() + (b.red() - a.red()) * t),
        round(a.green() + (b.green() - a.green()) * t),
        round(a.blue() + (b.blue() - a.blue()) * t),
    ).name()


class ElidedLabel(QLabel):
    """Single-line label that ellipsizes instead of forcing the window wider."""

    def minimumSizeHint(self) -> QSize:
        return QSize(0, super().minimumSizeHint().height())

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        metrics = self.fontMetrics()
        text = metrics.elidedText(
            self.text(),
            Qt.TextElideMode.ElideRight,
            self.contentsRect().width(),
        )
        painter.setPen(self.palette().color(self.foregroundRole()))
        painter.drawText(
            self.contentsRect(), int(self.alignment()), text
        )


class _GlassStripLabel(QLabel):
    """Glass continuation strip clipped to the window's rounded outline."""

    def paintEvent(self, event) -> None:
        pixmap = self.pixmap()
        if pixmap is None or pixmap.isNull():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        clip_painter_to_window(painter, self)
        painter.drawPixmap(self.rect(), pixmap)
        painter.end()


class ImagePreviewLabel(QLabel):
    zoom_requested = Signal(float, QPoint)
    pan_requested = Signal(QPoint)

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self._source_pixmap: QPixmap | None = None
        self._preview_scale = 1.0
        self._preview_dpr = 1.0
        self._image_origin = QPointF()
        self._dragging = False
        self._last_drag_position: QPoint | None = None
        # Optional crossfade layer: the previous frame stays painted on top
        # while its opacity animates to zero.
        self._fade_pixmap: QPixmap | None = None
        self._fade_scale = 1.0
        self._fade_dpr = 1.0
        self._fade_origin = QPointF()
        self._fade_opacity = 1.0

    @staticmethod
    def _picture_rect(
        pixmap: QPixmap | None, scale: float, dpr: float, origin: QPointF
    ) -> QRectF:
        if pixmap is None or pixmap.isNull():
            return QRectF()
        return QRectF(
            origin.x(),
            origin.y(),
            pixmap.width() * scale / dpr,
            pixmap.height() * scale / dpr,
        )

    def _painted_rect(self) -> QRectF:
        rect = self._picture_rect(
            self._source_pixmap,
            self._preview_scale,
            self._preview_dpr,
            self._image_origin,
        )
        fade = self._picture_rect(
            self._fade_pixmap, self._fade_scale, self._fade_dpr, self._fade_origin
        )
        if not fade.isNull():
            rect = fade if rect.isNull() else rect.united(fade)
        return rect

    def set_preview(
        self,
        pixmap: QPixmap | None,
        scale: float,
        dpr: float,
        origin: QPointF | None = None,
    ) -> None:
        before = self._painted_rect()
        self._source_pixmap = pixmap
        self._preview_scale = scale
        self._preview_dpr = max(1.0, dpr)
        if origin is not None:
            self._image_origin = QPointF(origin)
        if pixmap is None or pixmap.isNull():
            self._dragging = False
            self._last_drag_position = None
        if not self._dragging:
            self.setCursor(
                Qt.CursorShape.OpenHandCursor
                if pixmap is not None and not pixmap.isNull()
                else Qt.CursorShape.ArrowCursor
            )
        after = self._painted_rect()
        if before.isNull() or after.isNull():
            self.update()
            return
        # Repaint only the union of the old and new picture rects. The
        # letterbox background is uniform, so repainting it every zoom frame
        # would needlessly force every translucent side-card widget that
        # overlaps the canvas to repaint as well.
        dirty = (
            before.united(after)
            .adjusted(-2.0, -2.0, 2.0, 2.0)
            .toAlignedRect()
            .intersected(self.rect())
        )
        if dirty.isEmpty():
            self.update()
        else:
            self.update(dirty)

    def paintEvent(self, event) -> None:
        if self._source_pixmap is None or self._source_pixmap.isNull():
            super().paintEvent(event)
            return

        super().paintEvent(event)
        painter = QPainter(self)
        clip_painter_to_window(painter, self)
        # Keep 100% view point-to-point; interpolate only while scaled.
        if abs(self._preview_scale - 1.0) > 1e-6:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        width = self._source_pixmap.width() * self._preview_scale / self._preview_dpr
        height = self._source_pixmap.height() * self._preview_scale / self._preview_dpr
        target = QRectF(
            self._image_origin.x(),
            self._image_origin.y(),
            width,
            height,
        )
        source = QRectF(0, 0, self._source_pixmap.width(), self._source_pixmap.height())
        painter.drawPixmap(target, self._source_pixmap, source)
        self._paint_crossfade(painter)

    def begin_crossfade(
        self, pixmap: QPixmap, scale: float, dpr: float, origin: QPointF
    ) -> None:
        """Keep the previous frame on top; fade it out via the opacity setter."""
        if pixmap is None or pixmap.isNull():
            return
        self._fade_pixmap = pixmap
        self._fade_scale = scale
        self._fade_dpr = max(1.0, dpr)
        self._fade_origin = QPointF(origin)
        self._fade_opacity = 1.0
        self.update()

    def set_crossfade_opacity(self, value: float) -> None:
        self._fade_opacity = max(0.0, min(1.0, float(value)))
        if self._fade_opacity <= 0.001:
            self._fade_pixmap = None
        self.update()

    def clear_crossfade(self) -> None:
        if self._fade_pixmap is not None:
            self._fade_pixmap = None
            self.update()

    def _paint_crossfade(self, painter: QPainter) -> None:
        pixmap = self._fade_pixmap
        if pixmap is None or pixmap.isNull() or self._fade_opacity <= 0.0:
            return
        painter.setOpacity(self._fade_opacity)
        painter.setRenderHint(
            QPainter.RenderHint.SmoothPixmapTransform,
            abs(self._fade_scale - 1.0) > 1e-6,
        )
        fade_width = pixmap.width() * self._fade_scale / self._fade_dpr
        fade_height = pixmap.height() * self._fade_scale / self._fade_dpr
        painter.drawPixmap(
            QRectF(
                self._fade_origin.x(),
                self._fade_origin.y(),
                fade_width,
                fade_height,
            ),
            pixmap,
            QRectF(0, 0, pixmap.width(), pixmap.height()),
        )
        painter.setOpacity(1.0)

    def wheelEvent(self, event: QWheelEvent) -> None:
        delta = event.angleDelta().y()
        if delta:
            self.zoom_requested.emit(
                delta / 120.0,
                event.globalPosition().toPoint(),
            )
            event.accept()
            return
        super().wheelEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._source_pixmap is not None:
            self._dragging = True
            self._last_drag_position = event.globalPosition().toPoint()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        current = event.globalPosition().toPoint()
        if self._dragging and self._last_drag_position is not None:
            delta = current - self._last_drag_position
            self._last_drag_position = current
            if not delta.isNull():
                self.pan_requested.emit(delta)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            self._last_drag_position = None
            self.setCursor(
                Qt.CursorShape.OpenHandCursor
                if self._source_pixmap is not None
                else Qt.CursorShape.ArrowCursor
            )
            event.accept()
            return
        super().mouseReleaseEvent(event)


class SmoothTextLabel(QLabel):
    """Draws centred text as antialiased outlines instead of ClearType.

    Windows' DirectWrite engine keeps using RGB subpixel antialiasing for small
    Chinese glyphs, which leaves coloured fringes on a dark canvas. Painting
    the outlines directly gives even, grayscale antialiasing.
    """

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        font = self.font()
        metrics = QFontMetricsF(font)
        text = self.text()
        width = metrics.horizontalAdvance(text)
        x = (self.width() - width) / 2.0
        y = (self.height() - metrics.height()) / 2.0 + metrics.ascent()
        path = QPainterPath()
        path.addText(x, y, font, text)
        painter.fillPath(path, self.palette().color(self.foregroundRole()))


class ArtworkLabel(QLabel):
    """Empty-state illustration painted with smooth high-DPI downscaling."""

    def __init__(
        self, pixmap: QPixmap, width: int, height: int, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.setObjectName("emptyArtwork")
        self._source = pixmap
        self.setFixedSize(width, height)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def paintEvent(self, event) -> None:
        if self._source.isNull():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.drawPixmap(
            QRectF(self.rect()), self._source, QRectF(self._source.rect())
        )


class _PreviewTaskSignals(QObject):
    ready = Signal(str, QImage)
    finished = Signal(str)


class _AdjacentPreviewTask(QRunnable):
    """Read one neighboring JPEG preview without blocking navigation."""

    def __init__(self, path: Path, max_size: QSize) -> None:
        super().__init__()
        self.path = str(path)
        self.max_size = QSize(max_size)
        self.signals = _PreviewTaskSignals()

    def run(self) -> None:
        try:
            if Path(self.path).suffix.lower() in RAW_EXTENSIONS:
                image = extract_embedded_preview(self.path)
            else:
                image = read_raster_preview(self.path, self.max_size)
            if image is not None and not image.isNull():
                self.signals.ready.emit(self.path, image)
        except Exception:
            pass
        finally:
            self.signals.finished.emit(self.path)


class _NeighborImageSignals(QObject):
    ready = Signal(object)  # LoadedImage
    failed = Signal(str)
    finished = Signal(str)


class _NeighborImageTask(QRunnable):
    """Fully decode one neighboring raster image for instant navigation."""

    def __init__(self, path: Path) -> None:
        super().__init__()
        self.path = str(path)
        self.signals = _NeighborImageSignals()

    def run(self) -> None:
        try:
            loaded = load_image(self.path, read_paired_metadata=True)
        except Exception:
            self.signals.failed.emit(self.path)
        else:
            self.signals.ready.emit(loaded)
        finally:
            self.signals.finished.emit(self.path)


class SpecRow(QWidget):
    """Text-only exposure values separated by thin vertical rules."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(12)

    def set_items(self, items: list[str]) -> None:
        while self._layout.count():
            item = self._layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._layout.addStretch(1)
        for index, text in enumerate(items):
            if index:
                separator = QFrame(self)
                separator.setObjectName("specSeparator")
                separator.setFixedSize(1, 13)
                self._layout.addWidget(
                    separator, 0, Qt.AlignmentFlag.AlignVCenter
                )
                separator.show()
            label = QLabel(text, self)
            label.setObjectName("specValue")
            self._layout.addWidget(label, 0, Qt.AlignmentFlag.AlignVCenter)
            label.show()

    def clear(self) -> None:
        self.set_items([])


class BlurNotice(QWidget):
    """Red glass pill showing the low sharpness score.

    It stays compact until hovered, then the capsule expands to the right to
    reveal a close (×) button that dismisses the notice for this image.
    """

    dismissed = Signal()

    _HEIGHT = 28.0
    _PAD_X = 10.0
    _CLOSE_SIZE = 16.0
    _GAP = 6.0
    _EXPAND_MS = 150

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("blurNotice")
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMouseTracking(True)
        self._score: float | None = None
        self._base_width = 0.0
        self._hover_width = 0.0
        self._anchor_x = 16
        self._expand = 0.0
        self._expand_anim: QVariantAnimation | None = None
        self._close_hover = False
        self._close_rect = QRectF()
        self._font = QFont(self.font())
        self._font.setPixelSize(11)
        self._font.setWeight(QFont.Weight.Medium)
        self.hide()

    def _score_text(self) -> str:
        return f"清晰度 {self._score:.1f} 分" if self._score is not None else ""

    def set_warning(self, score: float, *, raw_preview: bool = False) -> None:
        if self._expand_anim is not None:
            self._expand_anim.stop()
            self._expand_anim.deleteLater()
            self._expand_anim = None
        self._score = float(score)
        metrics = QFontMetricsF(self._font)
        text_width = metrics.horizontalAdvance(self._score_text())
        self._base_width = self._PAD_X * 2.0 + text_width
        self._hover_width = (
            self._base_width + self._GAP + self._CLOSE_SIZE
        )
        self._expand = 0.0
        self._close_hover = False
        self._close_rect = QRectF()
        self.setFixedSize(
            int(round(self._base_width)), int(round(self._HEIGHT))
        )
        note = f"清晰度 {score:.1f} 分（{SHARPNESS_METHOD_NOTE}"
        if raw_preview:
            note += "；RAW/DNG 内嵌预览"
        note += "）"
        self.setToolTip(note)
        self.show()
        self.anchor()
        self.raise_()
        self.update()

    def clear(self) -> None:
        if self._expand_anim is not None:
            self._expand_anim.stop()
            self._expand_anim.deleteLater()
            self._expand_anim = None
        self._score = None
        self._expand = 0.0
        self._close_hover = False
        self._close_rect = QRectF()
        self.hide()

    def anchor(self) -> None:
        parent = self.parentWidget()
        if parent is not None:
            # Anchor keeps the collapsed pill centred; expansion grows to the
            # right without shifting the left edge.
            x = max(16, (parent.width() - int(round(self._base_width))) // 2)
            max_x = max(8, parent.width() - int(round(self._hover_width)) - 8)
            self._anchor_x = min(x, max_x)
            self.move(self._anchor_x, 16)

    def _animate_expand(self, target: float) -> None:
        if self._score is None:
            return
        target = 1.0 if target > 0.5 else 0.0
        if abs(self._expand - target) < 1e-6 and self._expand_anim is None:
            return
        if self._expand_anim is not None:
            self._expand_anim.stop()
            self._expand_anim.deleteLater()
            self._expand_anim = None
        anim = QVariantAnimation(self)
        anim.setDuration(self._EXPAND_MS)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.setStartValue(float(self._expand))
        anim.setEndValue(float(target))
        anim.valueChanged.connect(self._on_expand_value)
        anim.finished.connect(lambda current=anim: self._finish_expand(current))
        self._expand_anim = anim
        anim.start()

    def _on_expand_value(self, value) -> None:
        self._expand = max(0.0, min(1.0, float(value)))
        width = round(
            self._base_width
            + (self._hover_width - self._base_width) * self._expand
        )
        self.setFixedSize(max(1, int(width)), int(round(self._HEIGHT)))
        self.move(self._anchor_x, 16)
        self.update()

    def _finish_expand(self, anim: QVariantAnimation) -> None:
        if self._expand_anim is anim:
            self._expand_anim = None
        anim.deleteLater()
        self.update()

    def enterEvent(self, event) -> None:
        self._animate_expand(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        if self._close_hover:
            self._close_hover = False
            self.setCursor(Qt.CursorShape.ArrowCursor)
        self._animate_expand(0.0)
        super().leaveEvent(event)

    def _update_close_hover(self, pos: QPointF) -> None:
        hover = self._expand > 0.55 and self._close_rect.contains(pos)
        if hover != self._close_hover:
            self._close_hover = hover
            self.setCursor(
                Qt.CursorShape.PointingHandCursor
                if hover
                else Qt.CursorShape.ArrowCursor
            )
            self.update()

    def mouseMoveEvent(self, event) -> None:
        self._update_close_hover(event.position())
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event) -> None:
        if (
            event.button() == Qt.MouseButton.LeftButton
            and self._expand > 0.55
            and self._close_rect.contains(event.position())
        ):
            event.accept()
            self.dismissed.emit()
            return
        event.ignore()

    def wheelEvent(self, event) -> None:
        event.ignore()

    def paintEvent(self, event) -> None:
        if self._score is None:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        body = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        painter.setPen(QPen(QColor(218, 88, 66, 175), 1.0))
        painter.setBrush(QColor(42, 20, 21, 224))
        painter.drawRoundedRect(body, body.height() / 2.0, body.height() / 2.0)
        painter.setFont(self._font)
        painter.setPen(QColor("#FFE3DB"))
        text_w = QFontMetricsF(self._font).horizontalAdvance(self._score_text())
        painter.drawText(
            QRectF(self._PAD_X, 0.0, text_w + 1.0, self.height()),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            self._score_text(),
        )
        self._close_rect = QRectF(
            self.width() - self._PAD_X - self._CLOSE_SIZE,
            (self.height() - self._CLOSE_SIZE) / 2.0,
            self._CLOSE_SIZE,
            self._CLOSE_SIZE,
        )
        if self._expand > 0.55:
            if self._close_hover:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(255, 255, 255, 26))
                painter.drawEllipse(self._close_rect)
            pen = QPen(
                QColor("#FFF1EC") if self._close_hover else QColor("#E8B3A8"),
                1.4,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
            )
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            center = self._close_rect.center()
            arm = 3.2
            painter.drawLine(
                QPointF(center.x() - arm, center.y() - arm),
                QPointF(center.x() + arm, center.y() + arm),
            )
            painter.drawLine(
                QPointF(center.x() + arm, center.y() - arm),
                QPointF(center.x() - arm, center.y() + arm),
            )
        painter.end()


class ImageStage(QWidget):
    """Image canvas filling the card between the side panels."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("imageStage")
        self.preview = ImagePreviewLabel("")
        self.preview.setObjectName("imageLabel")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        self.preview.setMinimumSize(0, 0)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.preview)

        self.loading_overlay = ColdOpenPlaceholder(self)
        self.loading_overlay.hide()

        # Small floating glass panel in the top-right corner, shown while the
        # full RAW decode runs behind the already-visible preview frame.
        self.decode_badge = DecodeBadge(self)
        self.decode_badge.hide()
        self.blur_notice = BlurNotice(self)
        self.blur_notice.hide()

    def show_blur_warning(self, score: float, *, raw_preview: bool = False) -> None:
        self.blur_notice.set_warning(score, raw_preview=raw_preview)

    def clear_blur_warning(self) -> None:
        self.blur_notice.clear()

    def set_loading(self, loading: bool) -> None:
        self.loading_overlay.set_active(loading)

    def show_decode_badge(self) -> None:
        self.decode_badge.show_badge()

    def set_decode_seed(self, image: QImage) -> None:
        self.decode_badge.set_seed(image)

    def complete_decode(self, pixmap: QPixmap) -> None:
        self.decode_badge.complete(pixmap)

    def hide_decode_badge(self) -> None:
        self.decode_badge.hide_badge()

    def is_decoding(self) -> bool:
        return self.decode_badge.is_running()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self.loading_overlay.setGeometry(self.rect())
        self.decode_badge.anchor()
        self.blur_notice.anchor()


class ColdOpenPlaceholder(QWidget):
    """Quiet text placeholder for a cold image open."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
    def set_active(self, active: bool) -> None:
        if active:
            self.show()
            self.raise_()
            self.update()
        else:
            self.hide()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setPen(QColor("#D9DEEA"))
        font = self.font()
        font.setPixelSize(14)
        font.setWeight(QFont.Weight.Medium)
        painter.setFont(font)
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "正在读取图像…")


class _WindowSwitchOverlay(QWidget):
    """Freezes the screen with a snapshot while the viewer changes rect.

    Resizing the native window is immediate, but painting and presenting
    the new layout takes a couple of frames; in between, the compositor
    shows the old content laid out for the old window at the new rect (the
    visible "two-step" jump). This always-on-top, transparent-for-input
    window covers the screen with a grab of what was already on screen, so
    the window underneath can resize and repaint unnoticed; when the overlay
    hides, the final frame appears in one step.
    """

    def __init__(self) -> None:
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._pixmap: QPixmap | None = None

    def set_snapshot(self, pixmap: QPixmap) -> None:
        self._pixmap = pixmap
        self.update()

    def paintEvent(self, event) -> None:
        if self._pixmap is None or self._pixmap.isNull():
            return
        painter = QPainter(self)
        painter.drawPixmap(0, 0, self._pixmap)
        painter.end()


def _natural_key(text: str):
    return [int(part) if part.isdigit() else part for part in re.split(r"(\d+)", text)]


def _folder_images(folder: Path) -> list[Path]:
    """Supported images in a folder, preferring RAW over its JPEG twin."""
    try:
        entries = [
            path
            for path in folder.iterdir()
            if path.is_file() and is_supported_image(path)
        ]
    except OSError:
        return []
    raw_stems = {
        path.stem.casefold()
        for path in entries
        if path.suffix.lower() in RAW_EXTENSIONS
    }
    visible = [
        path
        for path in entries
        if not (
            path.suffix.lower() in JPEG_EXTENSIONS
            and path.stem.casefold() in raw_stems
        )
    ]
    visible.sort(key=lambda path: _natural_key(path.name.casefold()))
    return visible


def _thumbnail_image(path: Path, size: int = 240) -> QImage:
    image = QImage()
    if path.suffix.lower() in HEIF_EXTENSIONS:
        image = decode_heif_image(path, QSize(size, size))
        if image is None:
            return QImage()
    elif path.suffix.lower() in RAW_EXTENSIONS:
        try:
            import rawpy

            with rawpy.imread(str(path)) as raw:
                thumb = raw.extract_thumb()
            if thumb.format == rawpy.ThumbFormat.JPEG:
                # Ask Qt to decode the embedded JPEG at thumbnail size;
                # decoding its full 4000+ px frame would stall the UI.
                buffer = QBuffer()
                buffer.setData(bytes(thumb.data))
                buffer.open(QIODevice.OpenModeFlag.ReadOnly)
                reader = QImageReader(buffer, b"JPEG")
                reader.setAutoTransform(True)
                original = reader.size()
                if original.isValid() and original.width() > 0:
                    reader.setScaledSize(
                        original.scaled(
                            QSize(size, size),
                            Qt.AspectRatioMode.KeepAspectRatio,
                        )
                    )
                image = reader.read()
                buffer.close()
            else:
                data = thumb.data
                height, width = data.shape[:2]
                image = QImage(
                    data.data,
                    width,
                    height,
                    int(data.strides[0]),
                    QImage.Format.Format_RGB888,
                ).copy()
        except Exception:
            return QImage()
    else:
        reader = QImageReader(str(path))
        reader.setAutoTransform(True)
        original = reader.size()
        if original.isValid() and original.width() > 0:
            reader.setScaledSize(
                original.scaled(
                    QSize(size, size), Qt.AspectRatioMode.KeepAspectRatio
                )
            )
        image = reader.read()
    if image.isNull():
        return QImage()
    return image.scaled(
        size,
        size,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )


def _calculate_histogram_data(
    rgb: np.ndarray,
) -> tuple[list[np.ndarray], np.ndarray, tuple[float, float, float]]:
    """Count all rendered RGB pixels in bounded row chunks."""
    if rgb.ndim != 3 or rgb.shape[2] < 3:
        raise ValueError(f"Expected an RGB array, got shape {rgb.shape!r}")
    if rgb.dtype != np.uint8:
        rgb = np.clip(rgb[:, :, :3], 0, 255).astype(np.uint8)

    counts = [np.zeros(256, dtype=np.int64) for _ in range(3)]
    luminance_counts = np.zeros(256, dtype=np.int64)
    black_pixels = highlight_pixels = midtone_pixels = 0
    height, width = rgb.shape[:2]
    for top in range(0, height, 256):
        block = rgb[top : top + 256, :, :3]
        for channel in range(3):
            counts[channel] += np.bincount(
                block[:, :, channel].ravel(), minlength=256
            )

        # Rec. 709 luma on gamma-encoded sRGB display values.
        luma = block[:, :, 0].astype(np.uint32) * 2126
        luma += block[:, :, 1].astype(np.uint32) * 7152
        luma += block[:, :, 2].astype(np.uint32) * 722
        luma //= 10000
        luminance_counts += np.bincount(luma.ravel(), minlength=256)
        black_pixels += int(np.count_nonzero(luma <= 8))
        highlight_pixels += int(np.count_nonzero(luma >= 230))
        midtone_pixels += int(
            np.count_nonzero((luma >= 64) & (luma <= 196))
        )

    total = float(height * width) or 1.0
    return counts, luminance_counts, (
        black_pixels / total * 100.0,
        highlight_pixels / total * 100.0,
        midtone_pixels / total * 100.0,
    )


class _HistogramTaskSignals(QObject):
    ready = Signal(object, object)


class _HistogramTask(QRunnable):
    """Build an exact preview histogram away from the GUI thread."""

    def __init__(
        self,
        cache_key: tuple,
        rgb: np.ndarray | None,
        raster_image: QImage | None,
    ) -> None:
        super().__init__()
        self.cache_key = cache_key
        self.rgb = rgb
        self.raster_image = raster_image
        self.signals = _HistogramTaskSignals()

    def run(self) -> None:
        try:
            rgb = self.rgb
            if rgb is None and self.raster_image is not None:
                image = self.raster_image.convertToFormat(
                    QImage.Format.Format_RGB888
                )
                width, height = image.width(), image.height()
                rows = np.frombuffer(
                    bytes(image.constBits()), dtype=np.uint8
                ).reshape(height, image.bytesPerLine())
                rgb = rows[:, : width * 3].reshape(height, width, 3)
            data = (
                _calculate_histogram_data(rgb)
                if rgb is not None
                else None
            )
        except Exception:
            data = None
        self.signals.ready.emit(self.cache_key, data)


class _SharpnessTaskSignals(QObject):
    ready = Signal(str, object)


class _SharpnessTask(QRunnable):
    """Score one photo original away from the GUI thread."""

    def __init__(self, path: str) -> None:
        super().__init__()
        self.path = path
        self.signals = _SharpnessTaskSignals()

    def run(self) -> None:
        try:
            result = score_photo(self.path)
        except Exception:
            result = None
        self.signals.ready.emit(self.path, result)


class ThumbnailLoader(QThread):
    """Decodes folder thumbnails and blur scores away from the GUI thread."""

    ready = Signal(int, int, QImage, object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._mutex = QMutex()
        self._wait = QWaitCondition()
        self._jobs: list[tuple[int, int, Path]] = []
        self._generation = 0
        self._stopping = False

    def request(self, generation: int, jobs: list[tuple[int, Path]]) -> None:
        with QMutexLocker(self._mutex):
            self._generation = generation
            self._jobs = [
                (generation, index, path) for index, path in jobs
            ]
            self._wait.wakeAll()

    def clear(self) -> None:
        with QMutexLocker(self._mutex):
            self._jobs.clear()

    def stop(self) -> None:
        with QMutexLocker(self._mutex):
            self._stopping = True
            self._jobs.clear()
            self._wait.wakeAll()
        self.wait(3000)

    def run(self) -> None:
        while True:
            with QMutexLocker(self._mutex):
                while not self._stopping and not self._jobs:
                    self._wait.wait(self._mutex)
                if self._stopping:
                    return
                generation, index, path = self._jobs.pop(0)
            image = _thumbnail_image(path)
            result = (
                analyze_photo_image(path, image)
                if not image.isNull()
                else None
            )
            self.ready.emit(generation, index, image, result)


class SlimScrollBar(QScrollBar):
    """Vertical scrollbar with a short floating thumb that travels the track.

    Qt sizes the native thumb from the visible/total ratio, so a folder with
    a few thumbnails gets a thumb that runs nearly the whole card and only
    moves a short distance. This bar draws its own thumb at 40 % of the
    native length and maps it across the full groove, so the thumb's travel
    stays comfortable; dragging is handled here so the pointer remains glued
    to the drawn thumb instead of the native slider rectangle.
    """

    _SHORT_FACTOR = 0.4
    _MIN_THUMB = 26.0

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(Qt.Orientation.Vertical, parent)
        self._hover = False
        self._dragging = False
        self._drag_offset = 0.0
        self._track_top = 2.0
        self._track_bottom = 2.0

    def set_track_margins(self, top: float, bottom: float) -> None:
        """Inset the groove so it lines up with the thumbnails themselves."""
        self._track_top = max(0.0, float(top))
        self._track_bottom = max(0.0, float(bottom))
        self.update()

    def _track_rect(self) -> QRectF:
        height = float(self.height()) - self._track_top - self._track_bottom
        return QRectF(
            0.0, self._track_top, float(self.width()), max(0.0, height)
        )

    def _slider_rect(self) -> QRect:
        """The native slider rect, used only to derive the thumb length."""
        option = QStyleOptionSlider()
        self.initStyleOption(option)
        return self.style().subControlRect(
            QStyle.ComplexControl.CC_ScrollBar,
            option,
            QStyle.SubControl.SC_ScrollBarSlider,
            self,
        )

    def _thumb_height(self) -> float:
        track = self._track_rect()
        native = self._slider_rect().height()
        height = (
            max(self._MIN_THUMB, native * self._SHORT_FACTOR)
            if native > 0
            else self._MIN_THUMB
        )
        return min(track.height(), height)

    def _thumb_rect(self) -> QRectF:
        track = self._track_rect()
        height = self._thumb_height()
        span = self.maximum() - self.minimum()
        fraction = (self.value() - self.minimum()) / span if span > 0 else 0.0
        top = track.top() + (track.height() - height) * fraction
        return QRectF(track.left(), top, track.width(), height)

    def _value_at(self, thumb_top: float) -> int:
        track = self._track_rect()
        height = self._thumb_height()
        span = track.height() - height
        if span <= 0:
            return self.minimum()
        fraction = (thumb_top - track.top()) / span
        fraction = max(0.0, min(1.0, fraction))
        value = self.minimum() + round(fraction * (self.maximum() - self.minimum()))
        return int(value)

    def enterEvent(self, event) -> None:
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if (
            event.button() != Qt.MouseButton.LeftButton
            or self.maximum() <= self.minimum()
        ):
            super().mousePressEvent(event)
            return
        thumb = self._thumb_rect()
        if thumb.contains(event.position()):
            self._dragging = True
            self._drag_offset = event.position().y() - thumb.top()
            self.setSliderDown(True)
            self.update()
            event.accept()
            return
        step = self.pageStep() if event.position().y() > thumb.center().y() else -self.pageStep()
        self.setValue(max(self.minimum(), min(self.maximum(), self.value() + step)))
        event.accept()

    def mouseMoveEvent(self, event) -> None:
        if self._dragging:
            self.setValue(self._value_at(event.position().y() - self._drag_offset))
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._dragging and event.button() == Qt.MouseButton.LeftButton:
            self._dragging = False
            self.setSliderDown(False)
            self.update()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:
        if self.maximum() <= self.minimum():
            return
        thumb = self._thumb_rect()
        width = max(3.0, thumb.width() - 2.0)
        rect = QRectF(
            (self.width() - width) / 2.0, thumb.top(), width, thumb.height()
        )
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        active = self._hover or self.isSliderDown()
        painter.setBrush(QColor("#5B6373") if active else QColor("#4A5160"))
        radius = width / 2.0
        painter.drawRoundedRect(rect, radius, radius)
        painter.end()


class SmoothScrollArea(QScrollArea):
    """Scroll area whose wheel scrolling glides instead of snapping."""

    _WHEEL_STEP = 44.0
    _SCROLL_MS = 190

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._scroll_anim = QVariantAnimation(self)
        self._scroll_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._scroll_anim.valueChanged.connect(self._on_scroll_value)
        self._scroll_target = 0.0

    def _on_scroll_value(self, value) -> None:
        self.verticalScrollBar().setValue(int(round(float(value))))

    def stop_scroll(self) -> None:
        """Cancel a running glide (used when the card's content changes)."""
        if self._scroll_anim.state() == QAbstractAnimation.State.Running:
            self._scroll_anim.stop()
        self._scroll_target = float(self.verticalScrollBar().value())

    def wheelEvent(self, event: QWheelEvent) -> None:
        bar = self.verticalScrollBar()
        angle = event.angleDelta().y()
        pixels = event.pixelDelta().y()
        if bar.maximum() <= bar.minimum() or (angle == 0 and pixels == 0):
            super().wheelEvent(event)
            return
        step = (
            -float(pixels)
            if pixels
            else -angle / 120.0 * self._WHEEL_STEP
        )
        anim = self._scroll_anim
        running = anim.state() == QAbstractAnimation.State.Running
        base = self._scroll_target if running else float(bar.value())
        target = max(
            float(bar.minimum()),
            min(float(bar.maximum()), base + step),
        )
        self._scroll_target = target
        start = float(bar.value())
        if abs(target - start) < 0.5:
            event.accept()
            return
        anim.stop()
        distance = abs(target - start)
        anim.setDuration(
            min(260, max(140, int(120 + distance * 0.7)))
        )
        anim.setStartValue(start)
        anim.setEndValue(target)
        anim.start()
        event.accept()


class SmoothThumbnailList(QListWidget):
    """Thumbnail grid whose wheel scrolls by short pixels with a short glide."""

    _SCROLL_MS = 200
    _WHEEL_STEP = 36.0
    _TICK_MS = 8
    _WHEEL_MIN_MS = 150.0
    _WHEEL_MAX_MS = 240.0

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._scroll_anim = QVariantAnimation(self)
        self._scroll_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._scroll_anim.valueChanged.connect(self._on_scroll_value)
        # Wheel scrolling uses a fine 8 ms tick instead of Qt's 16 ms
        # animation driver, so the glide stays smooth on high-refresh
        # displays and under quick repeated notches.
        self._wheel_timer = QTimer(self)
        self._wheel_timer.setInterval(self._TICK_MS)
        self._wheel_timer.timeout.connect(self._on_wheel_tick)
        self._wheel_clock = QElapsedTimer()
        self._wheel_start = 0.0
        self._wheel_target = 0.0
        self._wheel_duration = self._WHEEL_MIN_MS
        # Hover enlargement for the thumbnail card under the pointer.
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self._hover_row = -1
        self._hover_active_row = -1
        self._hover_progress = 0.0
        self._hover_in_anim: QVariantAnimation | None = None
        self._hover_fade: dict[int, float] = {}
        self._hover_out_anims: dict[int, QVariantAnimation] = {}

    _HOVER_IN_MS = 240
    _HOVER_OUT_MS = 220

    def reset_hover(self) -> None:
        if self._hover_in_anim is not None:
            self._hover_in_anim.stop()
            self._hover_in_anim.deleteLater()
            self._hover_in_anim = None
        for anim in list(self._hover_out_anims.values()):
            anim.stop()
            anim.deleteLater()
        self._hover_out_anims.clear()
        self._hover_fade.clear()
        self._hover_row = -1
        self._hover_active_row = -1
        self._hover_progress = 0.0
        self.viewport().update()

    def hover_progress_for(self, row: int) -> float:
        if row == self._hover_row:
            return self._hover_progress
        return self._hover_fade.get(row, 0.0)

    def restore_hover_state(self, row: int, progress: float) -> None:
        """Keep the hovered card's scale/progress intact across a rebuild."""
        if self._hover_in_anim is not None:
            self._hover_in_anim.stop()
            self._hover_in_anim.deleteLater()
            self._hover_in_anim = None
        for anim in list(self._hover_out_anims.values()):
            anim.stop()
            anim.deleteLater()
        self._hover_out_anims.clear()
        self._hover_fade.clear()
        self._hover_row = row
        self._hover_active_row = row
        self._hover_progress = max(0.0, min(1.0, float(progress))) if row >= 0 else 0.0
        self.viewport().update()

    def _animate_hover_in(self, target: float) -> None:
        if self._hover_in_anim is not None:
            self._hover_in_anim.stop()
            self._hover_in_anim.deleteLater()
            self._hover_in_anim = None
        anim = QVariantAnimation(self)
        anim.setDuration(self._HOVER_IN_MS)
        anim.setEasingCurve(QEasingCurve.Type.InOutCubic)
        anim.setStartValue(float(self._hover_progress))
        anim.setEndValue(float(target))
        anim.valueChanged.connect(self._on_hover_in_value)
        anim.finished.connect(lambda current=anim: self._finish_hover_in(current))
        self._hover_in_anim = anim
        anim.start()
        self.viewport().update()

    def _on_hover_in_value(self, value) -> None:
        self._hover_progress = float(value)
        self.viewport().update()

    def _finish_hover_in(self, anim: QVariantAnimation) -> None:
        if self._hover_in_anim is anim:
            self._hover_in_anim = None
            if self._hover_active_row >= 0 and self._hover_row == self._hover_active_row:
                self._hover_progress = 1.0
        anim.deleteLater()
        self.viewport().update()

    def _cancel_fade_out(self, row: int) -> None:
        anim = self._hover_out_anims.pop(row, None)
        if anim is not None:
            anim.stop()
            anim.deleteLater()
        self._hover_fade.pop(row, None)

    def _start_fade_out(self, row: int, progress: float) -> None:
        self._cancel_fade_out(row)
        self._hover_fade[row] = float(progress)
        anim = QVariantAnimation(self)
        anim.setDuration(self._HOVER_OUT_MS)
        anim.setEasingCurve(QEasingCurve.Type.InOutCubic)
        anim.setStartValue(float(progress))
        anim.setEndValue(0.0)
        anim.valueChanged.connect(
            lambda value, target_row=row: self._on_fade_out_value(target_row, value)
        )
        anim.finished.connect(
            lambda current=anim, target_row=row: self._finish_fade_out(target_row, current)
        )
        self._hover_out_anims[row] = anim
        anim.start()
        self.viewport().update()

    def _on_fade_out_value(self, row: int, value) -> None:
        if row in self._hover_fade:
            self._hover_fade[row] = float(value)
            self.viewport().update()

    def _finish_fade_out(self, row: int, anim: QVariantAnimation) -> None:
        if self._hover_out_anims.get(row) is anim:
            self._hover_out_anims.pop(row, None)
            self._hover_fade.pop(row, None)
        anim.deleteLater()
        self.viewport().update()

    def _start_leaving_current(self) -> None:
        if self._hover_in_anim is not None:
            self._hover_in_anim.stop()
            self._hover_in_anim.deleteLater()
            self._hover_in_anim = None
        if self._hover_row >= 0 and self._hover_progress > 0.001:
            # Keep animating the card that was hovered so moving away (also
            # vertically between cards) eases it back instead of snapping.
            self._start_fade_out(self._hover_row, self._hover_progress)
        self._hover_row = -1
        self._hover_progress = 0.0
        self.viewport().update()

    def _set_hover_row(self, row: int) -> None:
        if row == self._hover_active_row:
            return
        self._hover_active_row = row
        if row < 0:
            self._start_leaving_current()
            return
        # Starting to hover a new row: ease the previous hovered card out
        # while the new one eases in, even when moving up/down between cards.
        if self._hover_row >= 0 and self._hover_row != row:
            if self._hover_in_anim is not None:
                self._hover_in_anim.stop()
                self._hover_in_anim.deleteLater()
                self._hover_in_anim = None
            if self._hover_progress > 0.001:
                self._start_fade_out(self._hover_row, self._hover_progress)
            self._hover_row = -1
            self._hover_progress = 0.0
        if row in self._hover_fade:
            self._hover_progress = self._hover_fade[row]
            self._cancel_fade_out(row)
        self._hover_row = row
        self._animate_hover_in(1.0)

    def mouseMoveEvent(self, event) -> None:
        super().mouseMoveEvent(event)
        index = self.indexAt(event.position().toPoint())
        self._set_hover_row(index.row() if index.isValid() else -1)

    def viewportEvent(self, event) -> bool:
        if event.type() == QEvent.Type.Leave:
            self._set_hover_row(-1)
        return super().viewportEvent(event)

    def stop_wheel_scroll(self) -> None:
        self._wheel_timer.stop()

    def _on_scroll_value(self, value) -> None:
        self.verticalScrollBar().setValue(int(round(float(value))))

    def select_item_smooth(self, item: QListWidgetItem) -> None:
        """Select an item and glide it to the center without a Qt jump."""
        bar = self.verticalScrollBar()
        self._wheel_timer.stop()
        self._scroll_anim.stop()
        start = bar.value()
        item_rect = self.visualItemRect(item)
        if not item_rect.isValid():
            self.setCurrentItem(item)
            self.scrollToItem(item, QListView.ScrollHint.PositionAtCenter)
            return
        target = start + item_rect.center().y() - self.viewport().height() // 2
        target = max(bar.minimum(), min(bar.maximum(), target))
        self.setCurrentItem(item)
        # setCurrentItem may scroll to ensure visibility; restore the prior
        # offset in the same event turn, then animate to the computed target.
        bar.setValue(start)
        if target == start:
            return
        animation = self._scroll_anim
        animation.setDuration(min(360, max(180, abs(target - start) // 2)))
        animation.setStartValue(float(start))
        animation.setEndValue(float(target))
        animation.start()

    def wheelEvent(self, event) -> None:
        bar = self.verticalScrollBar()
        delta = event.angleDelta().y()
        if delta == 0 or bar.maximum() <= bar.minimum():
            super().wheelEvent(event)
            return
        base = (
            self._wheel_target
            if self._wheel_timer.isActive()
            else float(bar.value())
        )
        target = base - delta / 120.0 * self._WHEEL_STEP
        target = max(float(bar.minimum()), min(float(bar.maximum()), target))
        if abs(target - self._wheel_target) < 1e-6 and not self._wheel_timer.isActive():
            event.accept()
            return
        self._set_hover_row(-1)
        self._wheel_start = float(bar.value())
        self._wheel_target = target
        distance = abs(target - self._wheel_start)
        self._wheel_duration = min(
            self._WHEEL_MAX_MS,
            max(self._WHEEL_MIN_MS, 120.0 + distance * 0.8),
        )
        self._wheel_clock.restart()
        if not self._wheel_timer.isActive():
            self._wheel_timer.start()
        event.accept()

    def _on_wheel_tick(self) -> None:
        elapsed = float(self._wheel_clock.elapsed())
        progress = elapsed / max(1.0, self._wheel_duration)
        if progress >= 1.0:
            self.verticalScrollBar().setValue(int(round(self._wheel_target)))
            self._wheel_timer.stop()
            return
        eased = 1.0 - (1.0 - progress) ** 3
        value = self._wheel_start + (self._wheel_target - self._wheel_start) * eased
        self.verticalScrollBar().setValue(int(round(value)))


_STACK_LEN_ROLE = Qt.ItemDataRole.UserRole + 2
_STACK_EXPANDED_ROLE = Qt.ItemDataRole.UserRole + 3
_MEMBER_INDEX_ROLE = Qt.ItemDataRole.UserRole + 4
_STACK_INDEX_ROLE = Qt.ItemDataRole.UserRole + 5
_BLURRY_ROLE = Qt.ItemDataRole.UserRole + 6
_SHARPNESS_ROLE = Qt.ItemDataRole.UserRole + 7
_THUMB_PIXMAP_ROLE = Qt.ItemDataRole.UserRole + 8
_FORMAT_LABEL_ROLE = Qt.ItemDataRole.UserRole + 9
_FILENAME_ROLE = Qt.ItemDataRole.UserRole + 10
_ROW_FACTOR_ROLE = Qt.ItemDataRole.UserRole + 11

_FORMAT_LABELS = {
    ".jpg": "JPEG",
    ".jpeg": "JPEG",
    ".raf": "RAF RAW",
    ".dng": "DNG RAW",
    ".cr2": "CR2 RAW",
    ".cr3": "CR3 RAW",
    ".nef": "NEF RAW",
    ".arw": "ARW RAW",
    ".rw2": "RW2 RAW",
    ".heic": "HEIC",
    ".heif": "HEIF",
    ".png": "PNG",
    ".tif": "TIFF",
    ".tiff": "TIFF",
    ".bmp": "BMP",
    ".webp": "WebP",
    ".gif": "GIF",
}


def _format_label(path: Path) -> str:
    suffix = path.suffix.lower()
    return _FORMAT_LABELS.get(suffix, suffix.lstrip(".").upper() or "IMAGE")


class _ThumbnailDelegate(QStyledItemDelegate):
    """Draw thumbnails, burst-stack badges and hover/selected captions."""

    _FOOTER = 20.0
    _ROW_GAP = 10.0
    _BLUR_LABEL = "清晰度可能较低"
    _SCALE_BOOST = 0.03

    @classmethod
    def card_scale(cls, selected: bool, hover_progress: float) -> float:
        boost = 1.0 if selected else max(0.0, min(1.0, float(hover_progress)))
        return 1.0 + cls._SCALE_BOOST * boost

    @staticmethod
    def _scaled_rect(rect: QRectF, factor: float) -> QRectF:
        if factor <= 1.0001:
            return QRectF(rect)
        center = rect.center()
        width = rect.width() * factor
        height = rect.height() * factor
        return QRectF(
            center.x() - width / 2.0,
            center.y() - height / 2.0,
            width,
            height,
        )

    @staticmethod
    def expand_hit_rect(cell: QRectF) -> QRectF:
        return QRectF(cell.right() - 31.0, cell.top() + 5.0, 26.0, 26.0)

    @classmethod
    def _raw_row_metrics(cls, view, index) -> tuple[int, float]:
        row_width = max(1, view.viewport().width() - 8) if isinstance(view, QListView) else 145
        image = index.data(Qt.ItemDataRole.UserRole + 1)
        image_height = 96.0
        if isinstance(image, QImage) and not image.isNull() and image.width() > 0:
            image_height = min(112.0, (row_width - 8.0) * image.height() / image.width())
            image_height = max(56.0, image_height)
        return row_width, image_height + 12.0 + cls._FOOTER

    def sizeHint(self, option, index) -> QSize:
        row_width, base_height = self._raw_row_metrics(option.widget, index)
        full_height = base_height + self._ROW_GAP
        factor = index.data(_ROW_FACTOR_ROLE)
        if factor is not None:
            value = max(0.0, min(1.0, float(factor)))
            if value <= 0.004:
                return QSize(row_width, 0)
            return QSize(row_width, max(1, int(round(full_height * value))))
        return QSize(row_width, int(round(full_height)))

    def paint(self, painter, option, index) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        view = option.widget
        raw_cell = QRectF(option.rect)
        factor = index.data(_ROW_FACTOR_ROLE)
        _row_w, base_height = self._raw_row_metrics(view, index)
        if factor is not None:
            value = max(0.0, min(1.0, float(factor)))
            if value <= 0.004:
                painter.restore()
                return
            cell = QRectF(
                raw_cell.left(), raw_cell.top(), raw_cell.width(), base_height
            )
            clip_rect = raw_cell.adjusted(-2.0, 0.0, 2.0, 0.0)
        else:
            cell = QRectF(
                raw_cell.left(), raw_cell.top(), raw_cell.width(), base_height
            )
            clip_rect = raw_cell.adjusted(-2.0, -2.0, 2.0, 2.0)
        member_index = index.data(_MEMBER_INDEX_ROLE) or 0
        stack_len = index.data(_STACK_LEN_ROLE) or 1
        expanded = bool(index.data(_STACK_EXPANDED_ROLE))
        blurry = bool(index.data(_BLURRY_ROLE))
        indent = 10.0 if (
            member_index > 0 or (expanded and stack_len > 1)
        ) else 0.0
        stack_cover = member_index == 0 and stack_len > 1
        collapsed_cover = stack_cover and not expanded
        tile_width = max(1.0, cell.width() - 8.0 - indent)
        tile_height = max(1.0, cell.height() - 12.0 - self._FOOTER)
        area_center_y = cell.top() + 6.0 + tile_height / 2.0
        rect = QRectF(0.0, 0.0, tile_width, tile_height)
        rect.moveCenter(QPointF(cell.center().x(), area_center_y))
        if indent:
            rect.moveLeft(rect.left() + indent)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        if isinstance(view, QListView):
            selected = selected or view.currentIndex() == index
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        hover_progress = 1.0 if hovered else 0.0
        if isinstance(view, SmoothThumbnailList):
            hover_progress = view.hover_progress_for(index.row())
        boost = 1.0 if selected else hover_progress
        scale_factor = self.card_scale(selected, hover_progress)
        inner = QRectF(rect)
        if collapsed_cover:
            # Leave room on the right/bottom for the visible stack sheets.
            inner.setRight(rect.right() - 9.0)
            inner.setBottom(rect.bottom() - 9.0)
        image_rect = QRectF(inner)

        # The expanded-stack rail stays fixed while the card itself scales
        # and spans every member row, including the first image.
        if expanded and stack_len > 1:
            rail_pen = QPen(QColor("#2B4C90"), 2.0)
            rail_pen.setCapStyle(Qt.PenCapStyle.FlatCap)
            painter.setPen(rail_pen)
            rail_top = (
                cell.top() + 6.0
                if member_index == 0
                else cell.top() - 8.0
            )
            rail_bottom = (
                cell.bottom() - 6.0
                if member_index == stack_len - 1
                else cell.bottom() + 8.0
            )
            painter.drawLine(
                QPointF(cell.left() + 4.0, rail_top),
                QPointF(cell.left() + 4.0, rail_bottom),
            )

        painter.save()
        painter.setClipRect(clip_rect)
        if scale_factor > 1.0001:
            # Scale the whole card around the exact centre of its slot; the
            # anchor never moves during the animation, so it cannot drift
            # sideways while growing.
            anchor = cell.center()
            painter.translate(anchor.x(), anchor.y())
            painter.scale(scale_factor, scale_factor)
            painter.translate(-anchor.x(), -anchor.y())
        thumbnail = index.data(Qt.ItemDataRole.UserRole + 1)
        cached_pixmap = index.data(_THUMB_PIXMAP_ROLE)
        if isinstance(cached_pixmap, QPixmap) and not cached_pixmap.isNull():
            dpr = cached_pixmap.devicePixelRatio() or 1.0
            logical_w = cached_pixmap.width() / dpr
            logical_h = cached_pixmap.height() / dpr
            scale = min(inner.width() / logical_w, inner.height() / logical_h)
            target = QRectF(
                0.0, 0.0, logical_w * scale, logical_h * scale
            )
            target.moveCenter(inner.center())
            image_rect = target
            if collapsed_cover:
                self._draw_stack_sheets(painter, target)
            if abs(scale - 1.0) < 0.025:
                painter.drawPixmap(target.topLeft(), cached_pixmap)
            else:
                painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
                painter.drawPixmap(target, cached_pixmap, QRectF(cached_pixmap.rect()))
        elif isinstance(thumbnail, QImage) and not thumbnail.isNull():
            scale = min(
                inner.width() / thumbnail.width(),
                inner.height() / thumbnail.height(),
            )
            target = QRectF(
                0.0,
                0.0,
                thumbnail.width() * scale,
                thumbnail.height() * scale,
            )
            target.moveCenter(inner.center())
            image_rect = target
            if collapsed_cover:
                self._draw_stack_sheets(painter, target)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            painter.drawImage(target, thumbnail, QRectF(thumbnail.rect()))
        else:
            icon = index.data(Qt.ItemDataRole.DecorationRole)
            pixmap = icon.pixmap(QSize(512, 512)) if isinstance(icon, QIcon) else QPixmap()
            if pixmap.isNull() or pixmap.width() <= 0 or pixmap.height() <= 0:
                painter.fillRect(inner, QColor("#161B23"))
            else:
                scale = min(
                    inner.width() / pixmap.width(),
                    inner.height() / pixmap.height(),
                )
                target = QRectF(
                    0.0,
                    0.0,
                    pixmap.width() * scale,
                    pixmap.height() * scale,
                )
                target.moveCenter(inner.center())
                image_rect = target
                painter.drawPixmap(target, pixmap, QRectF(pixmap.rect()))
        if boost > 0.01:
            self._draw_card_caption(
                painter, image_rect, index, min(1.0, float(boost))
            )
        # Badges live in the dedicated footer strip below the picture so
        # they never cover image content.
        right_offset = 7.0
        if blurry:
            blur_width = self._draw_blur_badge(painter, cell, right_offset)
            right_offset += blur_width + 4.0
        if stack_len > 1 and member_index == 0:
            if expanded:
                self._draw_stack_badge(
                    painter, cell, f"1/{stack_len}", accent=False,
                    right_offset=right_offset,
                )
                self._draw_expand_button(painter, cell, True)
            else:
                self._draw_stack_badge(
                    painter, cell, f"{stack_len} 张", accent=True,
                    right_offset=right_offset,
                )
                self._draw_expand_button(painter, cell, False)
        elif stack_len > 1:
            self._draw_stack_badge(
                painter, cell, f"{member_index + 1}/{stack_len}", accent=False,
                right_offset=right_offset,
            )
        painter.restore()
        painter.restore()

    @staticmethod
    def _draw_card_caption(
        painter: QPainter, image_rect: QRectF, index, opacity: float
    ) -> None:
        """Reveal a compact info plate at the hovered/selected card's corner."""
        if image_rect.width() < 44.0 or image_rect.height() < 34.0:
            return
        filename = str(index.data(_FILENAME_ROLE) or "")
        format_label = str(index.data(_FORMAT_LABEL_ROLE) or "")
        if not filename and not format_label:
            return
        painter.save()
        painter.setOpacity(max(0.0, min(1.0, opacity)))
        painter.setClipRect(image_rect)
        name_font = QFont(painter.font())
        name_font.setPixelSize(10)
        name_font.setWeight(QFont.Weight.DemiBold)
        fmt_font = QFont(painter.font())
        fmt_font.setPixelSize(9)
        fmt_font.setWeight(QFont.Weight.Medium)
        name_metrics = QFontMetricsF(name_font)
        fmt_metrics = QFontMetricsF(fmt_font)
        margin = 5.0
        max_plate_w = max(1.0, image_rect.width() - margin * 2.0)
        plate_h = 29.0
        content_w = max(
            name_metrics.horizontalAdvance(filename),
            fmt_metrics.horizontalAdvance(format_label),
        )
        plate_w = min(max_plate_w, content_w + 12.0)
        plate = QRectF(
            image_rect.left() + margin,
            image_rect.bottom() - margin - plate_h,
            plate_w,
            plate_h,
        )
        if plate.top() < image_rect.top():
            plate.setTop(image_rect.top() + 1.0)
        painter.setPen(QPen(QColor(255, 255, 255, 32), 1.0))
        painter.setBrush(QColor(16, 20, 28, 208))
        painter.drawRoundedRect(plate, 6.0, 6.0)
        text_left = plate.left() + 6.0
        text_width = max(8.0, plate.width() - 12.0)
        painter.setFont(name_font)
        painter.setPen(QColor("#F5F8FC"))
        elided = name_metrics.elidedText(
            filename, Qt.TextElideMode.ElideMiddle, text_width
        )
        painter.drawText(
            QRectF(text_left, plate.top() + 3.0, text_width, 13.0),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            elided,
        )
        painter.setFont(fmt_font)
        painter.setPen(QColor("#B9C7DD"))
        painter.drawText(
            QRectF(text_left, plate.top() + 15.5, text_width, 11.0),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            format_label,
        )
        painter.restore()

    @staticmethod
    def _draw_stack_sheets(painter: QPainter, target: QRectF) -> None:
        """Clearly visible stacked-card layers peeking out behind the cover."""
        painter.setPen(QPen(QColor("#7C8EAD"), 1.0))
        painter.setBrush(QColor("#35415A"))
        painter.drawRect(target.translated(9.0, 9.0))
        painter.setPen(QPen(QColor("#586883"), 1.0))
        painter.setBrush(QColor("#232C3D"))
        painter.drawRect(target.translated(4.5, 4.5))

    @staticmethod
    def _badge_rect(cell: QRectF, width: float, right_offset: float) -> QRectF:
        return QRectF(
            cell.right() - right_offset - width,
            cell.bottom() - 19.0,
            width,
            18.0,
        )

    @staticmethod
    def _draw_stack_badge(
        painter: QPainter, cell: QRectF, text: str, *, accent: bool,
        right_offset: float = 7.0,
    ) -> float:
        font = painter.font()
        font.setPixelSize(10)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        metrics = QFontMetricsF(font)
        width = metrics.horizontalAdvance(text) + 12.0
        rect = _ThumbnailDelegate._badge_rect(cell, width, right_offset)
        if accent:
            painter.setPen(QPen(QColor(86, 138, 255, 190), 1.0))
            painter.setBrush(QColor(16, 24, 42, 232))
            ink = QColor("#DCE7FF")
        else:
            painter.setPen(QPen(QColor(120, 132, 150, 150), 1.0))
            painter.setBrush(QColor(18, 23, 31, 220))
            ink = QColor("#C1C8D4")
        painter.drawRoundedRect(rect, 9.0, 9.0)
        painter.setPen(ink)
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
        return width

    @staticmethod
    def _draw_blur_badge(
        painter: QPainter, cell: QRectF, right_offset: float = 7.0
    ) -> float:
        text = _ThumbnailDelegate._BLUR_LABEL
        font = painter.font()
        font.setPixelSize(10)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        metrics = QFontMetricsF(font)
        width = metrics.horizontalAdvance(text) + 12.0
        rect = _ThumbnailDelegate._badge_rect(cell, width, right_offset)
        painter.setPen(QPen(QColor(255, 148, 110, 190), 1.0))
        painter.setBrush(QColor(190, 62, 42, 236))
        painter.drawRoundedRect(rect, 9.0, 9.0)
        painter.setPen(QColor("#FFF1EA"))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
        return width

    @classmethod
    def _draw_expand_button(
        cls, painter: QPainter, cell: QRectF, expanded: bool
    ) -> None:
        rect = cls.expand_hit_rect(cell)
        center = rect.center()
        painter.setPen(QPen(QColor(86, 138, 255, 190), 1.0))
        painter.setBrush(QColor(15, 21, 32, 232))
        painter.drawEllipse(center, 10.0, 10.0)
        icon = icons.icon_pixmap(
            "chevron_down" if expanded else "chevron_right", "#DCE7FF", 12
        )
        painter.drawPixmap(
            QRectF(center.x() - 6.0, center.y() - 6.0, 12.0, 12.0),
            icon,
            QRectF(icon.rect()),
        )


class ActiveCapsuleGroup(QWidget):
    """Paint one shared capsule behind each adjacent run of open panels."""

    # Same translucent white as the hover selection so open/pressed buttons
    # read with the same light glass tint instead of a dark fill.
    _FILL = QColor(255, 255, 255, 18)

    def __init__(self, container: QWidget, buttons: tuple[QPushButton, ...]) -> None:
        super().__init__(container)
        self._container = container
        self._buttons = buttons
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setGeometry(container.rect())
        container.installEventFilter(self)
        for button in buttons:
            button.installEventFilter(self)
        self.lower()

    def eventFilter(self, obj, event) -> bool:
        kind = event.type()
        if obj is self._container and kind in (
            QEvent.Type.Resize,
            QEvent.Type.LayoutRequest,
        ):
            self.setGeometry(self._container.rect())
            self.update()
        elif obj in self._buttons and kind in (
            QEvent.Type.DynamicPropertyChange,
            QEvent.Type.Move,
            QEvent.Type.Resize,
            QEvent.Type.Show,
            QEvent.Type.Hide,
        ):
            self.update()
        return False

    def paintEvent(self, event) -> None:
        runs: list[list[QPushButton]] = []
        for index, button in enumerate(self._buttons):
            if button.property("active") is True:
                if (
                    not runs
                    or index != self._buttons.index(runs[-1][-1]) + 1
                ):
                    runs.append([button])
                else:
                    runs[-1].append(button)

        if not runs:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._FILL)
        for run in runs:
            first = run[0].mapTo(self._container, QPoint(0, 0))
            last = run[-1].mapTo(self._container, QPoint(0, 0))
            rect = QRectF(
                float(first.x()),
                float(first.y()),
                float(last.x() + run[-1].width() - first.x()),
                float(run[0].height()),
            )
            radius = min(12.0, rect.height() / 2.0)
            painter.drawRoundedRect(rect, radius, radius)
        painter.end()


class SideCard(QFrame):
    """Frosted floating card with a reusable opacity transition."""

    visibility_finished = Signal(bool)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("sidePanel")
        self._visibility_effect = QGraphicsOpacityEffect(self)
        self._visibility_effect.setOpacity(1.0)
        self.setGraphicsEffect(self._visibility_effect)
        self._visibility_animation = QVariantAnimation(self)
        self._visibility_animation.setDuration(170)
        self._visibility_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._visibility_animation.valueChanged.connect(
            self._visibility_effect.setOpacity
        )
        self._visibility_animation.finished.connect(self._finish_visibility)
        self._visibility_target = True

    def begin_motion(self) -> None:
        # Keep hover and selection states live while the image is being panned.
        # Snapshotting child widgets froze those states as grey rectangles.
        return

    def end_motion(self) -> None:
        return

    def set_animated_visible(self, visible: bool) -> None:
        was_visible = self.isVisible()
        self._visibility_animation.stop()
        self._visibility_target = bool(visible)
        effect = self._visibility_effect
        if visible:
            if not was_visible:
                effect.setOpacity(0.0)
            self.show()
        elif not was_visible:
            effect.setOpacity(0.0)
            self.visibility_finished.emit(False)
            return

        start = effect.opacity()
        target = 1.0 if visible else 0.0
        if abs(start - target) < 0.01:
            effect.setOpacity(target)
            if not visible:
                self.hide()
            self.visibility_finished.emit(visible)
            return
        self._visibility_animation.setStartValue(start)
        self._visibility_animation.setEndValue(target)
        self._visibility_animation.start()

    def _finish_visibility(self) -> None:
        visible = self._visibility_target
        self._visibility_effect.setOpacity(1.0 if visible else 0.0)
        if not visible:
            self.hide()
        self.visibility_finished.emit(visible)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)


class _MinimalCheckBox(QCheckBox):
    """Compact dark checkbox with a hollow box and a small drawn check mark."""

    _BOX = 14.0
    _TEXT_GAP = 6.0

    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        font = self.font()
        font.setPixelSize(11)
        self.setFont(font)

    def sizeHint(self) -> QSize:
        metrics = QFontMetricsF(self.font())
        width = self._BOX + self._TEXT_GAP + metrics.horizontalAdvance(self.text()) + 2.0
        height = max(20.0, metrics.height() + 4.0)
        return QSize(int(round(width)), int(round(height)))

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def hitButton(self, pos) -> bool:
        return self.rect().contains(pos)

    def enterEvent(self, event) -> None:
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event) -> None:
        super().leaveEvent(event)
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        checked = self.isChecked()
        enabled = self.isEnabled()
        hovered = self.underMouse() and enabled
        top = (self.height() - self._BOX) / 2.0
        box = QRectF(0.5, top + 0.5, self._BOX - 1.0, self._BOX - 1.0)
        if checked:
            border = QColor("#6D94FF") if enabled else QColor("#4A5770")
            fill = QColor(53, 109, 250, 34)
        elif hovered:
            border = QColor("#5E6C82")
            fill = QColor("#19212F")
        else:
            border = QColor("#3A4658")
            fill = QColor("#141A24")
        painter.setPen(QPen(border, 1.2))
        painter.setBrush(fill)
        painter.drawRoundedRect(box, 3.4, 3.4)
        if checked:
            tick = QPen(
                QColor("#A9C4FF") if enabled else QColor("#6C778B"),
                1.6,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin,
            )
            painter.setPen(tick)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            path = QPainterPath()
            cx = box.center().x()
            cy = box.center().y()
            path.moveTo(cx - 2.8, cy + 0.2)
            path.lineTo(cx - 0.8, cy + 2.2)
            path.lineTo(cx + 3.0, cy - 2.3)
            painter.drawPath(path)
        painter.setFont(self.font())
        if not enabled:
            ink = QColor("#5D6574")
        elif checked:
            ink = QColor("#E6EDFF")
        else:
            ink = QColor("#B8BEC9")
        painter.setPen(ink)
        text_rect = QRectF(
            self._BOX + self._TEXT_GAP,
            0.0,
            max(0.0, self.width() - self._BOX - self._TEXT_GAP),
            float(self.height()),
        )
        painter.drawText(
            text_rect,
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            self.text(),
        )
        painter.end()


class _HomeMenuDelegate(QStyledItemDelegate):
    """Full-row painter for the home overflow menu (icon + label)."""

    def __init__(self, view: QWidget) -> None:
        super().__init__(view)
        self._view = view

    def sizeHint(self, option, index) -> QSize:
        return QSize(self._view.width(), int(_HomeMenuView.ROW_HEIGHT))

    def paint(self, painter, option, index) -> None:
        view = self._view
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        cell = QRectF(option.rect)
        highlight = view.highlight_rect()
        if not highlight.isNull():
            overlap = highlight.intersected(cell)
            if not overlap.isEmpty():
                clip_path = QPainterPath()
                clip_path.addRoundedRect(
                    QRectF(view.viewport().rect()),
                    6.0,
                    6.0,
                )
                painter.save()
                painter.setClipPath(clip_path)
                painter.fillRect(overlap, QColor(255, 255, 255, 16))
                painter.restore()
        active = view.active_row() == index.row()
        icon = index.data(Qt.ItemDataRole.DecorationRole)
        has_icon = False
        if isinstance(icon, QIcon):
            pixmap = icon.pixmap(QSize(15, 15))
            if not pixmap.isNull():
                has_icon = True
                icon_rect = QRectF(
                    cell.left() + 10.0,
                    cell.center().y() - 7.5,
                    15.0,
                    15.0,
                )
                painter.drawPixmap(
                    icon_rect, pixmap, QRectF(pixmap.rect())
                )
        font = painter.font()
        font.setPixelSize(11)
        font.setWeight(
            QFont.Weight.Medium if active else QFont.Weight.Normal
        )
        painter.setFont(font)
        painter.setPen(QColor("#E6EDFF") if active else QColor("#B9C1CF"))
        left = 32.0 if has_icon else 10.0
        painter.drawText(
            cell.adjusted(left, 0.0, -8.0, 0.0),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            str(index.data(Qt.ItemDataRole.DisplayRole)),
        )
        painter.restore()


class _HomeMenuView(QListWidget):
    """Compact popup menu matching the sort menu's sliding full-row hover."""

    ROW_HEIGHT = 28.0
    _SLIDE_MS = 160
    activated_data = Signal(str)
    closed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setObjectName("homeMenuView")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setUniformItemSizes(True)
        self.setSpacing(0)
        self.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        self.setStyleSheet(
            "QListWidget#homeMenuView { background:transparent; color:#B9C1CF;"
            " border:none; padding:1px; outline:0; }"
        )
        # A sibling painted behind the transparent viewport gives the rounded
        # dark card background reliably on frameless translucent popups.
        self._card_bg = QFrame(self)
        self._card_bg.setObjectName("homeMenuCard")
        self._card_bg.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents, True
        )
        self._card_bg.setStyleSheet(
            "QFrame#homeMenuCard { background:#141A24;"
            " border:1px solid #283142; border-radius:7px; }"
        )
        self._card_bg.lower()
        self.setItemDelegate(_HomeMenuDelegate(self))
        self._active_row = -1
        self._initial_row = 0
        self._highlight = QRectF()
        self._slide_from = QRectF()
        self._slide_to = QRectF()
        self._anim: QVariantAnimation | None = None
        self.entered.connect(self._on_entered)
        self.itemClicked.connect(self._on_item_clicked)

    def set_entries(
        self,
        entries: list[tuple[str | None, str, str]],
        *,
        width: int | None = None,
        show_icons: bool = True,
        initial_row: int = 0,
    ) -> None:
        self.clear()
        metrics = QFontMetricsF(self.font())
        font = QFont(self.font())
        font.setPixelSize(11)
        metrics = QFontMetricsF(font)
        max_text = 0.0
        for icon_name, text, data in entries:
            icon = (
                icons.icon(icon_name, "#C7CDD7", 15, "#565D6B")
                if show_icons and icon_name
                else QIcon()
            )
            item = QListWidgetItem(icon, text)
            item.setData(Qt.ItemDataRole.UserRole, str(data))
            self.addItem(item)
            max_text = max(max_text, metrics.horizontalAdvance(text))
        left = 32.0 if show_icons else 10.0
        if width is None:
            width = int(math.ceil(left + max_text + 14.0)) + 2
        self._initial_row = max(0, min(len(entries) - 1, int(initial_row)))
        self.setFixedSize(
            max(1, int(width)),
            max(1, len(entries) * int(self.ROW_HEIGHT) + 2),
        )

    def active_row(self) -> int:
        return self._active_row

    def highlight_rect(self) -> QRectF:
        return self._highlight

    def _row_rect(self, row: int) -> QRectF:
        if not 0 <= row < self.count():
            return QRectF()
        rect = self.visualItemRect(self.item(row))
        if not rect.isValid():
            return QRectF(
                0.0,
                float(row) * self.ROW_HEIGHT,
                float(self.viewport().width()),
                float(self.ROW_HEIGHT),
            )
        return QRectF(
            0.0, float(rect.top()), float(self.viewport().width()), float(rect.height())
        )

    def _set_active(self, row: int, *, animate: bool) -> None:
        rect = self._row_rect(row)
        if rect.isNull():
            return
        if row == self._active_row:
            if self._anim is not None or self._highlight == rect:
                return
        if self._anim is not None:
            self._anim.stop()
            self._anim.deleteLater()
            self._anim = None
        if animate and not self._highlight.isNull():
            self._slide_from = QRectF(self._highlight)
            self._slide_to = QRectF(rect)
            self._active_row = row
            anim = QVariantAnimation(self)
            anim.setDuration(self._SLIDE_MS)
            anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            anim.setStartValue(0.0)
            anim.setEndValue(1.0)
            anim.valueChanged.connect(self._on_slide_value)
            anim.finished.connect(lambda current=anim: self._finish_slide(current))
            self._anim = anim
            anim.start()
        else:
            self._active_row = row
            self._highlight = QRectF(rect)
            self.viewport().update()

    def _on_entered(self, index) -> None:
        if index.isValid():
            self._set_active(index.row(), animate=True)

    def mouseMoveEvent(self, event) -> None:
        super().mouseMoveEvent(event)
        index = self.indexAt(event.position().toPoint())
        if index.isValid() and index.row() != self._active_row:
            self._set_active(index.row(), animate=True)

    def _on_slide_value(self, value) -> None:
        t = float(value)
        e = self._slide_from
        s = self._slide_to
        self._highlight = QRectF(
            e.x() + (s.x() - e.x()) * t,
            e.y() + (s.y() - e.y()) * t,
            e.width() + (s.width() - e.width()) * t,
            e.height() + (s.height() - e.height()) * t,
        )
        self.viewport().update()

    def _finish_slide(self, anim: QVariantAnimation) -> None:
        if self._anim is anim:
            self._anim = None
            self._highlight = QRectF(self._slide_to)
        anim.deleteLater()
        self.viewport().update()

    def _on_item_clicked(self, item: QListWidgetItem) -> None:
        if item is None:
            return
        data = item.data(Qt.ItemDataRole.UserRole)
        self.activated_data.emit(str(data or ""))
        self.close()

    def keyPressEvent(self, event) -> None:
        key = event.key()
        if key == Qt.Key.Key_Escape:
            self.close()
            return
        if key in (Qt.Key.Key_Down, Qt.Key.Key_Up):
            step = 1 if key == Qt.Key.Key_Down else -1
            row = max(0, min(self.count() - 1, self._active_row + step))
            self._set_active(row, animate=True)
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if 0 <= self._active_row < self.count():
                self._on_item_clicked(self.item(self._active_row))
            return
        super().keyPressEvent(event)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._card_bg.setGeometry(self.rect())
        self._card_bg.lower()
        self.doItemsLayout()
        self._set_active(self._initial_row, animate=False)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._card_bg.setGeometry(self.rect())
        self._card_bg.lower()
        if self._active_row >= 0:
            self._highlight = self._row_rect(self._active_row)

    def hideEvent(self, event) -> None:
        if self._anim is not None:
            self._anim.stop()
            self._anim.deleteLater()
            self._anim = None
        super().hideEvent(event)
        self.closed.emit()


class _SortCombo(QComboBox):
    """Sort selector whose popup uses the same sliding full-row menu view."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._popup: _HomeMenuView | None = None

    def showPopup(self) -> None:
        if self._popup is not None and self._popup.isVisible():
            return
        entries = [
            (None, self.itemText(index), str(self.itemData(index) or ""))
            for index in range(self.count())
        ]
        if not entries:
            return
        popup = _HomeMenuView(self)
        popup.set_entries(
            entries,
            width=self.width(),
            show_icons=False,
            initial_row=max(0, self.currentIndex()),
        )
        popup.activated_data.connect(self._on_popup_chosen)
        popup.closed.connect(lambda current=popup: self._on_popup_closed(current))
        self._popup = popup
        popup.move(self.mapToGlobal(QPoint(0, self.height() + 2)))
        popup.show()
        popup.raise_()
        popup.setFocus()

    def hidePopup(self) -> None:
        if self._popup is not None:
            self._popup.close()
            self._popup = None

    def _on_popup_chosen(self, data: str) -> None:
        for index in range(self.count()):
            if str(self.itemData(index) or "") == data:
                if index != self.currentIndex():
                    self.setCurrentIndex(index)
                break

    def _on_popup_closed(self, popup: _HomeMenuView) -> None:
        if self._popup is popup:
            self._popup = None
        popup.deleteLater()


class ThumbnailPanel(SideCard):
    """Lazily-filled thumbnail card with burst stacks, sharpness and filters."""

    file_activated = Signal(str)
    threshold_changed = Signal(float)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("sidePanel")
        self._files: list[Path] = []
        self._stacks: list[list[Path]] = []
        self._display_paths: list[Path] = []
        self._capture_times: dict[str, float] = {}
        self._expanded: set[int] = set()
        self._thumb_cache: dict[str, QImage] = {}
        self._pixmap_cache: dict[str, QPixmap] = {}
        self._sharpness_cache: dict[str, SharpnessResult | None] = {}
        self._threshold = DEFAULT_SHARPNESS_THRESHOLD
        self._sort_mode = "time"
        self._filter_low = False
        self._signature: tuple = ()
        self._current: Path | None = None
        self._pending: set[int] = set()
        self._generation = 0
        self._available = 0
        self._rebuild_pending = False
        self._scroll_restore_token = 0
        self._row_anim: QVariantAnimation | None = None
        self._row_anim_stack: int | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        header = QHBoxLayout()
        header.setSpacing(8)
        icon_label = QLabel()
        icon_label.setObjectName("sidePanelIcon")
        icon_label.setFixedSize(20, 20)
        icon_label.setPixmap(
            icons.icon_pixmap("viewer_grid", UI_TOKENS["color"]["accent"], 18)
        )
        icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        header.addWidget(icon_label)
        title = QLabel("缩略图")
        title.setObjectName("sidePanelTitle")
        header.addWidget(title)
        header.addStretch(1)
        self.close_button = HoverFadeButton(hover="#1E2634", radius=7.0)
        self.close_button.setObjectName("sidePanelClose")
        self.close_button.setIcon(icons.icon("close", "#C4CAD4", 17, "#565D6B"))
        self.close_button.setIconSize(QSize(17, 17))
        self.close_button.setFixedSize(28, 28)
        self.close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_button.setToolTip("收起缩略图")
        header.addWidget(self.close_button)
        layout.addLayout(header)

        # ---- Curation controls: sort by sharpness / hide low scores ----
        sort_row = QHBoxLayout()
        sort_row.setSpacing(6)
        sort_label = QLabel("排序")
        sort_label.setStyleSheet("color:#8A919D; font-size:11px;")
        sort_row.addWidget(sort_label)
        self.sort_combo = _SortCombo()
        self.sort_combo.setObjectName("thumbSortCombo")
        self.sort_combo.setFixedHeight(24)
        self.sort_combo.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sort_combo.addItem("拍摄时间", "time")
        self.sort_combo.addItem("文件名", "name")
        self.sort_combo.addItem("清晰度（高→低）", "sharpness")
        self.sort_combo.setStyleSheet(
            "QComboBox { background:#141A24; color:#D5DBE6;"
            " border:1px solid #232C3C; border-radius:6px;"
            " padding:1px 6px; font-size:11px; }"
            "QComboBox::drop-down { border:none; width:16px; }"
        )
        sort_row.addWidget(self.sort_combo, 1)
        layout.addLayout(sort_row)

        filter_row = QHBoxLayout()
        filter_row.setSpacing(6)
        self.filter_check = _MinimalCheckBox("隐藏低分")
        self.filter_check.setObjectName("thumbFilterCheck")
        self.filter_check.setToolTip("隐藏低于阈值的疑似糊图（非拍摄原片不参与）")
        filter_row.addWidget(self.filter_check)
        filter_row.addStretch(1)
        threshold_label = QLabel("阈值")
        threshold_label.setStyleSheet("color:#8A919D; font-size:11px;")
        filter_row.addWidget(threshold_label)
        self.threshold_spin = QDoubleSpinBox()
        self.threshold_spin.setObjectName("thumbThresholdSpin")
        self.threshold_spin.setDecimals(1)
        self.threshold_spin.setRange(0.0, 100000.0)
        self.threshold_spin.setSingleStep(5.0)
        self.threshold_spin.setValue(self._threshold)
        self.threshold_spin.setFixedSize(52, 24)
        self.threshold_spin.setButtonSymbols(
            QDoubleSpinBox.ButtonSymbols.NoButtons
        )
        self.threshold_spin.setStyleSheet(
            "QDoubleSpinBox { background:#141A24; color:#D5DBE6;"
            " border:1px solid #232C3C; border-radius:6px;"
            " padding:1px 4px; font-size:11px; }"
        )
        self.threshold_spin.setToolTip(
            "糊图阈值：清晰度低于该分数时标记为糊了并被过滤隐藏"
        )
        filter_row.addWidget(self.threshold_spin)
        layout.addLayout(filter_row)

        note = QLabel(SHARPNESS_METHOD_NOTE)
        note.setWordWrap(True)
        note.setStyleSheet("color:#727B8B; font-size:10px;")
        layout.addWidget(note)

        self.sort_combo.currentIndexChanged.connect(self._on_sort_changed)
        self.filter_check.toggled.connect(self._on_filter_toggled)
        self.threshold_spin.valueChanged.connect(self._on_threshold_changed)

        self.list_widget = SmoothThumbnailList()
        self.list_widget.setObjectName("sideThumbnailGrid")
        self.list_widget.setVerticalScrollBar(
            SlimScrollBar(self.list_widget)
        )
        self.list_widget.setViewMode(QListView.ViewMode.ListMode)
        self.list_widget.setIconSize(QSize(143, 108))
        self.list_widget.setGridSize(QSize())
        # Keep a clear gutter between tile content and the scroll thumb.
        self.list_widget.setViewportMargins(0, 5, 8, 5)
        self.list_widget.verticalScrollBar().set_track_margins(4.0, 4.0)
        self.list_widget.setResizeMode(QListView.ResizeMode.Adjust)
        self.list_widget.setMovement(QListView.Movement.Static)
        self.list_widget.setUniformItemSizes(False)
        self.list_widget.setSpacing(0)
        self.list_widget.setMouseTracking(True)
        self.list_widget.setVerticalScrollMode(
            QListView.ScrollMode.ScrollPerPixel
        )
        self.list_widget.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.list_widget.setItemDelegate(_ThumbnailDelegate(self.list_widget))
        self.list_widget.itemClicked.connect(self._activate)
        self.list_widget.viewport().installEventFilter(self)
        layout.addWidget(self.list_widget, 1)

        self._loader = ThumbnailLoader(self)
        self._loader.ready.connect(self._on_thumbnail_ready)
        self._loader.start()

    _GRID_HEIGHT = 128
    _HEADER_EXTRA = 86

    @staticmethod
    def _path_key(path: Path) -> str:
        try:
            return str(path.resolve()).casefold()
        except OSError:
            return str(path).casefold()

    def _display_pixmap(self, image: QImage) -> QPixmap:
        """Pre-scale a decoded thumbnail once for its display slot.

        The list row width is fixed by the card width, so painting can then
        blit this pixmap directly instead of resampling a QImage every frame
        while the grid scrolls.
        """
        viewport_w = max(80, self.list_widget.viewport().width())
        logical = image.size().scaled(
            QSize(max(56, viewport_w - 16), 112),
            Qt.AspectRatioMode.KeepAspectRatio,
        )
        dpr = max(1.0, float(self.devicePixelRatioF()))
        target = QSize(
            max(1, round(logical.width() * dpr)),
            max(1, round(logical.height() * dpr)),
        )
        scaled = image.scaled(
            target,
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        pixmap = QPixmap.fromImage(scaled)
        pixmap.setDevicePixelRatio(dpr)
        return pixmap

    @staticmethod
    def _format_time(value: float | None) -> str:
        if value is None:
            return "—"
        base = time.strftime("%H:%M:%S", time.localtime(value))
        centis = int((value % 1.0) * 100)
        return f"{base}.{centis:02d}"

    def sharpness_threshold(self) -> float:
        return float(self._threshold)

    def set_sharpness_threshold(self, value: float) -> None:
        value = max(0.0, float(value))
        if abs(value - self._threshold) < 1e-9:
            return
        self._threshold = value
        self.threshold_spin.blockSignals(True)
        self.threshold_spin.setValue(value)
        self.threshold_spin.blockSignals(False)
        if self._stacks:
            self._rebuild_items()

    def _desired_panel_height(self, count: int) -> int:
        rows = max(1, int(count))
        height = (
            14 + 28 + 10 + self._HEADER_EXTRA + rows * self._GRID_HEIGHT + 14
        )
        if self._available:
            height = min(height, max(253, self._available - 20))
        return max(253, height)

    def apply_available_height(self, available: int) -> None:
        """Grow with the folder contents, never past the image area."""
        self._available = max(0, int(available))
        count = len(self._display_paths) if self._display_paths else len(self._files)
        self.setFixedHeight(self._desired_panel_height(count))

    def set_images(
        self,
        files: list[Path],
        current: Path | None,
        stacks: list[list[Path]] | None = None,
        capture_times: dict[str, float] | None = None,
    ) -> None:
        self._current = current
        groups = [list(stack) for stack in (stacks or []) if stack]
        if not groups:
            groups = [[path] for path in files]
        signature = tuple(tuple(str(path) for path in stack) for stack in groups)
        if signature == self._signature:
            self._select_current()
            return
        self._signature = signature
        self._files = list(files)
        self._stacks = groups
        self._capture_times = dict(capture_times or {})
        self._expanded.clear()
        self._rebuild_items()
        self._select_current()

    # ---- sorting / filtering -------------------------------------------

    def _on_sort_changed(self, index: int) -> None:
        mode = self.sort_combo.itemData(index) or "time"
        if mode == self._sort_mode:
            return
        self._sort_mode = str(mode)
        self._rebuild_items()

    def _on_filter_toggled(self, checked: bool) -> None:
        self._filter_low = bool(checked)
        self._rebuild_items()

    def _on_threshold_changed(self, value: float) -> None:
        value = max(0.0, float(value))
        if abs(value - self._threshold) < 1e-9:
            return
        self._threshold = value
        self._rebuild_items()
        self.threshold_changed.emit(value)

    def _passes_filter(self, path: Path) -> bool:
        if not self._filter_low:
            return True
        key = self._path_key(path)
        if key not in self._sharpness_cache:
            return True
        result = self._sharpness_cache[key]
        if isinstance(result, SharpnessResult) and result.score < self._threshold:
            return False
        return True

    def _visible_stacks(self) -> list[tuple[int, list[Path]]]:
        visible: list[tuple[int, list[Path]]] = []
        for stack_index, stack in enumerate(self._stacks):
            members = [path for path in stack if self._passes_filter(path)]
            if members:
                visible.append((stack_index, members))
        if self._sort_mode == "name":
            visible.sort(
                key=lambda item: _natural_key(item[1][0].name.casefold())
            )
        elif self._sort_mode == "sharpness":
            def sharpness_key(item: tuple[int, list[Path]]):
                best: float | None = None
                for path in item[1]:
                    result = self._sharpness_cache.get(self._path_key(path))
                    if isinstance(result, SharpnessResult):
                        best = result.score if best is None else max(best, result.score)
                if best is None:
                    return (1, 0.0, item[0])
                return (0, -best, item[0])

            visible.sort(key=sharpness_key)
        return visible

    def _display_count_for_expansion(self) -> int:
        count = 0
        for stack_index, members in self._visible_stacks():
            if len(members) > 1 and stack_index in self._expanded:
                count += len(members)
            else:
                count += 1
        return max(1, count)

    def _rebuild_items(
        self,
        *,
        keep_scroll: bool = False,
        smooth_select: bool = True,
        initial_row_factor: tuple[int, float] | None = None,
    ) -> None:
        if self._row_anim is not None:
            anim = self._row_anim
            self._row_anim = None
            self._row_anim_stack = None
            anim.stop()
            anim.deleteLater()
        lw = self.list_widget
        bar = lw.verticalScrollBar()
        old_scroll = bar.value() if keep_scroll else 0
        hover_key: str | None = None
        hover_progress = 0.0
        if 0 <= lw._hover_row < len(self._display_paths):
            hover_key = self._path_key(self._display_paths[lw._hover_row])
            hover_progress = lw.hover_progress_for(lw._hover_row)
        self._scroll_restore_token += 1
        token = self._scroll_restore_token
        self._generation += 1
        self._loader.clear()
        lw._scroll_anim.stop()
        lw.stop_wheel_scroll()
        lw.reset_hover()
        lw.clear()
        self._display_paths = []
        self._pending = set()
        placeholder = icons.icon("photo", "#3A4150", 120)
        for stack_index, members in self._visible_stacks():
            stack_len = len(members)
            expanded = stack_len > 1 and stack_index in self._expanded
            self._append_item(
                members[0], stack_index, 0, stack_len, expanded, placeholder
            )
            if expanded:
                member_factor = None
                if initial_row_factor is not None and initial_row_factor[0] == stack_index:
                    member_factor = initial_row_factor[1]
                for member_index in range(1, stack_len):
                    self._append_item(
                        members[member_index],
                        stack_index,
                        member_index,
                        stack_len,
                        False,
                        placeholder,
                        row_factor=member_factor,
                    )
        self.apply_available_height(self._available)
        self._select_without_expand(smooth=smooth_select)
        if hover_key is not None:
            for index, path in enumerate(self._display_paths):
                if self._path_key(path) == hover_key:
                    lw.restore_hover_state(index, hover_progress)
                    break
        if keep_scroll:
            # Force the delayed view layout so the scrollbar range reflects
            # the new rows, then restore the exact pre-toggle offset; the
            # cover item keeps its position so repeated expand/collapse no
            # longer makes the scrollbar jump.
            layout = self.layout()
            if layout is not None:
                layout.activate()
            self.list_widget.updateGeometries()
            self.list_widget.doItemsLayout()

            def restore_scroll(expected_token: int = token, offset: int = old_scroll):
                if expected_token != self._scroll_restore_token:
                    return
                bar_now = self.list_widget.verticalScrollBar()
                bar_now.setValue(
                    max(bar_now.minimum(), min(bar_now.maximum(), offset))
                )

            restore_scroll()
            QTimer.singleShot(0, restore_scroll)
        if self.isVisible():
            self._start_loading()

    def _append_item(
        self,
        path: Path,
        stack_index: int,
        member_index: int,
        stack_len: int,
        expanded: bool,
        placeholder: QIcon,
        row_factor: float | None = None,
    ) -> None:
        index = len(self._display_paths)
        self._display_paths.append(path)
        item = QListWidgetItem(placeholder, "")
        item.setData(Qt.ItemDataRole.UserRole, str(path))
        item.setData(_STACK_INDEX_ROLE, stack_index)
        item.setData(_MEMBER_INDEX_ROLE, member_index)
        item.setData(_STACK_LEN_ROLE, stack_len)
        item.setData(_STACK_EXPANDED_ROLE, expanded)
        if row_factor is not None:
            item.setData(_ROW_FACTOR_ROLE, float(row_factor))
        item.setData(_FILENAME_ROLE, path.name)
        item.setData(_FORMAT_LABEL_ROLE, _format_label(path))
        path_key = self._path_key(path)
        result = self._sharpness_cache.get(path_key)
        result_ok = isinstance(result, SharpnessResult)
        item.setData(_SHARPNESS_ROLE, result.score if result_ok else None)
        item.setData(
            _BLURRY_ROLE,
            result_ok and result.score < self._threshold,
        )
        cached = self._thumb_cache.get(path_key)
        if cached is not None and not cached.isNull():
            item.setData(Qt.ItemDataRole.UserRole + 1, cached)
            pixmap = self._pixmap_cache.get(path_key)
            if pixmap is None or pixmap.isNull():
                pixmap = self._display_pixmap(cached)
                self._pixmap_cache[path_key] = pixmap
            item.setData(_THUMB_PIXMAP_ROLE, pixmap)
        else:
            self._pending.add(index)
        self.list_widget.addItem(item)

    def _tooltip_for(self, path: Path, member_index: int, stack_len: int) -> str:
        path_key = self._path_key(path)
        result = self._sharpness_cache.get(path_key)
        lines: list[str] = []
        if stack_len > 1:
            if member_index == 0:
                times = []
                for group in self._stacks:
                    if any(self._path_key(member) == path_key for member in group):
                        times = [
                            self._capture_times.get(self._path_key(member))
                            for member in group
                        ]
                        break
                start = self._format_time(times[0] if times else None)
                end = self._format_time(times[-1] if times else None)
                lines.append(
                    f"{path}\n连拍 {stack_len} 张 · {start} – {end}"
                    "\n点击右上角箭头展开 / 收起"
                )
            else:
                capture = self._capture_times.get(path_key)
                lines.append(
                    f"{path}\n连拍第 {member_index + 1}/{stack_len} 张 · "
                    f"{self._format_time(capture)}"
                )
        else:
            lines.append(str(path))
        if isinstance(result, SharpnessResult):
            note = f"清晰度：{result.score:.1f} 分（{SHARPNESS_METHOD_NOTE}"
            if result.is_raw_preview:
                note += "；RAW/DNG 内嵌预览"
            note += "）"
            if result.score < self._threshold:
                note += f"\n低于阈值 {self._threshold:g}：清晰度可能较低"
            lines.append(note)
        elif path_key not in self._sharpness_cache and is_sharpness_photo(path):
            lines.append("清晰度：计算中…")
        return "\n".join(lines)

    def _start_loading(self) -> None:
        if not self._pending:
            return
        jobs = [
            (index, self._display_paths[index])
            for index in sorted(self._pending)
            if index < len(self._display_paths)
        ]
        self._loader.request(self._generation, jobs)

    def _on_thumbnail_ready(
        self, generation: int, index: int, image: QImage, result
    ) -> None:
        if generation != self._generation:
            return
        if not 0 <= index < len(self._display_paths):
            return
        path = self._display_paths[index]
        path_key = self._path_key(path)
        if image is not None and not image.isNull():
            self._thumb_cache[path_key] = image
            self._sharpness_cache[path_key] = (
                result if isinstance(result, SharpnessResult) else None
            )
        else:
            self._sharpness_cache.setdefault(path_key, None)
        self._pending.discard(index)
        item = self.list_widget.item(index)
        if item is not None and str(item.data(Qt.ItemDataRole.UserRole)) == str(path):
            if image is not None and not image.isNull():
                item.setData(Qt.ItemDataRole.UserRole + 1, image)
                pixmap = self._display_pixmap(image)
                self._pixmap_cache[path_key] = pixmap
                item.setData(_THUMB_PIXMAP_ROLE, pixmap)
            result_ok = isinstance(result, SharpnessResult)
            item.setData(_SHARPNESS_ROLE, result.score if result_ok else None)
            item.setData(
                _BLURRY_ROLE,
                result_ok and result.score < self._threshold,
            )
        if (
            (self._sort_mode == "sharpness" or self._filter_low)
            and not self._pending
            and not self._rebuild_pending
        ):
            self._rebuild_pending = True
            QTimer.singleShot(0, self._deferred_rebuild)

    def _deferred_rebuild(self) -> None:
        self._rebuild_pending = False
        if self._sort_mode == "sharpness" or self._filter_low:
            self._rebuild_items()

    def shutdown(self) -> None:
        if self._loader.isRunning():
            self._loader.stop()

    def _select_current(self) -> None:
        if self._current is None:
            return
        current_key = self._path_key(self._current)
        for stack_index, stack in enumerate(self._stacks):
            if len(stack) <= 1 or stack_index in self._expanded:
                continue
            keys = [self._path_key(member) for member in stack]
            if current_key in keys and keys[0] != current_key:
                self._expanded.add(stack_index)
                self._rebuild_items()
                return
        self._select_without_expand()

    def _select_without_expand(self, *, smooth: bool = True) -> None:
        if self._current is None:
            return
        for index in range(self.list_widget.count()):
            item = self.list_widget.item(index)
            if (
                item is not None
                and self._same_path(
                    str(item.data(Qt.ItemDataRole.UserRole)), self._current
                )
            ):
                if smooth:
                    self.list_widget.select_item_smooth(item)
                else:
                    self.list_widget.setCurrentItem(item)
                return

    @staticmethod
    def _same_path(left: str, right: Path) -> bool:
        try:
            return str(Path(left).resolve()).casefold() == str(right.resolve()).casefold()
        except OSError:
            return left.casefold() == str(right).casefold()

    def _activate(self, item: QListWidgetItem) -> None:
        path = item.data(Qt.ItemDataRole.UserRole)
        if path and Path(path) != self._current:
            self.file_activated.emit(path)

    def _stack_member_items(self, stack_index: int) -> list[QListWidgetItem]:
        items: list[QListWidgetItem] = []
        lw = self.list_widget
        for index in range(lw.count()):
            item = lw.item(index)
            if (
                item is not None
                and item.data(_STACK_INDEX_ROLE) == stack_index
                and (item.data(_MEMBER_INDEX_ROLE) or 0) > 0
            ):
                items.append(item)
        return items

    def _current_stack_factor(self, stack_index: int) -> float:
        for item in self._stack_member_items(stack_index):
            value = item.data(_ROW_FACTOR_ROLE)
            if value is not None:
                return max(0.0, min(1.0, float(value)))
        return 1.0

    def _apply_stack_factor(self, stack_index: int, factor: float) -> None:
        for item in self._stack_member_items(stack_index):
            item.setData(_ROW_FACTOR_ROLE, float(factor))
        lw = self.list_widget
        lw.doItemsLayout()
        lw.viewport().update()

    def _start_row_animation(
        self,
        stack_index: int,
        from_factor: float,
        to_factor: float,
        start_height: int,
        target_height: int,
    ) -> None:
        if self._row_anim is not None:
            old = self._row_anim
            self._row_anim = None
            old.stop()
            old.deleteLater()
        self._row_anim_stack = stack_index
        anim = QVariantAnimation(self)
        anim.setDuration(220 if to_factor >= from_factor else 190)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.valueChanged.connect(
            lambda value, si=stack_index, f0=from_factor, f1=to_factor,
            h0=start_height, h1=target_height: self._on_row_anim_value(
                si, f0, f1, h0, h1, value
            )
        )
        anim.finished.connect(
            lambda current=anim: self._finish_row_animation(current)
        )
        self._row_anim = anim
        anim.start()

    def _on_row_anim_value(
        self, stack_index: int, f0: float, f1: float,
        h0: int, h1: int, value
    ) -> None:
        t = float(value)
        self._apply_stack_factor(stack_index, f0 + (f1 - f0) * t)
        self.setFixedHeight(
            max(253, int(round(h0 + (h1 - h0) * t)))
        )

    def _finish_row_animation(self, anim: QVariantAnimation) -> None:
        if self._row_anim is not anim:
            return
        self._row_anim = None
        self._row_anim_stack = None
        anim.deleteLater()
        self._rebuild_items(keep_scroll=True, smooth_select=False)

    def _toggle_stack(self, stack_index: int) -> None:
        if self._row_anim is not None:
            if self._row_anim_stack == stack_index:
                # Reverse the in-flight animation smoothly from its current
                # height/factor, so rapid clicking never pops or restarts.
                if stack_index in self._expanded:
                    self._expanded.discard(stack_index)
                    target = 0.0
                else:
                    self._expanded.add(stack_index)
                    target = 1.0
                current = self._current_stack_factor(stack_index)
                target_height = self._desired_panel_height(
                    self._display_count_for_expansion()
                )
                self._start_row_animation(
                    stack_index, current, target, self.height(), target_height
                )
                return
            anim = self._row_anim
            self._row_anim = None
            self._row_anim_stack = None
            anim.stop()
            anim.deleteLater()
            self._rebuild_items(keep_scroll=True, smooth_select=False)
        if stack_index in self._expanded:
            self._expanded.discard(stack_index)
            current = self._current_stack_factor(stack_index)
            start_height = self.height()
            target_height = self._desired_panel_height(
                self._display_count_for_expansion()
            )
            self._start_row_animation(
                stack_index, current, 0.0, start_height, target_height
            )
        else:
            self._expanded.add(stack_index)
            start_height = self.height()
            self._rebuild_items(
                keep_scroll=True,
                smooth_select=False,
                initial_row_factor=(stack_index, 0.0),
            )
            target_height = self._desired_panel_height(
                self._display_count_for_expansion()
            )
            self.setFixedHeight(start_height)
            self._start_row_animation(
                stack_index, 0.0, 1.0, start_height, target_height
            )

    def eventFilter(self, watched, event) -> bool:
        viewport = self.list_widget.viewport()
        if watched is viewport:
            kind = event.type()
            if kind in (
                QEvent.Type.MouseButtonRelease,
                QEvent.Type.MouseMove,
            ):
                pos = event.position().toPoint()
                index = self.list_widget.indexAt(pos)
                over_button = False
                if index.isValid():
                    item = self.list_widget.item(index.row())
                    if (
                        item is not None
                        and (item.data(_STACK_LEN_ROLE) or 1) > 1
                        and (item.data(_MEMBER_INDEX_ROLE) or 0) == 0
                    ):
                        cell = QRectF(self.list_widget.visualItemRect(item))
                        over_button = _ThumbnailDelegate.expand_hit_rect(
                            cell
                        ).contains(QPointF(pos))
                if kind == QEvent.Type.MouseMove:
                    viewport.setCursor(
                        Qt.CursorShape.PointingHandCursor
                        if over_button
                        else Qt.CursorShape.ArrowCursor
                    )
                elif over_button and event.button() == Qt.MouseButton.LeftButton:
                    item = self.list_widget.item(index.row())
                    self._toggle_stack(item.data(_STACK_INDEX_ROLE))
                    return True
        return super().eventFilter(watched, event)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._start_loading()

    def hideEvent(self, event) -> None:
        self._loader.clear()
        super().hideEvent(event)


class HistogramTabs(QWidget):
    """Segmented RGB / R / G / B selector for the histogram card.

    The capsule is split into four full-height quarters: the selected one
    fills its whole section (rounded only on the capsule's outer edge) and
    carries the blue underline. Hovering reuses the toolbar's shared-selection
    feel — one quarter fades in, glides between sections and fades away when
    the pointer leaves — instead of a per-label instant highlight.
    """

    channel_changed = Signal(int)

    LABELS = ("RGB", "R", "G", "B")

    _IN_MS = 140
    _MOVE_MS = 280
    _OUT_MS = 170
    _GRACE_MS = 60
    _SCALE_FROM = 0.92
    _RADIUS = 10.0

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._index = 0
        self._hover = -1
        self._presence = 0.0
        self._hover_rect = QRectF()
        self._move_from = QRectF()
        self._move_to = QRectF()
        self.setFixedHeight(34)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self._font = QFont(self.font())
        self._font.setPixelSize(13)
        self._font.setWeight(QFont.Weight.Medium)
        self._font_active = QFont(self._font)
        self._font_active.setWeight(QFont.Weight.DemiBold)

        self._grace_timer = QTimer(self)
        self._grace_timer.setSingleShot(True)
        self._grace_timer.timeout.connect(self._grace_over)

        self._presence_anim = QVariantAnimation(self)
        self._presence_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._presence_anim.valueChanged.connect(self._on_presence_value)
        self._presence_anim.finished.connect(self._on_presence_finished)

        self._move_anim = QVariantAnimation(self)
        self._move_anim.setDuration(self._MOVE_MS)
        self._move_anim.setStartValue(0.0)
        self._move_anim.setEndValue(1.0)
        self._move_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._move_anim.valueChanged.connect(self._on_move_value)

    def current_index(self) -> int:
        return self._index

    def set_index(self, index: int) -> None:
        index = max(0, min(len(self.LABELS) - 1, int(index)))
        if index != self._index:
            self._index = index
            self.update()

    def _track_rect(self) -> QRectF:
        return QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)

    def _cell_rect(self, index: int) -> QRectF:
        track = self._track_rect()
        width = track.width() / len(self.LABELS)
        return QRectF(
            track.left() + width * index, track.top(), width, track.height()
        )

    def _cell_at(self, x: float) -> int:
        ratio = x / max(1.0, float(self.width()))
        return max(0, min(len(self.LABELS) - 1, int(ratio * len(self.LABELS))))

    # ---- hover animation (toolbar shared-selection timings) --------------

    def _enter_cell(self, cell: int) -> None:
        self._hover = cell
        self._grace_timer.stop()
        target = self._cell_rect(cell)
        if self._presence <= 0.001 or not self._hover_rect.isValid():
            self._hover_rect = target
            self._move_anim.stop()
            self._ramp(1.0, self._IN_MS)
            return
        self._move_from = QRectF(self._hover_rect)
        self._move_to = target
        self._move_anim.stop()
        self._move_anim.start()
        if self._presence < 0.999:
            self._ramp(1.0, self._IN_MS)

    def _grace_over(self) -> None:
        if self._hover != -1:
            return
        self._ramp(0.0, self._OUT_MS)

    def _ramp(self, target: float, duration: int) -> None:
        anim = self._presence_anim
        anim.stop()
        anim.setDuration(duration)
        anim.setStartValue(float(self._presence))
        anim.setEndValue(float(target))
        anim.start()
        self.update()

    def _on_presence_value(self, value) -> None:
        self._presence = float(value)
        self.update()

    def _on_presence_finished(self) -> None:
        if self._hover == -1 and self._presence <= 0.001:
            self._hover_rect = QRectF()
            self.update()

    def _on_move_value(self, value) -> None:
        t = float(value)
        start, end = self._move_from, self._move_to
        self._hover_rect = QRectF(
            start.x() + (end.x() - start.x()) * t,
            start.y() + (end.y() - start.y()) * t,
            start.width() + (end.width() - start.width()) * t,
            start.height() + (end.height() - start.height()) * t,
        )
        self.update()

    # ---- interaction -----------------------------------------------------

    def enterEvent(self, event) -> None:
        cell = self._cell_at(event.position().x())
        if cell != self._hover:
            self._enter_cell(cell)
        super().enterEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            index = self._cell_at(event.position().x())
            if index != self._index:
                self._index = index
                self.channel_changed.emit(index)
            self.update()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        cell = self._cell_at(event.position().x())
        if cell != self._hover:
            self._enter_cell(cell)
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover = -1
        self._grace_timer.start(self._GRACE_MS)
        super().leaveEvent(event)

    # ---- painting --------------------------------------------------------

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        track = self._track_rect()
        painter.setPen(QPen(QColor("#242B36"), 1.0))
        painter.setBrush(QColor(255, 255, 255, 5))
        painter.drawRoundedRect(track, self._RADIUS, self._RADIUS)

        clip = QPainterPath()
        clip.addRoundedRect(track, self._RADIUS, self._RADIUS)
        painter.save()
        painter.setClipPath(clip)
        painter.setPen(Qt.PenStyle.NoPen)

        # Shared hover box: fades in under the pointer, glides between the
        # four quarters, and fades back out after the pointer leaves.
        if self._presence > 0.001 and self._hover_rect.isValid():
            painter.setOpacity(max(0.0, min(1.0, self._presence)))
            rect = QRectF(self._hover_rect)
            centre = rect.center()
            scale = self._SCALE_FROM + (1.0 - self._SCALE_FROM) * self._presence
            rect.setWidth(max(1.0, rect.width() * scale))
            rect.setHeight(max(1.0, rect.height() * scale))
            rect.moveCenter(centre)
            painter.fillRect(rect, QColor("#232935"))
            painter.setOpacity(1.0)

        # Selected quarter stays highlighted exactly like the hover box —
        # same shape and fill — so leaving the pointer does not extinguish
        # it; the blue underline marks the active channel.
        selected = self._cell_rect(self._index)
        painter.fillRect(selected, QColor("#232935"))
        painter.restore()

        painter.setBrush(QColor("#2E7DFF"))
        painter.drawRoundedRect(
            QRectF(selected.left() + 3.0, track.bottom() - 2.2,
                   selected.width() - 6.0, 2.0),
            1.0,
            1.0,
        )

        for index, label in enumerate(self.LABELS):
            cell = self._cell_rect(index)
            if index == self._index:
                color = QColor("#E9EDF4")
            elif index == self._hover:
                color = QColor("#C3CAD5")
            else:
                color = QColor("#98A0AC")
            painter.setFont(self._font_active if index == self._index else self._font)
            painter.setPen(color)
            painter.drawText(cell, Qt.AlignmentFlag.AlignCenter, label)
        painter.end()


class HistogramView(QWidget):
    """Histogram chart: vertical grid, luminance body and channel fills."""

    _CHANNELS = (
        (QColor(240, 86, 86, 150), QColor("#F05656")),
        (QColor(74, 192, 96, 150), QColor("#4AC060")),
        (QColor(86, 112, 244, 150), QColor("#5670F4")),
    )
    _BODY_FILL = QColor(173, 201, 244, 220)
    _BODY_LINE = QColor("#3D7BF7")

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._counts: list[np.ndarray] = []
        self._luminance: np.ndarray | None = None
        self._mode = 0
        self._loading = False

    def set_data(
        self, counts: list[np.ndarray], luminance: np.ndarray | None
    ) -> None:
        self._counts = counts
        self._luminance = luminance
        self._loading = False
        self.update()

    def set_loading(self, loading: bool) -> None:
        """Show 「正在加载」 while a newly picked image is still decoding."""
        loading = bool(loading)
        if loading != self._loading:
            self._loading = loading
            self.update()

    def set_mode(self, index: int) -> None:
        index = max(0, min(3, int(index)))
        if index != self._mode:
            self._mode = index
            self.update()

    @staticmethod
    def _curve_path(values: list[float], peak: float, chart: QRectF) -> QPainterPath:
        path = QPainterPath()
        path.moveTo(chart.left(), chart.bottom())
        count = len(values)
        for index, value in enumerate(values):
            x = chart.left() + chart.width() * index / max(1, count - 1)
            y = chart.bottom() - chart.height() * min(1.0, value / peak)
            path.lineTo(x, y)
        path.lineTo(chart.right(), chart.bottom())
        path.closeSubpath()
        return path

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        frame = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setPen(QPen(QColor("#232A34"), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(frame, 5.0, 5.0)
        chart = frame.adjusted(1.0, 1.0, -1.0, -1.0)
        painter.setPen(QPen(QColor("#222A34"), 1.0))
        for step in (1, 2, 3):
            x = chart.left() + chart.width() * step / 4.0
            painter.drawLine(QPointF(x, chart.top()), QPointF(x, chart.bottom()))
        if self._loading:
            font = QFont(self.font())
            font.setPixelSize(12)
            painter.setFont(font)
            painter.setPen(QColor("#8A919D"))
            painter.drawText(
                chart, Qt.AlignmentFlag.AlignCenter, "正在加载"
            )
            painter.end()
            return
        if not self._counts or self._luminance is None:
            painter.end()
            return
        clip = QPainterPath()
        clip.addRoundedRect(chart, 4.0, 4.0)
        painter.setClipPath(clip)
        curves = [np.asarray(counts, dtype=float) for counts in self._counts]
        luminance = np.asarray(self._luminance, dtype=float)
        if len(curves) != 3 or luminance.size != 256:
            painter.end()
            return
        shown = curves + [luminance] if self._mode == 0 else [curves[self._mode - 1]]
        peak = max(float(values.max()) for values in shown) or 1.0
        if self._mode == 0:
            # Channels first, then the pale luminance body on top: this is
            # what keeps the body light-blue while channel peaks poke out.
            for counts, (fill, _) in zip(curves, self._CHANNELS):
                path = self._curve_path(counts.tolist(), peak, chart)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(fill)
                painter.drawPath(path)
            body = self._curve_path(luminance.tolist(), peak, chart)
            painter.setPen(QPen(self._BODY_LINE, 1.2))
            painter.setBrush(self._BODY_FILL)
            painter.drawPath(body)
        else:
            counts = curves[self._mode - 1]
            fill, line = self._CHANNELS[self._mode - 1]
            strong = QColor(fill)
            strong.setAlpha(215)
            path = self._curve_path(counts.tolist(), peak, chart)
            painter.setPen(QPen(line, 1.2))
            painter.setBrush(strong)
            painter.drawPath(path)
        painter.end()


class HomeHero(QWidget):
    """Home illustration, kept flat without halo or glow effects."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("homeHero")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setFixedSize(160, 86)
        self._source = icons.empty_artwork_pixmap(112, 86)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        if not self._source.isNull():
            width = float(self.width())
            height = float(self.height())
            target_w = 104.0
            target_h = target_w * self._source.height() / self._source.width()
            if target_h > height:
                target_h = height
                target_w = target_h * self._source.width() / self._source.height()
            target = QRectF(
                (width - target_w) / 2.0,
                (height - target_h) / 2.0,
                target_w,
                target_h,
            )
            painter.drawPixmap(
                target, self._source, QRectF(self._source.rect())
            )
        painter.end()


class HomeCard(QFrame):
    """Near edge-to-edge home card with a flat dark surface."""

    # Same corner radius and circular-arc silhouette as every app window.
    _CORNER_RADIUS_PX = WINDOW_CORNER_RADIUS

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        body = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        radius = self._CORNER_RADIUS_PX
        path = squircle_path(body, radius)
        painter.fillPath(path, QColor(255, 255, 255, 8))
        active = bool(self.property("dragActive"))
        painter.setPen(
            QPen(QColor("#3B6DFF") if active else QColor("#252D3F"), 1.0)
        )
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)
        painter.end()


class MainWindow(QMainWindow):
    # Wheel zoom steps grow with magnification; the +/- buttons keep their
    # independent 25% step for predictable one-click changes.
    _WHEEL_ZOOM_MS = 170
    _WHEEL_ZOOM_FACTOR = 1.15
    _ZOOM_STEP_MS = 155
    _MAX_ZOOM = 10.0   # 1000 %
    _MIN_ZOOM = 0.1
    # Compact lightweight home window: outer size includes the 30 px custom
    # caption bar, keeping the card at 420 x 270 just like the old client area.
    _HOME_SIZE = QSize(420, 300)
    _HOME_MIN_SIZE = QSize(360, 260)
    _HOME_TITLEBAR_HEIGHT = 30
    _VIEWER_MIN_SIZE = QSize(860, 540)
    # Outer window corner shared with every other RawSift window.
    _HOME_CORNER_RADIUS_PX = WINDOW_CORNER_RADIUS

    def __init__(self, compact_home: bool = True) -> None:
        super().__init__()
        self.setWindowTitle(f"RawSift {__version__}")
        if QApplication.instance() is not None:
            self.setWindowIcon(QApplication.instance().windowIcon())
        self._viewer_window_size = self._initial_window_size()
        self._home_compact = bool(compact_home)
        # Home keeps the larger squircle shell; the single-image viewer keeps
        # the previous, tighter circular-arc corners.
        self._window_corner_style = (
            "squircle" if self._home_compact else "circle"
        )
        self._window_corner_radius = (
            WINDOW_CORNER_RADIUS
            if self._home_compact
            else WINDOW_CIRCLE_CORNER_RADIUS
        )
        # Every window is a frameless translucent shell with one shared
        # self-drawn rounded silhouette, so home and viewer stay consistent.
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
        if self._home_compact:
            self.resize(self._HOME_SIZE)
            self.setMinimumSize(self._HOME_MIN_SIZE)
        else:
            self.resize(self._viewer_window_size)
            self.setMinimumSize(self._VIEWER_MIN_SIZE)
        self._home_menu: QMenu | None = None
        self._home_menu_closed_at = 0.0
        self._grid_return_size: QSize | None = None
        self._home_drop_zone_ref: QWidget | None = None
        self.setAcceptDrops(True)
        self._titlebar_applied = False
        self._placed_once = False
        # Custom instant maximize state for the frameless viewer.
        self._window_maximized = False
        self._window_normal_geometry: QRect | None = None
        self._window_switching = False
        self._switch_overlay: _WindowSwitchOverlay | None = None
        self._immersive = False
        self._comparison_active = False
        self._comparison_return_path: Path | None = None
        # RAW/JPEG pair compare shares the single-image right-side cards.
        self._compare_card_loaded: LoadedImage | None = None
        self._worker: ImageLoadWorker | None = None
        self._pair_worker: PairImageLoadWorker | None = None
        self._pending_load_path: str | None = None
        # Decoded pixels waiting for the decode card's 「就绪」 + a short beat
        # before the big image crossfades from preview to RAW.
        self._pending_swap_path: str | None = None
        self._pending_swap_pixmap: QPixmap | None = None
        self._pending_swap_loaded: LoadedImage | None = None
        self._swap_fade_anim: QVariantAnimation | None = None
        self._control_enable_anim: QVariantAnimation | None = None
        self._immersive_transition_anim: QVariantAnimation | None = None
        self._immersive_effects: list[QGraphicsOpacityEffect] = []
        self._more_menu: QMenu | None = None
        self._pair_entrance_anim: QVariantAnimation | None = None
        self._pair_entrance_effects: list[QGraphicsOpacityEffect] = []
        self._decode_actions_dimmed = False
        self._last_favorite_toggle = 0.0
        self._control_reveal_step: int | None = None
        self._swap_timer = QTimer(self)
        self._swap_timer.setSingleShot(True)
        self._swap_timer.timeout.connect(self._apply_pending_swap)
        self._pair_switch_view: dict[str, float | bool | str] | None = None
        self._paired_path: Path | None = None
        self._loaded: LoadedImage | None = None
        self._current_path: Path | None = None
        # Bounded to the active RAW/JPEG pair. The cache retains decoded RGB
        # arrays; only the currently visible image owns a full-size QPixmap.
        self._decoded_pair_cache: dict[str, LoadedImage] = {}
        self._pair_cache_failures: set[str] = set()
        self._prefetched_previews: dict[str, QImage] = {}
        self._prefetched_preview_bytes = 0
        self._preview_tasks: dict[str, _AdjacentPreviewTask] = {}
        self._preview_pool = QThreadPool(self)
        self._preview_pool.setMaxThreadCount(1)
        # A dedicated lane so the preview of the image being stepped to never
        # waits behind speculative neighbour decodes.
        self._urgent_preview_tasks: dict[str, _AdjacentPreviewTask] = {}
        self._urgent_preview_pool = QThreadPool(self)
        self._urgent_preview_pool.setMaxThreadCount(1)
        # Fully decoded previous/next raster frames keep navigation instant.
        # Three entries cover the previous, current, and next image.
        self._navigation_cache: dict[str, LoadedImage] = {}
        self._neighbor_tasks: dict[str, _NeighborImageTask] = {}
        self._neighbor_pool = QThreadPool(self)
        self._neighbor_pool.setMaxThreadCount(1)
        # Quality of the frame currently painted: 0 none, 2 screen preview,
        # 3 full resolution. Frames only ever upgrade.
        self._frame_key: str | None = None
        self._frame_quality = 0
        self._pair_prefetch_timer = QTimer(self)
        self._pair_prefetch_timer.setSingleShot(True)
        # Wait until browsing pauses: demosaicing the pair must never compete
        # with the neighbor decodes that keep previous/next navigation fluid.
        self._pair_prefetch_timer.setInterval(1200)
        self._pair_prefetch_timer.timeout.connect(self._start_pair_prefetch)
        self._sharpness_threshold = DEFAULT_SHARPNESS_THRESHOLD
        self._blur_notice_dismissed_key: str | None = None
        self._sharpness_pool = QThreadPool(self)
        self._sharpness_pool.setMaxThreadCount(1)
        self._sharpness_tasks: set[str] = set()
        self._sharpness_task_objects: dict[str, object] = {}
        self._folder_files: list[Path] = []
        # Burst stacks: images captured within 0.5 s chain into one group.
        self._folder_stacks: list[list[Path]] = []
        self._stack_lookup: dict[str, tuple[int, int]] = {}
        self._capture_times: dict[str, float] = {}
        self._capture_time_cache: dict[str, tuple[int, int, float]] = {}
        self._folder_index = 0
        self._rgb: np.ndarray | None = None
        self._histogram_pool = QThreadPool(self)
        self._histogram_pool.setMaxThreadCount(1)
        self._histogram_cache: dict[
            tuple, tuple[list[np.ndarray], np.ndarray, tuple[float, float, float]]
        ] = {}
        self._histogram_pending_key: tuple | None = None
        self._histogram_task: _HistogramTask | None = None
        self._pixmap: QPixmap | None = None
        self._manual_zoom: float | None = None  # None means fit-to-window.
        # Stand-in frames (thumbnails/previews) may be smaller than the window;
        # upscale them so the picture never appears to shrink while the full
        # resolution frame is still decoding.
        self._fit_allow_upscale = False
        self._display_scale: float | None = None
        self._zoom_target_scale: float | None = None
        self._zoom_anchor_source: QPointF | None = None
        self._zoom_anchor_viewport: QPointF | None = None
        self._image_offset: QPointF | None = None
        # True when a fitted picture keeps an explicit (anchored) position
        # instead of snapping back to the centre.
        self._free_offset = False
        # "适合窗口" glides the picture's centre back to the viewport centre
        # while it rescales, so it also doubles as a recenter action.
        self._fit_recenter = False
        self._zoom_progress = 0.0
        self._zoom_animation = QVariantAnimation(self)
        self._zoom_animation.setDuration(180)
        self._zoom_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._zoom_animation.valueChanged.connect(self._on_zoom_animation_value)
        self._zoom_animation.finished.connect(self._on_zoom_animation_finished)
        # While the picture moves, the cards repaint only their translucent
        # shell over the live image and blit their content from a snapshot.
        self._card_motion_active = False
        self._card_motion_timer = QTimer(self)
        self._card_motion_timer.setSingleShot(True)
        self._card_motion_timer.setInterval(140)
        self._card_motion_timer.timeout.connect(self._end_card_motion)
        # Translation-only glide used when "适合窗口" only has to recentre.
        self._recenter_animation = QVariantAnimation(self)
        self._recenter_animation.setDuration(200)
        self._recenter_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._recenter_animation.valueChanged.connect(self._on_recenter_animation_value)
        self._recenter_from: QPointF | None = None
        self._recenter_to: QPointF | None = None
        # Continuous zoom while the +/- zoom buttons are held down: a frame
        # clock advances the target smoothly instead of restarting a short
        # animation on every auto-repeat tick (which juddered).
        self._zoom_hold_direction = 0
        self._zoom_hold_target = 1.0
        self._zoom_hold_last = 0.0
        self._zoom_hold_timer = QTimer(self)
        self._zoom_hold_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._zoom_hold_timer.setInterval(8)
        self._zoom_hold_timer.timeout.connect(self._advance_hold_zoom)
        self._screen_change_connected = False
        self._build_ui()
        self._apply_style()
        self._build_resize_grips()
        self._sync_home_surface(self._home_compact)
        app = QApplication.instance()
        if app is not None:
            # Catch clicks on non-focusable empty-state surfaces so leaving
            # the search field also restores its idle appearance.
            app.installEventFilter(self)

    @staticmethod
    def _initial_window_size() -> QSize:
        """Pick a comfortable default window size for the current monitor."""
        screen = QApplication.primaryScreen()
        if screen is None:
            return QSize(1000, 660)
        available = screen.availableGeometry()
        width = max(900, min(int(available.width() * 0.65), 1100))
        height = max(600, min(int(available.height() * 0.78), 740))
        width = min(width, max(860, available.width() - 80))
        height = min(height, max(540, available.height() - 80))
        return QSize(width, height)

    def _build_resize_grips(self) -> None:
        self._resize_grips = build_resize_grips(self)
        self._sync_resize_grips()

    def _sync_resize_grips(self) -> None:
        if not hasattr(self, "_resize_grips"):
            return
        sync_resize_grips(self, self._resize_grips)

    def _sync_home_surface(self, compact: bool) -> None:
        """Keep page surfaces transparent; the window paints the shell."""
        for widget in (self, getattr(self, "page_stack", None)):
            if widget is None:
                continue
            widget.setProperty("homeSurface", True)
            style = widget.style()
            style.unpolish(widget)
            style.polish(widget)
            widget.update()

    def _apply_home_frame(self, compact: bool) -> None:
        """Keep the frameless translucent shell for both home and viewer."""
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        if not (self.windowFlags() & Qt.WindowType.FramelessWindowHint):
            self.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
        self._window_corner_style = "squircle" if compact else "circle"
        self._window_corner_radius = (
            WINDOW_CORNER_RADIUS
            if compact
            else WINDOW_CIRCLE_CORNER_RADIUS
        )
        self._sync_home_surface(True)
        self.update()

    def _set_compact_home_mode(self, compact: bool) -> None:
        """Switch between the small launcher window and the full viewer."""
        if compact == self._home_compact:
            return
        if self.isMaximized() or self.isFullScreen():
            self.showNormal()
        previous_normal = self._window_normal_geometry
        was_maximized = self._window_maximized
        self._window_maximized = False
        self._window_normal_geometry = None
        current_geometry = self.geometry()
        center_x = current_geometry.x() + current_geometry.width() / 2.0
        center_y = current_geometry.y() + current_geometry.height() / 2.0
        if compact:
            self._viewer_window_size = (
                previous_normal.size()
                if was_maximized and previous_normal is not None
                else self.size()
            )
            self._home_compact = True
            self._apply_home_frame(True)
            target_size = self._HOME_SIZE
            minimum = self._HOME_MIN_SIZE
        else:
            was_small = (
                self.width() <= self._HOME_SIZE.width() + 24
                and self.height() <= self._HOME_SIZE.height() + 24
            )
            self._home_compact = False
            self._apply_home_frame(False)
            target_size = self._viewer_window_size if was_small else self.size()
            minimum = self._VIEWER_MIN_SIZE
        width, height = target_size.width(), target_size.height()
        x = round(center_x - width / 2.0)
        y = round(center_y - height / 2.0)
        available = self.screen().availableGeometry() if self.screen() else None
        if available is not None:
            x = max(available.left(), min(x, available.right() - width + 1))
            y = max(available.top(), min(y, available.bottom() - height + 1))
        if compact:
            # Lower the minimum before shrinking; raise it only after the
            # viewer has already reached its larger size.
            self.setMinimumSize(minimum)
            self.setGeometry(x, y, width, height)
        else:
            self.setGeometry(x, y, width, height)
            self.setMinimumSize(minimum)
        self.show()
        self._sync_resize_grips()
        if not compact:
            QTimer.singleShot(0, self._apply_dark_title_bar)

    def _place_window(self) -> None:
        screen = self.screen() or QApplication.primaryScreen()
        if screen is None:
            return
        frame = self.frameGeometry()
        frame.moveCenter(screen.availableGeometry().center())
        self.move(frame.topLeft())

    def _build_ui(self) -> None:
        font = QFont()
        font.setFamilies(["Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI"])
        font.setPointSizeF(10)
        # Grayscale antialiasing avoids the coloured fringes ClearType leaves
        # around small Chinese glyphs on a dark background.
        font.setStyleStrategy(
            QFont.StyleStrategy.PreferAntialias
            | QFont.StyleStrategy.NoSubpixelAntialias
        )
        self.setFont(font)

        self.page_stack = QStackedWidget()
        self.page_stack.setObjectName("pageStack")
        self.setCentralWidget(self.page_stack)

        self.viewer_page = self._build_viewer_page()
        self.page_stack.addWidget(self.viewer_page)

        self.empty_page = self._build_empty_page()
        self.page_stack.addWidget(self.empty_page)
        self.grid_page = GridWorkspace(
            chrome_titlebar=HomeTitleBar(title=f"RawSift {__version__}"), compact_preview=True
        )
        self.grid_page.back_requested.connect(self._exit_grid_mode)
        self.grid_page.open_requested.connect(self._open_grid_window)
        self.grid_page.layout_changed.connect(self._fit_grid_window_to_content)
        self.page_stack.addWidget(self.grid_page)
        self.page_stack.setCurrentWidget(self.empty_page)

        open_action = QAction("打开图像（支持多选）…", self)
        open_action.setShortcut("Ctrl+O")
        open_action.triggered.connect(self.open_dialog)
        self.addAction(open_action)
        self._pair_action = QAction("切换 RAW/JPEG", self)
        self._pair_action.setShortcuts(["Ctrl+J", "J"])
        self._pair_action.triggered.connect(self.toggle_paired_file)
        self.addAction(self._pair_action)
        delete_action = QAction("删除图像", self)
        delete_action.setShortcut("Delete")
        delete_action.triggered.connect(self._delete_current)
        self.addAction(delete_action)
        self._set_pair_control_enabled(False)
        fullscreen_action = QAction("沉浸预览", self)
        fullscreen_action.setShortcut("F11")
        fullscreen_action.triggered.connect(self._toggle_fullscreen)
        self.addAction(fullscreen_action)
        escape_action = QAction("退出沉浸预览", self)
        escape_action.setShortcut("Esc")
        # Esc first cancels an open zoom-chip edit; a window shortcut takes
        # priority over the chip's own key handling, so route it here.
        escape_action.triggered.connect(self._on_escape)
        self.addAction(escape_action)
        previous_action = QAction("上一张", self)
        previous_action.setShortcut("Left")
        previous_action.triggered.connect(lambda: self._step_image(-1))
        self.addAction(previous_action)
        next_action = QAction("下一张", self)
        next_action.setShortcut("Right")
        next_action.triggered.connect(lambda: self._step_image(1))
        self.addAction(next_action)

    def _build_viewer_page(self) -> QWidget:
        colors = UI_TOKENS["color"]
        page = QWidget()
        page.setObjectName("viewerPage")
        self.viewer_page = page
        root = QVBoxLayout(page)
        # The image canvas runs edge to edge; the toolbar and footer keep
        # their own 10 px inner padding, so the chrome stays on the same rails.
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.viewer_root_layout = root

        # Custom caption bar for the frameless viewer, matching the home
        # window's shell so every window shares the same rounded outline.
        self.viewer_titlebar = HomeTitleBar(
            page,
            title=f"RawSift {__version__}",
            buttons=("min", "max", "close"),
        )
        root.addWidget(self.viewer_titlebar)

        self.window_glass_highlight = QFrame(page)
        self.window_glass_highlight.setObjectName("windowGlassHighlight")
        self.window_glass_highlight.setFixedHeight(1)
        root.addWidget(self.window_glass_highlight)

        # ---- Top toolbar: a light, compact row above the preview ----
        self.viewer_toolbar = QFrame()
        self.viewer_toolbar.setObjectName("viewerToolbar")
        toolbar = QHBoxLayout(self.viewer_toolbar)
        # The canvas is edge to edge now, so the chrome carries the full
        # 20 px inset itself to keep its contents on the previous rail.
        toolbar.setContentsMargins(8, 1, 8, 1)
        toolbar.setSpacing(0)
        toolbar.addSpacing(2)
        self.back_button = self._viewer_nav_button("chevron_left", "上一张")
        self.forward_button = self._viewer_nav_button("chevron_right", "下一张")
        self.back_button.clicked.connect(lambda: self._step_image(-1))
        self.forward_button.clicked.connect(lambda: self._step_image(1))
        toolbar.addWidget(self.back_button)
        toolbar.addSpacing(2)
        toolbar.addWidget(self.forward_button)
        toolbar.addSpacing(10)

        file_column = QVBoxLayout()
        file_column.setContentsMargins(0, 0, 0, 0)
        file_column.setSpacing(0)
        self.filename_label = ElidedLabel("")
        self.filename_label.setObjectName("viewerFilename")
        self.filename_label.setMinimumWidth(0)
        self.index_label = QLabel("")
        self.index_label.setObjectName("viewerIndex")
        file_column.addWidget(self.filename_label)
        file_column.addWidget(self.index_label)
        toolbar.addLayout(file_column)
        toolbar.addStretch(1)

        self.favorite_button = PulseFavoriteButton()
        self.favorite_button.setToolTip("加入收藏夹")
        self.favorite_button.setAccessibleName("收藏")
        self.favorite_button.clicked.connect(self._toggle_favorite)
        toolbar.addWidget(self.favorite_button)

        # Quick actions live beside the favourite star; no vertical separators.
        self.grid_button = self._footer_button("viewer_grid", "缩略图")
        self.grid_button.clicked.connect(self._show_thumbnails)
        toolbar.addWidget(self.grid_button)
        self.histogram_button = self._footer_button("viewer_histogram", "直方图")
        self.histogram_button.clicked.connect(self._show_histogram)
        toolbar.addWidget(self.histogram_button)
        self.info_button = self._footer_button("viewer_info", "图像信息")
        self.info_button.clicked.connect(self._show_info_dialog)
        toolbar.addWidget(self.info_button)
        self.fullscreen_button = self._footer_button("viewer_fullscreen", "沉浸预览 (F11)")
        self.fullscreen_button.clicked.connect(self._toggle_fullscreen)
        toolbar.addWidget(self.fullscreen_button)
        self.delete_button = self._footer_button("viewer_delete", "删除当前图像 (Delete)")
        self.delete_button.clicked.connect(self._delete_current)
        toolbar.addWidget(self.delete_button)

        self.more_button = self._ghost_button("viewer_more", "更多")
        self.more_button.clicked.connect(self._show_more_menu)
        toolbar.addWidget(self.more_button)
        toolbar.addSpacing(8)

        self._build_format_button()
        toolbar.addWidget(self.format_button, 0, Qt.AlignmentFlag.AlignVCenter)
        toolbar.addSpacing(6)

        # Glyph-only, so it sits in the icon row like every other action; the
        # folder icon and warm tooltip keep it discoverable.
        self.open_button = QPushButton()
        self.open_button.setObjectName("ghostIconButton")
        self.open_button.setIcon(icons.icon("folder", "#C7CDD7", 15, "#565D6B"))
        self.open_button.setIconSize(QSize(15, 15))
        self.open_button.setFixedSize(32, 32)
        self.open_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.open_button.setToolTip("打开图像…（可用鼠标框选多张）")
        self.open_button.setAccessibleName("打开图像")
        self.open_button.clicked.connect(self.open_dialog)
        toolbar.addWidget(self.open_button)
        toolbar.addSpacing(2)
        root.addWidget(self.viewer_toolbar)

        # One shared warm label serves every small toolbar button: a cold
        # hover waits a few seconds, and moving between buttons glides the
        # same label instead of re-popping it.
        self.warm_tooltips = WarmTooltips(self)
        for button in (
            self.back_button,
            self.forward_button,
            self.favorite_button,
            self.grid_button,
            self.histogram_button,
            self.info_button,
            self.fullscreen_button,
            self.delete_button,
            self.more_button,
            self.format_button,
            self.open_button,
        ):
            self.warm_tooltips.install(button)

        # The icon row shares one hover selection that fades in, glides
        # between buttons and fades out, instead of blinking per button.
        self.toolbar_hover = HoverSelection(self.viewer_toolbar)
        for button in (
            self.favorite_button,
            self.grid_button,
            self.histogram_button,
            self.info_button,
            self.fullscreen_button,
            self.delete_button,
            self.more_button,
            self.format_button,
            self.open_button,
        ):
            self.toolbar_hover.install(button)
        # The flip pair shares its own selection so its hover fill fades and
        # glides exactly like the icon row without crossing the filename.
        self.nav_hover = HoverSelection(self.viewer_toolbar)
        self.nav_hover.install(self.back_button)
        self.nav_hover.install(self.forward_button)
        self.toolbar_hover.set_magnetic_buttons(
            (
                self.favorite_button,
                self.grid_button,
                self.histogram_button,
                self.info_button,
                self.fullscreen_button,
                self.delete_button,
                self.more_button,
            )
        )
        self.active_panel_capsules = ActiveCapsuleGroup(
            self.viewer_toolbar,
            (
                self.favorite_button,
                self.grid_button,
                self.histogram_button,
                self.info_button,
                self.fullscreen_button,
                self.delete_button,
                self.more_button,
            ),
        )
        self.toolbar_hover.set_active_capsules(self.active_panel_capsules)

        # ---- Main card: image (with side cards), info rows, bottom toolbar ----
        self.viewer_card = QFrame()
        self.viewer_card.setObjectName("viewerCard")
        card_layout = QVBoxLayout(self.viewer_card)
        card_layout.setContentsMargins(0, 0, 0, 0)
        card_layout.setSpacing(0)
        self.viewer_card_layout = card_layout

        content_row = QGridLayout()
        content_row.setContentsMargins(0, 0, 0, 0)
        content_row.setSpacing(0)

        self.thumbnail_panel = ThumbnailPanel()
        self.thumbnail_panel.hide()
        self._thumbnail_panel_open = False
        self.thumbnail_panel.visibility_finished.connect(
            self._on_thumbnail_visibility_finished
        )
        self.thumbnail_panel.close_button.clicked.connect(
            self._toggle_thumbnail_panel
        )
        self.thumbnail_panel.file_activated.connect(self.load_file)
        self.thumbnail_panel.threshold_changed.connect(
            self._on_sharpness_threshold_changed
        )
        self.left_panel_host = self._wrap_side_panel(self.thumbnail_panel)

        self.image_stage = ImageStage()
        self.image_stage.decode_badge.ready.connect(self._on_decode_badge_ready)
        self.image_stage.blur_notice.dismissed.connect(
            self._on_blur_notice_dismissed
        )
        self.image_label = self.image_stage.preview
        self.image_label.zoom_requested.connect(self._wheel_zoom)
        self.image_label.pan_requested.connect(self._pan_preview)
        self.image_label.setText("")
        content_row.addWidget(self.image_stage, 0, 0)
        self.right_panel_host = self._build_side_cards()
        content_row.addWidget(
            self.left_panel_host,
            0,
            0,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
        )
        content_row.addWidget(
            self.right_panel_host,
            0,
            0,
            Qt.AlignmentFlag.AlignRight,
        )
        self.compare_workspace = CompareWorkspace(self.viewer_card)
        self.compare_workspace.close_requested.connect(self._exit_comparison)
        self.compare_workspace.raw_changed.connect(
            self._on_compare_raw_changed
        )
        content_row.addWidget(self.compare_workspace, 0, 0)
        self.compare_workspace.hide()
        # The compare top bar's two buttons toggle the same histogram and
        # information cards as the single-image view.
        self.compare_workspace.histogram_requested.connect(self._show_histogram)
        self.compare_workspace.info_requested.connect(self._show_info_dialog)
        content_row.setRowStretch(0, 1)
        content_row.setColumnStretch(0, 1)
        card_layout.addLayout(content_row, 1)
        # Card close buttons join the same warm hover-label group as the
        # top-bar icons (the layout above makes them children of the card).
        for close in self.viewer_card.findChildren(QPushButton, "sidePanelClose"):
            self.warm_tooltips.install(close)

        self.footer_panel = QFrame()
        self.footer_panel.setObjectName("viewerFooterPanel")
        footer_row = QHBoxLayout(self.footer_panel)
        footer_row.setContentsMargins(8, 3, 8, 3)
        footer_row.setSpacing(0)
        self.footer_row = footer_row

        self.footer_left_box = QWidget(self.footer_panel)
        self.footer_left_box.setObjectName("footerIdentity")
        left_layout = QHBoxLayout(self.footer_left_box)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(6)
        self.camera_icon = _icon_label(
            "camera", colors["muted"], 15, self.footer_left_box
        )
        left_layout.addWidget(self.camera_icon)
        self.camera_label = QLabel("—")
        self.camera_label.setObjectName("infoPrimary")
        left_layout.addWidget(self.camera_label)
        self.footer_divider = QFrame(self.footer_left_box)
        self.footer_divider.setObjectName("footerDivider")
        self.footer_divider.setFixedSize(1, 14)
        left_layout.addWidget(
            self.footer_divider, 0, Qt.AlignmentFlag.AlignVCenter
        )
        self.lens_icon = _icon_label(
            "lens", colors["muted"], 15, self.footer_left_box
        )
        left_layout.addWidget(self.lens_icon)
        self.lens_label = ElidedLabel("—")
        self.lens_label.setObjectName("infoSecondary")
        self.lens_label.setMinimumWidth(0)
        self.lens_label.setMaximumWidth(420)
        left_layout.addWidget(self.lens_label)
        self.format_label = QLabel("")
        self.format_label.setObjectName("footerFormatLabel")
        self.format_label.hide()
        left_layout.addWidget(self.format_label)
        self.footer_left_box.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred
        )
        footer_row.addWidget(
            self.footer_left_box,
            0,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
        )
        self._footer_left_spacer = QSpacerItem(
            0, 0, QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Minimum
        )
        footer_row.addSpacerItem(self._footer_left_spacer)

        self.zoom_control = ZoomControl(self.footer_panel)
        self.zoom_control.value_requested.connect(self._zoom_control_changed)
        self.zoom_control.step_requested.connect(self._step_zoom)
        self.zoom_control.hold_started.connect(self._begin_hold_zoom)
        self.zoom_control.hold_ended.connect(self._end_hold_zoom)
        self.zoom_control.slider_released.connect(self._on_zoom_slider_released)
        self.fit_button = self._footer_button("fit_window", "适合窗口")
        self.fit_button.clicked.connect(self._set_fit_zoom)
        self.footer_zoom_box = QWidget(self.footer_panel)
        self.footer_zoom_box.setObjectName("footerZoom")
        zoom_layout = QHBoxLayout(self.footer_zoom_box)
        zoom_layout.setContentsMargins(0, 0, 0, 0)
        zoom_layout.setSpacing(0)
        zoom_layout.addWidget(
            self.zoom_control, 0, Qt.AlignmentFlag.AlignVCenter
        )
        zoom_layout.addSpacing(4)
        zoom_layout.addWidget(
            self.fit_button, 0, Qt.AlignmentFlag.AlignVCenter
        )
        footer_row.addWidget(
            self.footer_zoom_box, 0, Qt.AlignmentFlag.AlignCenter
        )
        self._footer_right_spacer = QSpacerItem(
            0, 0, QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Minimum
        )
        footer_row.addSpacerItem(self._footer_right_spacer)

        # The fit button shares the footer's hover selection.
        self.footer_hover = HoverSelection(self.footer_panel)
        self.footer_hover.install(self.fit_button)

        # Zoom controls leave while a RAW decodes and return with the same
        # fade the footer parameters use at the swap.
        # The footer's only described icon is "适合窗口"; it uses the same
        # warm hover label as the top-bar icons. The zoom -/+ buttons carry
        # no tooltip.
        self.warm_tooltips.install(self.fit_button)

        self._zoom_controls_hidden = False
        self._zoom_control_effects = []
        for widget in (self.zoom_control, self.fit_button):
            effect = QGraphicsOpacityEffect(widget)
            effect.setOpacity(1.0)
            effect.setEnabled(False)
            widget.setGraphicsEffect(effect)
            self._zoom_control_effects.append(effect)

        # Icon buttons that sit disabled while a RAW decodes behind the
        # preview; they all light up together when the decoded RAW lands.
        self._gated_icon_buttons = (
            (self.grid_button, "viewer_grid", 15, "#C7CDD7"),
            (self.histogram_button, "viewer_histogram", 15, "#C7CDD7"),
            (self.info_button, "viewer_info", 15, "#C7CDD7"),
            (self.fullscreen_button, "viewer_fullscreen", 15, "#C7CDD7"),
            (self.delete_button, "viewer_delete", 15, "#C7CDD7"),
            (self.more_button, "viewer_more", 15, "#C7CDD7"),
            (self.fit_button, "fit_window", 15, "#C7CDD7"),
        )
        self._gated_action_buttons = (
            self.more_button,
            self.format_button,
            self.open_button,
        )
        self._gated_action_effects = []
        for button in self._gated_action_buttons:
            effect = QGraphicsOpacityEffect(button)
            effect.setOpacity(1.0)
            effect.setEnabled(False)
            button.setGraphicsEffect(effect)
            self._gated_action_effects.append(effect)

        self.spec_row = SpecRow(self.footer_panel)
        self.footer_right_box = QWidget(self.footer_panel)
        self.footer_right_box.setObjectName("footerSpecs")
        right_layout = QHBoxLayout(self.footer_right_box)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)
        right_layout.addStretch(1)
        right_layout.addWidget(
            self.spec_row,
            0,
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
        )
        self.footer_right_box.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred
        )
        footer_row.addWidget(
            self.footer_right_box,
            0,
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
        )

        # Camera/lens metadata fades in with the RAW crossfade, so it never
        # appears while the embedded preview is still on screen.
        self._footer_meta_reveal = False
        self._pending_footer_meta = None
        self._footer_meta_effects = []
        for widget in (
            self.camera_icon,
            self.camera_label,
            self.footer_divider,
            self.lens_icon,
            self.lens_label,
            self.spec_row,
        ):
            effect = QGraphicsOpacityEffect(widget)
            effect.setOpacity(1.0)
            effect.setEnabled(False)
            widget.setGraphicsEffect(effect)
            self._footer_meta_effects.append(effect)

        root.addWidget(self.viewer_card, 1)
        # A frozen full-window cover sample sits behind each toolbar. Its
        # content never follows pan or intermediate zoom frames.
        self._glass_top = QWidget(self.viewer_toolbar)
        self._glass_bottom = QWidget(self.footer_panel)
        self._glass_images = (
            _GlassStripLabel(self._glass_top),
            _GlassStripLabel(self._glass_bottom),
        )
        self._chrome_glass_cache_key = None
        self._chrome_glass_cache: tuple[QPixmap, QPixmap] | None = None
        # The first image load invalidates the glass cache before any toolbar
        # patch is generated, so visibility state must exist from startup.
        self._glass_visible = [False, False]
        for glass in (self._glass_top, self._glass_bottom):
            glass.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            glass.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
            glass.hide()
            glass.lower()
            opacity = QGraphicsOpacityEffect(glass)
            opacity.setOpacity(0.0)
            glass.setGraphicsEffect(opacity)
        for image in self._glass_images:
            image.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            image.setScaledContents(True)
            image.setStyleSheet("background: transparent; border: none;")
        self._glass_effects = (
            self._glass_top.graphicsEffect(),
            self._glass_bottom.graphicsEffect(),
        )
        self._glass_animations = []
        for index, effect in enumerate(self._glass_effects):
            animation = QVariantAnimation(self)
            animation.setDuration(150)
            animation.setEasingCurve(QEasingCurve.Type.OutCubic)
            animation.valueChanged.connect(
                lambda value, target=effect: target.setOpacity(float(value))
            )
            animation.finished.connect(
                lambda strip=index: self._hide_glass_if_transparent(strip)
            )
            self._glass_animations.append(animation)

        # The footer remains a compact, stable toolbar below the preview.
        root.addWidget(self.footer_panel)
        return page

    @staticmethod
    def _wrap_side_panel(inner: QWidget) -> QWidget:
        host = QWidget()
        host.setObjectName("sidePanelHost")
        host.setFixedWidth(235)
        layout = QVBoxLayout(host)
        layout.setContentsMargins(20, 10, 20, 10)
        layout.addWidget(inner)
        host.hide()
        return host

    def _build_side_cards(self) -> QWidget:
        """Right-side floating stack for the histogram and file details."""
        host = QWidget()
        host.setObjectName("sidePanelHost")
        host.setFixedWidth(345)
        column = QVBoxLayout(host)
        column.setContentsMargins(20, 10, 20, 10)
        column.setSpacing(0)

        # ---- Histogram (top-right) ----
        self.histogram_card = SideCard()
        self.histogram_card.setObjectName("sidePanel")
        self.histogram_card.setFixedSize(305, 240)
        histogram_layout = QVBoxLayout(self.histogram_card)
        histogram_layout.setContentsMargins(18, 14, 18, 14)
        histogram_layout.setSpacing(10)
        histogram_layout.addLayout(
            self._side_card_header(
                "直方图",
                "收起直方图卡片",
                self._close_histogram_card,
                icon_name="viewer_histogram",
            )
        )
        self.histogram_tabs = HistogramTabs()
        self.histogram_tabs.channel_changed.connect(self._on_histogram_channel)
        histogram_layout.addWidget(self.histogram_tabs)
        self.side_histogram = HistogramView()
        self.side_histogram.setMinimumHeight(80)
        self.side_histogram.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        histogram_layout.addWidget(self.side_histogram, 1)
        stats_row = QHBoxLayout()
        stats_row.setContentsMargins(2, 0, 2, 0)
        stats_row.setSpacing(6)
        self._hist_stat_values: list[QLabel] = []
        for index, label_text in enumerate(("黑色", "亮部", "中间调")):
            stat_label = QLabel(label_text)
            stat_label.setObjectName("histStatLabel")
            stat_value = QLabel("—")
            stat_value.setObjectName("histStatValue")
            stats_row.addWidget(stat_label)
            stats_row.addWidget(stat_value)
            self._hist_stat_values.append(stat_value)
            if index < 2:
                stats_row.addStretch(1)
        histogram_layout.addLayout(stats_row)
        column.addWidget(self.histogram_card, 0, Qt.AlignmentFlag.AlignTop)
        column.addStretch(1)

        # ---- Image information (bottom-right) ----
        self.info_card = SideCard()
        self.info_card.setObjectName("sidePanel")
        self.info_card.setFixedSize(305, 374)
        info_layout = QVBoxLayout(self.info_card)
        info_layout.setContentsMargins(18, 14, 18, 14)
        info_layout.setSpacing(10)
        info_layout.addLayout(
            self._side_card_header(
                "图像信息",
                "收起信息卡",
                self._close_info_card,
                icon_name="viewer_info",
            )
        )

        self.inspector_info_scroll = SmoothScrollArea()
        self.inspector_info_scroll.setObjectName("sidePanelScroll")
        self.inspector_info_scroll.setWidgetResizable(True)
        self.inspector_info_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.inspector_info_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        info_body = QWidget()
        info_body.setObjectName("sidePanelScrollBody")
        grid = QGridLayout(info_body)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(10)
        grid.setColumnMinimumWidth(0, 64)
        self._side_info_values: dict[str, QLabel] = {}
        self._side_info_key_labels: dict[str, QLabel] = {}
        info_keys = (
            "文件名", "尺寸", "格式", "色彩空间", "文件大小",
            "修改时间", "清晰度", "路径",
        )
        for row, key in enumerate(info_keys):
            key_label = QLabel(key)
            key_label.setObjectName("sideInfoKey")
            value_label = QLabel("—")
            value_label.setObjectName("sideInfoValue")
            value_label.setWordWrap(True)
            value_label.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextSelectableByMouse
            )
            grid.addWidget(key_label, row, 0, Qt.AlignmentFlag.AlignTop)
            grid.addWidget(value_label, row, 1)
            self._side_info_values[key] = value_label
            self._side_info_key_labels[key] = key_label
        self._side_info_key_labels["清晰度"].hide()
        self._side_info_values["清晰度"].hide()
        grid.setColumnStretch(1, 1)
        self.inspector_info_scroll.setWidget(info_body)
        info_layout.addWidget(self.inspector_info_scroll, 1)

        self.info_loading = QLabel("正在加载")
        self.info_loading.setObjectName("sideInfoLoading")
        self.info_loading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.info_loading.hide()
        info_layout.addWidget(self.info_loading, 1)
        column.addWidget(self.info_card, 0, Qt.AlignmentFlag.AlignBottom)

        self.info_card_open = False
        self.histogram_card_open = False
        self.histogram_card.hide()
        self.info_card.hide()
        self.histogram_card.visibility_finished.connect(
            self._on_right_card_visibility_finished
        )
        self.info_card.visibility_finished.connect(
            self._on_right_card_visibility_finished
        )
        host.hide()
        return host

    @staticmethod
    def _side_card_header(
        title: str,
        tooltip: str,
        slot,
        *,
        icon_name: str | None = None,
    ) -> QHBoxLayout:
        header = QHBoxLayout()
        header.setSpacing(8)
        if icon_name is not None:
            icon_label = QLabel()
            icon_label.setObjectName("sidePanelIcon")
            icon_label.setFixedSize(20, 20)
            icon_label.setPixmap(
                icons.icon_pixmap(icon_name, UI_TOKENS["color"]["accent"], 18)
            )
            icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            header.addWidget(icon_label)
        title_label = QLabel(title)
        title_label.setObjectName("sidePanelTitle")
        header.addWidget(title_label)
        header.addStretch(1)
        close_button = HoverFadeButton(hover="#1E2634", radius=7.0)
        close_button.setObjectName("sidePanelClose")
        close_button.setIcon(icons.icon("close", "#C4CAD4", 17, "#565D6B"))
        close_button.setIconSize(QSize(17, 17))
        close_button.setFixedSize(28, 28)
        close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        close_button.setToolTip(tooltip)
        close_button.clicked.connect(slot)
        header.addWidget(close_button)
        return header

    def _viewer_nav_button(self, icon_name: str, tooltip: str) -> QPushButton:
        button = QPushButton()
        button.setObjectName("ghostIconButton")
        button.setIcon(icons.icon(icon_name, "#C7CDD7", 15, "#565D6B"))
        button.setIconSize(QSize(15, 15))
        button.setFixedSize(32, 32)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setToolTip(tooltip)
        return button

    def _ghost_button(self, icon_name: str, tooltip: str) -> QPushButton:
        button = QPushButton()
        button.setObjectName("ghostIconButton")
        button.setIcon(icons.icon(icon_name, "#C7CDD7", 15, "#565D6B"))
        button.setIconSize(QSize(15, 15))
        button.setFixedSize(32, 32)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setToolTip(tooltip)
        return button

    def _build_format_button(self) -> None:
        """RAW ⇄ JPG toggle, kept as slim as the glyph buttons around it.

        The pill shows the swap glyph and only the *current* format tag, so
        the state stays readable at icon-button width; the tooltip names the
        exact counterpart file and the ``J`` shortcut.
        """
        self.format_button = QPushButton()
        self.format_button.setObjectName("ghostIconButton")
        self.format_button.setFixedHeight(32)
        self.format_button.setAccessibleName("切换 RAW/JPG 显示")
        toggle_row = QHBoxLayout(self.format_button)
        toggle_row.setContentsMargins(9, 0, 9, 0)
        toggle_row.setSpacing(4)
        # Set the font before measuring: the fixed width is derived from the
        # label's hint, and QSS applies its font only after construction.
        switch_font = QFont(self.font())
        switch_font.setPixelSize(11)
        switch_font.setWeight(QFont.Weight.DemiBold)
        self.format_mid = QLabel(self.format_button)
        self.format_mid.setObjectName("formatSwitchArrow")
        self.format_mid.setFixedSize(15, 16)
        self.format_mid.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.format_mid.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents
        )
        toggle_row.addWidget(self.format_mid)
        side_label = QLabel("RAW", self.format_button)
        side_label.setObjectName("formatSwitchText")
        side_label.setFont(switch_font)
        metrics = QFontMetricsF(switch_font)
        side_label.setFixedWidth(
            round(
                max(
                    metrics.horizontalAdvance("RAW"),
                    metrics.horizontalAdvance("JPG"),
                    metrics.horizontalAdvance("—"),
                )
            )
        )
        side_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        toggle_row.addWidget(side_label)
        self._format_side_label = side_label
        self.format_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.format_button.setEnabled(False)
        self.format_button.setToolTip("没有相机 JPEG/RAW 配对文件")
        self.format_button.clicked.connect(self.toggle_paired_file)
        self.format_button.hide()
        self._refresh_format_arrows()
        self._sync_format_width()

    def _sync_format_width(self) -> None:
        """Size the pill from the row hint plus a little slack.

        The hint must be measured after the switch font is in place; a width
        frozen before QSS fonts applied used to clip the swap glyph.
        """
        row = self.format_button.layout()
        if row is not None:
            self.format_button.setFixedWidth(row.sizeHint().width() + 2)

    def _refresh_format_arrows(self) -> None:
        """Grey the swap glyph and tag when no RAW/JPEG pair is available.

        The label colour is set through the palette instead of QSS: a
        descendant ``:disabled`` selector is not reliably re-polished when the
        parent's enabled state flips, which left the text stuck grey.
        """
        color = "#C7CDD7" if self.format_button.isEnabled() else "#5A6270"
        self.format_mid.setPixmap(icons.icon_pixmap("swap_half", color, 15))
        palette = self._format_side_label.palette()
        palette.setColor(QPalette.ColorRole.WindowText, QColor(color))
        self._format_side_label.setPalette(palette)
        self._sync_format_width()

    def _footer_button(
        self, icon_name: str, tooltip: str, size: int = 32
    ) -> QPushButton:
        button = QPushButton()
        button.setObjectName("viewerIconButton")
        button.setIcon(icons.icon(icon_name, "#C7CDD7", 15, "#565D6B"))
        button.setIconSize(QSize(15, 15))
        button.setFixedSize(size, size)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setToolTip(tooltip)
        return button

    def eventFilter(self, watched, event) -> bool:
        for menu_attr, button_attr in (
            ("_more_menu", "more_button"),
            ("_home_menu", "home_menu_button"),
        ):
            menu = getattr(self, menu_attr, None)
            button = getattr(self, button_attr, None)
            if (
                button is not None
                and watched is button
                and event.type() == QEvent.Type.MouseButtonPress
                and menu is not None
                and menu.isVisible()
            ):
                # QMenu consumes clicks outside itself. Intercept a click on
                # its anchor so it closes instead of reopening immediately.
                menu.close()
                return True
        home_menu = getattr(self, "_home_menu", None)
        if (
            home_menu is not None
            and home_menu.isVisible()
            and event.type() == QEvent.Type.MouseButtonPress
        ):
            pos = event.globalPosition().toPoint()
            if not home_menu.rect().contains(home_menu.mapFromGlobal(pos)):
                home_menu.close()
        return super().eventFilter(watched, event)

    def _build_empty_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("emptyPage")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.home_titlebar = HomeTitleBar(
            page, title=f"RawSift {__version__}"
        )
        layout.addWidget(self.home_titlebar)

        body = QWidget()
        body.setObjectName("homeBody")
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(3, 3, 3, 3)
        body_layout.setSpacing(0)
        layout.addWidget(body, 1)

        drop_zone = HomeCard()
        drop_zone.setObjectName("homeDropZone")
        drop_zone.setFrameShape(QFrame.Shape.NoFrame)
        self._home_drop_zone_ref = drop_zone
        card_layout = QVBoxLayout(drop_zone)
        card_layout.setContentsMargins(0, 0, 0, 0)
        card_layout.setSpacing(0)

        self.home_stack = QStackedWidget()
        self.home_stack.setObjectName("homeStack")
        card_layout.addWidget(self.home_stack)

        # ---- Welcome / drop page ----
        welcome = QWidget()
        welcome.setObjectName("homePage")
        welcome_layout = QVBoxLayout(welcome)
        welcome_layout.setContentsMargins(18, 0, 18, 4)
        welcome_layout.setSpacing(0)
        welcome_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        welcome_layout.addStretch(1)
        artwork = HomeHero()
        welcome_layout.addWidget(artwork, 0, Qt.AlignmentFlag.AlignHCenter)
        welcome_layout.addSpacing(4)
        headline = SmoothTextLabel("拖放文件到此处")
        headline.setObjectName("homeHeadline")
        headline.setAlignment(Qt.AlignmentFlag.AlignCenter)
        welcome_layout.addWidget(headline)
        welcome_layout.addSpacing(12)
        center_open = self._open_split_button(
            192, 40, icon_size=17, compact=True
        )
        welcome_layout.addWidget(center_open, 0, Qt.AlignmentFlag.AlignHCenter)
        welcome_layout.addStretch(1)
        self.home_welcome_page = welcome
        self.home_stack.addWidget(welcome)

        # ---- Favorites page (navigated in-window from the collapsed menu) ----
        favorites_page = QWidget()
        favorites_page.setObjectName("homePage")
        favorites_layout = QVBoxLayout(favorites_page)
        favorites_layout.setContentsMargins(8, 8, 8, 8)
        favorites_layout.setSpacing(4)
        self.home_favorites_header = QFrame()
        self.home_favorites_header.setObjectName("homeFavoritesHeader")
        header_row = QHBoxLayout(self.home_favorites_header)
        header_row.setContentsMargins(0, 0, 0, 0)
        header_row.setSpacing(4)
        self.home_back_button = self._footer_button("viewer_previous", "返回")
        self.home_back_button.clicked.connect(self._show_home_welcome)
        header_row.addWidget(self.home_back_button)
        title = QLabel("收藏图片")
        title.setObjectName("homeViewTitle")
        header_row.addWidget(title)
        header_row.addStretch(1)
        self.home_fav_mode_button = self._footer_button(
            "home_list", "切换为文字预览"
        )
        self.home_fav_mode_button.clicked.connect(
            self._toggle_home_favorites_mode
        )
        header_row.addWidget(self.home_fav_mode_button)
        favorites_layout.addWidget(self.home_favorites_header)

        self.home_favorites_stack = QStackedWidget()
        self.home_favorites_stack.setObjectName("homeFavoritesStack")
        self.home_favorites_list = QListWidget()
        self.home_favorites_list.setObjectName("homeFavoritesList")
        self.home_favorites_list.setFrameShape(QFrame.Shape.NoFrame)
        self.home_favorites_list.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.home_favorites_list.setVerticalScrollMode(
            QListView.ScrollMode.ScrollPerPixel
        )
        self.home_favorites_list.setSpacing(2)
        self.home_favorites_list.setCursor(Qt.CursorShape.PointingHandCursor)
        self.home_favorites_list.itemClicked.connect(
            self._on_home_favorite_clicked
        )
        self.home_favorites_stack.addWidget(self.home_favorites_list)
        self.home_favorites_cards = QListWidget()
        self.home_favorites_cards.setObjectName("homeFavoritesCards")
        self.home_favorites_cards.setFrameShape(QFrame.Shape.NoFrame)
        self.home_favorites_cards.setViewMode(QListView.ViewMode.IconMode)
        self.home_favorites_cards.setFlow(QListView.Flow.LeftToRight)
        self.home_favorites_cards.setWrapping(True)
        self.home_favorites_cards.setResizeMode(QListView.ResizeMode.Adjust)
        self.home_favorites_cards.setMovement(QListView.Movement.Static)
        self.home_favorites_cards.setIconSize(QSize(96, 72))
        self.home_favorites_cards.setGridSize(QSize(116, 98))
        self.home_favorites_cards.setUniformItemSizes(True)
        self.home_favorites_cards.setSpacing(2)
        self.home_favorites_cards.setWordWrap(False)
        self.home_favorites_cards.setTextElideMode(
            Qt.TextElideMode.ElideMiddle
        )
        self.home_favorites_cards.setMouseTracking(True)
        self.home_favorites_cards.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.home_favorites_cards.setVerticalScrollMode(
            QListView.ScrollMode.ScrollPerPixel
        )
        self.home_favorites_cards.setCursor(Qt.CursorShape.PointingHandCursor)
        self.home_favorites_cards.itemClicked.connect(
            self._on_home_favorite_clicked
        )
        self.home_favorites_stack.addWidget(self.home_favorites_cards)
        favorites_layout.addWidget(self.home_favorites_stack, 1)
        for fav_view in (self.home_favorites_list, self.home_favorites_cards):
            fav_view.setContextMenuPolicy(
                Qt.ContextMenuPolicy.CustomContextMenu
            )
            fav_view.customContextMenuRequested.connect(
                lambda pos, view=fav_view: self._show_home_favorite_menu(
                    view, pos
                )
            )
        self.home_favorites_empty = QLabel("暂无收藏图片")
        self.home_favorites_empty.setObjectName("homeEmptyNote")
        self.home_favorites_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        favorites_layout.addWidget(self.home_favorites_empty, 1)
        self.home_favorites_page = favorites_page
        self.home_stack.addWidget(favorites_page)

        # Collapsed menu button lives inside the card at the top-left corner.
        self.home_menu_button = QPushButton(drop_zone)
        self.home_menu_button.setObjectName("homeMenuButton")
        self.home_menu_button.setIcon(
            icons.icon("home_menu", "#BFC6D2", 15, "#565D6B")
        )
        self.home_menu_button.setIconSize(QSize(15, 15))
        self.home_menu_button.setFixedSize(32, 32)
        self.home_menu_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.home_menu_button.setToolTip("更多")
        self.home_menu_button.move(8, 8)
        self.home_menu_button.clicked.connect(self._show_home_menu)
        self.home_menu_hover = HoverSelection(drop_zone)
        self.home_menu_hover.install(self.home_menu_button)
        self.home_menu_capsules = ActiveCapsuleGroup(
            drop_zone, (self.home_menu_button,)
        )
        self.home_menu_hover.set_active_capsules(self.home_menu_capsules)
        self.home_menu_hover._glow.raise_()
        self.home_menu_capsules.raise_()
        self.home_menu_button.raise_()
        self.warm_tooltips.install(self.home_menu_button)

        self.home_back_hover = HoverSelection(self.home_favorites_header)
        self.home_back_hover.set_move_animated(False)
        self.home_back_hover.install(self.home_back_button)
        self.home_back_hover.install(self.home_fav_mode_button)
        self.warm_tooltips.install(self.home_back_button)
        self.warm_tooltips.install(self.home_fav_mode_button)

        self._home_fav_generation = 0
        self._home_fav_paths: list[Path] = []
        self._home_fav_card_mode = True
        self._home_fav_loader = ThumbnailLoader(self)
        self._home_fav_loader.ready.connect(
            self._on_home_favorite_thumb_ready
        )
        self._home_fav_loader.start()
        self._refresh_home_favorites()
        self.home_stack.setCurrentWidget(welcome)
        body_layout.addWidget(drop_zone, 1)
        return page

    def _open_split_button(
        self, width: int, height: int, icon_size: int = 16, compact: bool = False
    ) -> QFrame:
        split = SquircleFrame(fill="#4476FB")
        split.setObjectName("emptyOpenSplit")
        split.setProperty("compact", compact)
        split.setFixedSize(width, height)
        row = QHBoxLayout(split)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        open_button = QPushButton("打开图像…")
        open_button.setObjectName("emptyOpenPrimary")
        open_button.setIcon(icons.icon("folder", "#FFFFFF", icon_size))
        open_button.setIconSize(QSize(icon_size, icon_size))
        open_button.setCursor(Qt.CursorShape.PointingHandCursor)
        open_button.setToolTip("可用鼠标框选多张图片")
        open_button.clicked.connect(self.open_dialog)
        row.addWidget(open_button, 1)
        divider = QFrame()
        divider.setObjectName("emptyOpenDivider")
        divider.setFixedSize(1, 17 if compact else 22)
        row.addWidget(divider, 0, Qt.AlignmentFlag.AlignVCenter)
        menu_button = QPushButton()
        menu_button.setObjectName("emptyOpenArrow")
        menu_button.setIcon(icons.icon("chevron_down", "#FFFFFF", 14))
        menu_button.setIconSize(QSize(14, 14))
        menu_button.setFixedWidth(36 if compact else 38)
        menu_button.setToolTip("打开图像（支持鼠标框选多张）")
        self.warm_tooltips.install(menu_button)
        menu_button.setCursor(Qt.CursorShape.PointingHandCursor)
        menu_button.clicked.connect(self.open_dialog)
        row.addWidget(menu_button)
        return split

    def _apply_home_favorites_mode(self) -> None:
        if self._home_fav_card_mode:
            self.home_favorites_stack.setCurrentWidget(
                self.home_favorites_cards
            )
            self.home_fav_mode_button.setIcon(
                icons.icon("home_list", "#C7CDD7", 15, "#565D6B")
            )
            self.home_fav_mode_button.setToolTip("切换为文字预览")
        else:
            self.home_favorites_stack.setCurrentWidget(
                self.home_favorites_list
            )
            self.home_fav_mode_button.setIcon(
                icons.icon("fav_cards", "#C7CDD7", 15, "#565D6B")
            )
            self.home_fav_mode_button.setToolTip("切换为卡片预览")

    def _toggle_home_favorites_mode(self) -> None:
        self._home_fav_card_mode = not self._home_fav_card_mode
        self._apply_home_favorites_mode()

    def _refresh_home_favorites(self) -> None:
        self._home_fav_generation += 1
        generation = self._home_fav_generation
        self._home_fav_loader.clear()
        self.home_favorites_list.clear()
        self.home_favorites_cards.clear()
        existing = [
            Path(item)
            for item in sorted(self._favorites())
            if Path(item).is_file()
        ]
        self._home_fav_paths = existing
        placeholder = icons.icon("photo", "#3A4150", 72)
        for index, path in enumerate(existing):
            item = QListWidgetItem(
                icons.icon("star", "#E8B45C", 15, "#565D6B"), path.name
            )
            item.setData(Qt.ItemDataRole.UserRole, str(path))
            item.setToolTip(str(path))
            item.setSizeHint(QSize(10, 34))
            self.home_favorites_list.addItem(item)
            card = QListWidgetItem(placeholder, path.name)
            card.setData(Qt.ItemDataRole.UserRole, str(path))
            card.setToolTip(str(path))
            card.setTextAlignment(Qt.AlignmentFlag.AlignHCenter)
            self.home_favorites_cards.addItem(card)
        has_items = bool(existing)
        self.home_favorites_stack.setVisible(has_items)
        self.home_favorites_empty.setVisible(not has_items)
        self.home_fav_mode_button.setVisible(has_items)
        self._apply_home_favorites_mode()
        if has_items:
            self._home_fav_loader.request(
                generation,
                [(index, path) for index, path in enumerate(existing)],
            )

    def _on_home_favorite_thumb_ready(
        self, generation: int, index: int, image: QImage, result
    ) -> None:
        if generation != self._home_fav_generation or image.isNull():
            return
        if not 0 <= index < len(self._home_fav_paths):
            return
        item = self.home_favorites_cards.item(index)
        if item is not None:
            item.setIcon(QIcon(QPixmap.fromImage(image)))

    def _on_home_favorite_clicked(self, item: QListWidgetItem) -> None:
        target = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(target, str) and Path(target).is_file():
            self._open_file_in_new_window(target)

    def _show_home_favorite_menu(self, view: QListWidget, pos: QPoint) -> None:
        item = view.itemAt(pos)
        if item is None:
            return
        target = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(target, str) or not target:
            return
        menu = _HomeMenuView(self)
        menu.set_entries([("star_filled", "取消收藏", target)])
        menu.activated_data.connect(self._remove_home_favorite)
        menu.closed.connect(menu.deleteLater)
        point = view.viewport().mapToGlobal(pos)
        screen = self.screen() or QApplication.primaryScreen()
        if screen is not None:
            available = screen.availableGeometry()
            point.setX(
                max(
                    available.left(),
                    min(point.x(), available.right() - menu.width() + 1),
                )
            )
            point.setY(
                max(
                    available.top(),
                    min(point.y(), available.bottom() - menu.height() + 1),
                )
            )
        menu.move(point)
        menu.show()
        menu.raise_()
        menu.setFocus()

    def _remove_home_favorite(self, target: str) -> None:
        favorites = self._favorites()
        if target in favorites:
            favorites.discard(target)
            self._settings().setValue("favorites", sorted(favorites))
        self._refresh_home_favorites()

    def _show_home_welcome(self) -> None:
        self.home_stack.setCurrentWidget(self.home_welcome_page)
        self.home_menu_button.show()
        self.home_menu_button.raise_()
        self.home_back_hover.reset()

    def _show_home_favorites(self) -> None:
        self._refresh_home_favorites()
        self.home_stack.setCurrentWidget(self.home_favorites_page)
        self.home_menu_hover.reset()
        self.home_menu_button.hide()

    @staticmethod
    def _home_menu_entries() -> list[tuple[str, str, str]]:
        """Home overflow menu entries; future features can be appended here."""
        return [
            ("star", "收藏图片", "home:favorites"),
            ("multi_grid", "并排网格", "home:grid"),
        ]

    def _show_home_menu(self) -> None:
        if self._home_menu is not None:
            if self._home_menu.isVisible():
                self._home_menu.close()
            return
        # A click on the anchor while the popup is open can also reach the
        # button as a release after the popup dismissed itself on press;
        # swallow that trailing click instead of reopening for one frame.
        if time.monotonic() - self._home_menu_closed_at < 0.2:
            return
        view = _HomeMenuView(self)
        view.set_entries(self._home_menu_entries())
        view.activated_data.connect(self._on_home_menu_activated)
        view.closed.connect(lambda current=view: self._on_home_menu_closed(current))
        self._home_menu = view
        self._set_panel_active(self.home_menu_button, True)
        position = self.home_menu_button.mapToGlobal(
            QPoint(0, self.home_menu_button.height() + 4)
        )
        view.move(position)
        view.show()
        view.raise_()
        view.setFocus()

    def _on_home_menu_activated(self, target: str) -> None:
        if target == "home:favorites":
            self._show_home_favorites()
        elif target == "home:grid":
            self._enter_grid_mode()

    def _on_home_menu_closed(self, view) -> None:
        if self._home_menu is view:
            self._home_menu = None
            self._home_menu_closed_at = time.monotonic()
            self._set_panel_active(self.home_menu_button, False)
        view.deleteLater()

    def _enter_grid_mode(self) -> None:
        if self._comparison_active:
            self._exit_comparison()
        self._grid_return_size = self.size()
        self.grid_page.show_empty()
        self.page_stack.setCurrentWidget(self.grid_page)

    def _fit_grid_window_to_content(self) -> None:
        if (
            self.grid_page.compact_preview
            or not self._home_compact
            or self.page_stack.currentWidget() is not self.grid_page
            or not self.grid_page.tiles()
        ):
            return
        screen = self.screen() or QApplication.primaryScreen()
        if screen is not None:
            available = screen.availableGeometry()
            max_width = max(self._HOME_MIN_SIZE.width(), available.width() - 24)
            max_height = max(self._HOME_MIN_SIZE.height(), available.height() - 24)
        else:
            max_width, max_height = 1200, 760
        width = max(self._HOME_MIN_SIZE.width(), min(self.width(), max_width))
        preferred = self.grid_page.preferred_size(
            width, max_height, fixed_width=width
        )
        if preferred.isEmpty():
            return
        target_height = max(
            self._HOME_MIN_SIZE.height(), min(preferred.height(), max_height)
        )
        if self.width() == width and self.height() == target_height:
            return
        center = self.frameGeometry().center()
        self.resize(width, target_height)
        frame = self.frameGeometry()
        frame.moveCenter(center)
        self.move(frame.topLeft())
        self._sync_resize_grips()
        self.update()

    def _exit_grid_mode(self) -> None:
        if self.page_stack.currentWidget() is not self.grid_page:
            return
        self.grid_page.clear()
        self.page_stack.setCurrentWidget(self.empty_page)
        self._set_compact_home_mode(True)
        restore = self._grid_return_size
        self._grid_return_size = None
        if self._home_compact:
            target = (
                restore.expandedTo(self._HOME_MIN_SIZE)
                if restore is not None
                else self._HOME_SIZE
            )
            screen = self.screen() or QApplication.primaryScreen()
            if screen is not None:
                available = screen.availableGeometry()
                target.setWidth(min(target.width(), available.width() - 24))
                target.setHeight(min(target.height(), available.height() - 24))
            if self.size() != target:
                center = self.frameGeometry().center()
                self.resize(target)
                frame = self.frameGeometry()
                frame.moveCenter(center)
                self.move(frame.topLeft())
                self._sync_resize_grips()
                self.update()
        self._refresh_home_menu_state()

    def _open_grid_window(self) -> None:
        paths = self.grid_page.paths()
        if len(paths) < 2:
            return
        images = [tile.image() for tile in self.grid_page.tiles()]
        details = [tile.info_detail() for tile in self.grid_page.tiles()]
        window = GridViewerWindow(
            paths, images, self._initial_window_size(), details=details
        )
        window.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        window_id = id(window)
        _GRID_WINDOWS[window_id] = window
        window.destroyed.connect(
            lambda _obj=None, key=window_id: _GRID_WINDOWS.pop(key, None)
        )
        window.show()
        window.raise_()
        window.activateWindow()

    def _refresh_home_menu_state(self) -> None:
        if self._home_menu is not None and self._home_menu.isVisible():
            self._home_menu.close()
        self._show_home_welcome()

    def _set_home_drag_active(self, active: bool) -> None:
        zone = self._home_drop_zone_ref
        if zone is None:
            return
        if self.page_stack.currentWidget() is not self.empty_page:
            active = False
        if bool(zone.property("dragActive")) == active:
            return
        zone.setProperty("dragActive", bool(active))
        zone.style().unpolish(zone)
        zone.style().polish(zone)
        zone.update()

    def _apply_style(self) -> None:
        colors = UI_TOKENS["color"]
        sizes = UI_TOKENS["font_size"]
        weights = UI_TOKENS["font_weight"]
        spaces = UI_TOKENS["space"]
        radii = UI_TOKENS["radius"]
        self.setStyleSheet(f"""
            QMainWindow, QStackedWidget#pageStack, QWidget#viewerPage,
            QWidget#emptyPage, QWidget#emptyContent {{
                background: transparent;
                color: {colors['text']};
            }}
            QMainWindow[homeSurface="true"],
            QStackedWidget#pageStack[homeSurface="true"] {{
                background: transparent;
            }}
            QWidget#viewerPage {{
                background: transparent;
                border: none;
            }}
            QFrame#windowGlassHighlight {{
                border: none;
                background: qlineargradient(
                    x1: 0, y1: 0, x2: 1, y2: 0,
                    stop: 0 rgba(111, 129, 154, 0),
                    stop: 0.18 rgba(111, 129, 154, 18),
                    stop: 0.5 rgba(158, 175, 199, 34),
                    stop: 0.82 rgba(111, 129, 154, 18),
                    stop: 1 rgba(111, 129, 154, 0)
                );
            }}
            QFrame#viewerToolbar, QFrame#viewerFooterPanel {{
                background: transparent;
                border: none;
                border-radius: 0;
            }}
            QFrame#viewerToolbar {{ min-height: 34px; }}
            QLabel#iconLabel, QLabel#logo, QLabel#brandLogo,
            QLabel#emptyArtwork, QWidget#imageStage {{
                background: transparent;
            }}
            QPushButton {{
                min-height: {UI_TOKENS['control_height']}px;
                color: {colors['text']};
                background: {colors['button']};
                border: none;
                border-radius: {radii['button']}px;
                padding: 0 {spaces['button_h']}px;
                font-size: {sizes['button']}px;
                font-weight: {weights['medium']};
            }}
            QPushButton:hover {{ background: {colors['button_hover']}; }}
            QPushButton:pressed {{ background: {colors['button_pressed']}; }}
            QPushButton:disabled {{
                color: {colors['button_disabled_text']};
                background: {colors['button_disabled']};
            }}

            /* ---- Loaded image view ---- */
            QLabel#viewerFilename {{
                color: {colors['text']};
                font-size: 12px;
                font-weight: {weights['semibold']};
            }}
            QLabel#viewerIndex {{
                color: #7E8695;
                font-size: 11px;
            }}
            QPushButton#ghostIconButton {{
                background: transparent;
                border: none;
                border-radius: 9px;
                padding: 0;
                min-height: 32px;
                max-height: 32px;
            }}
            QPushButton#ghostIconButton:hover {{ background: #232935; }}
            QPushButton#ghostIconButton:disabled {{ background: transparent; }}
            QFrame#viewerCard {{
                background: transparent;
                border: none;
                border-radius: 0;
            }}
            QLabel#infoPrimary {{
                color: {colors['text']};
                font-size: 11px;
                font-weight: {weights['semibold']};
            }}
            QLabel#footerFormatLabel {{
                color: #A6ADBA;
                font-size: 11px;
                font-weight: {weights['semibold']};
            }}
            QLabel#infoValue, QLabel#infoSecondary {{
                color: #A6ADBA;
                font-size: 11px;
            }}
            QLabel#specValue {{
                color: #B8BEC9;
                font-size: 11px;
            }}
            QFrame#specSeparator, QFrame#footerDivider {{
                background: #252D38;
                border: none;
            }}
            QLabel#formatSwitchText {{
                background: transparent;
                font-size: 11px;
                font-weight: {weights['semibold']};
            }}
            QLabel#formatSwitchArrow {{ background: transparent; }}
            QPushButton#viewerIconButton {{
                background: transparent;
                border: none;
                border-radius: 9px;
                padding: 0;
                min-height: 32px;
                max-height: 32px;
            }}
            QPushButton#viewerIconButton:hover {{ background: #232935; }}
            QPushButton#viewerIconButton[active="true"] {{
                color: #E4EBF8;
                background: transparent;
            }}
            QPushButton#viewerIconButton:disabled {{ background: transparent; }}
            /* The hover groups draw the selection themselves. */
            QPushButton#viewerIconButton[groupHover="true"]:hover,
            QPushButton#ghostIconButton[groupHover="true"]:hover {{
                background: transparent;
            }}
            QPushButton#viewerIconButton[active="true"][groupHover="true"]:hover {{
                background: transparent;
            }}
            QWidget#zoomControl {{
                background: rgba(23, 27, 35, 210);
                border: 1px solid rgba(112, 126, 149, 45);
                border-radius: 15px;
            }}
            QLabel#zoomValueLabel {{
                color: #CBD1DC;
                font-size: 11px;
                font-weight: 500;
                background: transparent;
            }}
            QToolButton#zoomStepButton {{
                color: #C7CDD7;
                background: transparent;
                border: none;
                border-radius: 10px;
                padding: 0;
                font-size: 15px;
                min-height: 22px;
                max-height: 22px;
            }}
            QToolButton#zoomStepButton:disabled {{ color: #626B79; }}
            /* ZoomSlider paints its own track and handle. */
            QSlider#zoomSlider {{ background: transparent; }}
            QLabel#imageLabel {{
                background: transparent;
                color: {colors['muted']};
                font-size: {sizes['placeholder']}px;
            }}

            /* ---- Side cards ---- */
            QWidget#sidePanelHost {{ background: transparent; }}
            QFrame#sidePanel {{
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 rgba(21, 25, 32, 238),
                    stop:1 rgba(14, 17, 23, 245));
                border: 1px solid #2C333D;
                border-radius: 16px;
            }}
            QLabel#sidePanelTitle {{
                color: #ECEFEF;
                font-size: 16px;
                font-weight: {weights['semibold']};
            }}
            QPushButton#sidePanelClose {{
                background: transparent;
                border: none;
                border-radius: 7px;
                padding: 0;
                min-height: 0;
            }}
            QListWidget#sideThumbnailGrid {{
                background: transparent;
                border: none;
                outline: none;
            }}
            QListWidget#sideThumbnailGrid::item {{
                background: transparent;
                border: none;
                padding: 0;
            }}
            QListWidget#sideThumbnailGrid::item:hover,
            QListWidget#sideThumbnailGrid::item:selected {{
                background: transparent;
            }}
            QLabel#sideInfoKey {{
                color: #A6ADB8;
                font-size: 13px;
            }}
            QLabel#sideInfoValue {{
                color: #E8ECF3;
                font-size: 13px;
            }}
            QLabel#histStatLabel {{
                color: #E8ECF3;
                font-size: 14px;
                font-weight: {weights['semibold']};
            }}
            QLabel#histStatValue {{
                color: #A6ADB8;
                font-size: 14px;
            }}
            QLabel#sideInfoLoading {{
                color: #8A919D;
                font-size: 12px;
            }}
            QScrollArea#sidePanelScroll,
            QScrollArea#sidePanelScroll QWidget,
            QWidget#sidePanelScrollBody {{
                background: transparent;
                border: none;
            }}
            QListWidget#sideThumbnailGrid QScrollBar:vertical,
            QScrollArea#sidePanelScroll QScrollBar:vertical {{
                background: transparent;
                width: 6px;
                margin: 2px 0;
                border: none;
            }}
            QListWidget#sideThumbnailGrid QScrollBar::handle:vertical,
            QScrollArea#sidePanelScroll QScrollBar::handle:vertical {{
                background: #4A5160;
                border-radius: 3px;
                min-height: 28px;
            }}
            QListWidget#sideThumbnailGrid QScrollBar::add-line:vertical,
            QListWidget#sideThumbnailGrid QScrollBar::sub-line:vertical,
            QScrollArea#sidePanelScroll QScrollBar::add-line:vertical,
            QScrollArea#sidePanelScroll QScrollBar::sub-line:vertical {{
                height: 0;
            }}
            QListWidget#sideThumbnailGrid QScrollBar::add-page:vertical,
            QListWidget#sideThumbnailGrid QScrollBar::sub-page:vertical,
            QScrollArea#sidePanelScroll QScrollBar::add-page:vertical,
            QScrollArea#sidePanelScroll QScrollBar::sub-page:vertical {{
                background: transparent;
            }}

            /* ---- Immersive preview ---- */
            QWidget#viewerPage[immersive="true"] {{
                background: transparent;
            }}
            QFrame#viewerCard[immersive="true"] {{
                background: transparent;
                border: none;
                border-radius: 0;
            }}

            /* ---- Compact home view ---- */
            QWidget#emptyPage, QWidget#homeBody, QWidget#homeTitleBar {{
                background: transparent;
            }}
            QStackedWidget#homeStack, QWidget#homePage {{
                background: transparent;
                border: none;
            }}
            QFrame#homeDropZone {{
                background: transparent;
                border: none;
            }}
            QPushButton#homeMenuButton {{
                background: transparent;
                border: none;
                border-radius: 12px;
                padding: 0;
                min-height: 0;
            }}
            QLabel#homeHeadline {{
                color: #F2F5FA;
                font-size: 15px;
                font-weight: {weights['semibold']};
            }}
            QFrame#homeFavoritesHeader {{
                background: transparent;
                border: none;
            }}
            QLabel#homeViewTitle {{
                color: {colors['text']};
                font-size: 13px;
                font-weight: {weights['semibold']};
            }}
            QListWidget#homeFavoritesList {{
                background: transparent;
                border: none;
                outline: 0;
                color: #D5DBE6;
                font-size: 12px;
            }}
            QListWidget#homeFavoritesList::item {{
                color: #D5DBE6;
                border-radius: 8px;
                padding: 0 8px;
            }}
            QListWidget#homeFavoritesList::item:hover {{
                background: rgba(255, 255, 255, 16);
            }}
            QListWidget#homeFavoritesList::item:selected {{
                background: rgba(255, 255, 255, 24);
                color: #FFFFFF;
            }}
            QStackedWidget#homeFavoritesStack {{
                background: transparent;
                border: none;
            }}
            QListWidget#homeFavoritesCards {{
                background: transparent;
                border: none;
                outline: 0;
                color: #C7CEDB;
                font-size: 11px;
            }}
            QListWidget#homeFavoritesCards::item {{
                color: #C7CEDB;
                border-radius: 8px;
                padding: 4px 4px 3px 4px;
            }}
            QListWidget#homeFavoritesCards::item:hover {{
                background: rgba(255, 255, 255, 16);
                color: #F2F4F8;
            }}
            QListWidget#homeFavoritesCards::item:selected {{
                background: rgba(255, 255, 255, 24);
                color: #FFFFFF;
            }}
            QLabel#homeEmptyNote {{
                color: #7F8796;
                font-size: 12px;
            }}
            QFrame#emptyOpenSplit {{
                background: transparent;
                border: none;
            }}
            QPushButton#emptyOpenPrimary, QPushButton#emptyOpenArrow {{
                color: #FFFFFF;
                background: transparent;
                border: none;
                padding: 0;
                min-height: 0;
                font-size: 14px;
                font-weight: {weights['semibold']};
            }}
            QPushButton#emptyOpenPrimary {{
                border-radius: 0;
                padding-left: 14px;
                padding-right: 6px;
            }}
            QFrame#emptyOpenSplit[compact="true"] QPushButton#emptyOpenPrimary {{
                font-size: 14px;
                padding-left: 20px;
                padding-right: 0;
            }}
            QPushButton#emptyOpenArrow {{
                border-radius: 0;
            }}
            QFrame#emptyOpenDivider {{
                background: rgba(255, 255, 255, 0.28);
                border: none;
            }}
            /* ---- Menus and dialogs ---- */
            QMenu {{
                background: #141A24;
                color: {colors['text']};
                border: 1px solid #242D3B;
                border-radius: 8px;
                padding: 6px;
            }}
            QMenu::item {{ padding: 6px 18px; border-radius: 6px; }}
            QMenu::item:selected {{ background: #1F2836; }}
            QMenu::item:disabled {{ color: #5F6875; }}
            QMenu::separator {{
                height: 1px;
                background: #232C3A;
                margin: 5px 8px;
            }}
            QToolTip {{
                background: #161C27;
                color: {colors['text']};
                border: 1px solid {colors['line']};
                padding: 6px 8px;
                border-radius: 6px;
            }}
        """)

    def open_dialog(self) -> None:
        raw_patterns = " ".join(
            f"*{extension}" for extension in RAW_EXTENSIONS
        )
        raster_patterns = " ".join(
            f"*{extension}" for extension in RASTER_EXTENSIONS
        )
        filenames, _ = QFileDialog.getOpenFileNames(
            self,
            "选择 RAW 或图片（可同时选中 RAW 与同名 JPEG 并排比较）",
            "",
            "所有支持的图片 "
            f"({raw_patterns} {raster_patterns});;RAW 文件 ({raw_patterns});;"
            f"普通图片 ({raster_patterns});;所有文件 (*)",
        )
        if not filenames:
            return
        if len(filenames) == 1:
            self.open_image_path(filenames[0])
            return
        self.open_paths(filenames)

    def open_paths(self, filenames: list[str]) -> None:
        """Open dragged/selected/command-line paths.

        Only a RAW and its same-stem JPEG open side by side (in this window);
        any other selection opens its first image in the normal single view.
        """
        paths: list[Path] = []
        seen: set[str] = set()
        for filename in filenames:
            path = Path(filename).expanduser().resolve()
            if not is_supported_image(path):
                continue
            key = self._cache_key(path)
            if key not in seen:
                seen.add(key)
                paths.append(path)
        if not paths:
            return
        pair = self._explicit_raw_jpeg_pair(paths)
        if self._home_compact:
            # The launcher keeps its own window; the picture opens in a
            # dedicated viewer window instead of morphing this one.
            if pair is not None:
                self._open_pair_in_new_window(pair[0], pair[1])
            else:
                self._open_file_in_new_window(str(paths[0]))
            return
        if pair is not None:
            if self._comparison_active:
                self._exit_comparison()
            self._enter_pair_comparison(pair[0], pair[1])
            return
        if self._comparison_active:
            self._exit_comparison()
        self.load_file(str(paths[0]))

    @staticmethod
    def _explicit_raw_jpeg_pair(paths: list[Path]) -> tuple[Path, Path] | None:
        """Return (RAW, JPEG) when the selection is exactly such a twin pair."""
        if len(paths) != 2:
            return None
        raws = [p for p in paths if p.suffix.lower() in RAW_EXTENSIONS]
        jpegs = [p for p in paths if p.suffix.lower() in JPEG_EXTENSIONS]
        if len(raws) != 1 or len(jpegs) != 1:
            return None
        raw, jpeg = raws[0], jpegs[0]
        if raw.parent == jpeg.parent and raw.stem.casefold() == jpeg.stem.casefold():
            return raw, jpeg
        return None

    def open_image_path(self, filename: str) -> None:
        """Open an image in its own viewer window, leaving the launcher alone."""
        self._open_file_in_new_window(filename)

    @staticmethod
    def _create_viewer_window() -> "MainWindow":
        """Build and register a standalone viewer window."""
        window = MainWindow(compact_home=False)
        window.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        window_id = id(window)
        _OPEN_WINDOWS[window_id] = window
        window.destroyed.connect(
            lambda _obj=None, key=window_id: _OPEN_WINDOWS.pop(key, None)
        )
        return window

    @staticmethod
    def _open_file_in_new_window(filename: str) -> None:
        """Open a selected image in a separate window, leaving this one alone."""
        window = MainWindow._create_viewer_window()
        window.show()
        window.load_file(filename)

    @staticmethod
    def _open_pair_in_new_window(raw_path: Path, jpeg_path: Path) -> None:
        """Compare a RAW/JPEG pair in a separate window."""
        window = MainWindow._create_viewer_window()
        window.show()
        window._enter_pair_comparison(raw_path, jpeg_path)

    def load_file(self, filename: str) -> None:
        if not is_supported_image(filename):
            QMessageBox.warning(
                self,
                "不支持的格式",
                "支持 RAF、DNG、CR2、CR3、NEF、ARW、RW2、HEIC/HEIF、JPEG、PNG、TIFF、BMP、WebP 和 GIF。",
            )
            return
        requested_path = Path(filename).expanduser().resolve()
        switching_page = self.page_stack.currentWidget() is not self.viewer_page
        if switching_page:
            self.setUpdatesEnabled(False)
        if self.page_stack.currentWidget() is self.grid_page:
            self.grid_page.clear()
            self._grid_return_size = None
            if self._home_compact:
                self.resize(self._HOME_SIZE)
        self._set_compact_home_mode(False)
        self._end_hold_zoom()
        self._end_card_motion()
        self._cancel_pending_swap()
        self._capture_pair_switch_view(requested_path)
        self.page_stack.setCurrentWidget(self.viewer_page)
        if switching_page:
            self.setUpdatesEnabled(True)
            self.update()
        self._blur_notice_dismissed_key = None
        self.image_stage.clear_blur_warning()
        self._pair_prefetch_timer.stop()
        self._trim_navigation_cache(requested_path.parent)
        target_key = self._cache_key(requested_path)
        cached_preview = self._take_neighbor_preview(requested_path)
        # RAW decodes show the small floating badge in the canvas corner; the
        # camera's embedded JPEG (or a cached frame) is shown immediately.
        is_raw_target = requested_path.suffix.lower() in RAW_EXTENSIONS
        cached = self._decoded_pair_cache.get(self._cache_key(requested_path))
        if cached is not None:
            self._pending_load_path = None
            self._cache_loaded_image(cached)
            self._current_path = requested_path
            self._sync_format_button_visibility(requested_path)
            self.image_stage.hide_decode_badge()
            self._reset_view_for_new_target()
            self._refresh_folder_list(requested_path)
            self.filename_label.setText(requested_path.name)
            self._update_navigation()
            self._on_loaded(cached)
            return
        neighbor = self._take_navigation_image(requested_path)
        if neighbor is not None:
            # The frame was decoded in the background; show it immediately
            # instead of running the loader again.
            self._pending_load_path = None
            self._cache_loaded_image(neighbor)
            self._current_path = requested_path
            self._sync_format_button_visibility(requested_path)
            self.image_stage.hide_decode_badge()
            self._reset_view_for_new_target()
            self._refresh_folder_list(requested_path)
            self.filename_label.setText(requested_path.name)
            self._update_navigation()
            self._on_loaded(neighbor)
            return
        if (
            self._pair_worker is not None
            and self._pair_worker.isRunning()
            and self._cache_key(Path(self._pair_worker.path))
            == self._cache_key(requested_path)
        ):
            self._pending_load_path = filename
            return
        if self._worker is not None and self._worker.isRunning():
            # The current decode keeps running, but a cached frame for the
            # new target can be painted right away so rapid stepping never
            # falls back to a loading state. The full decode is queued.
            self._current_path = requested_path
            self._loaded = None
            self._paired_path = None
            self._sync_format_button_visibility(requested_path)
            self._set_pair_control_enabled(False)
            self._set_footer_loading()
            self._set_zoom_controls_enabled(False)
            self.zoom_control.set_blank()
            self._refresh_folder_list(requested_path)
            self.filename_label.setText(requested_path.name)
            self._update_navigation()
            self._update_favorite_icon()
            if is_raw_target:
                self.image_stage.show_decode_badge()
                self._dim_decode_actions()
            else:
                self.image_stage.hide_decode_badge()
                self._reveal_decode_actions()
            if self.left_panel_host.isVisible():
                self.thumbnail_panel.set_images(
                    self._folder_files or [requested_path],
                    requested_path,
                    self._folder_stacks or [[requested_path]],
                    self._capture_times,
                )
            if self.histogram_card_open:
                self._update_side_histogram()
            if self.info_card_open:
                self._update_side_info()
            has_frame = self._pixmap is not None and not self._pixmap.isNull()
            if cached_preview is not None:
                self._show_frame(cached_preview, 2, target_key)
            elif has_frame:
                self._request_urgent_preview(requested_path)
            self._pending_load_path = filename
            return
        self._reset_view_for_new_target()
        self.open_button.setEnabled(False)
        self._loaded = None
        self._pair_cache_failures.clear()
        # Keep the recent-image cache so backward/forward navigation can reuse
        # the last full-resolution frame instead of decoding it again.
        self._paired_path = None
        self._set_pair_control_enabled(False)
        self._current_path = Path(filename).expanduser().resolve()
        self._sync_format_button_visibility(self._current_path)
        self._refresh_folder_list(self._current_path)
        self.filename_label.setText(self._current_path.name)
        self.index_label.setText("正在读取…")
        self._set_footer_loading()
        self.zoom_control.set_blank()
        self._set_zoom_controls_enabled(False)
        self.image_label.setText("")
        # Keep the previous frame on screen while the next one decodes; only
        # a cold open (no image yet) shows the centered loading overlay.
        has_frame = self._pixmap is not None and not self._pixmap.isNull()
        self.image_stage.set_loading(not has_frame)
        if is_raw_target:
            self.image_stage.show_decode_badge()
            self._dim_decode_actions()
        else:
            self.image_stage.hide_decode_badge()
            self._reveal_decode_actions()
        if self.left_panel_host.isVisible():
            self.thumbnail_panel.set_images(
                self._folder_files or [self._current_path],
                self._current_path,
                self._folder_stacks or [[self._current_path]],
                self._capture_times,
            )
        if self.histogram_card_open:
            self._update_side_histogram()
        if self.info_card_open:
            self._update_side_info()
        self._update_favorite_icon()

        worker = ImageLoadWorker(
            str(self._current_path),
            self._raster_preview_size(),
            skip_raster_preview=cached_preview is not None,
        )
        self._worker = worker
        worker.preview_ready.connect(self._on_preview)
        worker.raw_seed_ready.connect(self._on_raw_seed)
        worker.loaded.connect(self._on_loaded)
        worker.failed.connect(self._on_failed)
        worker.finished.connect(self._on_worker_finished)
        worker.start()
        if cached_preview is not None:
            self._show_frame(cached_preview, 2, target_key)
        elif has_frame:
            # Keep the previous frame until a real screen preview lands;
            # a tiny Explorer thumbnail would only flash here.
            self._request_urgent_preview(self._current_path)
        # A cold open keeps the loading overlay until the screen preview or
        # full decode arrives, so the image never flashes at a small scale.

    # Retain this convenience alias for scripts that used the original API.
    def load_raf(self, filename: str) -> None:
        self.load_file(filename)

    def _refresh_folder_list(self, path: Path, *, rescan: bool = False) -> None:
        try:
            resolved = path.resolve()
        except OSError:
            resolved = path
        files = self._folder_files
        same_folder = bool(files) and files[0].parent == resolved.parent
        if rescan or not same_folder:
            scanned = _folder_images(path.parent)
            if not scanned:
                scanned = [path]
            files = self._apply_folder_stacks(scanned)
            self._folder_files = files
        elif not self._folder_stacks:
            files = self._apply_folder_stacks(files)
            self._folder_files = files
        self._folder_index = 0
        found = False
        for index, candidate in enumerate(files):
            try:
                candidate_resolved = candidate.resolve()
            except OSError:
                candidate_resolved = candidate
            if candidate_resolved == resolved:
                self._folder_index = index
                found = True
                break
        if not found:
            # A paired JPEG is hidden from the list in favour of its RAW
            # twin; navigate from that twin's position instead of the start.
            for index, candidate in enumerate(files):
                if candidate.stem.casefold() == path.stem.casefold():
                    self._folder_index = index
                    break

    def _capture_time_for(self, path: Path) -> float:
        """EXIF capture time (fallback: file mtime), cached per file stamp."""
        key = str(path)
        try:
            stat = path.stat()
            cached = self._capture_time_cache.get(key)
            if (
                cached is not None
                and cached[0] == stat.st_mtime_ns
                and cached[1] == stat.st_size
            ):
                return cached[2]
            captured = read_capture_time(path)
            if captured is None:
                captured = stat.st_mtime
            self._capture_time_cache[key] = (
                stat.st_mtime_ns,
                stat.st_size,
                captured,
            )
            return captured
        except OSError:
            return 0.0

    def _apply_folder_stacks(self, files: list[Path]) -> list[Path]:
        """Cluster by capture time; return the flat path order for navigation."""
        times: dict[str, float] = {}
        entries: list[tuple[Path, float]] = []
        for file_path in files:
            captured = self._capture_time_for(file_path)
            times[self._cache_key(file_path)] = captured
            entries.append((file_path, captured))
        stacks = group_bursts(entries)
        self._capture_times = times
        self._folder_stacks = stacks
        lookup: dict[str, tuple[int, int]] = {}
        ordered: list[Path] = []
        for stack_index, stack in enumerate(stacks):
            for member_index, member in enumerate(stack):
                lookup[self._cache_key(member)] = (stack_index, member_index)
                ordered.append(member)
        self._stack_lookup = lookup
        return ordered

    def _stack_position(self, path: Path | None) -> tuple[int, int] | None:
        if path is None:
            return None
        return self._stack_lookup.get(self._cache_key(path))

    def _update_navigation(self) -> None:
        total = len(self._folder_stacks)
        position = self._stack_position(self._current_path)
        if total:
            if position is not None:
                stack_index, member_index = position
                stack_len = len(self._folder_stacks[stack_index])
                if stack_len > 1:
                    self.index_label.setText(
                        f"{stack_index + 1} / {total} · 连拍 {member_index + 1}/{stack_len}"
                    )
                else:
                    self.index_label.setText(f"{stack_index + 1} / {total}")
            else:
                self.index_label.setText(f"{self._folder_index + 1} / {total}")
        if position is None:
            self.back_button.setEnabled(False)
            self.forward_button.setEnabled(False)
            return
        stack_index = position[0]
        self.back_button.setEnabled(stack_index > 0)
        self.forward_button.setEnabled(stack_index < total - 1)

    def _step_image(self, offset: int) -> None:
        if self._comparison_active:
            # The single-image canvas is hidden during RAW/JPEG comparison.
            return
        if not self._folder_stacks:
            return
        base_index = self._folder_index
        if self._pending_load_path is not None:
            # Rapid clicks step from the queued image, not the one on screen.
            for index, candidate in enumerate(self._folder_files):
                if str(candidate) == self._pending_load_path:
                    base_index = index
                    break
        base_path = (
            self._folder_files[base_index]
            if 0 <= base_index < len(self._folder_files)
            else None
        )
        position = self._stack_position(base_path)
        if position is None:
            return
        target = position[0] + offset
        if not 0 <= target < len(self._folder_stacks):
            return
        # A burst stack counts as one picture while stepping: land on its
        # first frame; individual frames can be picked from the thumbnails.
        self.load_file(str(self._folder_stacks[target][0]))

    @staticmethod
    def _settings() -> QSettings:
        # Keep the original settings identity so favourites and window
        # geometry survive the RawSift rename.
        return QSettings("RAFViewer", "RAF Viewer")

    def _favorites(self) -> set[str]:
        stored = self._settings().value("favorites", [])
        if isinstance(stored, str):
            stored = [stored]
        return {str(item) for item in (stored or [])}

    def _toggle_favorite(self) -> None:
        if self._current_path is None or self.image_stage.is_decoding():
            return
        now = time.monotonic()
        if now - self._last_favorite_toggle < 0.25:
            # Rate-limit keyboard/tap bursts; pointer clicks are already
            # swallowed while the star's pulse runs.
            return
        self._last_favorite_toggle = now
        key = str(self._current_path)
        favorites = self._favorites()
        if key in favorites:
            favorites.discard(key)
        else:
            favorites.add(key)
        self._settings().setValue("favorites", sorted(favorites))
        self._update_favorite_icon()

    def _update_favorite_icon(self) -> None:
        active = (
            self._current_path is not None
            and str(self._current_path) in self._favorites()
        )
        self.favorite_button.set_liked(active)
        self.favorite_button.setToolTip("取消收藏" if active else "加入收藏夹")

    # ---- decode-time availability of favourite / immersive -----------------

    def _dim_decode_actions(self) -> None:
        """Grey out the gated icons while a RAW decodes behind the preview."""
        if self._decode_actions_dimmed:
            return
        self._decode_actions_dimmed = True
        self._stage_zoom_controls_hidden()
        self._stop_control_enable_anim()
        for button in self._gated_action_buttons:
            button.setEnabled(False)
        for effect in self._gated_action_effects:
            effect.setEnabled(True)
            effect.setOpacity(0.0)
        self.favorite_button.setEnabled(False)
        self.fullscreen_button.setEnabled(False)
        self._control_reveal_step = None
        self._apply_control_enable_progress(0.0)

    def _reveal_decode_actions(self, synced: QVariantAnimation | None = None) -> None:
        """Light the gated icons back up with the RAW crossfade's timeline."""
        if not self._decode_actions_dimmed:
            return
        self._decode_actions_dimmed = False
        self.favorite_button.setEnabled(True)
        self.fullscreen_button.setEnabled(True)
        self.more_button.setEnabled(True)
        self.open_button.setEnabled(True)
        if self._loaded is not None:
            self._update_pair_control(self._loaded)
        for effect in self._gated_action_effects:
            effect.setEnabled(True)
            effect.setOpacity(0.0)
        self._control_reveal_step = None
        self._apply_control_enable_progress(0.0)
        self._stop_control_enable_anim()
        if synced is not None:
            # The crossfade runs 1 -> 0 (OutCubic); the icons run 0 -> 1 on
            # the very same values, so the reveal is frame-locked to the swap.
            synced.valueChanged.connect(self._follow_swap_reveal)
            return
        anim = QVariantAnimation(self)
        anim.setDuration(260)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.valueChanged.connect(self._apply_control_enable_progress)
        anim.finished.connect(self._on_control_enable_finished)
        self._control_enable_anim = anim
        anim.start()

    def _follow_swap_reveal(self, value) -> None:
        self._apply_control_enable_progress(1.0 - float(value))

    def _rebalance_footer_layout(self) -> None:
        """Keep zoom centered, moving it right only to fit a long lens name."""
        row = getattr(self, "footer_row", None)
        if row is None:
            return
        for box in (
            self.footer_left_box,
            self.footer_right_box,
        ):
            # Clear the previous fixed width before measuring natural hints.
            box.setMinimumWidth(0)
            box.setMaximumWidth(16777215)
        for box in (
            self.footer_left_box,
            self.footer_zoom_box,
            self.footer_right_box,
        ):
            layout = box.layout()
            if layout is not None:
                layout.invalidate()
                layout.activate()
            box.updateGeometry()
        spec_layout = self.spec_row.layout()
        if spec_layout is not None:
            spec_layout.invalidate()
            spec_layout.activate()
        self.spec_row.updateGeometry()
        margins = row.contentsMargins()
        available = (
            self.footer_panel.width() - margins.left() - margins.right()
        )
        camera_mode = bool(getattr(self, "_footer_camera_mode", True))
        left_hint = (
            self.footer_left_box.layout().sizeHint().width()
            if camera_mode
            else 0
        )
        right_hint = self.footer_right_box.layout().sizeHint().width()
        center_width = self.footer_zoom_box.layout().sizeHint().width()
        # The lens model gets priority: give the identity block its full
        # natural width (forcing the zoom group right) and only shrink the
        # right-side exposure specs when the window is too narrow.
        left_width = min(left_hint, max(0, available - center_width))
        right_width = min(
            right_hint, max(0, available - center_width - left_width)
        )
        self.footer_left_box.setFixedWidth(left_width)
        self.footer_right_box.setFixedWidth(right_width)
        extra = max(0, available - center_width - left_width - right_width)
        if camera_mode and right_width > 0:
            # Both the lens identity and the exposure specs are present:
            # center the zoom group in the space between them, leaving two
            # equally wide gaps.
            left_gap = extra // 2
            right_gap = extra - left_gap
        else:
            # Missing camera/lens info or missing specs: center the zoom
            # group on the bottom bar itself.
            half = (available - center_width) / 2.0
            if left_width > half:
                left_gap, right_gap = 0, extra
            elif right_width > half:
                left_gap, right_gap = extra, 0
            else:
                left_gap = max(0.0, half - left_width)
                right_gap = max(0.0, half - right_width)
            left_gap = int(round(left_gap))
            right_gap = min(int(round(right_gap)), max(0, extra - left_gap))
        self._footer_left_spacer.changeSize(
            left_gap, 0, QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Minimum
        )
        self._footer_right_spacer.changeSize(
            right_gap, 0, QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Minimum
        )
        row.invalidate()

    def _set_footer_identity_mode(self, show_camera: bool) -> None:
        """Show the camera/lens block only when it has readable content."""
        self._footer_camera_mode = bool(show_camera)
        for widget in (
            self.camera_icon,
            self.camera_label,
            self.footer_divider,
            self.lens_icon,
            self.lens_label,
        ):
            widget.setVisible(show_camera)
        self.format_label.setVisible(False)
        self.footer_left_box.setVisible(show_camera)
        self._rebalance_footer_layout()

    def _set_footer_loading(self, text: str = "正在读取…") -> None:
        self._set_footer_identity_mode(True)
        self.camera_label.setText(text)
        self.lens_label.setText("")
        self.spec_row.clear()
        self._rebalance_footer_layout()

    def _apply_footer_identity(self, loaded: LoadedImage) -> None:
        """Show camera/lens when readable; otherwise just the image format."""
        metadata = loaded.metadata
        spec_items = self._format_metadata(metadata)
        paired_raw = (
            loaded.paired_path is not None
            and loaded.paired_path.suffix.lower() in RAW_EXTENSIONS
        )
        readable = (
            loaded.is_raw
            or paired_raw
            or bool((metadata.camera_model or "").strip())
            or bool((metadata.lens or "").strip())
            or bool(spec_items)
        )
        if readable:
            self._set_footer_identity_mode(True)
            self.camera_label.setText(self._camera_display_name(loaded))
            self.lens_label.setText(metadata.lens or "—")
        else:
            # No readable camera/lens/exposure info: leave the left side
            # empty (no format caption) so only the zoom stays centered.
            self._set_footer_identity_mode(False)
            self.camera_label.setText("")
            self.lens_label.setText("")
        self.spec_row.set_items(spec_items)
        self._rebalance_footer_layout()

    def _stage_footer_metadata(self, pending) -> None:
        """Swap in the decoded image's camera/lens text, hidden until the swap."""
        camera, lens, spec_items = pending
        self._set_footer_identity_mode(True)
        self.camera_label.setText(camera)
        self.lens_label.setText(lens)
        self.spec_row.set_items(spec_items)
        self._rebalance_footer_layout()
        self._footer_meta_reveal = True
        for effect in self._footer_meta_effects:
            effect.setEnabled(True)
            effect.setOpacity(0.0)

    def _finish_footer_metadata_reveal(self) -> None:
        self._footer_meta_reveal = False
        for effect in self._footer_meta_effects:
            effect.setOpacity(1.0)
            effect.setEnabled(False)

    def _stage_zoom_controls_hidden(self) -> None:
        """Hide the zoom chip and fit button behind a decode."""
        self._zoom_controls_hidden = True
        for effect in self._zoom_control_effects:
            effect.setEnabled(True)
            effect.setOpacity(0.0)

    def _finish_zoom_controls_reveal(self) -> None:
        self._zoom_controls_hidden = False
        for effect in self._zoom_control_effects:
            effect.setOpacity(1.0)
            effect.setEnabled(False)

    def _apply_control_enable_progress(self, progress: float) -> None:
        progress = max(0.0, min(1.0, float(progress)))
        self.favorite_button.set_availability_progress(progress)
        if self._zoom_controls_hidden:
            for effect in self._zoom_control_effects:
                effect.setOpacity(progress)
            if progress >= 0.999:
                self._finish_zoom_controls_reveal()
        for effect in self._gated_action_effects:
            effect.setOpacity(progress)
            if progress >= 0.999:
                effect.setEnabled(False)
        if self._footer_meta_reveal:
            for effect in self._footer_meta_effects:
                effect.setOpacity(progress)
            if progress >= 0.999:
                self._finish_footer_metadata_reveal()
        if progress >= 0.999:
            self._control_reveal_step = None
            for button, name, size, active in self._gated_icon_buttons:
                button.setIcon(icons.icon(name, active, size, "#565D6B"))
            return
        # Ten tint steps keep the reveal smooth without re-rendering every
        # icon on each animation frame.
        step = int(round(progress * 10))
        if step == self._control_reveal_step:
            return
        self._control_reveal_step = step
        if step == 0:
            # Disabled buttons must show the exact grey, not Qt's faded
            # disabled rendering of a normal-only pixmap.
            for button, name, size, active in self._gated_icon_buttons:
                button.setIcon(icons.icon(name, "#565D6B", size, "#565D6B"))
            return
        fraction = step / 10.0
        for button, name, size, active in self._gated_icon_buttons:
            color = _blend_color("#565D6B", active, fraction)
            button.setIcon(QIcon(icons.icon_pixmap(name, color, size)))

    def _on_control_enable_finished(self) -> None:
        self._apply_control_enable_progress(1.0)
        self._control_enable_anim = None

    def _stop_control_enable_anim(self) -> None:
        if self._control_enable_anim is not None:
            self._control_enable_anim.stop()
            self._control_enable_anim = None

    def _show_more_menu(self) -> None:
        if self._more_menu is not None and self._more_menu.isVisible():
            self._more_menu.close()
            return
        menu = QMenu(self)
        self._more_menu = menu
        self._set_panel_active(self.more_button, True)
        copy_action = menu.addAction("复制文件路径")
        reveal_action = menu.addAction("在文件夹中显示")
        folder_action = menu.addAction("打开文件夹…")
        pair_sources = self._pair_comparison_sources()
        compare_action = menu.addAction("并排比较 RAW / JPEG")
        path_ready = self._current_path is not None
        copy_action.setEnabled(path_ready)
        reveal_action.setEnabled(path_ready)
        folder_action.setEnabled(path_ready)
        compare_action.setEnabled(pair_sources is not None)
        position = self.more_button.mapToGlobal(QPoint(0, self.more_button.height() + 6))
        try:
            chosen = menu.exec(position)
        finally:
            if self._more_menu is menu:
                self._more_menu = None
                self._set_panel_active(self.more_button, False)
            menu.deleteLater()
        if chosen is copy_action and self._current_path is not None:
            QApplication.clipboard().setText(str(self._current_path))
        elif chosen is reveal_action and self._current_path is not None:
            subprocess.Popen(["explorer", "/select,", str(self._current_path)])
        elif chosen is folder_action and self._current_path is not None:
            self._open_folder_dialog(self._current_path.parent)
        elif chosen is compare_action:
            self._open_pair_comparison()

    def _pair_comparison_sources(
        self,
    ) -> tuple[Path, Path, LoadedImage | None, LoadedImage | None] | None:
        """The current image's RAW/JPEG twin pair, when the twin exists."""
        loaded = self._loaded
        if loaded is None:
            return None
        paired = loaded.paired_path
        if paired is None or not paired.is_file():
            return None
        if loaded.is_raw:
            raw_path, jpeg_path = loaded.path, paired
            raw_loaded, jpeg_loaded = loaded, None
        else:
            raw_path, jpeg_path = paired, loaded.path
            raw_loaded, jpeg_loaded = None, loaded
        cache_key = self._cache_key(paired)
        cached = self._decoded_pair_cache.get(cache_key) or self._navigation_cache.get(cache_key)
        if loaded.is_raw:
            jpeg_loaded = cached
        else:
            raw_loaded = cached
        return raw_path, jpeg_path, raw_loaded, jpeg_loaded

    def _open_pair_comparison(self) -> None:
        sources = self._pair_comparison_sources()
        if sources is None:
            return
        raw_path, jpeg_path, raw_loaded, jpeg_loaded = sources
        cache = {
            self._cache_key(item.path): item
            for item in (raw_loaded, jpeg_loaded)
            if item is not None
        }
        if self._loaded is not None:
            cache[self._cache_key(self._loaded.path)] = self._loaded
        for collection in (self._decoded_pair_cache, self._navigation_cache):
            cache.update(collection)
        self._enter_pair_comparison(raw_path, jpeg_path, loaded_by_path=cache)

    def _enter_pair_comparison(
        self,
        raw_path: Path,
        jpeg_path: Path,
        *,
        loaded_by_path: dict[str, LoadedImage] | None = None,
    ) -> None:
        """Compare a RAW and its JPEG twin side by side in this window."""
        if self._comparison_active:
            self.compare_workspace.shutdown()
        self._comparison_active = True
        current = self._current_path
        if current is not None and self._cache_key(current) in (
            self._cache_key(raw_path),
            self._cache_key(jpeg_path),
        ):
            self._comparison_return_path = current
        else:
            self._comparison_return_path = raw_path
        cache = dict(loaded_by_path or {})
        if self._loaded is not None:
            cache[self._cache_key(self._loaded.path)] = self._loaded
        for collection in (self._decoded_pair_cache, self._navigation_cache):
            cache.update(collection)
        self.page_stack.setCurrentWidget(self.viewer_page)
        self.viewer_toolbar.hide()
        self.footer_panel.hide()
        self.window_glass_highlight.hide()
        self.image_stage.hide()
        self.left_panel_host.hide()
        self.right_panel_host.hide()
        self.compare_workspace.set_pair(raw_path, jpeg_path, cache)
        self.compare_workspace.show()
        self.compare_workspace.raise_()
        self._compare_card_loaded = self.compare_workspace.raw_loaded()
        self._set_right_host_top_inset(44)
        if self.info_card_open or self.histogram_card_open:
            self.right_panel_host.show()
            self.right_panel_host.raise_()
            self._apply_right_cards()
        else:
            self._update_right_host_mask()

    def _set_right_host_top_inset(self, top: int) -> None:
        layout = self.right_panel_host.layout()
        if layout is not None:
            layout.setContentsMargins(20, top, 20, 10)
        self._update_right_host_mask()

    def _update_right_host_mask(self) -> None:
        """Keep the compare-mode card host from swallowing top-bar clicks.

        During RAW/JPEG comparison the right host shares the grid cell with
        the compare workspace and sits above it, but its cards start below
        the 34 px top bar. Masking off that top strip lets pointer events
        reach the toolbar buttons while the first card is open.
        """
        host = self.right_panel_host
        if self._comparison_active and host.isVisible():
            top = 44
            height = max(0, host.height() - top)
            host.setMask(QRegion(QRect(0, top, host.width(), height)))
        else:
            host.clearMask()

    def _card_source_loaded(self) -> LoadedImage | None:
        """Image the right-side cards describe (pair compare uses its RAW)."""
        if self._comparison_active:
            return self._compare_card_loaded
        return self._loaded

    def _on_compare_raw_changed(self, loaded: LoadedImage | None) -> None:
        if not self._comparison_active:
            return
        self._compare_card_loaded = loaded
        if self.info_card_open:
            self._update_side_info()
        if self.histogram_card_open:
            self._update_side_histogram()

    def _exit_comparison(self) -> None:
        if not self._comparison_active:
            return
        return_path = self._comparison_return_path
        returned_image = self.compare_workspace.take_loaded(return_path)
        self.compare_workspace.shutdown()
        self.compare_workspace.clear()
        self.compare_workspace.hide()
        self._comparison_active = False
        self._compare_card_loaded = None
        self._set_right_host_top_inset(10)
        self.image_stage.show()
        if not self._immersive:
            self.viewer_toolbar.show()
            self.footer_panel.show()
            self.window_glass_highlight.show()
        if self._thumbnail_panel_open:
            self.left_panel_host.show()
        if self.info_card_open or self.histogram_card_open:
            self.right_panel_host.show()
            self._apply_right_cards()
        else:
            self.right_panel_host.hide()

        self._comparison_return_path = None
        if returned_image is not None:
            self._navigation_cache[self._cache_key(returned_image.path)] = returned_image
        if return_path is not None and (
            self._current_path is None
            or self._cache_key(return_path) != self._cache_key(self._current_path)
            or self._loaded is None
        ):
            self.load_file(str(return_path))
        else:
            self._update_blur_notice()

    def _open_folder_dialog(self, start_dir: Path | None = None) -> None:
        directory = QFileDialog.getExistingDirectory(
            self, "打开文件夹", str(start_dir or Path.home())
        )
        if not directory:
            return
        images = _folder_images(Path(directory))
        if not images:
            QMessageBox.information(
                self, "打开文件夹", "该文件夹中没有支持的图片。"
            )
            return
        self.load_file(str(images[0]))

    def _delete_current(self) -> None:
        """Move the current image to the Recycle Bin and open the next one."""
        if self._comparison_active:
            return
        if self._loaded is None or self._worker is not None:
            return
        path = self._loaded.path
        dialog = DeleteConfirmDialog(path.name, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        if not _move_to_recycle_bin(path):
            QMessageBox.warning(
                self, "删除失败", f"无法将文件移到回收站：\n{path}"
            )
            return

        favorites = self._favorites()
        if str(path) in favorites:
            favorites.discard(str(path))
            self._settings().setValue("favorites", sorted(favorites))

        self._navigation_cache.pop(self._cache_key(path), None)
        position = self._stack_position(path)
        deleted_stack = position[0] if position is not None else self._folder_index
        remaining = _folder_images(path.parent)
        if not remaining:
            self._show_empty_state()
            return
        self._folder_files = self._apply_folder_stacks(remaining)
        target_stack = min(deleted_stack, len(self._folder_stacks) - 1)
        self.load_file(str(self._folder_stacks[target_stack][0]))

    def _show_empty_state(self) -> None:
        """Return to the start page after the last file was removed."""
        self._invalidate_chrome_glass()
        self._cancel_pending_swap()
        self._finish_zoom_controls_reveal()
        self.image_stage.set_loading(False)
        self.image_stage.hide_decode_badge()
        self.image_stage.clear_blur_warning()
        self._blur_notice_dismissed_key = None
        self._zoom_animation.stop()
        self._recenter_animation.stop()
        self._zoom_target_scale = None
        self._display_scale = None
        self._manual_zoom = None
        self._image_offset = None
        self._free_offset = False
        self._clear_zoom_anchor()
        self._loaded = None
        self._rgb = None
        self._pixmap = None
        self._paired_path = None
        self._current_path = None
        self._folder_files = []
        self._folder_stacks = []
        self._stack_lookup = {}
        self._capture_times = {}
        self._folder_index = 0
        self._navigation_cache.clear()
        self._frame_key = None
        self._frame_quality = 0
        self._fit_allow_upscale = False
        self.image_label.setPixmap(QPixmap())
        self.image_label.set_preview(None, 1.0, self._display_dpr())
        self.image_label.setText("")
        self._close_inspector()
        if self.left_panel_host.isVisible():
            self._thumbnail_panel_open = False
            self.left_panel_host.hide()
            self.thumbnail_panel.hide()
            self._set_panel_active(self.grid_button, False)
        self._set_zoom_controls_enabled(False)
        self.page_stack.setCurrentWidget(self.empty_page)
        self._set_compact_home_mode(True)
        self._refresh_home_menu_state()

    def _info_rows(self, loaded: LoadedImage) -> list[tuple[str, str]]:
        metadata = loaded.metadata
        try:
            stat = loaded.path.stat()
            size_text = f"{stat.st_size / (1024 * 1024):.1f} MB"
            time_text = time.strftime(
                "%Y-%m-%d %H:%M", time.localtime(stat.st_mtime)
            )
        except OSError:
            size_text = "—"
            time_text = "—"
        return [
            ("文件名", loaded.path.name),
            ("尺寸", f"{metadata.width} × {metadata.height}"),
            ("格式", metadata.file_format),
            ("色彩空间", metadata.output_profile),
            ("文件大小", size_text),
            ("修改时间", time_text),
            ("路径", str(loaded.path)),
        ]

    def _on_sharpness_threshold_changed(self, value: float) -> None:
        self._sharpness_threshold = float(value)
        self._blur_notice_dismissed_key = None
        if self.info_card_open:
            self._update_side_info()
        self._update_blur_notice()

    def _request_sharpness_score(self, path: Path) -> None:
        key = self._cache_key(path)
        if key in self._sharpness_tasks:
            return
        self._sharpness_tasks.add(key)
        task = _SharpnessTask(str(path))
        task.signals.setParent(self)
        task.signals.ready.connect(self._on_sharpness_ready)
        self._sharpness_task_objects[key] = task
        self._sharpness_pool.start(task)

    def _on_sharpness_ready(self, path: str, result) -> None:
        key = self._cache_key(Path(path))
        self._sharpness_tasks.discard(key)
        self._sharpness_task_objects.pop(key, None)
        if self.info_card_open:
            self._update_side_info()
        self._update_blur_notice()

    def _on_blur_notice_dismissed(self) -> None:
        if self._loaded is not None:
            self._blur_notice_dismissed_key = self._cache_key(
                self._loaded.path
            )
        self.image_stage.clear_blur_warning()

    def _update_blur_notice(self) -> None:
        """Show the low sharpness score on the open single image when below threshold."""
        if self._comparison_active or self._loaded is None:
            self.image_stage.clear_blur_warning()
            return
        path = self._loaded.path
        if not is_sharpness_photo(path):
            self.image_stage.clear_blur_warning()
            return
        known, result = cached_sharpness(path)
        if not known:
            self.image_stage.clear_blur_warning()
            self._request_sharpness_score(path)
            return
        if result is None or result.score >= self._sharpness_threshold:
            self.image_stage.clear_blur_warning()
            return
        if self._blur_notice_dismissed_key == self._cache_key(path):
            self.image_stage.clear_blur_warning()
            return
        self.image_stage.show_blur_warning(
            result.score, raw_preview=result.is_raw_preview
        )

    def _sharpness_info_value(self, loaded: LoadedImage) -> str | None:
        path = loaded.path
        if not is_sharpness_photo(path):
            return None
        known, result = cached_sharpness(path)
        if not known:
            self._request_sharpness_score(path)
            return "正在计算…"
        if result is None:
            return None
        lines = [f"{result.score:.1f} 分"]
        if result.is_raw_preview:
            lines[0] += " · RAW 内嵌预览"
        lines.append(SHARPNESS_METHOD_NOTE)
        if result.score < self._sharpness_threshold:
            lines.append(
                f"低于阈值 {self._sharpness_threshold:g}，疑似糊了"
            )
        return "\n".join(lines)

    def _update_side_info(self) -> None:
        self.inspector_info_scroll.stop_scroll()
        loaded = self._card_source_loaded()
        if loaded is None:
            # The newly picked image is still decoding.
            self.info_loading.show()
            self.inspector_info_scroll.hide()
            for label in self._side_info_values.values():
                label.setText("—")
            return
        self.info_loading.hide()
        self.inspector_info_scroll.show()
        for key, value in self._info_rows(loaded):
            label = self._side_info_values.get(key)
            if label is not None:
                label.setText(str(value))
        sharpness_text = self._sharpness_info_value(loaded)
        key_label = self._side_info_key_labels.get("清晰度")
        value_label = self._side_info_values.get("清晰度")
        if key_label is not None and value_label is not None:
            show = sharpness_text is not None
            key_label.setVisible(show)
            value_label.setVisible(show)
            if show:
                value_label.setText(sharpness_text)

    def _update_side_histogram(self) -> None:
        loaded = self._card_source_loaded()
        if loaded is None:
            self.side_histogram.set_loading(True)
            for value in self._hist_stat_values:
                value.setText("—")
            return

        cache_key = self._histogram_key(loaded)

        cached = self._histogram_cache.get(cache_key)
        if cached is not None:
            self._set_side_histogram_data(cached)
            return
        if cache_key == self._histogram_pending_key:
            self.side_histogram.set_loading(True)
            return

        # Return control to the event loop immediately. Large raster-to-RGB
        # conversions and full-resolution counting both run in the worker.
        self.side_histogram.set_loading(True)
        for value in self._hist_stat_values:
            value.setText("—")
        self._histogram_pending_key = cache_key
        rgb = (
            self._rgb
            if loaded is self._loaded and self._rgb is not None
            else loaded.rgb
        )
        task = _HistogramTask(cache_key, rgb, loaded.raster_image)
        task.signals.setParent(self)
        task.signals.ready.connect(self._on_histogram_ready)
        self._histogram_task = task
        self._histogram_pool.start(task)

    @staticmethod
    def _histogram_key(loaded: LoadedImage) -> tuple:
        try:
            stat = loaded.path.stat()
            return (
                str(loaded.path),
                stat.st_size,
                stat.st_mtime_ns,
                loaded.metadata.width,
                loaded.metadata.height,
            )
        except OSError:
            return (
                str(loaded.path),
                loaded.metadata.width,
                loaded.metadata.height,
            )

    def _on_histogram_ready(self, cache_key: tuple, data: object) -> None:
        if data is not None:
            histogram = data
            self._histogram_cache[cache_key] = histogram
            while len(self._histogram_cache) > 4:
                self._histogram_cache.pop(next(iter(self._histogram_cache)))
        else:
            histogram = None
        if self._histogram_pending_key == cache_key:
            self._histogram_pending_key = None
            self._histogram_task = None
        loaded = self._card_source_loaded()
        if loaded is None or not self.histogram_card_open:
            return
        if self._histogram_key(loaded) != cache_key:
            self._update_side_histogram()
            return
        if histogram is None:
            self.side_histogram.set_data([], None)
            for value in self._hist_stat_values:
                value.setText("—")
            return
        self._set_side_histogram_data(histogram)

    def _set_side_histogram_data(
        self,
        data: tuple[list[np.ndarray], np.ndarray, tuple[float, float, float]],
    ) -> None:
        counts, luminance, stats = data
        self.side_histogram.set_data(counts, luminance)
        for value, percent in zip(self._hist_stat_values, stats):
            value.setText(f"{percent:.1f}%")

    @staticmethod
    def _set_panel_active(button: QPushButton, active: bool) -> None:
        button.setProperty("active", active)
        button.style().unpolish(button)
        button.style().polish(button)

    def _toggle_thumbnail_panel(self) -> None:
        if self._loaded is None:
            return
        self._end_card_motion()
        self._thumbnail_panel_open = not self._thumbnail_panel_open
        if not self._thumbnail_panel_open:
            self.thumbnail_panel.set_animated_visible(False)
            self._set_panel_active(self.grid_button, False)
        else:
            self.thumbnail_panel.apply_available_height(
                self.image_stage.height()
            )
            self.thumbnail_panel.set_images(
                self._folder_files or [self._loaded.path],
                self._loaded.path,
                self._folder_stacks or [[self._loaded.path]],
                self._capture_times,
            )
            self.left_panel_host.show()
            self.thumbnail_panel.set_animated_visible(True)
            self._set_panel_active(self.grid_button, True)
        # Panels float above the canvas: opening or closing them must not
        # re-render, re-center or rescale the picture underneath.

    def _toggle_info_card(self) -> None:
        if not self._comparison_active and self._loaded is None:
            return
        self.info_card_open = not self.info_card_open
        self._apply_right_cards()

    def _toggle_histogram_card(self) -> None:
        if not self._comparison_active and self._loaded is None:
            return
        self.histogram_card_open = not self.histogram_card_open
        self._apply_right_cards()

    def _on_histogram_channel(self, index: int) -> None:
        self.side_histogram.set_mode(index)

    def _close_info_card(self) -> None:
        self.info_card_open = False
        self._apply_right_cards()

    def _close_histogram_card(self) -> None:
        self.histogram_card_open = False
        self._apply_right_cards()

    def _close_inspector(self) -> None:
        """Close both right-side cards (immersive mode, failed load)."""
        if not (self.info_card_open or self.histogram_card_open):
            return
        self.info_card_open = False
        self.histogram_card_open = False
        self._apply_right_cards()

    def _fit_side_card_heights(self) -> None:
        """Keep both right cards inside the canvas at any window size."""
        if self._comparison_active:
            available = self.compare_workspace.height()
            top_inset = 44
        else:
            available = self.image_stage.height()
            top_inset = 10
        if available <= 0:
            return
        inner = max(260, available - top_inset - 10)
        gap = 12
        # 218 is the histogram's own minimum: header, tabs, plot and stats.
        histogram = max(218, min(240, round(inner * 0.40)))
        info = min(352, max(190, inner - histogram - gap))
        if histogram + info > inner:
            info = max(150, inner - histogram - gap)
        self.histogram_card.setFixedHeight(histogram)
        self.info_card.setFixedHeight(info)

    def _apply_right_cards(self) -> None:
        """Show or hide the floating inspection cards over the image."""
        self._end_card_motion()
        self._fit_side_card_heights()
        if self.info_card_open or self.histogram_card_open:
            self.right_panel_host.show()
        self.info_card.set_animated_visible(self.info_card_open)
        self.histogram_card.set_animated_visible(self.histogram_card_open)
        self._set_panel_active(self.info_button, self.info_card_open)
        self._set_panel_active(self.histogram_button, self.histogram_card_open)
        self._set_panel_active(
            self.compare_workspace.pair_info_button, self.info_card_open
        )
        self._set_panel_active(
            self.compare_workspace.pair_hist_button, self.histogram_card_open
        )
        if self._comparison_active:
            self.right_panel_host.raise_()
        self._update_right_host_mask()
        if self.info_card_open:
            self._update_side_info()
        if self.histogram_card_open:
            self._update_side_histogram()

    def _on_thumbnail_visibility_finished(self, visible: bool) -> None:
        if not visible and not self._thumbnail_panel_open:
            self.left_panel_host.hide()

    def _on_right_card_visibility_finished(self, _visible: bool) -> None:
        if not (self.info_card_open or self.histogram_card_open):
            if not self.info_card.isVisible() and not self.histogram_card.isVisible():
                self.right_panel_host.hide()

    def _show_info_dialog(self) -> None:
        self._toggle_info_card()

    def _show_histogram(self) -> None:
        self._toggle_histogram_card()

    def _show_thumbnails(self) -> None:
        self._toggle_thumbnail_panel()

    def _on_preview(self, path: str, image: QImage) -> None:
        """Show an early preview only if it belongs to the requested file."""
        if (
            image.isNull()
            or self._loaded is not None
            or self._current_path is None
            or self._cache_key(Path(path)) != self._cache_key(self._current_path)
            or self._pending_load_path is not None
        ):
            return

        self._display_preview(image)

    def _on_raw_seed(self, path: str, image: QImage) -> None:
        """Feed the decode card's mini scan with a half-size RAW render."""
        if (
            image.isNull()
            or self._current_path is None
            or self._cache_key(Path(path)) != self._cache_key(self._current_path)
            or not self.image_stage.is_decoding()
        ):
            return
        self.image_stage.set_decode_seed(image)

    def _show_frame(self, image: QImage, quality: int, path_key: str) -> None:
        """Paint a frame unless a sharper one for the same file is showing."""
        if image.isNull():
            return
        if self._frame_key == path_key and self._frame_quality >= quality:
            return
        self._invalidate_chrome_glass()
        self.image_stage.set_loading(False)
        self._frame_key = path_key
        self._frame_quality = quality
        # Only screen-sized previews (quality 2) may fill the canvas. Shell
        # thumbnails (quality 1) stay at native size instead of being blown
        # up to a blurry full-window frame while a burst sibling loads.
        self._fit_allow_upscale = quality == 2
        self._pixmap = QPixmap.fromImage(image)
        self._display_scale = None
        self._manual_zoom = None
        self._image_offset = None
        self._free_offset = False
        self._clear_zoom_anchor()
        self.image_label.setText("")
        self._update_navigation()
        self._render_image()
        if quality >= 2:
            self._prefetch_adjacent_previews()

    def _display_preview(self, image: QImage) -> None:
        key = (
            self._cache_key(self._current_path)
            if self._current_path is not None
            else ""
        )
        self._show_frame(image, 2, key)

    def _on_loaded(self, loaded: LoadedImage) -> None:
        if (
            self._current_path is not None
            and self._cache_key(self._current_path)
            != self._cache_key(loaded.path)
        ):
            self._cache_loaded_image(loaded)
            return
        if (
            self._pending_load_path is not None
            and self._cache_key(Path(self._pending_load_path))
            != self._cache_key(loaded.path)
        ):
            self._cache_loaded_image(loaded)
            return
        pair_switching = (
            self._pair_switch_view is not None
            and self._pair_switch_view.get("target")
            == self._cache_key(loaded.path)
        )
        self.image_stage.set_loading(False)
        metadata = loaded.metadata
        self._cache_loaded_image(loaded)
        # Pair decoding runs on a separate low-priority worker, so navigation
        # can begin as soon as this image has been displayed.
        self._loaded = loaded
        self._paired_path = loaded.paired_path
        self._rgb = loaded.rgb
        self._current_path = loaded.path
        if loaded.raster_image is not None:
            source_image = loaded.raster_image
            width, height = source_image.width(), source_image.height()
            decoded_pixmap = QPixmap.fromImage(source_image)
        elif loaded.rgb is not None:
            height, width, _ = loaded.rgb.shape
            # RAW pixels stay in their decoded NumPy buffer through rendering.
            source_image = QImage(
                loaded.rgb.data,
                width,
                height,
                int(loaded.rgb.strides[0]),
                QImage.Format.Format_RGB888,
            )
            decoded_pixmap = QPixmap.fromImage(source_image)
        else:
            self._on_failed("解码器没有返回可显示的像素数据。")
            return

        # While the decode card is up, keep the preview on screen; the card
        # scans the decoded pixels in its viewport, reports 「就绪」, and
        # only 0.3 s later does the big image crossfade to the RAW.
        decodes_in_card = self.image_stage.is_decoding()
        if not decodes_in_card:
            self.open_button.setEnabled(True)
        if decodes_in_card:
            self._pending_swap_path = self._cache_key(loaded.path)
            self._pending_swap_pixmap = decoded_pixmap
            self._pending_swap_loaded = loaded
            self._dim_decode_actions()
            # The footer keeps showing 「正在读取…」; the camera/lens text is
            # staged and only revealed with the big-image swap.
            self._pending_footer_meta = (
                self._camera_display_name(loaded),
                metadata.lens or "—",
                self._format_metadata(metadata),
            )
        else:
            self._cancel_pending_swap()
            self._reveal_decode_actions()
            self._invalidate_chrome_glass()
            self._display_scale = None
            self._frame_key = self._cache_key(loaded.path)
            self._frame_quality = 3
            self._fit_allow_upscale = False
            self._pixmap = decoded_pixmap
            self._restore_pair_switch_view(loaded)
            self.image_label.setText("")
            self._render_image()
            self._refresh_chrome_glass()

        if not decodes_in_card:
            self._apply_footer_identity(loaded)
        self._update_pair_control(loaded)
        self._update_navigation()
        if not decodes_in_card:
            self._set_zoom_controls_enabled(True)
        self._update_favorite_icon()
        self._prefetch_adjacent_previews()
        self._prefetch_adjacent_images()
        self._pair_prefetch_timer.start()
        if self.left_panel_host.isVisible():
            self.thumbnail_panel.set_images(
                self._folder_files or [loaded.path],
                loaded.path,
                self._folder_stacks or [[loaded.path]],
                self._capture_times,
            )
        if self.info_card_open:
            self._update_side_info()
        if self.histogram_card_open:
            self._update_side_histogram()
        if decodes_in_card and self._pending_swap_pixmap is decoded_pixmap:
            # Kick off the card's final scan only once the rest of the load
            # has settled, so the sweep animation runs without a hitch.
            self.image_stage.complete_decode(decoded_pixmap)
        if (
            not pair_switching
            and not loaded.is_raw
            and loaded.paired_path is not None
            and loaded.paired_path.suffix.lower() in RAW_EXTENSIONS
        ):
            key = self._cache_key(loaded.path)
            QTimer.singleShot(
                0,
                lambda: self._animate_paired_jpeg_controls(key),
            )
        self._update_blur_notice()

    def _animate_paired_jpeg_controls(self, expected_key: str) -> None:
        """Reveal toolbar and exposure metadata together for a paired JPEG."""
        if (
            self._immersive
            or self._current_path is None
            or self._cache_key(self._current_path) != expected_key
        ):
            return
        if self._pair_entrance_anim is not None:
            self._pair_entrance_anim.stop()
            self._finish_paired_jpeg_controls()
        self._pair_entrance_effects = []
        for widget in (self.viewer_toolbar, self.footer_panel):
            effect = QGraphicsOpacityEffect(widget)
            effect.setOpacity(0.0)
            widget.setGraphicsEffect(effect)
            self._pair_entrance_effects.append(effect)
        anim = QVariantAnimation(self)
        anim.setDuration(210)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.valueChanged.connect(self._set_paired_jpeg_controls_opacity)
        anim.finished.connect(self._finish_paired_jpeg_controls)
        self._pair_entrance_anim = anim
        anim.start()

    def _set_paired_jpeg_controls_opacity(self, value) -> None:
        opacity = float(value)
        for effect in self._pair_entrance_effects:
            effect.setOpacity(opacity)

    def _finish_paired_jpeg_controls(self) -> None:
        anim = self._pair_entrance_anim
        self._pair_entrance_anim = None
        if anim is not None:
            anim.deleteLater()
        for widget in (self.viewer_toolbar, self.footer_panel):
            widget.setGraphicsEffect(None)
        self._pair_entrance_effects.clear()

    def _on_decode_badge_ready(self) -> None:
        """Card finished its scan: hold 0.3 s, then swap in the RAW."""
        if self._pending_swap_pixmap is None or self._pending_swap_path is None:
            return
        if (
            self._current_path is None
            or self._cache_key(self._current_path) != self._pending_swap_path
        ):
            self._cancel_pending_swap()
            return
        self._swap_timer.start(300)

    def _apply_pending_swap(self) -> None:
        pixmap = self._pending_swap_pixmap
        loaded = self._pending_swap_loaded
        key = self._pending_swap_path
        self._pending_swap_pixmap = None
        self._pending_swap_loaded = None
        self._pending_swap_path = None
        if pixmap is None or key is None or self._current_path is None:
            return
        if self._cache_key(self._current_path) != key:
            return
        self._invalidate_chrome_glass()

        old_pixmap = self._pixmap
        old_scale = self._display_scale
        old_origin = self._image_offset
        dpr = self._display_dpr()

        # The decoded RAW is taking the canvas: the footer metadata appears
        # and the toolbar/zoom controls become available again, all lighting
        # up with the same crossfade timeline.
        pending_meta = self._pending_footer_meta
        self._pending_footer_meta = None
        if pending_meta is not None:
            self._stage_footer_metadata(pending_meta)
        self._set_zoom_controls_enabled(True)
        self._pixmap = pixmap
        self._frame_key = key
        self._frame_quality = 3
        self._fit_allow_upscale = False
        self._display_scale = None
        if loaded is not None:
            self._restore_pair_switch_view(loaded)
        self.image_label.setText("")
        self._render_image()
        self._refresh_chrome_glass()

        if (
            old_pixmap is not None
            and not old_pixmap.isNull()
            and old_scale is not None
            and old_origin is not None
        ):
            # Crossfade: the preview frame stays on top and dissolves into
            # the decoded RAW underneath it.
            self.image_label.begin_crossfade(old_pixmap, old_scale, dpr, old_origin)
            anim = QVariantAnimation(self)
            anim.setDuration(260)
            anim.setStartValue(1.0)
            anim.setEndValue(0.0)
            anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            anim.valueChanged.connect(self.image_label.set_crossfade_opacity)
            anim.finished.connect(self._on_swap_fade_done)
            self._swap_fade_anim = anim
            self._reveal_decode_actions(synced=anim)
            anim.start()
        else:
            self._reveal_decode_actions()

    def _on_swap_fade_done(self) -> None:
        self.image_label.set_crossfade_opacity(0.0)
        self._swap_fade_anim = None

    def _cancel_pending_swap(self) -> None:
        self._swap_timer.stop()
        self._pending_swap_path = None
        self._pending_swap_pixmap = None
        self._pending_swap_loaded = None
        self._pending_footer_meta = None
        if self._footer_meta_reveal:
            self._finish_footer_metadata_reveal()
        if self._swap_fade_anim is not None:
            self._swap_fade_anim.stop()
            self._swap_fade_anim = None
        self.image_label.clear_crossfade()

    @staticmethod
    def _cache_key(path: Path) -> str:
        return str(path.expanduser().resolve()).casefold()

    def _reset_view_for_new_target(self) -> None:
        """Every new image starts fitted; no zoom leaks across navigation."""
        self._zoom_animation.stop()
        self._recenter_animation.stop()
        self._zoom_target_scale = None
        self._display_scale = None
        self._manual_zoom = None
        self._image_offset = None
        self._free_offset = False
        self._fit_allow_upscale = False
        self._clear_zoom_anchor()

    def _capture_pair_switch_view(self, target: Path) -> None:
        """Freeze the current zoom frame and remember its viewport anchor."""
        source = self._current_path
        paired = self._paired_path
        if (
            self._loaded is None
            or self._pixmap is None
            or source is None
            or paired is None
            or self._cache_key(target) != self._cache_key(paired)
        ):
            self._pair_switch_view = None
            return

        viewport = self.image_label.size()
        anchor = QPointF(viewport.width() / 2.0, viewport.height() / 2.0)
        dpr = self._display_dpr()
        scale = self._display_scale
        if scale is None:
            scale = self._manual_zoom if self._manual_zoom is not None else self._fit_scale()
        origin = self._image_offset
        if origin is None:
            origin = QPointF(
                (viewport.width() - self._pixmap.width() * scale / dpr) / 2.0,
                (viewport.height() - self._pixmap.height() * scale / dpr) / 2.0,
            )

        # Freeze the displayed width and the source fraction at the viewport
        # center. Matching the displayed width keeps the horizontal image rect
        # identical across switch even when JPEG and RAW differ in aspect
        # ratio or pixel resolution, so the picture never jumps left/right.
        display_width = self._pixmap.width() * scale / dpr
        display_height = self._pixmap.height() * scale / dpr
        if display_width <= 0.0 or display_height <= 0.0:
            self._pair_switch_view = None
            return
        normalized_x = (anchor.x() - origin.x()) / display_width
        normalized_y = (anchor.y() - origin.y()) / display_height
        fit_mode = self._manual_zoom is None and self._zoom_target_scale is None
        self._pair_switch_view = {
            "target": self._cache_key(target),
            "fit": fit_mode,
            "display_width": float(display_width),
            "x": float(normalized_x),
            "y": float(normalized_y),
        }

        # If the user switches mid-animation, keep the currently painted frame
        # instead of snapping to the animation's old target value.
        self._zoom_animation.stop()
        self._recenter_animation.stop()
        self._zoom_target_scale = None
        self._clear_zoom_anchor()
        self._manual_zoom = None if fit_mode else float(scale)
        self._display_scale = None if fit_mode else float(scale)
        self._image_offset = None if fit_mode else QPointF(origin)
        self._free_offset = False

    def _restore_pair_switch_view(self, loaded: LoadedImage) -> None:
        state = self._pair_switch_view
        self._pair_switch_view = None
        if state is None or state.get("target") != self._cache_key(loaded.path):
            return

        if bool(state["fit"]):
            self._manual_zoom = None
            self._display_scale = None
            self._image_offset = None
            self._free_offset = False
            return

        dpr = self._display_dpr()
        viewport = self.image_label.size()
        anchor = QPointF(viewport.width() / 2.0, viewport.height() / 2.0)
        display_width = float(state["display_width"])
        scale = display_width * dpr / max(1, self._pixmap.width())
        display_height = self._pixmap.height() * scale / dpr
        self._manual_zoom = scale
        self._display_scale = scale
        self._image_offset = QPointF(
            anchor.x() - float(state["x"]) * display_width,
            anchor.y() - float(state["y"]) * display_height,
        )
        self._free_offset = True

    def _cache_loaded_image(self, loaded: LoadedImage) -> None:
        self._decoded_pair_cache[self._cache_key(loaded.path)] = loaded
        # Keep only one RAW/JPEG pair even if the folder navigator moves on.
        while len(self._decoded_pair_cache) > 2:
            oldest = next(iter(self._decoded_pair_cache))
            del self._decoded_pair_cache[oldest]

    def _trim_navigation_cache(self, folder: Path) -> None:
        """Drop prefetched frames when the user opens another folder."""
        folder_key = str(folder).casefold()
        if self._navigation_cache:
            cached = next(iter(self._navigation_cache.values())).path.parent
            if str(cached).casefold() != folder_key:
                self._navigation_cache.clear()
        if self._prefetched_previews:
            preview_folder = Path(next(iter(self._prefetched_previews))).parent
            if str(preview_folder).casefold() != folder_key:
                self._prefetched_previews.clear()
                self._prefetched_preview_bytes = 0
    def _take_navigation_image(self, path: Path) -> LoadedImage | None:
        key = self._cache_key(path)
        cached = self._navigation_cache.get(key)
        if cached is not None:
            # Refresh its position so the LRU keeps the latest frame.
            self._navigation_cache.pop(key, None)
            self._navigation_cache[key] = cached
        return cached

    def _cache_navigation_image(self, loaded: LoadedImage) -> None:
        key = self._cache_key(loaded.path)
        self._navigation_cache.pop(key, None)
        self._navigation_cache[key] = loaded
        current_key = (
            self._cache_key(self._current_path) if self._current_path else None
        )
        while len(self._navigation_cache) > 3:
            victim = next(
                (k for k in self._navigation_cache if k != current_key), None
            )
            if victim is None:
                break
            del self._navigation_cache[victim]

    def _prefetch_adjacent_images(self) -> None:
        """Decode the previous and next raster frames for instant switching."""
        if self._loaded is None or not self._folder_files:
            return
        if self._worker is not None and self._worker.isRunning():
            return
        folder = self._loaded.path.parent
        for index in (self._folder_index + 1, self._folder_index - 1):
            if not 0 <= index < len(self._folder_files):
                continue
            path = self._folder_files[index]
            if path.suffix.lower() not in RASTER_EXTENSIONS:
                continue
            key = self._cache_key(path)
            if key in self._navigation_cache or key in self._neighbor_tasks:
                continue
            if path.parent != folder:
                continue
            task = _NeighborImageTask(path)
            task.signals.ready.connect(self._on_neighbor_loaded)
            task.signals.failed.connect(self._on_neighbor_task_finished)
            task.signals.finished.connect(self._on_neighbor_task_finished)
            self._neighbor_tasks[key] = task
            self._neighbor_pool.start(task, 0)

    def _on_neighbor_loaded(self, loaded: LoadedImage) -> None:
        folder = self._loaded.path.parent if self._loaded is not None else None
        if folder is None or loaded.path.parent != folder:
            return
        self._cache_navigation_image(loaded)

    def _on_neighbor_task_finished(self, path: str) -> None:
        self._neighbor_tasks.pop(self._cache_key(Path(path)), None)

    def _on_pair_loaded(self, loaded: LoadedImage) -> None:
        current = self._current_path
        if current is None or current.parent != loaded.path.parent:
            return
        if current.stem.casefold() != loaded.path.stem.casefold():
            return
        self._cache_loaded_image(loaded)
        if self._loaded is not None:
            self._update_pair_control(self._loaded)
        if self._pending_load_path is not None:
            if self._cache_key(Path(self._pending_load_path)) == self._cache_key(loaded.path):
                self._pending_load_path = None
                self._zoom_animation.stop()
                self._recenter_animation.stop()
                self._zoom_target_scale = None
                self._display_scale = None
                self._clear_zoom_anchor()
                self._refresh_folder_list(loaded.path)
                self.filename_label.setText(loaded.path.name)
                self._update_navigation()
                self._current_path = loaded.path
                self._on_loaded(loaded)

    def _on_pair_cache_failed(self, path: str, _message: str) -> None:
        candidate = Path(path).expanduser().resolve()
        current = self._current_path
        if (
            current is None
            or current.parent != candidate.parent
            or current.stem.casefold() != candidate.stem.casefold()
        ):
            return
        self._pair_cache_failures.add(self._cache_key(candidate))
        if self._loaded is not None:
            self._update_pair_control(self._loaded)

    def _on_paired_metadata(
        self, source_path: str, raw_metadata: ImageMetadata
    ) -> None:
        """Apply camera metadata after the JPEG has already appeared."""
        loaded = self._loaded
        if (
            loaded is None
            or self._cache_key(loaded.path) != self._cache_key(Path(source_path))
            or loaded.is_raw
        ):
            return
        metadata = replace(
            loaded.metadata,
            camera_model=raw_metadata.camera_model,
            iso=raw_metadata.iso,
            shutter_seconds=raw_metadata.shutter_seconds,
            aperture=raw_metadata.aperture,
            focal_length_mm=raw_metadata.focal_length_mm,
            lens=raw_metadata.lens,
        )
        updated = replace(loaded, metadata=metadata)
        self._loaded = updated
        self._decoded_pair_cache[self._cache_key(updated.path)] = updated
        self._apply_footer_identity(updated)
        if self.info_card_open:
            self._update_side_info()

    def _on_failed(self, message: str) -> None:
        self._invalidate_chrome_glass()
        self._cancel_pending_swap()
        self._finish_zoom_controls_reveal()
        self.image_stage.set_loading(False)
        self.image_stage.hide_decode_badge()
        self._pair_switch_view = None
        self.index_label.setText("读取失败")
        self._set_footer_identity_mode(False)
        self.format_label.clear()
        self.format_label.hide()
        self.spec_row.clear()
        self._rebalance_footer_layout()
        self._pixmap = None
        self._rgb = None
        self.image_label.setPixmap(QPixmap())
        self.image_label.set_preview(None, 1.0, self._display_dpr())
        self.image_label.setText("无法读取此图像文件")
        self._loaded = None
        self._decoded_pair_cache.clear()
        self._navigation_cache.clear()
        self._frame_key = None
        self._frame_quality = 0
        self._fit_allow_upscale = False
        self._pair_cache_failures.clear()
        self._paired_path = None
        self._close_inspector()
        if self.left_panel_host.isVisible():
            self._thumbnail_panel_open = False
            self.left_panel_host.hide()
            self.thumbnail_panel.hide()
            self._set_panel_active(self.grid_button, False)
        self._set_pair_control_enabled(False)
        self.zoom_control.set_blank()
        QMessageBox.critical(self, "图像读取失败", message)

    def _on_worker_finished(self) -> None:
        self.open_button.setEnabled(not self._decode_actions_dimmed)
        self._worker = None
        pending_path = self._pending_load_path
        self._pending_load_path = None
        if pending_path is not None:
            self.load_file(pending_path)
        elif self._loaded is not None:
            self._pair_prefetch_timer.start()

    @staticmethod
    def _format_metadata(metadata: ImageMetadata) -> list[str]:
        items: list[str] = []
        if metadata.iso is not None:
            items.append(f"ISO {metadata.iso:g}")
        if metadata.shutter_seconds is not None:
            seconds = metadata.shutter_seconds
            shutter = f"1/{round(1 / seconds)} s" if seconds < 1 else f"{seconds:g} s"
            items.append(shutter)
        if metadata.aperture is not None:
            items.append(f"f/{metadata.aperture:g}")
        if metadata.focal_length_mm is not None:
            items.append(f"{metadata.focal_length_mm:g} mm")
        return items

    @staticmethod
    def _camera_display_name(loaded: LoadedImage) -> str:
        """Show a recognized maker using its customary brand capitalization."""
        model = (loaded.metadata.camera_model or "").strip()
        if not model:
            if loaded.paired_path is not None:
                paired_brand = _FORMAT_BRANDS.get(loaded.paired_path.suffix.lower())
                if paired_brand:
                    return paired_brand
            if loaded.is_raw:
                brand = _FORMAT_BRANDS.get(loaded.path.suffix.lower())
                return f"{brand} · 机型未提供" if brand else "机型未提供"
            return "普通图片"
        folded_model = model.casefold()
        fallback_suffix = loaded.path.suffix.lower()
        if not loaded.is_raw and loaded.paired_path is not None:
            fallback_suffix = loaded.paired_path.suffix.lower()
        brand = next(
            (label for marker, label in _CAMERA_BRANDS if marker in folded_model),
            _FORMAT_BRANDS.get(fallback_suffix),
        )
        if brand:
            for marker, _label in _CAMERA_BRANDS:
                if folded_model.startswith(marker):
                    model = model[len(marker):].lstrip(" -_:")
                    break
            return f"{brand} {model}".strip()
        return model

    def _set_pair_control_enabled(self, enabled: bool) -> None:
        self.format_button.setEnabled(enabled and not self._decode_actions_dimmed)
        self._refresh_format_arrows()
        self._pair_action.setEnabled(enabled and not self._decode_actions_dimmed)

    def _sync_format_button_visibility(self, path: Path) -> None:
        """Show the RAW/JPG swap pill only for RAW and JPEG files."""
        suffix = path.suffix.lower()
        visible = suffix in RAW_EXTENSIONS or suffix in JPEG_EXTENSIONS
        if visible != (not self.format_button.isHidden()):
            self.format_button.setVisible(visible)

    def _update_pair_control(self, loaded: LoadedImage) -> None:
        is_raw = loaded.is_raw
        is_jpeg = loaded.path.suffix.lower() in JPEG_EXTENSIONS
        self._sync_format_button_visibility(loaded.path)
        paired = loaded.paired_path
        has_format_pair = paired is not None and (
            (is_raw and paired.suffix.lower() in JPEG_EXTENSIONS)
            or (is_jpeg and paired.suffix.lower() in RAW_EXTENSIONS)
        )
        pair_ready = (
            paired is not None
            and self._cache_key(paired) in self._decoded_pair_cache
        )
        pair_failed = (
            paired is not None
            and self._cache_key(paired) in self._pair_cache_failures
        )
        # The toggle stays enabled even while the counterpart is still being
        # prefetched: pressing it queues the load or shows the cached frame as
        # soon as the preload lands.
        self._format_side_label.setText(
            "RAW" if is_raw else "JPG" if is_jpeg else "—"
        )
        self.format_button.setEnabled(
            has_format_pair and not self._decode_actions_dimmed
        )
        self._refresh_format_arrows()
        self._pair_action.setEnabled(
            has_format_pair and not self._decode_actions_dimmed
        )
        self.format_button.setToolTip(
            f"切换到 {paired.name} (J)"
            if pair_ready
            else "配对图像预加载失败；点击后重新尝试加载"
            if pair_failed
            else "正在后台准备配对图像…"
            if paired is not None
            else "没有相机 JPEG/RAW 配对文件"
        )

    def toggle_paired_file(self) -> None:
        if self._comparison_active:
            return
        if self._paired_path is not None:
            self.load_file(str(self._paired_path))

    def _display_dpr(self) -> float:
        """Read the DPR of the screen currently containing this window."""
        handle = self.windowHandle()
        screen = handle.screen() if handle is not None else self.screen()
        if screen is not None:
            return max(1.0, float(screen.devicePixelRatio()))
        return max(1.0, float(self.devicePixelRatioF()))
    def _fit_scale(self) -> float:
        if self._pixmap is None:
            return 1.0
        area = self.image_label.size()
        dpr = self._display_dpr()
        physical_width = area.width() * dpr
        physical_height = area.height() * dpr
        limit = float("inf") if self._fit_allow_upscale else 1.0
        return min(
            physical_width / self._pixmap.width(),
            physical_height / self._pixmap.height(),
            limit,
        )

    def _raster_preview_size(self) -> QSize:
        """Choose a preview decode size with headroom for display scaling."""
        viewport = self.image_label.size()
        longest_side = max(viewport.width(), viewport.height(), 1100)
        pixels = max(1, round(longest_side * self._display_dpr() * 1.5))
        return QSize(pixels, pixels)

    def _cache_neighbor_preview(self, path: str, image: QImage) -> None:
        if image.isNull():
            return
        key = self._cache_key(Path(path))
        old = self._prefetched_previews.pop(key, None)
        if old is not None:
            self._prefetched_preview_bytes -= old.sizeInBytes()
        self._prefetched_previews[key] = image
        self._prefetched_preview_bytes += image.sizeInBytes()
        limit = 64 * 1024 * 1024
        while self._prefetched_previews and self._prefetched_preview_bytes > limit:
            _oldest_key = next(iter(self._prefetched_previews))
            oldest = self._prefetched_previews.pop(_oldest_key)
            self._prefetched_preview_bytes -= oldest.sizeInBytes()

    def _take_neighbor_preview(self, path: Path) -> QImage | None:
        key = self._cache_key(path)
        image = self._prefetched_previews.pop(key, None)
        if image is None:
            return None
        self._prefetched_previews[key] = image
        return image

    def _prefetch_adjacent_previews(self) -> None:
        if not self._folder_files:
            return
        for index in (self._folder_index - 1, self._folder_index + 1):
            if not 0 <= index < len(self._folder_files):
                continue
            path = self._folder_files[index]
            if path.suffix.lower() not in JPEG_EXTENSIONS:
                continue
            key = self._cache_key(path)
            if key in self._prefetched_previews or key in self._preview_tasks:
                continue
            task = _AdjacentPreviewTask(path, self._raster_preview_size())
            task.signals.ready.connect(self._cache_neighbor_preview)
            task.signals.finished.connect(self._on_preview_task_finished)
            self._preview_tasks[key] = task
            self._preview_pool.start(task)

    def _on_preview_task_finished(self, path: str) -> None:
        self._preview_tasks.pop(self._cache_key(Path(path)), None)

    def _request_urgent_preview(self, path: Path) -> None:
        """Decode a preview for the frame being stepped to, off the main lane."""
        key = self._cache_key(path)
        if key in self._prefetched_previews or key in self._urgent_preview_tasks:
            return
        task = _AdjacentPreviewTask(path, self._raster_preview_size())
        task.signals.ready.connect(self._on_urgent_preview_ready)
        task.signals.finished.connect(self._on_urgent_preview_finished)
        self._urgent_preview_tasks[key] = task
        self._urgent_preview_pool.start(task)

    def _on_urgent_preview_ready(self, path: str, image: QImage) -> None:
        path_key = self._cache_key(Path(path))
        self._cache_neighbor_preview(path, image)
        if (
            self._loaded is None
            and self._current_path is not None
            and path_key == self._cache_key(self._current_path)
        ):
            self._show_frame(image, 2, path_key)

    def _on_urgent_preview_finished(self, path: str) -> None:
        self._urgent_preview_tasks.pop(self._cache_key(Path(path)), None)

    def _start_pair_prefetch(self) -> None:
        if (
            self._worker is not None and self._worker.isRunning()
            or self._pair_worker is not None and self._pair_worker.isRunning()
            or self._loaded is None
            or self._loaded.paired_path is None
        ):
            return
        paired = self._loaded.paired_path
        pair_key = self._cache_key(paired)
        if pair_key in self._decoded_pair_cache:
            cached_pair = self._decoded_pair_cache[pair_key]
            if not self._loaded.is_raw:
                self._on_paired_metadata(
                    str(self._loaded.path), cached_pair.metadata
                )
            return
        if pair_key in self._pair_cache_failures:
            return
        worker = PairImageLoadWorker(paired, self._loaded.path)
        self._pair_worker = worker
        worker.loaded.connect(self._on_pair_loaded)
        worker.metadata_ready.connect(self._on_paired_metadata)
        worker.failed.connect(self._on_pair_cache_failed)
        worker.finished.connect(self._on_pair_worker_finished)
        worker.start(QThread.Priority.LowPriority)

    def _on_pair_worker_finished(self) -> None:
        worker = self._pair_worker
        self._pair_worker = None
        if worker is not None:
            worker.deleteLater()
        if self._pending_load_path is not None:
            pending_path = self._pending_load_path
            self._pending_load_path = None
            self.load_file(pending_path)
        elif self._loaded is not None:
            self._pair_prefetch_timer.start()
    def _zoom_step(
        self,
        direction: int,
        cursor_global: QPoint | None = None,
        *,
        factor: float | None = None,
        delta: float | None = None,
        duration: int | None = None,
    ) -> None:
        if self._pixmap is None or self._loaded is None:
            # Zooming a stand-in preview would leave the scale meaningless
            # once the full-resolution image arrives.
            return
        current = self._zoom_target_scale
        if current is None:
            current = self._display_scale
        if current is None:
            current = self._fit_scale() if self._manual_zoom is None else self._manual_zoom
        if delta is not None:
            # Wheel steps are 3 percentage points of the displayed zoom.
            target = current + (delta if direction > 0 else -delta)
        elif factor is not None:
            step = factor if direction > 0 else 1.0 / factor
            target = current * step
        else:
            step = 1.25 if direction > 0 else 0.8
            target = current * step
        target = min(self._MAX_ZOOM, max(self._MIN_ZOOM, target))
        self._animate_zoom(target, target, cursor_global, duration=duration)

    @staticmethod
    def _zoom_step_percent(percent: int) -> int:
        """Step size shared by the wheel and the +/- buttons.

        Steps grow with magnification (5 % of the current zoom, floored at
        3 and capped at 50 points for the 1000 % ceiling), so fine
        adjustments stay easy at low zoom while large later steps stay quick.
        """
        return max(3, min(50, round(percent * 0.05)))

    def _step_zoom(self, direction: int) -> None:
        """Single +/- press: one dynamic step, same size as one wheel notch."""
        if self._comparison_active or self._pixmap is None or self._loaded is None:
            return
        self._end_hold_zoom()
        current = self._zoom_target_scale
        if current is None:
            current = self._display_scale
        if current is None:
            current = self._fit_scale() if self._manual_zoom is None else self._manual_zoom
        percent = round(current * 100.0)
        step = self._zoom_step_percent(percent)
        target = (percent + (step if direction > 0 else -step)) / 100.0
        target = min(self._MAX_ZOOM, max(self._MIN_ZOOM, target))
        fit_scale = self._fit_scale()
        if target <= fit_scale:
            self._animate_zoom(fit_scale, None, duration=150)
            return
        # Button zoom anchors on the picture's own centre rather than a cursor.
        self._animate_zoom(target, target, duration=90)

    def _begin_hold_zoom(self, direction: int) -> None:
        """The +/- button has been held: glide continuously until released."""
        if self._comparison_active or self._pixmap is None or self._loaded is None:
            return
        self._zoom_animation.stop()
        self._recenter_animation.stop()
        self._zoom_target_scale = None
        self._clear_zoom_anchor()
        self._fit_recenter = False
        fit_scale = self._fit_scale()
        current = self._display_scale
        if current is None:
            current = fit_scale if self._manual_zoom is None else self._manual_zoom
        self._zoom_hold_direction = 1 if direction > 0 else -1
        self._zoom_hold_target = max(fit_scale, current)
        self._zoom_hold_last = time.perf_counter()
        self._zoom_hold_timer.start()

    def _end_hold_zoom(self) -> None:
        self._zoom_hold_timer.stop()
        self._zoom_hold_direction = 0

    def _advance_hold_zoom(self) -> None:
        if self._zoom_hold_direction == 0 or self._pixmap is None:
            self._end_hold_zoom()
            return
        now = time.perf_counter()
        dt = max(0.0, min(0.05, now - self._zoom_hold_last))
        self._zoom_hold_last = now
        target = self._zoom_hold_target
        percent = target * 100.0
        # Same dynamic step size as one wheel notch, paced faster for a
        # responsive press-and-hold glide (about two steps per 90 ms).
        step = self._zoom_step_percent(round(percent))
        interval = 0.045
        delta = self._zoom_hold_direction * (step / 100.0) * (dt / interval)
        fit_scale = self._fit_scale()
        new_target = target + delta
        at_limit = False
        if new_target <= fit_scale:
            new_target = fit_scale
            at_limit = self._zoom_hold_direction < 0
        elif new_target >= self._MAX_ZOOM:
            new_target = self._MAX_ZOOM
            at_limit = self._zoom_hold_direction > 0
        new_target = min(self._MAX_ZOOM, max(self._MIN_ZOOM, new_target))
        self._zoom_hold_target = new_target
        self._apply_live_zoom(new_target)
        if at_limit:
            self._end_hold_zoom()

    def _apply_live_zoom(self, scale: float) -> None:
        """Render a hold-zoom frame pinned to the viewport centre."""
        if self._pixmap is None:
            return
        fit_scale = self._fit_scale()
        if scale <= fit_scale + 1e-6:
            if (
                self._manual_zoom is None
                and self._display_scale is not None
                and abs(self._display_scale - fit_scale) < 1e-6
            ):
                return
            self._touch_card_motion()
            self._zoom_animation.stop()
            self._recenter_animation.stop()
            self._zoom_target_scale = None
            self._fit_recenter = False
            self._zoom_progress = 0.0
            start_scale = self._display_scale
            if start_scale is None:
                start_scale = fit_scale
            viewport = self.image_label
            center = QPointF(
                viewport.width() / 2.0, viewport.height() / 2.0
            )
            source_center = self._source_point_at(center, start_scale)
            self._manual_zoom = None
            self._free_offset = True
            self._zoom_anchor_viewport = center
            self._zoom_anchor_source = source_center
            self._display_scale = fit_scale
            self._render_image(fit_scale)
            self._clear_zoom_anchor()
            return
        start_scale = self._display_scale
        if start_scale is None:
            start_scale = fit_scale
        if abs(start_scale - scale) < 1e-6 and self._manual_zoom == scale:
            return
        self._touch_card_motion()
        self._zoom_animation.stop()
        self._recenter_animation.stop()
        self._zoom_target_scale = None
        self._fit_recenter = False
        self._zoom_progress = 0.0
        viewport = self.image_label
        center = QPointF(viewport.width() / 2.0, viewport.height() / 2.0)
        source_center = self._source_point_at(center, start_scale)
        self._manual_zoom = scale
        self._zoom_anchor_viewport = center
        self._zoom_anchor_source = source_center
        self._render_image(scale)
        self._clear_zoom_anchor()

    def _wheel_zoom(self, steps: float, cursor_global: QPoint) -> None:
        """Scale multiplicatively per notch, including fractional wheel deltas."""
        self._end_hold_zoom()
        current = self._zoom_target_scale
        if current is None:
            # An animation still in flight counts: the wheel steps from the
            # requested target rather than an out-of-date rendered frame.
            current = self._display_scale
        if current is None:
            current = self._fit_scale() if self._manual_zoom is None else self._manual_zoom
        target = current * (self._WHEEL_ZOOM_FACTOR ** float(steps))
        target = min(self._MAX_ZOOM, max(self._MIN_ZOOM, target))
        fit_scale = self._fit_scale()
        if target <= fit_scale:
            target = fit_scale
            manual_zoom = None
        else:
            manual_zoom = target
        # Anchor on the pointer only while it rests on the picture itself;
        # in the letterbox margins the picture's own centre stays pinned.
        visible = self._display_scale or current
        picture = self._picture_viewport_rect(visible)
        pointer = QPointF(self.image_label.mapFromGlobal(cursor_global))
        if picture.contains(pointer):
            self._animate_zoom(
                target, manual_zoom, cursor_global, duration=self._WHEEL_ZOOM_MS
            )
            return
        self._animate_zoom(
            target,
            manual_zoom,
            duration=self._WHEEL_ZOOM_MS,
            anchor_view=picture.center(),
        )

    def _zoom_control_changed(self, percent: int) -> None:
        if self._pixmap is None or self._loaded is None:
            return
        self._end_hold_zoom()
        if self.zoom_control.slider.isSliderDown():
            # Tracking animations lag behind rapid thumb movement. A later
            # wheel event then starts from the stale rendered frame and looks
            # like an extra zoom step. Keep drag scale and rendered scale in
            # lockstep; wheel zoom remains animated.
            self._set_zoom_from_slider(percent)
            return
        if percent <= 0:
            self._animate_zoom(self._fit_scale(), None, duration=150)
            return
        scale = min(self._MAX_ZOOM, max(0.01, percent / 100.0))
        duration = 75 if self.zoom_control.slider.isSliderDown() else 110
        self._animate_zoom(scale, scale, duration=duration)

    def _set_zoom_from_slider(self, percent: int) -> None:
        """Apply slider tracking directly so the next wheel step has no stale start."""
        self._zoom_animation.stop()
        self._recenter_animation.stop()
        self._zoom_target_scale = None
        self._fit_recenter = False
        self._zoom_progress = 0.0
        self._clear_zoom_anchor()

        if percent <= 0:
            target_scale = self._fit_scale()
            target_manual: float | None = None
        else:
            target_scale = min(self._MAX_ZOOM, max(0.01, percent / 100.0))
            target_manual = target_scale
        start_scale = self._display_scale
        if start_scale is None:
            start_scale = self._fit_scale() if self._manual_zoom is None else self._manual_zoom
        center = QPointF(self.image_label.width() / 2.0, self.image_label.height() / 2.0)
        source_center = self._source_point_at(center, start_scale)
        self._manual_zoom = target_manual
        self._free_offset = True
        self._zoom_anchor_viewport = center
        self._zoom_anchor_source = source_center
        self._render_image(target_scale)
        self._clear_zoom_anchor()

    def _on_zoom_slider_released(self) -> None:
        """Keep the pointer's endpoint until the image catches up to it."""
        self.zoom_control.hold_slider_until_animation_finishes()
        if self._zoom_animation.state() != QAbstractAnimation.State.Running:
            self.zoom_control.release_slider_sync()
            self.zoom_control.set_value(
                (self._display_scale or self._fit_scale()) * 100.0,
                fit=self._manual_zoom is None,
            )

    def _touch_card_motion(self) -> None:
        """Freeze card content (not the frosted shell) while the picture moves."""
        if self._pixmap is None:
            return
        if not self._card_motion_active:
            self._card_motion_active = True
            for card in (
                self.thumbnail_panel,
                self.histogram_card,
                self.info_card,
            ):
                card.begin_motion()
        self._card_motion_timer.start()

    def _end_card_motion(self) -> None:
        self._card_motion_timer.stop()
        if not self._card_motion_active:
            return
        self._card_motion_active = False
        for card in (
            self.thumbnail_panel,
            self.histogram_card,
            self.info_card,
        ):
            card.end_motion()
        if self.info_card_open:
            # Visibility of rows vs the loading label may have changed while
            # the content was frozen.
            self._update_side_info()

    def _invalidate_chrome_glass(self) -> None:
        """Drop the frozen glass source when the displayed image changes."""
        self._chrome_glass_cache_key = None
        self._chrome_glass_cache = None
        if hasattr(self, "_glass_top"):
            self._set_glass_strip(0, None)
            self._set_glass_strip(1, None)

    def _set_glass_strip(self, index: int, pixmap: QPixmap | None) -> None:
        label = (self._glass_top, self._glass_bottom)[index]
        image = self._glass_images[index]
        effect = self._glass_effects[index]
        animation = self._glass_animations[index]
        if pixmap is None or pixmap.isNull():
            if not self._glass_visible[index]:
                return
            self._glass_visible[index] = False
            animation.stop()
            label.setProperty("glassCacheKey", None)
            if effect.opacity() > 0.01:
                animation.setStartValue(effect.opacity())
                animation.setEndValue(0.0)
                animation.start()
            else:
                label.hide()
            return

        cache_key = int(pixmap.cacheKey())
        if self._glass_visible[index] and label.property("glassCacheKey") == cache_key:
            return
        was_visible = self._glass_visible[index]
        self._glass_visible[index] = True
        label.setGeometry(label.parentWidget().rect())
        image.setGeometry(label.rect())
        image.setPixmap(pixmap)
        label.setProperty("glassCacheKey", cache_key)
        label.show()
        label.lower()
        if was_visible:
            # Already fading in or fully visible: just swap in the new frame.
            # Restarting the fade here on every zoom frame kept opacity at 0
            # until the zoom animation ended.
            if animation.state() != QAbstractAnimation.State.Running:
                effect.setOpacity(1.0)
            return
        animation.stop()
        animation.setStartValue(effect.opacity())
        animation.setEndValue(1.0)
        animation.start()

    def _hide_glass_if_transparent(self, index: int) -> None:
        label = (self._glass_top, self._glass_bottom)[index]
        if self._glass_effects[index].opacity() <= 0.01:
            label.hide()

    def _make_chrome_glass_patches(self) -> tuple[QPixmap, QPixmap] | None:
        """Continue the live picture under the top and bottom bars.

        The bars are genuinely transparent: this paints exactly what the
        canvas would show in their place at the current scale and offset, so
        the chrome reads as clear glass instead of a dark tint. Only the bar
        rects are rendered, never the whole page.
        """
        if self._pixmap is None or self._display_scale is None:
            return None
        dpr = self._display_dpr()
        viewport = self.image_label.size()
        image_width = self._pixmap.width() * self._display_scale / dpr
        image_height = self._pixmap.height() * self._display_scale / dpr
        if self._image_offset is None:
            offset = QPointF(
                (viewport.width() - image_width) / 2.0,
                (viewport.height() - image_height) / 2.0,
            )
        else:
            offset = QPointF(self._image_offset)
        preview_pos = self.image_label.mapTo(self.viewer_page, QPoint(0, 0))
        image_rect = QRectF(
            QPointF(preview_pos) + offset,
            QSizeF(image_width, image_height),
        )

        def bar_patch(bar: QWidget) -> QPixmap:
            bar_pos = QPointF(bar.mapTo(self.viewer_page, QPoint(0, 0)))
            patch = QPixmap(
                max(1, round(bar.width() * dpr)),
                max(1, round(bar.height() * dpr)),
            )
            patch.setDevicePixelRatio(dpr)
            patch.fill(Qt.GlobalColor.transparent)
            bar_rect = QRectF(bar_pos, QSizeF(bar.size()))
            intersection = image_rect.intersected(bar_rect)
            if intersection.isEmpty():
                return QPixmap()
            painter = QPainter(patch)
            if abs(self._display_scale - 1.0) > 1e-6:
                painter.setRenderHint(
                    QPainter.RenderHint.SmoothPixmapTransform, True
                )
            source = QRectF(
                (intersection.left() - image_rect.left())
                / image_rect.width()
                * self._pixmap.width(),
                (intersection.top() - image_rect.top())
                / image_rect.height()
                * self._pixmap.height(),
                intersection.width() / image_rect.width() * self._pixmap.width(),
                intersection.height() / image_rect.height() * self._pixmap.height(),
            )
            target = QRectF(
                intersection.topLeft() - bar_pos, intersection.size()
            )
            painter.drawPixmap(target, self._pixmap, source)
            painter.end()
            return patch

        patches = []
        for bar in (self.viewer_toolbar, self.footer_panel):
            patch = bar_patch(bar)
            patches.append(
                QPixmap() if patch.isNull() else frost_bar_patch(patch, dpr)
            )
        return patches[0], patches[1]

    def _refresh_chrome_glass(self) -> None:
        if (
            self.page_stack.currentWidget() is not self.viewer_page
            or self._immersive
            or self._comparison_active
            or self._pixmap is None
            or self._display_scale is None
        ):
            self._set_glass_strip(0, None)
            self._set_glass_strip(1, None)
            return

        dpr = self._display_dpr()
        viewport = self.image_label.size()
        image_width = self._pixmap.width() * self._display_scale / dpr
        image_height = self._pixmap.height() * self._display_scale / dpr
        if self._image_offset is None:
            offset = QPointF(
                (viewport.width() - image_width) / 2.0,
                (viewport.height() - image_height) / 2.0,
            )
        else:
            offset = QPointF(self._image_offset)
        preview_pos = self.image_label.mapTo(self.viewer_page, QPoint(0, 0))
        image_rect = QRectF(
            QPointF(preview_pos) + offset,
            QSizeF(image_width, image_height),
        )
        bars = (self.viewer_toolbar, self.footer_panel)
        intersects = []
        for bar in bars:
            position = bar.mapTo(self.viewer_page, QPoint(0, 0))
            intersects.append(image_rect.intersects(QRectF(position, bar.size())))
        if not any(intersects):
            self._set_glass_strip(0, None)
            self._set_glass_strip(1, None)
            return
        cache_key = (
            self._frame_key,
            self._pixmap.cacheKey(),
            round(float(self._display_scale or 0.0), 4),
            round(offset.x(), 1),
            round(offset.y(), 1),
        )
        if self._chrome_glass_cache_key != cache_key:
            patches = self._make_chrome_glass_patches()
            if patches is None:
                self._chrome_glass_cache = None
                self._chrome_glass_cache_key = None
                return
            self._chrome_glass_cache = patches
            self._chrome_glass_cache_key = cache_key
        if self._chrome_glass_cache is not None:
            self._set_glass_strip(
                0, self._chrome_glass_cache[0] if intersects[0] else None
            )
            self._set_glass_strip(
                1, self._chrome_glass_cache[1] if intersects[1] else None
            )

    def _set_fit_zoom(self) -> None:
        self._animate_zoom(self._fit_scale(), None, recenter=True)

    def _set_zoom_controls_enabled(self, enabled: bool) -> None:
        if not enabled:
            self._end_hold_zoom()
        self.zoom_control.setEnabled(enabled)
        self.fit_button.setEnabled(enabled)
        self.info_button.setEnabled(enabled)
        self.histogram_button.setEnabled(enabled)
        self.grid_button.setEnabled(enabled)
        self.delete_button.setEnabled(enabled)
        self.favorite_button.setEnabled(enabled)
        self.fullscreen_button.setEnabled(enabled)

    def _toggle_window_maximized(self) -> None:
        """Switch the viewer between its normal rect and the screen area.

        The switch is made visually atomic with a snapshot overlay: the
        current screen is captured and frozen on top, the window is moved,
        resized and fully repainted underneath, and only then is the final
        frame revealed. Without the overlay the compositor briefly shows the
        old content laid out in the new rect while the new frame is painted,
        which reads as the window resizing in two steps.
        """
        if self._home_compact or self._window_switching:
            return
        if self._window_maximized:
            target = self._window_normal_geometry
            if target is None or target.width() < 120 or target.height() < 120:
                target = QRect(self.geometry())
                target.setSize(self._viewer_window_size)
                target.moveCenter(self.geometry().center())
            target = QRect(target)
            maximizing = False
        else:
            screen = self.screen() or QApplication.primaryScreen()
            if screen is None:
                return
            target = QRect(screen.availableGeometry())
            maximizing = True
        self._window_switching = True
        overlay = self._freeze_screen_for_switch()
        try:
            if maximizing:
                self._window_normal_geometry = QRect(self.geometry())
                self._window_maximized = True
            else:
                self._window_maximized = False
                self._window_normal_geometry = None
            self.setGeometry(target)
            self._sync_resize_grips()
            for bar in self.findChildren(HomeTitleBar):
                bar.update()
            self.update()
            # Paint and flush the final frame synchronously while the
            # snapshot still hides the window underneath.
            self.repaint()
            if overlay is not None:
                self._release_switch_overlay(overlay)
        finally:
            if overlay is not None:
                overlay.hide()
            self._window_switching = False

    def _freeze_screen_for_switch(self) -> _WindowSwitchOverlay | None:
        """Cover the screen with a snapshot of what is currently shown."""
        screen = self.screen() or QApplication.primaryScreen()
        if screen is None:
            return None
        try:
            pixmap = screen.grabWindow(0)
        except Exception:
            return None
        if pixmap is None or pixmap.isNull():
            return None
        overlay = self._switch_overlay
        if overlay is None:
            overlay = _WindowSwitchOverlay()
            self._switch_overlay = overlay
        overlay.set_snapshot(pixmap)
        overlay.setGeometry(screen.geometry())
        overlay.show()
        overlay.raise_()
        # Force the platform window to exist and present the snapshot before
        # the real window is touched underneath.
        overlay.winId()
        overlay.repaint()
        QApplication.processEvents()
        return overlay

    @staticmethod
    def _release_switch_overlay(overlay: _WindowSwitchOverlay) -> None:
        """Reveal the already-painted window, then park the overlay blank.

        Clearing the snapshot and flushing makes the overlay transparent,
        which reveals the final frame underneath in the same step; parking
        it blank ensures the next show() never flashes a stale snapshot
        before the fresh one is painted.
        """
        QApplication.processEvents()
        overlay.set_snapshot(QPixmap())
        overlay.repaint()
        QApplication.processEvents()

    def _toggle_fullscreen(self) -> None:
        # The compare workspace owns the whole window already.
        if self._comparison_active:
            return
        # While a RAW decodes the glyph is greyed out, so the shortcut that
        # mirrors it stays inactive too (leaving immersive always works).
        if not self._immersive and self.image_stage.is_decoding():
            return
        self._set_immersive(not self._immersive)

    def _leave_fullscreen(self) -> None:
        if self._immersive:
            self._set_immersive(False)

    def _on_escape(self) -> None:
        """Esc: close an open zoom-chip edit first, else leave immersive."""
        if self.page_stack.currentWidget() is self.grid_page:
            self._exit_grid_mode()
            return
        if self._comparison_active:
            self._exit_comparison()
            return
        self._leave_fullscreen()

    def _set_immersive(self, enabled: bool) -> None:
        """Fade the viewer chrome and fit the image into the newly available area."""
        if self._pair_entrance_anim is not None:
            self._pair_entrance_anim.stop()
            self._finish_paired_jpeg_controls()
        if self._immersive_transition_anim is not None:
            self._finish_immersive_transition()
        if enabled == self._immersive:
            return
        self._immersive = enabled
        self._set_panel_active(self.fullscreen_button, enabled)
        if enabled:
            if self._more_menu is not None:
                self._more_menu.close()
            self._close_inspector()
            if self.left_panel_host.isVisible():
                self._thumbnail_panel_open = False
                self.left_panel_host.hide()
                self.thumbnail_panel.hide()
                self._set_panel_active(self.grid_button, False)
        for widget in (self.viewer_page, self.viewer_card):
            widget.setProperty("immersive", enabled)
            widget.style().unpolish(widget)
            widget.style().polish(widget)
        self._end_hold_zoom()
        self._zoom_animation.stop()
        self._recenter_animation.stop()
        self._zoom_target_scale = None
        self._clear_zoom_anchor()
        if enabled:
            # Keep the normal layout intact while its chrome fades away. The
            # image then eases into the larger immersive viewport.
            self._start_immersive_chrome_fade(1.0, 0.0, entering=True)
        else:
            self._set_immersive_layout(False)
            self.viewer_titlebar.show()
            self.viewer_toolbar.show()
            self.footer_panel.show()
            self.window_glass_highlight.show()
            self._start_immersive_chrome_fade(0.0, 1.0, entering=False)
            QTimer.singleShot(0, self._fit_after_immersive_layout)

    def _start_immersive_chrome_fade(
        self, start: float, end: float, *, entering: bool
    ) -> None:
        widgets = (
            self.viewer_titlebar,
            self.viewer_toolbar,
            self.footer_panel,
            self.window_glass_highlight,
        )
        self._immersive_effects = []
        for widget in widgets:
            effect = QGraphicsOpacityEffect(widget)
            effect.setOpacity(start)
            widget.setGraphicsEffect(effect)
            self._immersive_effects.append(effect)
        anim = QVariantAnimation(self)
        anim.setDuration(150)
        anim.setStartValue(float(start))
        anim.setEndValue(float(end))
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.valueChanged.connect(self._set_immersive_chrome_opacity)
        anim.finished.connect(
            lambda: self._complete_immersive_transition(entering)
        )
        self._immersive_transition_anim = anim
        anim.start()

    def _set_immersive_chrome_opacity(self, value) -> None:
        opacity = float(value)
        for effect in self._immersive_effects:
            effect.setOpacity(opacity)

    def _set_immersive_layout(self, immersive: bool) -> None:
        self.viewer_root_layout.setContentsMargins(0, 0, 0, 0)
        self.viewer_root_layout.setSpacing(0)
        # Always flush: a 1 px inset here read as a hairline black frame
        # around the picture once the image filled the canvas edge to edge.
        self.viewer_card_layout.setContentsMargins(0, 0, 0, 0)
        # Hiding or showing the bars moves and resizes the image label. Keep
        # the picture at the same spot on screen across that change: using
        # the old label-relative offset in the new geometry made a fitted
        # picture jump upward by the toolbar height before recentring.
        anchor: QPointF | None = None
        if (
            self._pixmap is not None
            and self._display_scale is not None
            and self.page_stack.currentWidget() is self.viewer_page
        ):
            dpr = self._display_dpr()
            width = self._pixmap.width() * self._display_scale / dpr
            height = self._pixmap.height() * self._display_scale / dpr
            if self._manual_zoom is None or self._image_offset is None:
                viewport_size = self.image_label.size()
                origin = QPointF(
                    (viewport_size.width() - width) / 2.0,
                    (viewport_size.height() - height) / 2.0,
                )
            else:
                origin = QPointF(self._image_offset)
            label_pos = self.image_label.mapTo(self.viewer_page, QPoint(0, 0))
            anchor = QPointF(label_pos) + origin
        self.viewer_titlebar.setVisible(not immersive)
        self.viewer_toolbar.setVisible(not immersive)
        self.footer_panel.setVisible(not immersive)
        self.window_glass_highlight.setVisible(not immersive)
        if anchor is not None:
            # Let the layouts settle synchronously so the new label position
            # is known before the next frame is rendered.
            self.viewer_root_layout.activate()
            self.viewer_card_layout.activate()
            stage_layout = self.image_stage.layout()
            if stage_layout is not None:
                stage_layout.activate()
            if self.image_label.layout() is not None:
                self.image_label.layout().activate()
            new_pos = self.image_label.mapTo(self.viewer_page, QPoint(0, 0))
            self._image_offset = anchor - QPointF(new_pos)
            self._render_image(self._display_scale)

    def _clear_immersive_effects(self) -> None:
        for widget in (
            self.viewer_titlebar,
            self.viewer_toolbar,
            self.footer_panel,
            self.window_glass_highlight,
        ):
            widget.setGraphicsEffect(None)
        self._immersive_effects.clear()

    def _complete_immersive_transition(self, entering: bool) -> None:
        anim = self._immersive_transition_anim
        self._immersive_transition_anim = None
        if anim is not None:
            anim.deleteLater()
        self._set_immersive_layout(entering)
        self._clear_immersive_effects()
        QTimer.singleShot(0, self._fit_after_immersive_layout)

    def _finish_immersive_transition(self) -> None:
        anim = self._immersive_transition_anim
        if anim is None:
            return
        anim.stop()
        self._immersive_transition_anim = None
        anim.deleteLater()
        self._set_immersive_layout(self._immersive)
        self._clear_immersive_effects()

    def _fit_after_immersive_layout(self) -> None:
        if self._pixmap is None or self._loaded is None:
            return
        self._animate_zoom(
            self._fit_scale(), None, recenter=True, duration=170
        )

    def _apply_dark_title_bar(self) -> None:
        """Paint the native Windows title bar with the app's dark palette."""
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
            caption = ctypes.c_int(0x000F0A08)  # COLORREF of #080A0F
            text = ctypes.c_int(0x00F1ECE9)  # COLORREF of #E9ECF1
            # DWMWA_COLOR_NONE: no window outline. A hairline border reads as
            # a black frame once a bright photo fills the canvas edge to edge.
            border = ctypes.c_int(-2)  # 0xFFFFFFFE
            for attribute, value in ((35, caption), (36, text), (34, border)):
                dwmapi.DwmSetWindowAttribute(
                    hwnd, attribute, ctypes.byref(value), ctypes.sizeof(value)
                )
        except Exception:
            pass

    def _animate_zoom(
        self,
        target_scale: float,
        manual_zoom: float | None,
        cursor_global: QPoint | None = None,
        recenter: bool = False,
        duration: int | None = None,
        anchor_view: QPointF | None = None,
    ) -> None:
        if self._pixmap is None:
            return
        start_scale = self._display_scale
        if start_scale is None:
            start_scale = self._fit_scale() if self._manual_zoom is None else self._manual_zoom
        # Zoom is multiplicative, so animate in log space. Equal ratios then
        # travel at an even visual speed from fit size through 200% and beyond.
        start_log = math.log(max(1e-4, start_scale))
        target_log = math.log(max(1e-4, target_scale))
        distance = abs(target_log - start_log)
        base_duration = duration if duration is not None else self._ZOOM_STEP_MS
        # Short wheel moves stay crisp; larger jumps get enough time to settle.
        duration_ms = max(135, min(280, round(base_duration + distance * 90.0)))
        viewport = self.image_label
        self._zoom_animation.stop()
        self._recenter_animation.stop()
        self._manual_zoom = manual_zoom
        self._zoom_target_scale = target_scale
        if recenter:
            self._free_offset = False
        elif manual_zoom is None:
            self._free_offset = True
        if recenter:
            # Pin the anchor to the picture's own centre: combined with the
            # progress blend in _render_image this glides the centre from its
            # current spot to the viewport centre while the scale animates.
            dpr = self._display_dpr()
            origin = self._image_offset
            if origin is None:
                origin = QPointF(
                    (viewport.width() - self._pixmap.width() * start_scale / dpr) / 2.0,
                    (viewport.height() - self._pixmap.height() * start_scale / dpr) / 2.0,
                )
            self._zoom_anchor_viewport = QPointF(
                origin.x() + self._pixmap.width() * start_scale / dpr / 2.0,
                origin.y() + self._pixmap.height() * start_scale / dpr / 2.0,
            )
            self._zoom_anchor_source = QPointF(
                self._pixmap.width() / 2.0, self._pixmap.height() / 2.0
            )
            self._fit_recenter = True
            self._zoom_progress = 0.0
        else:
            self._fit_recenter = False
            if anchor_view is not None:
                anchor_point = QPointF(anchor_view)
            elif cursor_global is None:
                anchor_point = QPointF(viewport.width() / 2.0, viewport.height() / 2.0)
            else:
                anchor_point = QPointF(viewport.mapFromGlobal(cursor_global))
            self._zoom_anchor_viewport = anchor_point
            self._zoom_anchor_source = self._source_point_at(anchor_point, start_scale)
        if distance < 1e-4:
            self._display_scale = target_scale
            self._zoom_target_scale = None
            self._clear_zoom_anchor()
            self._fit_recenter = False
            if recenter and manual_zoom is None:
                # Already at fit scale: the click's remaining job is recentring,
                # so glide the picture over instead of snapping it.
                self._start_recenter_glide(target_scale)
                return
            if manual_zoom is None and recenter:
                self._image_offset = None
                self._free_offset = False
            self._render_image(target_scale)
            return
        self._rebuild_zoom_animation(duration_ms)
        self._zoom_animation.setStartValue(start_log)
        self._zoom_animation.setEndValue(target_log)
        self._zoom_animation.start()

    def _rebuild_zoom_animation(self, duration: int) -> None:
        """Replace the zoom animation before each run.

        PySide/Qt replays two or three interpolated values from the previous
        (interrupted) run when a stopped QVariantAnimation is started again,
        which made the picture flash somewhere else for a frame. A fresh
        instance always starts exactly on its start value.
        """
        old = self._zoom_animation
        old.stop()
        old.deleteLater()
        anim = QVariantAnimation(self)
        anim.setDuration(duration)
        # Symmetric easing starts and settles gently. Restarting a zoom from
        # its current frame therefore does not produce the sharp OutCubic kick.
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.valueChanged.connect(self._on_zoom_animation_value)
        anim.finished.connect(self._on_zoom_animation_finished)
        self._zoom_animation = anim

    def _on_zoom_animation_value(self, value) -> None:
        if value is None:
            return
        self._touch_card_motion()
        if self._fit_recenter:
            start = float(self._zoom_animation.startValue())
            end = float(self._zoom_animation.endValue())
            span = end - start
            progress = 0.0 if abs(span) < 1e-9 else (float(value) - start) / span
            self._zoom_progress = min(1.0, max(0.0, progress))
        scale = math.exp(float(value))
        self._render_image(scale)
        self.zoom_control.set_value(scale * 100.0)

    def _on_zoom_animation_finished(self) -> None:
        self._zoom_target_scale = None
        self._clear_zoom_anchor()
        self._fit_recenter = False
        self.zoom_control.release_slider_sync()
        if self._display_scale is not None:
            self.zoom_control.set_value(
                self._display_scale * 100.0,
                fit=self._manual_zoom is None,
            )
        self._refresh_chrome_glass()

    def _start_recenter_glide(self, scale: float) -> None:
        """Animate a pure translation from the current offset to the centre."""
        if self._pixmap is None:
            return
        dpr = self._display_dpr()
        viewport = self.image_label.size()
        image_width = self._pixmap.width() * scale / dpr
        image_height = self._pixmap.height() * scale / dpr
        centered = QPointF(
            (viewport.width() - image_width) / 2.0,
            (viewport.height() - image_height) / 2.0,
        )
        origin = self._image_offset
        if origin is None:
            self._render_image(scale)
            return
        if abs(origin.x() - centered.x()) < 0.5 and abs(origin.y() - centered.y()) < 0.5:
            self._image_offset = None
            self._free_offset = False
            self._render_image(scale)
            return
        self._recenter_from = QPointF(origin)
        self._recenter_to = centered
        old = self._recenter_animation
        old.stop()
        old.deleteLater()
        anim = QVariantAnimation(self)
        anim.setDuration(200)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.valueChanged.connect(self._on_recenter_animation_value)
        self._recenter_animation = anim
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.start()

    def _on_recenter_animation_value(self, value) -> None:
        if (
            value is None
            or self._pixmap is None
            or self._recenter_from is None
            or self._recenter_to is None
        ):
            return
        self._touch_card_motion()
        progress = float(value)
        scale = self._display_scale
        if scale is None:
            scale = self._fit_scale()
        origin = QPointF(
            self._recenter_from.x()
            + (self._recenter_to.x() - self._recenter_from.x()) * progress,
            self._recenter_from.y()
            + (self._recenter_to.y() - self._recenter_from.y()) * progress,
        )
        self._image_offset = origin
        self.image_label.set_preview(self._pixmap, scale, self._display_dpr(), origin)

    def _clear_zoom_anchor(self) -> None:
        self._zoom_anchor_source = None
        self._zoom_anchor_viewport = None

    def _picture_viewport_rect(self, scale: float) -> QRectF:
        """Where the picture sits in the canvas, in logical pixels."""
        if self._pixmap is None:
            return QRectF()
        dpr = self._display_dpr()
        viewport = self.image_label.size()
        width = self._pixmap.width() * scale / dpr
        height = self._pixmap.height() * scale / dpr
        origin = self._image_offset
        if origin is None:
            origin = QPointF(
                (viewport.width() - width) / 2.0,
                (viewport.height() - height) / 2.0,
            )
        return QRectF(origin.x(), origin.y(), width, height)

    def _source_point_at(self, viewport_point: QPointF, scale: float) -> QPointF:
        if self._pixmap is None:
            return QPointF()
        dpr = self._display_dpr()
        origin = self._image_offset
        if origin is None:
            viewport = self.image_label.size()
            origin = QPointF(
                (viewport.width() - self._pixmap.width() * scale / dpr) / 2.0,
                (viewport.height() - self._pixmap.height() * scale / dpr) / 2.0,
            )
        x = (viewport_point.x() - origin.x()) * dpr / scale
        y = (viewport_point.y() - origin.y()) * dpr / scale
        # Keep the true source point even when the viewport centre is outside
        # the picture: clamping to the image edge would drag the picture into
        # view (flash) on the next zoom step.
        return QPointF(x, y)

    def _render_image(self, scale: float | None = None) -> None:
        if self._pixmap is None:
            return
        dpr = self._display_dpr()
        if scale is None:
            scale = self._display_scale
        if scale is None:
            scale = self._fit_scale() if self._manual_zoom is None else self._manual_zoom
        self._display_scale = scale

        viewport = self.image_label.size()
        self.zoom_control.set_fit_value(round(self._fit_scale() * 100.0))
        image_width = self._pixmap.width() * scale / dpr
        image_height = self._pixmap.height() * scale / dpr
        if self._zoom_anchor_source is not None and self._zoom_anchor_viewport is not None:
            origin = QPointF(
                self._zoom_anchor_viewport.x()
                - self._zoom_anchor_source.x() * scale / dpr,
                self._zoom_anchor_viewport.y()
                - self._zoom_anchor_source.y() * scale / dpr,
            )
        elif self._image_offset is None or (
            self._manual_zoom is None and not self._free_offset
        ):
            origin = QPointF(
                (viewport.width() - image_width) / 2.0,
                (viewport.height() - image_height) / 2.0,
            )
        else:
            origin = QPointF(self._image_offset)

        if self._fit_recenter:
            # Blend from the zoom-anchor position towards the centred origin as
            # the animation progresses; the final frame is exactly centred.
            centered = QPointF(
                (viewport.width() - image_width) / 2.0,
                (viewport.height() - image_height) / 2.0,
            )
            progress = self._zoom_progress
            origin = QPointF(
                origin.x() + (centered.x() - origin.x()) * progress,
                origin.y() + (centered.y() - origin.y()) * progress,
            )

        if abs(scale - 1.0) < 1e-6:
            origin.setX(round(origin.x() * dpr) / dpr)
            origin.setY(round(origin.y() * dpr) / dpr)
        self._image_offset = origin
        self.image_label.set_preview(self._pixmap, scale, dpr, origin)
        self._refresh_chrome_glass()
        if self._zoom_target_scale is None:
            self.zoom_control.set_value(
                scale * 100.0, fit=self._manual_zoom is None
            )

    def _pan_preview(self, delta: QPoint) -> None:
        if self._pixmap is None or self._image_offset is None:
            return
        self._touch_card_motion()
        self._recenter_animation.stop()
        movement = QPointF(delta.x(), delta.y())
        self._image_offset += movement
        self._free_offset = True
        if self._zoom_target_scale is not None and self._zoom_anchor_viewport is not None:
            self._zoom_anchor_viewport += movement
        self.image_label.set_preview(
            self._pixmap,
            self._display_scale or 1.0,
            self._display_dpr(),
            self._image_offset,
        )
        self._refresh_chrome_glass()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        if not self._titlebar_applied:
            self._apply_dark_title_bar()
            self._titlebar_applied = True
        if not self._home_compact:
            # The dark-mode DWM attributes only stick once the native frame
            # exists; re-apply on the next loop turn as well.
            QTimer.singleShot(0, self._apply_dark_title_bar)
        if not self._placed_once:
            self._place_window()
            self._placed_once = True
        handle = self.windowHandle()
        if handle is not None and not self._screen_change_connected:
            handle.screenChanged.connect(self._on_screen_changed)
            self._screen_change_connected = True

    def _on_screen_changed(self, _screen) -> None:
        # Rebuild only the display pixmap; RAW decoding is not repeated.
        self._zoom_animation.stop()
        self._recenter_animation.stop()
        self._zoom_target_scale = None
        self._display_scale = None
        if self._manual_zoom is None:
            self._image_offset = None
            self._free_offset = False
        self._clear_zoom_anchor()
        self._render_image()
        if self._home_compact:
            self._sync_resize_grips()
            self.update()

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            self._sync_resize_grips()
            self.update()
            for bar in self.findChildren(HomeTitleBar):
                bar.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        path = window_surface_path(self)
        stack = getattr(self, "page_stack", None)
        viewer_shown = (
            not self._home_compact
            and stack is not None
            and stack.currentWidget() is getattr(self, "viewer_page", None)
        )
        if self._immersive:
            painter.fillPath(path, QColor("#05070C"))
        elif viewer_shown:
            rect = QRectF(self.rect())
            gradient = QLinearGradient(rect.topLeft(), rect.bottomLeft())
            gradient.setColorAt(0.0, QColor("#0D1118"))
            gradient.setColorAt(0.08, QColor("#0A0D13"))
            gradient.setColorAt(0.34, QColor("#080A0F"))
            gradient.setColorAt(1.0, QColor("#080A0F"))
            painter.fillPath(path, QBrush(gradient))
        else:
            painter.fillPath(path, QColor("#090B11"))
        painter.end()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._apply_resize_layout()

    def _apply_resize_layout(self) -> None:
        self._sync_resize_grips()
        self._rebalance_footer_layout()
        self.update()
        self._end_card_motion()
        if self.left_panel_host.isVisible():
            self.thumbnail_panel.apply_available_height(
                self.image_stage.height()
            )
        if self.info_card_open or self.histogram_card_open:
            self._fit_side_card_heights()
        self._update_right_host_mask()
        if (
            self._pixmap is not None
            and self._manual_zoom is None
            and not self._comparison_active
        ):
            self._zoom_animation.stop()
            self._recenter_animation.stop()
            self._zoom_target_scale = None
            self._display_scale = None
            self._image_offset = None
            self._free_offset = False
            self._clear_zoom_anchor()
            self._render_image()

    def closeEvent(self, event) -> None:
        if self._switch_overlay is not None:
            self._switch_overlay.hide()
            self._switch_overlay.deleteLater()
            self._switch_overlay = None
        self.compare_workspace.shutdown()
        self.compare_workspace.clear()
        self.grid_page.shutdown()
        if self._home_fav_loader.isRunning():
            self._home_fav_loader.stop()
        self.thumbnail_panel.shutdown()
        self._preview_pool.clear()
        self._urgent_preview_pool.clear()
        self._neighbor_pool.clear()
        self._navigation_cache.clear()
        super().closeEvent(event)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls() and any(
            Path(url.toLocalFile()).is_dir()
            or is_supported_image(url.toLocalFile())
            for url in event.mimeData().urls()
        ):
            event.acceptProposedAction()
            self._set_home_drag_active(True)

    def dragLeaveEvent(self, event) -> None:
        self._set_home_drag_active(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        self._set_home_drag_active(False)
        filenames: list[str] = []
        seen: set[str] = set()
        for url in event.mimeData().urls():
            path = Path(url.toLocalFile())
            candidates: list[Path] = []
            if path.is_dir():
                candidates = _folder_images(path)
            elif is_supported_image(path):
                candidates = [path]
            for candidate in candidates:
                key = str(candidate.expanduser().resolve()).casefold()
                if key not in seen:
                    seen.add(key)
                    filenames.append(str(candidate))
        if not filenames:
            return
        if self.page_stack.currentWidget() is self.grid_page:
            added = self.grid_page.add_images(
                [Path(item) for item in filenames]
            )
            if added == 0 and self.grid_page.tiles():
                if len(self.grid_page.tiles()) >= 6:
                    self.grid_page.hint_label.setText("最多支持 6 张图片")
                else:
                    self.grid_page.hint_label.setText("图片已在网格中")
            event.acceptProposedAction()
            return
        self.open_paths(filenames)
        event.acceptProposedAction()
