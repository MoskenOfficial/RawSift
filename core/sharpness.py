"""Read-only sharpness scoring (Laplacian variance) for photo originals.

Only camera/phone originals are scored: JPEG, HEIC/HEIF, DNG and other
camera RAW formats. Screenshots and generic raster formats are skipped
silently. RAW/DNG files never decode the full frame here; the existing
embedded JPEG preview is reused instead.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import threading

import numpy as np
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QImage, QImageReader

from models.image_data import (
    HEIF_EXTENSIONS,
    PHOTO_EXTENSIONS,
    RAW_EXTENSIONS,
)

DEFAULT_SHARPNESS_THRESHOLD = 80.0
SHARPNESS_METHOD_NOTE = "基于拉普拉斯方差，仅供参考"


@dataclass(frozen=True)
class SharpnessResult:
    """A Laplacian-variance sharpness score and where it was measured."""

    score: float
    source: str  # "embedded_preview" for RAW/DNG, "image" for JPEG/HEIC

    @property
    def is_raw_preview(self) -> bool:
        return self.source == "embedded_preview"


def is_sharpness_photo(path: str | Path) -> bool:
    """Only photo originals are scored; screenshots/raster formats skip."""
    return Path(path).suffix.lower() in PHOTO_EXTENSIONS


def _laplacian_variance(gray: np.ndarray) -> float:
    if gray.shape[0] < 3 or gray.shape[1] < 3:
        return 0.0
    laplacian = (
        gray[:-2, 1:-1]
        + gray[2:, 1:-1]
        + gray[1:-1, :-2]
        + gray[1:-1, 2:]
        - 4.0 * gray[1:-1, 1:-1]
    )
    return float(laplacian.var())


def laplacian_sharpness(image: QImage) -> float:
    """Sharpness score: max of global and central-50% Laplacian variance.

    Taking the higher of the two makes shallow-depth-of-field portraits
    less likely to be flagged: a soft background lowers the global variance
    while the in-focus central subject keeps the central score high.
    """
    if image is None or image.isNull():
        return 0.0
    if image.width() < 3 or image.height() < 3:
        return 0.0
    gray = image.convertToFormat(QImage.Format.Format_Grayscale8)
    width, height = gray.width(), gray.height()
    rows = np.frombuffer(bytes(gray.constBits()), dtype=np.uint8).reshape(
        height, gray.bytesPerLine()
    )
    values = rows[:, :width].astype(np.float32)
    global_score = _laplacian_variance(values)
    center_w = max(3, width // 2)
    center_h = max(3, height // 2)
    left = max(0, (width - center_w) // 2)
    top = max(0, (height - center_h) // 2)
    center = values[top : top + center_h, left : left + center_w]
    center_score = _laplacian_variance(center)
    return max(global_score, center_score)


def _path_key(path: Path) -> str:
    try:
        return str(path.resolve()).casefold()
    except OSError:
        return str(path).casefold()


def _fingerprint(path: Path) -> tuple[int, int] | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    return (int(stat.st_mtime_ns), int(stat.st_size))


_CACHE_LOCK = threading.Lock()
_CACHE: dict[str, tuple[tuple[int, int], SharpnessResult | None]] = {}
_CACHE_LIMIT = 4096


def _store(path: Path, result: SharpnessResult | None) -> None:
    fingerprint = _fingerprint(path)
    if fingerprint is None:
        return
    key = _path_key(path)
    with _CACHE_LOCK:
        _CACHE.pop(key, None)
        _CACHE[key] = (fingerprint, result)
        while len(_CACHE) > _CACHE_LIMIT:
            _CACHE.pop(next(iter(_CACHE)))


def cached_sharpness(
    path: str | Path,
) -> tuple[bool, SharpnessResult | None]:
    """Return (known, result); known is False when not scored/cached yet."""
    p = Path(path)
    fingerprint = _fingerprint(p)
    if fingerprint is None:
        return False, None
    with _CACHE_LOCK:
        entry = _CACHE.get(_path_key(p))
    if entry is not None and entry[0] == fingerprint:
        return True, entry[1]
    return False, None


def analyze_photo_image(
    path: str | Path, image: QImage | None
) -> SharpnessResult | None:
    """Score an already-decoded small image (thumbnail/embedded preview)."""
    p = Path(path)
    if not is_sharpness_photo(p) or image is None or image.isNull():
        return None
    source = (
        "embedded_preview"
        if p.suffix.lower() in RAW_EXTENSIONS
        else "image"
    )
    result = SharpnessResult(laplacian_sharpness(image), source)
    _store(p, result)
    return result


def _decode_small_photo(path: Path) -> QImage | None:
    target = QSize(240, 240)
    suffix = path.suffix.lower()
    if suffix in HEIF_EXTENSIONS:
        try:
            from core.image_loader import decode_heif_image

            return decode_heif_image(path, target)
        except Exception:
            return None
    try:
        reader = QImageReader(str(path))
        reader.setAutoTransform(True)
        source_size = reader.size()
        if source_size.isValid() and source_size.width() > 0:
            reader.setScaledSize(
                source_size.scaled(
                    target, Qt.AspectRatioMode.KeepAspectRatio
                )
            )
        image = reader.read()
    except Exception:
        return None
    if image is None or image.isNull():
        return None
    if max(image.width(), image.height()) > 240:
        image = image.scaled(
            target,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
    return image


def score_photo(path: str | Path) -> SharpnessResult | None:
    """Score a photo original, reusing the score cache when available.

    RAW/DNG files reuse the existing embedded preview extraction path; no
    full-resolution decode is started here. Failures return None silently.
    """
    p = Path(path)
    if not is_sharpness_photo(p):
        return None
    known, cached = cached_sharpness(p)
    if known:
        return cached
    if p.suffix.lower() in RAW_EXTENSIONS:
        try:
            from core.image_loader import extract_embedded_preview

            image = extract_embedded_preview(p, min_long_edge=1)
        except Exception:
            image = None
        if image is not None and not image.isNull() and max(
            image.width(), image.height()
        ) > 240:
            # Match the 240 px thumbnail scale used by the gallery worker so
            # the score is identical whichever path computes it first.
            image = image.scaled(
                QSize(240, 240),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        source = "embedded_preview"
    else:
        image = _decode_small_photo(p)
        source = "image"
    if image is None or image.isNull():
        _store(p, None)
        return None
    result = SharpnessResult(laplacian_sharpness(image), source)
    _store(p, result)
    return result
