"""Shared rounded-window shell used by every RawSift top-level window.

All windows are frameless with a translucent background and paint their own
outer silhouette, so the corner radius stays identical across the home
launcher, the single-image viewer, the standalone grid window and dialogs.
"""

from __future__ import annotations

import math

from PySide6.QtCore import (
    QPoint,
    QPointF,
    QRect,
    QRectF,
    Qt,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QPainter,
    QPainterPath,
    QPen,
)
from PySide6.QtWidgets import QFrame, QWidget

from app import icons

# One smooth superellipse ("squircle") corner shared by all windows.  The
# continuous-curvature arc avoids the abrupt join a circular radius leaves
# where the corner meets the straight edge.
WINDOW_CORNER_RADIUS = 16.0
WINDOW_CIRCLE_CORNER_RADIUS = 9.0
WINDOW_CORNER_EXPONENT = 4.0
WINDOW_TITLEBAR_HEIGHT = 30


def squircle_path(
    rect: QRectF,
    radius: float = WINDOW_CORNER_RADIUS,
    exponent: float = WINDOW_CORNER_EXPONENT,
    steps: int = 28,
) -> QPainterPath:
    """Rounded rectangle whose corners follow |x|^n + |y|^n = r^n.

    The superellipse meets each straight edge with zero curvature, giving the
    continuous, softer silhouette associated with squircle window shells.
    """
    path = QPainterPath()
    width = rect.width()
    height = rect.height()
    if width <= 0.0 or height <= 0.0:
        return path
    r = max(0.0, min(float(radius), width / 2.0, height / 2.0))
    if r <= 0.0:
        path.addRect(rect)
        return path
    power = 2.0 / max(2.0, float(exponent))
    x0, y0 = rect.left(), rect.top()
    x1, y1 = rect.right(), rect.bottom()

    def corner(cx: float, cy: float, sx: float, sy: float, reverse: bool) -> None:
        for step in range(1, steps + 1):
            t = (math.pi / 2.0) * (step / steps)
            if reverse:
                t = math.pi / 2.0 - t
            cs = max(0.0, math.cos(t))
            sn = max(0.0, math.sin(t))
            path.lineTo(
                cx + sx * r * (cs ** power),
                cy + sy * r * (sn ** power),
            )

    path.moveTo(x0 + r, y0)
    path.lineTo(x1 - r, y0)
    corner(x1 - r, y0 + r, 1.0, -1.0, True)    # top-right
    path.lineTo(x1, y1 - r)
    corner(x1 - r, y1 - r, 1.0, 1.0, False)    # bottom-right
    path.lineTo(x0 + r, y1)
    corner(x0 + r, y1 - r, -1.0, 1.0, True)    # bottom-left
    path.lineTo(x0, y0 + r)
    corner(x0 + r, y0 + r, -1.0, -1.0, False)  # top-left
    path.closeSubpath()
    return path


def window_is_maximized(window: QWidget) -> bool:
    """True for native maximized/fullscreen or the custom maximize state."""
    return (
        window.isMaximized()
        or window.isFullScreen()
        or bool(getattr(window, "_window_maximized", False))
    )


def window_surface_path(window: QWidget, rect: QRectF | None = None) -> QPainterPath:
    """Window silhouette (squircle or circular arc, square when maximized)."""
    if rect is None:
        rect = QRectF(window.rect())
    path = QPainterPath()
    if window_is_maximized(window):
        path.addRect(rect)
        return path
    style = getattr(window, "_window_corner_style", "squircle")
    radius = float(
        getattr(window, "_window_corner_radius", WINDOW_CORNER_RADIUS)
    )
    if style == "circle":
        path.addRoundedRect(rect, radius, radius)
        return path
    return squircle_path(rect, radius)


class SquircleFrame(QFrame):
    """Flat-filled container using the same squircle corners as the windows."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        fill: str = "#4476FB",
        radius: float = WINDOW_CORNER_RADIUS,
    ) -> None:
        super().__init__(parent)
        self._fill = QColor(fill)
        self._radius = float(radius)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        body = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.fillPath(squircle_path(body, self._radius), self._fill)
        painter.end()


def clip_painter_to_window(painter: QPainter, widget: QWidget) -> None:
    """Clip a child widget's painting to the window's rounded outline."""
    window = widget.window()
    if window is None or window_is_maximized(window):
        return
    path = window_surface_path(window)
    offset = widget.mapTo(window, QPoint(0, 0))
    if offset.x() or offset.y():
        path.translate(-offset.x(), -offset.y())
    painter.setClipPath(path, Qt.ClipOperation.IntersectClip)


class ResizeGrip(QWidget):
    """Invisible border strip that lets a frameless window resize."""

    def __init__(self, parent: QWidget, edges, cursor: Qt.CursorShape) -> None:
        super().__init__(parent)
        self._edges = edges
        self.setCursor(cursor)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setMouseTracking(True)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            handle = self.window().windowHandle()
            if handle is not None and handle.startSystemResize(self._edges):
                event.accept()
                return
        super().mousePressEvent(event)


def build_resize_grips(window: QWidget) -> list[tuple[ResizeGrip, str]]:
    edge = Qt.Edge
    cursor = Qt.CursorShape
    specs = (
        (edge.LeftEdge, cursor.SizeHorCursor, "left"),
        (edge.RightEdge, cursor.SizeHorCursor, "right"),
        (edge.TopEdge, cursor.SizeVerCursor, "top"),
        (edge.BottomEdge, cursor.SizeVerCursor, "bottom"),
        (edge.LeftEdge | edge.TopEdge, cursor.SizeFDiagCursor, "tl"),
        (edge.RightEdge | edge.BottomEdge, cursor.SizeFDiagCursor, "br"),
        (edge.RightEdge | edge.TopEdge, cursor.SizeBDiagCursor, "tr"),
        (edge.LeftEdge | edge.BottomEdge, cursor.SizeBDiagCursor, "bl"),
    )
    return [(ResizeGrip(window, edges, shape), name) for edges, shape, name in specs]


def sync_resize_grips(
    window: QWidget,
    grips: list[tuple[ResizeGrip, str]],
    *,
    grip: int = 6,
) -> None:
    if not grips:
        return
    width = window.width()
    height = window.height()
    hidden = window_is_maximized(window)
    # Keep the side grips clear of the caption buttons in the title bar.
    top = max(grip, int(WINDOW_TITLEBAR_HEIGHT))
    for widget, name in grips:
        if name == "left":
            rect = QRect(0, top, grip, max(0, height - top - grip))
        elif name == "right":
            rect = QRect(width - grip, top, grip, max(0, height - top - grip))
        elif name == "top":
            rect = QRect(grip, 0, max(0, width - 2 * grip), grip)
        elif name == "bottom":
            rect = QRect(grip, height - grip, max(0, width - 2 * grip), grip)
        elif name == "tl":
            rect = QRect(0, 0, grip, grip)
        elif name == "tr":
            rect = QRect(width - grip, 0, grip, grip)
        elif name == "bl":
            rect = QRect(0, height - grip, grip, grip)
        else:
            rect = QRect(width - grip, height - grip, grip, grip)
        widget.setGeometry(rect)
        widget.setVisible(not hidden)
        if not hidden:
            widget.raise_()


class HomeTitleBar(QWidget):
    """Compact custom caption bar shared by every frameless app window."""

    _BUTTON_WIDTH = 46
    _HEIGHT = WINDOW_TITLEBAR_HEIGHT

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        title: str = "RawSift",
        buttons: tuple[str, ...] = ("min", "close"),
    ) -> None:
        super().__init__(parent)
        self.setObjectName("homeTitleBar")
        self.setFixedHeight(self._HEIGHT)
        self.setMouseTracking(True)
        self._title = title
        self._buttons = tuple(buttons)
        self._hover_button: str | None = None
        self._pressed_button: str | None = None
        self._drag_offset: QPoint | None = None
        self._icon = icons.logo_pixmap(16)

    def _button_rects(self) -> list[tuple[str, QRectF]]:
        width = self.width()
        start = width - self._BUTTON_WIDTH * len(self._buttons)
        return [
            (
                name,
                QRectF(
                    start + index * self._BUTTON_WIDTH,
                    0.0,
                    self._BUTTON_WIDTH,
                    float(self.height()),
                ),
            )
            for index, name in enumerate(self._buttons)
        ]

    def _button_at(self, pos) -> str | None:
        x, y = pos.x(), pos.y()
        for name, rect in self._button_rects():
            if rect.contains(x, y):
                return name
        return None

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        height = self.height()
        if not self._icon.isNull():
            painter.drawPixmap(QPoint(12, (height - 16) // 2), self._icon)
        font = QFont(self.font())
        font.setPixelSize(12)
        font.setWeight(QFont.Weight.Medium)
        font.setStyleStrategy(
            QFont.StyleStrategy.PreferAntialias
            | QFont.StyleStrategy.NoSubpixelAntialias
        )
        painter.setFont(font)
        painter.setPen(QColor("#E9ECF1"))
        title_width = max(
            0.0,
            self.width() - (self._BUTTON_WIDTH * len(self._buttons) + 32.0),
        )
        painter.drawText(
            QRectF(34.0, 0.0, title_width, float(height)),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            self._title,
        )
        window = self.window()
        maximized = window_is_maximized(window)
        if not maximized:
            # Clip caption-button highlights to the window's own rounded
            # outline so a full-cell hover reads exactly like the native
            # single-image caption bar.
            clip = window_surface_path(window)
            offset = self.mapTo(window, QPoint(0, 0))
            clip.translate(-offset.x(), -offset.y())
            painter.setClipPath(clip)
        for name, rect in self._button_rects():
            active = self._pressed_button == name or self._hover_button == name
            if active:
                if name == "close":
                    fill = (
                        QColor("#B3261E")
                        if self._pressed_button == name
                        else QColor("#C42B1C")
                    )
                else:
                    fill = QColor(
                        255, 255, 255, 30 if self._pressed_button == name else 20
                    )
                painter.fillRect(rect, fill)
            glyph = (
                QColor("#FFFFFF")
                if (name == "close" and active)
                else QColor("#E9ECF1")
            )
            pen = QPen(glyph, 1.15)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            cx = rect.center().x()
            cy = rect.center().y()
            if name == "min":
                painter.drawLine(QPointF(cx - 5.0, cy), QPointF(cx + 5.0, cy))
            elif name == "max":
                if maximized:
                    # Restore-down: a solid front square with the back square
                    # peeking out as a clean L along its top and left edges.
                    painter.drawRect(QRectF(cx - 1.5, cy - 2.5, 8.0, 8.0))
                    painter.drawLine(
                        QPointF(cx - 4.5, cy - 5.5),
                        QPointF(cx + 3.5, cy - 5.5),
                    )
                    painter.drawLine(
                        QPointF(cx - 4.5, cy - 5.5),
                        QPointF(cx - 4.5, cy + 2.5),
                    )
                    painter.drawLine(
                        QPointF(cx + 3.5, cy - 5.5),
                        QPointF(cx + 3.5, cy - 2.5),
                    )
                    painter.drawLine(
                        QPointF(cx - 4.5, cy + 2.5),
                        QPointF(cx - 1.5, cy + 2.5),
                    )
                else:
                    painter.drawRect(QRectF(cx - 4.5, cy - 4.5, 9.0, 9.0))
            elif name == "close":
                painter.drawLine(
                    QPointF(cx - 5.0, cy - 5.0), QPointF(cx + 5.0, cy + 5.0)
                )
                painter.drawLine(
                    QPointF(cx + 5.0, cy - 5.0), QPointF(cx - 5.0, cy + 5.0)
                )
        painter.end()

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        button = self._button_at(event.position().toPoint())
        if button is not None:
            self._pressed_button = button
            self.update()
            event.accept()
            return
        self._pressed_button = None
        handle = self.window().windowHandle()
        if handle is not None and handle.startSystemMove():
            event.accept()
            return
        self._drag_offset = (
            event.globalPosition().toPoint()
            - self.window().frameGeometry().topLeft()
        )
        event.accept()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            super().mouseReleaseEvent(event)
            return
        pressed = self._pressed_button
        self._pressed_button = None
        self._drag_offset = None
        if pressed is not None:
            if self._button_at(event.position().toPoint()) == pressed:
                if pressed == "min":
                    self.window().showMinimized()
                elif pressed == "max":
                    self._toggle_maximize()
                else:
                    self.window().close()
            self.update()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _toggle_maximize(self) -> None:
        window = self.window()
        custom_toggle = getattr(window, "_toggle_window_maximized", None)
        if callable(custom_toggle):
            custom_toggle()
            return
        if window.isMaximized() or window.isFullScreen():
            window.showNormal()
        else:
            window.showMaximized()

    def mouseMoveEvent(self, event) -> None:
        if (
            self._drag_offset is not None
            and event.buttons() & Qt.MouseButton.LeftButton
        ):
            self.window().move(
                event.globalPosition().toPoint() - self._drag_offset
            )
            event.accept()
            return
        hover = self._button_at(event.position().toPoint())
        if hover != self._hover_button:
            self._hover_button = hover
            self.update()
        event.accept()

    def mouseDoubleClickEvent(self, event) -> None:
        if (
            event.button() == Qt.MouseButton.LeftButton
            and self._button_at(event.position().toPoint()) is None
        ):
            if "max" in self._buttons:
                self._toggle_maximize()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def leaveEvent(self, event) -> None:
        if self._hover_button is not None and self._pressed_button is None:
            self._hover_button = None
            self.update()
        super().leaveEvent(event)
