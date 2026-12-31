"""Vector icons and the app logo, rendered through Qt's SVG engine.

Icons are defined as small inline SVGs so the app stays asset-free and stays
crisp at any Windows display scaling.
"""

import sys
from pathlib import Path

import numpy as np

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QIcon,
    QImage,
    QLinearGradient,
    QPainter,
    QPixmap,
)
from PySide6.QtSvg import QSvgRenderer

# Stroke icons share a 24x24 canvas and a Lucide-like visual language.
_STROKE_ICONS: dict[str, str] = {
    "camera": (
        '<path d="M4.2 8.1h2.5l1.5-2.4h7.6l1.5 2.4h2.5A1.8 1.8 0 0 1 21.6 9.9v7.7'
        'a1.8 1.8 0 0 1-1.8 1.8H4.2a1.8 1.8 0 0 1-1.8-1.8V9.9a1.8 1.8 0 0 1 1.8-1.8Z"/>'
        '<circle cx="12" cy="13.5" r="3.6"/>'
    ),
    "folder": (
        '<path d="M3.2 7.8v10.1a1.7 1.7 0 0 0 1.7 1.7h14.2a1.7 1.7 0 0 0 1.7-1.7V9.6'
        'a1.7 1.7 0 0 0-1.7-1.7h-6.6L10 5.5a1.7 1.7 0 0 0-1.3-.6H4.9a1.7 1.7 0 0 0-1.7 1.7Z"/>'
    ),
    "photo": (
        '<rect x="3.2" y="4.6" width="17.6" height="14.8" rx="2.8"/>'
        '<circle cx="8.7" cy="9.7" r="1.5"/>'
        '<path d="M4.3 17.2l4.6-4.6a1.5 1.5 0 0 1 2.1 0l3.2 3.2 1.8-1.8a1.5 1.5 0 0 1 2.1 0l2.2 2.2"/>'
    ),
    "photo_size": (
        '<path d="M19.6 11.6V6.6a2.4 2.4 0 0 0-2.4-2.4H6.6a2.4 2.4 0 0 0-2.4 2.4v11'
        'a2.4 2.4 0 0 0 2.4 2.4h5.1"/>'
        '<circle cx="8.6" cy="8.8" r="1.3"/>'
        '<path d="M4.9 15.7l3.3-3.3a1.2 1.2 0 0 1 1.7 0l2.4 2.4"/>'
        '<path d="M14.8 14.8 21 21"/><path d="M15.6 21H21v-5.4"/>'
    ),
    "clock": (
        '<circle cx="12" cy="12" r="8.4"/>'
        '<path d="M12 7.4V12l3.1 1.9"/>'
    ),
    "aperture": (
        '<circle cx="12" cy="12" r="8.6"/>'
        '<path d="m14.1 8.4 4.9 8.5"/>'
        '<path d="M9.9 8.4h9.8"/>'
        '<path d="m7.9 12 4.9-8.5"/>'
        '<path d="M9.9 15.6 5 7.1"/>'
        '<path d="M14.1 15.6H4.3"/>'
        '<path d="m16.1 12-4.9 8.5"/>'
    ),
    "triangle": (
        '<path d="M13.73 4a2 2 0 0 0-3.46 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z"/>'
    ),
    "lens": (
        '<circle cx="12" cy="12" r="8.6"/>'
        '<circle cx="12" cy="12" r="4.2"/>'
        '<circle cx="12" cy="12" r="0.9" fill="{color}" stroke="none"/>'
    ),
    "layers": (
        '<path d="m12 3.2 8.6 4.6-8.6 4.6-8.6-4.6Z"/>'
        '<path d="m3.4 11.8 8.6 4.6 8.6-4.6"/>'
        '<path d="m3.4 16.2 8.6 4.6 8.6-4.6"/>'
    ),
    "fit_window": (
        '<path d="M3.4 7.6V5.8a2.2 2.2 0 0 1 2.2-2.2h1.9"/>'
        '<path d="M16.5 3.6h1.9a2.2 2.2 0 0 1 2.2 2.2v1.8"/>'
        '<path d="M20.6 16.4v1.8a2.2 2.2 0 0 1-2.2 2.2h-1.9"/>'
        '<path d="M7.5 20.4H5.6a2.2 2.2 0 0 1-2.2-2.2v-1.8"/>'
        '<rect x="7.9" y="7.9" width="8.2" height="8.2" rx="1.4"/>'
    ),
    "maximize": (
        '<path d="M8.2 3.6H5.8a2.2 2.2 0 0 0-2.2 2.2v2.4"/>'
        '<path d="M15.8 3.6h2.4a2.2 2.2 0 0 1 2.2 2.2v2.4"/>'
        '<path d="M20.4 15.8v2.4a2.2 2.2 0 0 1-2.2 2.2h-2.4"/>'
        '<path d="M3.6 15.8v2.4a2.2 2.2 0 0 0 2.2 2.2h2.4"/>'
    ),
    "minus": '<path d="M5.5 12h13"/>',
    "plus": '<path d="M12 5.5v13M5.5 12h13"/>',
    "home": (
        '<path d="m3.5 10.8 8.5-7.2 8.5 7.2"/>'
        '<path d="M5.8 9.2v10.2h12.4V9.2M9.4 19.4v-6.2h5.2v6.2"/>'
    ),
    "star": (
        '<path d="m12 3.4 2.7 5.5 6.1.9-4.4 4.3 1 6.1-5.4-2.9-5.4 2.9 1-6.1-4.4-4.3 6.1-.9Z"/>'
    ),
    "search": (
        '<circle cx="10.8" cy="10.8" r="6.7"/>'
        '<path d="m16 16 4.4 4.4"/>'
    ),
    "chevron_left": '<path d="m15 18-6-6 6-6"/>',
    "chevron_right": '<path d="m9 18 6-6-6-6"/>',
    # Compact viewer-toolbar glyphs: consistent optical weight with stronger,
    # simpler silhouettes at the small 15 DIP toolbar size.
    "viewer_previous": '<path d="m14.5 5.5-6.5 6.5 6.5 6.5"/>',
    "viewer_next": '<path d="m9.5 5.5 6.5 6.5-6.5 6.5"/>',
    "viewer_grid": (
        '<rect x="4.2" y="4.2" width="6.1" height="6.1" rx="1"/>'
        '<rect x="13.7" y="4.2" width="6.1" height="6.1" rx="1"/>'
        '<rect x="4.2" y="13.7" width="6.1" height="6.1" rx="1"/>'
        '<rect x="13.7" y="13.7" width="6.1" height="6.1" rx="1"/>'
    ),
    "viewer_histogram": (
        '<path d="M4 19.5h16"/>'
        '<path d="M6.5 17v-4M10.2 17V8M13.9 17V4.5M17.6 17v-6"/>'
    ),
    "viewer_sync_zoom": (
        '<path d="M4.2 10.2a7.6 7.6 0 0 1 12.7-4.4"/>'
        '<path d="M17 2.9v3.4h-3.4"/>'
        '<path d="M19.8 13.8a7.6 7.6 0 0 1-12.7 4.4"/>'
        '<path d="M7 21.1v-3.4h3.4"/>'
        '<circle cx="12" cy="12" r="1.7"/>'
    ),
    "viewer_info": (
        '<circle cx="12" cy="12" r="8.3"/>'
        '<path d="M12 10.8v5.4"/><circle cx="12" cy="7.8" r=".65" fill="{color}" stroke="none"/>'
    ),
    "viewer_fullscreen": (
        '<path d="M8.5 4.5H6.2a1.7 1.7 0 0 0-1.7 1.7v2.3M15.5 4.5h2.3a1.7 1.7 0 0 1 1.7 1.7v2.3"/>'
        '<path d="M19.5 15.5v2.3a1.7 1.7 0 0 1-1.7 1.7h-2.3M8.5 19.5H6.2a1.7 1.7 0 0 1-1.7-1.7v-2.3"/>'
    ),
    "viewer_delete": (
        '<path d="M4.8 7.2h14.4M9.2 7.2V5.5h5.6v1.7"/>'
        '<path d="m6.5 7.5.8 11.1h9.4l.8-11.1M10 10.5v5.5M14 10.5v5.5"/>'
    ),
    "fav_cards": (
        '<rect x="4.2" y="7.2" width="12.8" height="12" rx="2"/>'
        '<circle cx="8.2" cy="11.2" r="1.2"/>'
        '<path d="M5.3 17.2l3-3a1.2 1.2 0 0 1 1.7 0l1.8 1.8 1.4-1.4a1.2 1.2 0 0 1 1.7 0l1.7 1.7"/>'
        '<path d="M7.8 4.4h9.4a2.4 2.4 0 0 1 2.4 2.4v9.4"/>'
    ),
    "multi_grid": (
        '<rect x="3.4" y="4.6" width="17.2" height="14.8" rx="2.4"/>'
        '<path d="M12 4.6v14.8"/><path d="M3.4 12h17.2"/>'
    ),
    "home_list": (
        '<circle cx="5.6" cy="7.4" r="0.9" fill="{color}" stroke="none"/>'
        '<circle cx="5.6" cy="12" r="0.9" fill="{color}" stroke="none"/>'
        '<circle cx="5.6" cy="16.6" r="0.9" fill="{color}" stroke="none"/>'
        '<path d="M9.2 7.4h9.2"/><path d="M9.2 12h9.2"/><path d="M9.2 16.6h9.2"/>'
    ),
    "home_menu": (
        '<path d="M5.8 7.6h12.4"/>'
        '<path d="M5.8 12h8.4"/>'
        '<path d="M5.8 16.4h12.4"/>'
    ),
    "viewer_more": (
        '<circle cx="5.2" cy="12" r="1" fill="{color}" stroke="none"/>'
        '<circle cx="12" cy="12" r="1" fill="{color}" stroke="none"/>'
        '<circle cx="18.8" cy="12" r="1" fill="{color}" stroke="none"/>'
    ),
    "swap_half": (
        '<path d="M5.2 9.2h13.6"/><path d="m16 6.2 2.8 3"/>'
        '<path d="M18.8 14.8H5.2"/><path d="m8 17.8-2.8-3"/>'
    ),
    "chevron_down": '<path d="m6 9 6 6 6-6"/>',
    "grid": (
        '<rect x="4" y="4" width="6" height="6" rx="1.2"/>'
        '<rect x="14" y="4" width="6" height="6" rx="1.2"/>'
        '<rect x="4" y="14" width="6" height="6" rx="1.2"/>'
        '<rect x="14" y="14" width="6" height="6" rx="1.2"/>'
    ),
    "info": (
        '<circle cx="12" cy="12" r="9"/>'
        '<path d="M12 11v5M12 8h.01"/>'
    ),
    "histogram": (
        '<path d="M4 20V12M9.5 20V7M15 20V4M20 20v-9"/>'
    ),
    "more": (
        '<circle cx="5" cy="12" r=".8"/><circle cx="12" cy="12" r=".8"/>'
        '<circle cx="19" cy="12" r=".8"/>'
    ),
    "close": '<path d="M6.5 6.5l11 11M17.5 6.5l-11 11"/>',
    "trash": (
        '<path d="M4 7h16"/>'
        '<path d="M9.5 7V5.4a1.6 1.6 0 0 1 1.6-1.6h1.8a1.6 1.6 0 0 1 1.6 1.6V7"/>'
        '<path d="M6.2 7l.8 12.1a1.8 1.8 0 0 0 1.8 1.7h6.4a1.8 1.8 0 0 0 1.8-1.7'
        'L17.8 7"/>'
        '<path d="M10.4 10.8v6.2M13.6 10.8v6.2"/>'
    ),
    "rect": '<rect x="4" y="5.6" width="16" height="12.8" rx="3"/>',
    "heart": (
        '<path d="M12 20.3 5.2 13.5a4.6 4.6 0 0 1 0-6.5 4.6 4.6 0 0 1 6.5 0l.3.3.3-.3'
        'a4.6 4.6 0 0 1 6.5 0 4.6 4.6 0 0 1 0 6.5Z"/>'
    ),
    "heart_filled": (
        '<path fill="{color}" stroke="none" d="M12 20.3 5.2 13.5a4.6 4.6 0 0 1 0-6.5'
        ' 4.6 4.6 0 0 1 6.5 0l.3.3.3-.3a4.6 4.6 0 0 1 6.5 0 4.6 4.6 0 0 1 0 6.5Z"/>'
    ),
    "star_filled": (
        '<path fill="{color}" stroke="none" d="m12 3.4 2.7 5.5 6.1.9-4.4 4.3'
        ' 1 6.1-5.4-2.9-5.4 2.9 1-6.1-4.4-4.3 6.1-.9Z"/>'
    ),
}

# Minimal two-peak logo: tall bluish peak on the left, smaller indigo one right.
LOGO_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 34 26">
  <defs>
    <linearGradient id="peak-left" x1="0.15" y1="0" x2="0.85" y2="1">
      <stop offset="0" stop-color="#8FC6FF"/>
      <stop offset="0.5" stop-color="#5A8BF2"/>
      <stop offset="1" stop-color="#3F53D4"/>
    </linearGradient>
    <linearGradient id="peak-right" x1="0" y1="0" x2="0.8" y2="1">
      <stop offset="0" stop-color="#7FB6FF"/>
      <stop offset="1" stop-color="#6257E8"/>
    </linearGradient>
  </defs>
  <path fill="url(#peak-left)" d="M1.5 24.2 10.5 6.5c0.5-0.95 1.7-0.95 2.2 0l9 17.7
        c0.24 0.47-0.08 1.0-0.6 1.0H2.1c-0.52 0-0.84-0.53-0.6-1.0Z"/>
  <path fill="url(#peak-right)" d="M19.8 24.2 25.4 13.2c0.5-0.95 1.7-0.95 2.2 0l5.6 11
        c0.24 0.47-0.08 1.0-0.6 1.0H20.4c-0.52 0-0.84-0.53-0.6-1.0Z"/>
</svg>"""

EMPTY_ARTWORK_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 180 146">
  <g transform="rotate(10 112 82)">
    <rect x="64" y="26" width="106" height="104" rx="16" fill="#242A39"/>
  </g>
  <g transform="rotate(-7 78 66)">
    <rect x="16" y="10" width="126" height="112" rx="18" fill="#3A4259"
          stroke="#4B5675" stroke-width="4"/>
    <circle cx="60" cy="44" r="8" fill="#4A5372"/>
    <circle cx="117" cy="36" r="11" fill="#4A5372"/>
    <path d="M24 106 57 68l24 20 20-26 33 44v6H24Z" fill="#343B51"/>
  </g>
</svg>"""

_ICON_SUPERSAMPLE = 3.0


def _render_svg(
    svg: str,
    width: float,
    height: float,
    scale: float = _ICON_SUPERSAMPLE,
    offset: tuple[float, float] = (0.0, 0.0),
) -> QPixmap:
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    pixmap = QPixmap(round(width * scale), round(height * scale))
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    if offset != (0.0, 0.0):
        painter.translate(offset[0], offset[1])
    renderer.render(painter)
    painter.end()
    pixmap.setDevicePixelRatio(scale)
    return pixmap


def _ink_offset(pixmap: QPixmap) -> tuple[float, float]:
    """Device-pixel shift that centres the drawn ink inside the pixmap.

    Stroke glyphs rarely fill their 24×24 viewBox symmetrically (the star,
    for one, ends well above the box's bottom edge). Measuring the ink and
    shifting the render keeps every icon optically centred in its button's
    hover highlight.
    """
    image = pixmap.toImage()
    stride = image.bytesPerLine()
    alpha = np.frombuffer(image.constBits(), dtype=np.uint8)
    alpha = alpha[: stride * image.height()].reshape(image.height(), stride)
    alpha = alpha[:, : image.width() * 4].reshape(image.height(), image.width(), 4)[:, :, 3]
    ys, xs = np.nonzero(alpha > 24)
    if xs.size == 0:
        return 0.0, 0.0
    dx = (image.width() - (xs.min() + xs.max() + 1)) / 2.0
    dy = (image.height() - (ys.min() + ys.max() + 1)) / 2.0
    return float(dx), float(dy)


def icon_pixmap(name: str, color: str, size: int = 18) -> QPixmap:
    """Render a stroke icon as a logical-`size` pixmap in the requested color."""
    body = _STROKE_ICONS[name].replace("{color}", color)
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
        f'stroke="{color}" stroke-width="1.7" stroke-linecap="round" '
        f'stroke-linejoin="round">{body}</svg>'
    )
    pixmap = _render_svg(svg, size, size)
    dx, dy = _ink_offset(pixmap)
    if abs(dx) >= 0.5 or abs(dy) >= 0.5:
        pixmap = _render_svg(svg, size, size, offset=(dx, dy))
    return pixmap


def icon(
    name: str, color: str, size: int = 18, disabled_color: str | None = None
) -> QIcon:
    result = QIcon(icon_pixmap(name, color, size))
    if disabled_color:
        result.addPixmap(
            icon_pixmap(name, disabled_color, size), QIcon.Mode.Disabled
        )
    return result


_BADGE_FONTS = ("Segoe UI Black", "Segoe UI", "Microsoft YaHei UI", "Arial")
_BADGE_TOP = QColor("#15234E")
_BADGE_BOTTOM = QColor("#070D22")
_BADGE_TEXT = QColor("#7FB2FF")


def badge_image(size: int) -> QImage:
    """Adobe-style square badge with an "Rs" letter mark."""
    image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

    inset = size * 0.08
    rect = QRectF(inset, inset, size - 2 * inset, size - 2 * inset)
    gradient = QLinearGradient(rect.topLeft(), rect.bottomLeft())
    gradient.setColorAt(0.0, _BADGE_TOP)
    gradient.setColorAt(1.0, _BADGE_BOTTOM)
    painter.setBrush(gradient)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawRoundedRect(rect, size * 0.16, size * 0.16)

    font = QFont()
    font.setFamilies(list(_BADGE_FONTS))
    font.setWeight(QFont.Weight.Black)
    font.setPixelSize(max(1, round(size * 0.525)))
    font.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 100)
    painter.setFont(font)
    painter.setPen(_BADGE_TEXT)
    # Nudge the mark up slightly: the line box reserves descender space, so a
    # pure geometric centre leaves the two-letter mark sitting low.
    lift = size * 0.028
    painter.drawText(
        QRectF(inset - size * 0.01, inset - lift, size - 2 * inset, size - 2 * inset),
        Qt.AlignmentFlag.AlignCenter,
        "Rs",
    )
    painter.end()
    return image


def logo_pixmap(size: int = 22) -> QPixmap:
    """The in-app brand badge, supersampled for crisp header rendering."""
    pixmap = QPixmap.fromImage(badge_image(size * 4))
    pixmap.setDevicePixelRatio(4.0)
    return pixmap


def _asset_path(name: str) -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / "assets" / name


def empty_artwork_pixmap(width: int = 240, height: int = 196) -> QPixmap:
    """Load the empty-state illustration at its native resolution.

    Callers paint it with smooth scaling so edges stay clean on any display
    scale. The bundled artwork already has the canvas colour behind the
    shadow, so it sits on the empty canvas without a visible rectangle.
    """
    source = QPixmap(str(_asset_path("empty_artwork.png")))
    if source.isNull():
        return _render_svg(EMPTY_ARTWORK_SVG, width, height)
    return source
