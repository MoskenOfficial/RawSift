"""In-window multi-image grid workspace (2 / 4 / 6 pictures)."""

from __future__ import annotations

from pathlib import Path
import ctypes
import sys

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QMutex,
    QMutexLocker,
    QPoint,
    QPointF,
    QRectF,
    QSize,
    Qt,
    QThread,
    QVariantAnimation,
    QWaitCondition,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QImage,
    QImageReader,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QResizeEvent,
)
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
    QApplication,
)

from app import __version__, icons
from app.hover_selection import HoverSelection
from app.warm_tooltip import WarmTooltips
from app.window_shell import (
    HomeTitleBar,
    WINDOW_CIRCLE_CORNER_RADIUS,
    build_resize_grips,
    clip_painter_to_window,
    sync_resize_grips,
    window_surface_path,
)
from core.exif_reader import read_exif_summary
from core.image_loader import is_supported_image, load_image

_GRID_MAX_SIDE = 1600


def _grid_photo_detail(loaded) -> str:
    """Model/exposure summary for the hover caption, omitting missing data."""
    metadata = loaded.metadata
    camera = metadata.camera_model
    lens = metadata.lens
    iso = metadata.iso
    shutter = metadata.shutter_seconds
    aperture = metadata.aperture
    focal = metadata.focal_length_mm
    if (
        camera is None
        or iso is None
        or shutter is None
        or aperture is None
        or focal is None
    ):
        try:
            summary = read_exif_summary(loaded.path)
        except Exception:
            summary = None
        if summary is not None:
            camera = camera or summary.camera_model
            lens = lens or summary.lens
            iso = iso if iso is not None else summary.iso
            shutter = shutter if shutter is not None else summary.exposure_time
            aperture = aperture if aperture is not None else summary.f_number
            focal = focal if focal is not None else summary.focal_length_mm
    model_parts: list[str] = []
    if camera:
        model_parts.append(str(camera).strip())
    if lens:
        model_parts.append(str(lens).strip())
    param_parts: list[str] = []
    if iso is not None:
        param_parts.append(f"ISO {iso:g}")
    if shutter:
        param_parts.append(
            f"1/{round(1 / shutter)} s" if shutter < 1 else f"{shutter:g} s"
        )
    if aperture is not None:
        param_parts.append(f"f/{aperture:g}")
    if focal is not None:
        param_parts.append(f"{focal:g} mm")
    lines = [
        " · ".join(part for part in model_parts if part),
        " · ".join(part for part in param_parts if part),
    ]
    return "\n".join(line for line in lines if line)


class GridImageLoader(QThread):
    """Sequential background decoder for the grid tiles."""

    ready = Signal(int, int, str, QImage, str)
    failed = Signal(int, int, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._mutex = QMutex()
        self._wait = QWaitCondition()
        self._jobs: list[tuple[int, int, str]] = []
        self._stopping = False

    def request(self, generation: int, jobs: list[tuple[int, Path]]) -> None:
        with QMutexLocker(self._mutex):
            self._jobs = [(generation, index, str(path)) for index, path in jobs]
            self._wait.wakeAll()

    def clear(self) -> None:
        with QMutexLocker(self._mutex):
            self._jobs.clear()

    def stop(self) -> None:
        with QMutexLocker(self._mutex):
            self._stopping = True
            self._jobs.clear()
            self._wait.wakeAll()
        self.wait(2500)

    def run(self) -> None:
        while True:
            with QMutexLocker(self._mutex):
                while not self._stopping and not self._jobs:
                    self._wait.wait(self._mutex)
                if self._stopping:
                    return
                generation, index, path = self._jobs.pop(0)
            try:
                loaded = load_image(path)
                if loaded.raster_image is not None:
                    image = loaded.raster_image
                elif loaded.rgb is not None:
                    height, width, _ = loaded.rgb.shape
                    image = QImage(
                        loaded.rgb.data,
                        width,
                        height,
                        int(loaded.rgb.strides[0]),
                        QImage.Format.Format_RGB888,
                    ).copy()
                else:
                    raise ValueError("no pixels")
                if max(image.width(), image.height()) > _GRID_MAX_SIDE:
                    image = image.scaled(
                        QSize(_GRID_MAX_SIDE, _GRID_MAX_SIDE),
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                self.ready.emit(
                    generation, index, path, image, _grid_photo_detail(loaded)
                )
            except Exception:
                self.failed.emit(generation, index, path)


class GridTile(QWidget):
    """One rounded dark pane displaying a picture or a status message."""

    delete_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("gridTile")
        self.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        # Stay small enough that the fixed 8 px rails/gaps never get clipped
        # when the grid window is resized down to its minimum size.
        self.setMinimumSize(32, 24)
        self._image = QImage()
        self._message = ""
        self._error = False
        self._landscape = True
        self._preview_card = False
        self._delete_enabled = True
        self._info_title = ""
        self._info_detail = ""
        self._hovered = False
        self._hover_opacity = 0.0
        self._delete_hovered = False
        self._font = QFont(self.font())
        self._font.setPixelSize(12)
        self.setMouseTracking(True)
        self._hover_anim = QVariantAnimation(self)
        self._hover_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._hover_anim.valueChanged.connect(self._on_hover_anim_value)

    def image(self) -> QImage:
        return self._image

    def is_landscape(self) -> bool:
        return self._landscape

    def set_landscape(self, landscape: bool) -> None:
        self._landscape = bool(landscape)

    def set_preview_card(self, preview_card: bool) -> None:
        self._preview_card = bool(preview_card)
        self.update()

    def set_delete_enabled(self, enabled: bool) -> None:
        self._delete_enabled = bool(enabled)
        if not self._delete_enabled:
            self._delete_hovered = False

    def set_info_title(self, title: str) -> None:
        self._info_title = title or ""
        if self._hover_opacity > 0.001:
            self.update()

    def set_info_detail(self, detail: str) -> None:
        self._info_detail = detail or ""
        if self._hover_opacity > 0.001:
            self.update()

    def info_detail(self) -> str:
        return self._info_detail

    def aspect(self) -> float:
        if not self._image.isNull() and self._image.height() > 0:
            return self._image.width() / float(self._image.height())
        return 1.5 if self._landscape else 2.0 / 3.0

    def set_image(self, image: QImage) -> None:
        self._image = image
        if not image.isNull():
            self._landscape = image.width() >= image.height()
        self._message = ""
        self._error = False
        self.update()

    def set_message(self, message: str, *, error: bool = False) -> None:
        self._image = QImage()
        self._message = message
        self._error = error
        self.update()

    def _on_hover_anim_value(self, value) -> None:
        self._hover_opacity = max(0.0, min(1.0, float(value)))
        self.update()

    def _animate_hover(self, target: float) -> None:
        self._hover_anim.stop()
        if abs(self._hover_opacity - target) < 0.001:
            self._hover_opacity = target
            self.update()
            return
        self._hover_anim.setDuration(150 if target > self._hover_opacity else 190)
        self._hover_anim.setStartValue(float(self._hover_opacity))
        self._hover_anim.setEndValue(float(target))
        self._hover_anim.start()

    def _delete_rect(self) -> QRectF:
        size = 22.0
        margin = 6.0
        return QRectF(self.width() - margin - size, margin, size, size)

    def enterEvent(self, event) -> None:
        self._hovered = True
        self._animate_hover(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self._delete_hovered = False
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self._animate_hover(0.0)
        super().leaveEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        over = (
            self._delete_enabled
            and self._hover_opacity > 0.05
            and self._delete_rect().contains(event.position())
        )
        if over != self._delete_hovered:
            self._delete_hovered = over
            self.setCursor(
                Qt.CursorShape.PointingHandCursor
                if over
                else Qt.CursorShape.ArrowCursor
            )
            self.update()
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if (
            self._delete_enabled
            and event.button() == Qt.MouseButton.LeftButton
            and self._hover_opacity > 0.05
            and self._delete_rect().contains(event.position())
        ):
            self.delete_requested.emit()
            event.accept()
            return
        super().mousePressEvent(event)

    def _paint_hover_info(self, painter: QPainter) -> None:
        title = self._info_title.strip()
        detail = self._info_detail.strip()
        if (not title and not detail) or self.width() < 60 or self.height() < 36:
            return
        margin = 8.0
        max_text_width = max(1.0, self.width() - margin * 2.0 - 18.0)
        title_font = QFont(self.font())
        title_font.setPixelSize(12)
        title_font.setWeight(QFont.Weight.Medium)
        title_font.setStyleStrategy(
            QFont.StyleStrategy.PreferAntialias
            | QFont.StyleStrategy.NoSubpixelAntialias
        )
        detail_font = QFont(self.font())
        detail_font.setPixelSize(10)
        detail_font.setStyleStrategy(
            QFont.StyleStrategy.PreferAntialias
            | QFont.StyleStrategy.NoSubpixelAntialias
        )
        title_fm = QFontMetricsF(title_font)
        detail_fm = QFontMetricsF(detail_font)
        title_text = title_fm.elidedText(
            title, Qt.TextElideMode.ElideMiddle, max_text_width
        )
        detail_lines = [
            detail_fm.elidedText(line, Qt.TextElideMode.ElideRight, max_text_width)
            for line in (part.strip() for part in detail.splitlines())
            if line
        ]
        line_widths = [title_fm.horizontalAdvance(title_text)]
        line_widths.extend(detail_fm.horizontalAdvance(line) for line in detail_lines)
        pad_x = 9.0
        pad_y = 6.0
        title_h = title_fm.height()
        detail_h = detail_fm.height()
        gap = 2.0 if detail_lines else 0.0
        line_gap = 1.0
        box_width = min(
            self.width() - margin * 2.0,
            max(line_widths) + pad_x * 2.0,
        )
        box_height = (
            pad_y * 2.0
            + title_h
            + (gap + len(detail_lines) * detail_h + max(0, len(detail_lines) - 1) * line_gap
               if detail_lines
               else 0.0)
        )
        x = margin
        y = max(margin, self.height() - margin - box_height)
        box = QRectF(x, y, box_width, box_height)
        painter.setPen(QPen(QColor(255, 255, 255, 24), 1.0))
        painter.setBrush(QColor(10, 13, 19, 215))
        painter.drawRoundedRect(box, 6.0, 6.0)
        painter.setFont(title_font)
        painter.setPen(QColor("#F2F4F8"))
        painter.drawText(
            QRectF(x + pad_x, y + pad_y, box_width - pad_x * 2.0, title_h),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            title_text,
        )
        if detail_lines:
            painter.setFont(detail_font)
            painter.setPen(QColor("#A6ADB8"))
            line_top = y + pad_y + title_h + gap
            for line in detail_lines:
                painter.drawText(
                    QRectF(x + pad_x, line_top, box_width - pad_x * 2.0, detail_h),
                    Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                    line,
                )
                line_top += detail_h + line_gap

    def _paint_delete_button(self, painter: QPainter) -> None:
        if not self._delete_enabled:
            return
        rect = self._delete_rect()
        if rect.left() < 2.0 or rect.top() < 2.0:
            return
        active = self._delete_hovered
        painter.setPen(QPen(QColor(255, 255, 255, 46), 1.0))
        painter.setBrush(QColor("#C42B1C") if active else QColor(10, 13, 19, 215))
        painter.drawRoundedRect(rect, 6.0, 6.0)
        pen = QPen(QColor("#FFFFFF"), 1.35)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        cx = rect.center().x()
        cy = rect.center().y()
        painter.drawLine(QPointF(cx - 4.0, cy - 4.0), QPointF(cx + 4.0, cy + 4.0))
        painter.drawLine(QPointF(cx + 4.0, cy - 4.0), QPointF(cx - 4.0, cy + 4.0))

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        clip_painter_to_window(painter, self)
        if self._preview_card:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            body = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
            card_path = QPainterPath()
            card_path.addRoundedRect(body, 8.0, 8.0)
            painter.fillPath(card_path, QColor("#0D1119"))
            painter.setPen(QPen(QColor("#181F2C"), 1.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(card_path)
            if not self._image.isNull():
                painter.save()
                painter.setClipPath(card_path)
                inner = QRectF(self.rect()).adjusted(4.0, 4.0, -4.0, -4.0)
                scale = min(
                    inner.width() / float(self._image.width()),
                    inner.height() / float(self._image.height()),
                )
                width = self._image.width() * scale
                height = self._image.height() * scale
                target = QRectF(
                    inner.center().x() - width / 2.0,
                    inner.center().y() - height / 2.0,
                    width,
                    height,
                )
                painter.setRenderHint(
                    QPainter.RenderHint.SmoothPixmapTransform, True
                )
                painter.drawImage(
                    target, self._image, QRectF(self._image.rect())
                )
                painter.restore()
            elif self._message:
                painter.setFont(self._font)
                painter.setPen(QColor("#A6ADB8"))
                painter.drawText(
                    self.rect(),
                    Qt.AlignmentFlag.AlignCenter,
                    self._message,
                )
        elif not self._image.isNull():
            # Large grid window: fill the whole cell edge to edge like the
            # RAW/JPEG compare panes, cropping the overflow around the centre.
            scale = max(
                self.width() / float(self._image.width()),
                self.height() / float(self._image.height()),
            )
            width = self._image.width() * scale
            height = self._image.height() * scale
            target = QRectF(
                (self.width() - width) / 2.0,
                (self.height() - height) / 2.0,
                width,
                height,
            )
            painter.setRenderHint(
                QPainter.RenderHint.SmoothPixmapTransform, True
            )
            painter.setClipRect(self.rect(), Qt.ClipOperation.IntersectClip)
            painter.drawImage(target, self._image, QRectF(self._image.rect()))
        elif self._message:
            painter.setFont(self._font)
            painter.setPen(QColor("#A6ADB8"))
            painter.drawText(
                self.rect(),
                Qt.AlignmentFlag.AlignCenter,
                self._message,
            )
        if self._hover_opacity > 0.001:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setOpacity(self._hover_opacity)
            self._paint_hover_info(painter)
            self._paint_delete_button(painter)
            painter.setOpacity(1.0)
        painter.end()


class GridWorkspace(QWidget):
    """Simple multi-image grid page shown inside the main window."""

    back_requested = Signal()
    open_requested = Signal()
    layout_changed = Signal()

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        show_back: bool = True,
        show_open: bool = True,
        chrome_titlebar: QWidget | None = None,
        compact_preview: bool = False,
        allow_delete: bool = True,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("gridWorkspace")
        self._show_back = show_back
        self._show_open = show_open
        self._show_toolbar = bool(show_back or show_open)
        self._chrome_titlebar = chrome_titlebar
        self.compact_preview = bool(compact_preview)
        self._allow_delete = bool(allow_delete)
        self.setAcceptDrops(True)
        if chrome_titlebar is not None:
            chrome_titlebar.setParent(self)
        # The parent window paints the rounded shell; keep the workspace and
        # its 8 px rails transparent so the border matches the top bar.
        background = "background: transparent;"
        self.setStyleSheet(
            "QWidget#gridWorkspace { " + background + " }"
            "QPushButton#viewerIconButton { background: transparent;"
            " border: none; border-radius: 12px; padding: 0; min-height: 0; }"
            "QPushButton#viewerIconButton:hover { background: transparent; }"
            "QPushButton#gridOpenButton { background: #356DFA; color: #FFFFFF;"
            " border: none; border-radius: 9px; padding: 0 12px;"
            " min-height: 0; font-size: 12px; font-weight: 600; }"
            "QPushButton#gridOpenButton:hover { background: #4A7DFF; }"
            "QPushButton#gridOpenButton:pressed { background: #2A5BDD; }"
            "QPushButton#gridOpenButton:disabled { background: #1A2230;"
            " color: #5D6574; }"
        )
        self._generation = 0
        self._paths: list[Path] = []
        self._tiles: list[GridTile] = []
        self._failed: set[int] = set()

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        if chrome_titlebar is not None:
            root.addWidget(chrome_titlebar)

        self.toolbar = QFrame(self)
        self.toolbar.setObjectName("gridToolbar")
        self.toolbar.setFixedHeight(34)
        self.toolbar.setStyleSheet(
            "QFrame#gridToolbar { background: transparent; border: none; }"
        )
        bar = QHBoxLayout(self.toolbar)
        bar.setContentsMargins(8, 1, 8, 1)
        bar.setSpacing(4)
        self.back_button = QPushButton(self.toolbar)
        self.back_button.setObjectName("viewerIconButton")
        self.back_button.setIcon(icons.icon("viewer_previous", "#C7CDD7", 15, "#565D6B"))
        self.back_button.setIconSize(QSize(15, 15))
        self.back_button.setFixedSize(32, 32)
        self.back_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.back_button.setToolTip("返回主页")
        self.back_button.clicked.connect(self.back_requested.emit)
        self._hover = HoverSelection(self.toolbar)
        self._hover.install(self.back_button)
        self._tooltips = WarmTooltips(self)
        self._tooltips.install(self.back_button)
        if show_back:
            bar.addWidget(self.back_button)
        else:
            self.back_button.hide()
        title = QLabel("并排网格", self.toolbar)
        title.setStyleSheet(
            "color:#F2F4F8; font-size:12px; font-weight:600; padding-left:2px;"
        )
        bar.addWidget(title)
        bar.addStretch(1)
        self.hint_label = QLabel("拖入 2 / 4 / 6 张图片", self.toolbar)
        self.hint_label.setStyleSheet(
            "color:#8A919D; font-size:11px; padding-right:4px;"
        )
        self.hint_label.hide()
        self.open_button = QPushButton("打开", self.toolbar)
        self.open_button.setObjectName("gridOpenButton")
        self.open_button.setFixedHeight(24)
        self.open_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.open_button.setToolTip("在新窗口中并排查看这些图片")
        self.open_button.setEnabled(False)
        self.open_button.clicked.connect(self.open_requested.emit)
        if show_open:
            bar.addWidget(self.open_button)
        else:
            self.open_button.hide()
        if self._show_toolbar:
            root.addWidget(self.toolbar)
        else:
            # Standalone grid windows have no extra app toolbar: the native
            # title bar is enough and the pictures start right below it.
            self.toolbar.hide()

        body = QWidget(self)
        body_layout = QVBoxLayout(body)
        if self.compact_preview:
            # Small preview cards keep a complete dark rim around the grid.
            body_layout.setContentsMargins(8, 8, 8, 8)
        else:
            # Same 8 px left / middle / right rails as the RAW/JPEG compare
            # view; large pictures run flush beneath the title bar, with an
            # 8 px bottom rail so the rounded bottom edge keeps its outline.
            body_layout.setContentsMargins(8, 0, 8, 8)
        body_layout.setSpacing(0)
        self.content_stack = QStackedWidget(body)
        self.content_stack.setObjectName("gridStack")
        self.content_stack.setStyleSheet(
            "QStackedWidget#gridStack, QWidget#gridContainer, "
            "QWidget#gridPlaceholder { background: transparent; border: none; }"
        )

        self.placeholder = QWidget(self.content_stack)
        self.placeholder.setObjectName("gridPlaceholder")
        placeholder_layout = QVBoxLayout(self.placeholder)
        placeholder_layout.setContentsMargins(16, 12, 16, 12)
        placeholder_layout.setSpacing(0)
        placeholder_layout.addStretch(4)
        icon_label = QLabel(self.placeholder)
        icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_label.setPixmap(icons.icon_pixmap("photo", "#8FA6D9", 46))
        placeholder_layout.addWidget(
            icon_label, 0, Qt.AlignmentFlag.AlignHCenter
        )
        placeholder_layout.addSpacing(8)
        self.placeholder_label = QLabel(
            "将 2 / 4 / 6 张图片拖放到此处", self.placeholder
        )
        self.placeholder_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.placeholder_label.setStyleSheet(
            "color:#8A919D; font-size:12px;"
        )
        placeholder_layout.addWidget(self.placeholder_label)
        placeholder_layout.addStretch(6)
        self.content_stack.addWidget(self.placeholder)

        self.grid_container = QWidget(self.content_stack)
        self.grid_container.setObjectName("gridContainer")
        self.grid_layout = QGridLayout(self.grid_container)
        self.grid_layout.setContentsMargins(0, 0, 0, 0)
        self.grid_layout.setSpacing(8)
        self.content_stack.addWidget(self.grid_container)

        body_layout.addWidget(self.content_stack, 1)
        root.addWidget(body, 1)

        self._loader = GridImageLoader(self)
        self._loader.ready.connect(self._on_image_ready)
        self._loader.failed.connect(self._on_image_failed)
        self._loader.start()

    # ---- public API ------------------------------------------------------

    def _collect_drop_paths(self, mime) -> list[Path]:
        if not mime.hasUrls():
            return []
        paths: list[Path] = []
        seen: set[str] = set()
        for url in mime.urls():
            raw = Path(url.toLocalFile())
            candidates: list[Path] = []
            if raw.is_dir():
                try:
                    from app.main_window import _folder_images

                    candidates = _folder_images(raw)
                except Exception:
                    candidates = []
            elif is_supported_image(raw):
                candidates = [raw]
            for candidate in candidates:
                try:
                    key = str(candidate.expanduser().resolve()).casefold()
                except OSError:
                    key = str(candidate).casefold()
                if key not in seen:
                    seen.add(key)
                    paths.append(candidate)
        return paths

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls() and self._collect_drop_paths(
            event.mimeData()
        ):
            event.acceptProposedAction()

    def dragMoveEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        paths = self._collect_drop_paths(event.mimeData())
        if not paths:
            return
        added = self.add_images(paths)
        if added == 0 and self._tiles:
            if len(self._tiles) >= 6:
                self.hint_label.setText("最多支持 6 张图片")
            else:
                self.hint_label.setText("图片已在网格中")
        event.acceptProposedAction()

    def _sync_open_enabled(self) -> None:
        # A side-by-side grid window needs at least two pictures.
        self.open_button.setEnabled(
            self._show_open and len(self._tiles) >= 2
        )

    def tiles(self) -> list[GridTile]:
        return list(self._tiles)

    def paths(self) -> list[Path]:
        return list(self._paths)

    def show_empty(self, message: str = "将 2 / 4 / 6 张图片拖放到此处") -> None:
        self._generation += 1
        self._loader.clear()
        self._remove_tiles()
        self.placeholder_label.setText(message)
        self.hint_label.setText("拖入 2 / 4 / 6 张图片")
        self.open_button.setEnabled(False)
        self.content_stack.setCurrentWidget(self.placeholder)

    def clear(self) -> None:
        self.show_empty()

    def load_images(
        self,
        paths: list[Path],
        preloaded_images: list[QImage] | None = None,
        preloaded_details: list[str] | None = None,
    ) -> None:
        self.show_empty()
        self.add_images(
            paths,
            preloaded_images=preloaded_images,
            preloaded_details=preloaded_details,
        )

    def add_images(
        self,
        paths: list[Path],
        preloaded_images: list[QImage] | None = None,
        preloaded_details: list[str] | None = None,
    ) -> int:
        """Append dropped pictures as small cards; each drop shows at once."""
        existing_keys = {
            str(path.expanduser().resolve()).casefold() for path in self._paths
        }
        added = 0
        for path in paths:
            if len(self._paths) >= 6:
                break
            candidate = Path(path)
            try:
                key = str(candidate.expanduser().resolve()).casefold()
            except OSError:
                key = str(candidate).casefold()
            if key in existing_keys:
                continue
            existing_keys.add(key)
            tile = GridTile(self.grid_container)
            tile.set_preview_card(self.compact_preview)
            tile.set_delete_enabled(self._allow_delete)
            tile.delete_requested.connect(
                lambda current=tile: self._remove_tile(current)
            )
            tile.set_info_title(candidate.name)
            preloaded = None
            if preloaded_images is not None:
                index = len(self._paths)
                if index < len(preloaded_images):
                    preloaded = preloaded_images[index]
            if preloaded_details is not None:
                index = len(self._paths)
                if index < len(preloaded_details):
                    tile.set_info_detail(preloaded_details[index])
            if preloaded is not None and not preloaded.isNull():
                tile.set_image(preloaded)
            else:
                try:
                    reader = QImageReader(str(candidate))
                    reader.setAutoTransform(True)
                    header_size = reader.size()
                    if (
                        header_size.isValid()
                        and header_size.width() > 0
                        and header_size.height() > 0
                    ):
                        tile.set_landscape(
                            header_size.width() >= header_size.height()
                        )
                except Exception:
                    pass
                tile.set_message("正在读取…")
            self._paths.append(candidate)
            self._tiles.append(tile)
            added += 1
        if self._paths:
            self._arrange_tiles()
            self.content_stack.setCurrentWidget(self.grid_container)
            count = len(self._paths)
            if self._show_back:
                self.hint_label.setText(
                    "6 张图片 · 已达上限"
                    if count >= 6
                    else f"{count} 张图片 · 最多 6 张"
                )
            else:
                self.hint_label.setText(f"{count} 张图片")
            self._sync_open_enabled()
            self._request_pending()
        return added

    def _grid_columns(self, count: int) -> int:
        """Landscape pictures stack vertically; portraits pair horizontally."""
        if count <= 0:
            return 1
        landmarks = sum(1 for tile in self._tiles if tile.is_landscape())
        portraits = count - landmarks
        vertical = landmarks >= portraits
        if vertical:
            return {1: 1, 2: 1, 3: 1, 4: 2, 5: 2, 6: 2}.get(count, 2)
        return {1: 1, 2: 2, 3: 3, 4: 2, 5: 3, 6: 3}.get(count, 3)

    def preferred_size(
        self,
        max_width: int,
        max_height: int,
        *,
        fixed_width: int | None = None,
    ) -> QSize:
        """Content-aware window size that keeps cells matched to the pictures."""
        count = len(self._tiles)
        if count == 0:
            return QSize()
        columns = self._grid_columns(count)
        rows = (count + columns - 1) // columns
        aspects = [tile.aspect() for tile in self._tiles]
        aspect = sum(aspects) / len(aspects)
        aspect = max(0.3, min(3.5, aspect))
        gap = 8.0
        margin_x = 16.0
        chrome = self._chrome_titlebar.height() if self._chrome_titlebar is not None else 0
        toolbar_height = self.toolbar.height() if self._show_toolbar else 0
        bottom_rail = 0.0 if self.compact_preview else 8.0
        base_height = float(chrome + toolbar_height) + bottom_rail
        if fixed_width is not None:
            width = max(200, int(fixed_width))
            content_width = max(1.0, width - margin_x)
            cell_width = max(1.0, (content_width - (columns - 1) * gap) / columns)
            cell_height = cell_width / aspect
            content_height = rows * cell_height + (rows - 1) * gap
            max_content_height = max(1.0, max_height - base_height)
            if content_height > max_content_height:
                content_height = max_content_height
            return QSize(width, max(1, int(round(base_height + content_height))))
        content_max_w = max(1.0, max_width - margin_x)
        content_max_h = max(1.0, max_height - base_height)
        cell_height = min(
            (content_max_h - (rows - 1) * gap) / rows,
            (content_max_w - (columns - 1) * gap) / (columns * aspect),
        )
        cell_height = max(1.0, cell_height)
        cell_width = cell_height * aspect
        content_width = columns * cell_width + (columns - 1) * gap
        content_height = rows * cell_height + (rows - 1) * gap
        width = int(round(content_width + margin_x))
        height = int(round(base_height + content_height))
        return QSize(
            max(1, min(int(max_width), width)),
            max(1, min(int(max_height), height)),
        )

    def _remove_tile(self, tile: GridTile) -> None:
        if tile not in self._tiles:
            return
        index = self._tiles.index(tile)
        self._tiles.pop(index)
        self._paths.pop(index)
        new_failed: set[int] = set()
        for failed_index in self._failed:
            if failed_index < index:
                new_failed.add(failed_index)
            elif failed_index > index:
                new_failed.add(failed_index - 1)
        self._failed = new_failed
        self.grid_layout.removeWidget(tile)
        tile.setParent(None)
        tile.deleteLater()
        if not self._tiles:
            self._generation += 1
            self._loader.clear()
            self.placeholder_label.setText("将 2 / 4 / 6 张图片拖放到此处")
            self.hint_label.setText("拖入 2 / 4 / 6 张图片")
            self.open_button.setEnabled(False)
            self.content_stack.setCurrentWidget(self.placeholder)
            self.layout_changed.emit()
            return
        self._arrange_tiles()
        count = len(self._tiles)
        if self._show_back:
            self.hint_label.setText(
                "6 张图片 · 已达上限"
                if count >= 6
                else f"{count} 张图片 · 最多 6 张"
            )
        else:
            self.hint_label.setText(f"{count} 张图片")
        self._sync_open_enabled()
        self._request_pending()

    def _arrange_tiles(self) -> None:
        while self.grid_layout.count():
            item = self.grid_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(self.grid_container)
        for column in range(4):
            self.grid_layout.setColumnStretch(column, 0)
        for row in range(4):
            self.grid_layout.setRowStretch(row, 0)
        count = len(self._tiles)
        columns = self._grid_columns(count)
        rows = max(1, (count + columns - 1) // columns)
        for index, tile in enumerate(self._tiles):
            self.grid_layout.addWidget(
                tile, index // columns, index % columns
            )
            tile.show()
        for column in range(columns):
            self.grid_layout.setColumnStretch(column, 1)
        for row in range(rows):
            self.grid_layout.setRowStretch(row, 1)
        self.layout_changed.emit()

    def _request_pending(self) -> None:
        self._generation += 1
        generation = self._generation
        self._loader.clear()
        jobs = [
            (index, path)
            for index, path in enumerate(self._paths)
            if index not in self._failed
            and index < len(self._tiles)
            and self._tiles[index].image().isNull()
        ]
        if jobs:
            self._loader.request(generation, jobs)

    def shutdown(self) -> None:
        if self._loader.isRunning():
            self._loader.stop()

    # ---- internals -------------------------------------------------------

    def _remove_tiles(self) -> None:
        for tile in self._tiles:
            self.grid_layout.removeWidget(tile)
            tile.setParent(None)
            tile.deleteLater()
        self._tiles = []
        self._paths = []
        self._failed = set()
        while self.grid_layout.count():
            item = self.grid_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def _on_image_ready(
        self,
        generation: int,
        index: int,
        path: str,
        image: QImage,
        detail: str,
    ) -> None:
        if generation != self._generation or not 0 <= index < len(self._tiles):
            return
        if image.isNull():
            self._failed.add(index)
            self._tiles[index].set_message("无法读取此图片", error=True)
            return
        self._failed.discard(index)
        columns_before = self._grid_columns(len(self._tiles))
        self._tiles[index].set_info_detail(detail)
        self._tiles[index].set_image(image)
        if self._grid_columns(len(self._tiles)) != columns_before:
            self._arrange_tiles()
        else:
            self.layout_changed.emit()

    def _on_image_failed(self, generation: int, index: int, path: str) -> None:
        if generation != self._generation or not 0 <= index < len(self._tiles):
            return
        self._failed.add(index)
        self._tiles[index].set_message("无法读取此图片", error=True)


class GridViewerWindow(QMainWindow):
    """Standalone window showing the dropped pictures side by side in a grid."""

    # Matches the DWM caption color used before the shell became frameless;
    # the grid's 8 px rails share this exact tone with the top bar.
    _SURFACE_COLOR = "#080A0F"

    def __init__(
        self,
        paths: list[Path],
        images: list[QImage] | None = None,
        size: QSize | None = None,
        parent: QWidget | None = None,
        details: list[str] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("gridViewerWindow")
        self.setWindowTitle(f"RawSift {__version__} · 并排网格")
        app = QApplication.instance()
        if app is not None:
            self.setWindowIcon(app.windowIcon())
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
        # Restore the previous tighter circular-arc corners for image grids.
        self._window_corner_style = "circle"
        self._window_corner_radius = WINDOW_CIRCLE_CORNER_RADIUS
        target = QSize(size) if size is not None else QSize(1000, 660)
        self.resize(target)
        # The grid window sizes itself around the pictures instead of
        # matching the single-image window.
        self.setMinimumSize(QSize(320, 220))
        self._dark_title = False
        self._placed = False
        self.titlebar = HomeTitleBar(
            self, title=f"RawSift {__version__} · 并排网格"
        )
        self.workspace = GridWorkspace(
            self,
            show_back=False,
            show_open=False,
            allow_delete=False,
            chrome_titlebar=self.titlebar,
        )
        self.setCentralWidget(self.workspace)
        self._resize_grips = build_resize_grips(self)
        self._sync_resize_grips()
        self.workspace.layout_changed.connect(self._on_layout_changed)
        self.workspace.load_images(
            paths,
            preloaded_images=images,
            preloaded_details=details,
        )
        self._fit_to_content()

    def _sync_resize_grips(self) -> None:
        if hasattr(self, "_resize_grips"):
            sync_resize_grips(self, self._resize_grips)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillPath(window_surface_path(self), QColor(self._SURFACE_COLOR))
        painter.end()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._sync_resize_grips()
        self.titlebar.update()

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            self._sync_resize_grips()
            self.titlebar.update()
            self.update()

    def _on_layout_changed(self) -> None:
        if not self.workspace.tiles():
            self.close()
            return
        self._fit_to_content()

    def _fit_to_content(self) -> None:
        if not self.workspace.tiles():
            return
        screen = self.screen() or QApplication.primaryScreen()
        if screen is not None:
            available = screen.availableGeometry()
            max_width = max(320, available.width() - 40)
            max_height = max(220, available.height() - 80)
        else:
            max_width, max_height = 1000, 660
        preferred = self.workspace.preferred_size(max_width, max_height)
        if preferred.isEmpty():
            return
        new_size = preferred.expandedTo(QSize(320, 220))
        new_size.setWidth(min(new_size.width(), max_width))
        new_size.setHeight(min(new_size.height(), max_height))
        if self.size() == new_size:
            return
        center = self.frameGeometry().center() if self.isVisible() else None
        self.resize(new_size)
        if center is not None:
            frame = self.frameGeometry()
            frame.moveCenter(center)
            self.move(frame.topLeft())

    def _apply_dark_title_bar(self) -> None:
        if sys.platform != "win32":
            return
        try:
            hwnd = int(self.winId())
            dwmapi = ctypes.windll.dwmapi
            enabled = ctypes.c_int(1)
            dwmapi.DwmSetWindowAttribute(
                hwnd, 20, ctypes.byref(enabled), ctypes.sizeof(enabled)
            )
            caption = ctypes.c_int(0x000F0A08)
            text = ctypes.c_int(0x00F1ECE9)
            border = ctypes.c_int(-2)
            for attribute, value in ((35, caption), (36, text), (34, border)):
                dwmapi.DwmSetWindowAttribute(
                    hwnd, attribute, ctypes.byref(value), ctypes.sizeof(value)
                )
        except Exception:
            pass

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._dark_title:
            self._apply_dark_title_bar()
            self._dark_title = True
        self._sync_resize_grips()
        if not self._placed:
            screen = self.screen() or QApplication.primaryScreen()
            if screen is not None:
                frame = self.frameGeometry()
                frame.moveCenter(screen.availableGeometry().center())
                self.move(frame.topLeft())
            self._placed = True

    def closeEvent(self, event) -> None:
        self.workspace.shutdown()
        super().closeEvent(event)
