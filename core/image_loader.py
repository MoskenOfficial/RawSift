"""Format dispatch, JPEG pairing, and raster loading for the viewer."""

from dataclasses import replace
from pathlib import Path
import threading

import numpy as np
import rawpy
from PySide6.QtCore import QBuffer, QIODevice, QSize
from PySide6.QtGui import QImage, QImageIOHandler, QImageReader

from core.raw_decoder import decode_raw_with_metadata, read_raw_metadata
from models.image_data import (
    ImageMetadata,
    LoadedImage,
    HEIF_EXTENSIONS,
    JPEG_EXTENSIONS,
    RASTER_EXTENSIONS,
    RAW_EXTENSIONS,
    RAW_EXTENSION_PRIORITY,
    SUPPORTED_EXTENSIONS,
)

_HEIF_LOCK = threading.Lock()
_HEIF_REGISTERED = False


def _ensure_heif_registered() -> bool:
    global _HEIF_REGISTERED
    if _HEIF_REGISTERED:
        return True
    with _HEIF_LOCK:
        if _HEIF_REGISTERED:
            return True
        try:
            import pillow_heif

            pillow_heif.register_heif_opener()
            _HEIF_REGISTERED = True
        except Exception:
            return False
    return True


def decode_heif_image(
    path: str | Path, max_size: QSize | None = None
) -> QImage | None:
    """Decode a HEIC/HEIF image through pillow-heif (LibHEIF).

    Returns a QImage with EXIF orientation applied; ``max_size`` bounds the
    longest side for previews/thumbnails. Failures return None.
    """
    if not _ensure_heif_registered():
        return None
    try:
        from PIL import Image, ImageOps

        with Image.open(str(path)) as source:
            image = ImageOps.exif_transpose(source)
            if (
                max_size is not None
                and max_size.width() > 0
                and max_size.height() > 0
            ):
                image.thumbnail(
                    (max_size.width(), max_size.height()),
                    Image.Resampling.LANCZOS,
                )
            if image.mode != "RGB":
                image = image.convert("RGB")
            data = image.tobytes("raw", "RGB")
            return QImage(
                data,
                image.width,
                image.height,
                image.width * 3,
                QImage.Format.Format_RGB888,
            ).copy()
    except Exception:
        return None


def is_supported_image(path: str | Path) -> bool:
    """Return whether the path has one of the currently supported formats."""
    return Path(path).suffix.lower() in SUPPORTED_EXTENSIONS


def find_paired_file(path: str | Path) -> Path | None:
    """Find a same-directory, same-basename RAW/JPEG counterpart."""
    source = Path(path)
    if source.suffix.lower() not in RAW_EXTENSIONS + JPEG_EXTENSIONS:
        return None
    try:
        siblings = [item for item in source.parent.iterdir() if item.is_file()]
    except OSError:
        return None
    stem = source.stem.casefold()
    matches = [item for item in siblings if item.stem.casefold() == stem]

    if source.suffix.lower() in RAW_EXTENSIONS:
        for extension in (".jpg", ".jpeg"):
            for item in matches:
                if item.suffix.lower() == extension:
                    return item
        return None

    raw_rank = {extension: index for index, extension in enumerate(RAW_EXTENSION_PRIORITY)}
    candidates = [item for item in matches if item.suffix.lower() in RAW_EXTENSIONS]
    candidates.sort(key=lambda item: (raw_rank[item.suffix.lower()], item.name.casefold()))
    return candidates[0] if candidates else None


def _read_raster(path: Path) -> tuple[QImage, ImageMetadata]:
    suffix = path.suffix.lower()
    labels = {
        ".jpg": "JPEG",
        ".jpeg": "JPEG",
        ".heic": "HEIC",
        ".heif": "HEIF",
        ".png": "PNG",
        ".bmp": "BMP",
        ".webp": "WebP",
        ".gif": "GIF",
        ".tif": "TIFF",
        ".tiff": "TIFF",
    }
    if suffix in HEIF_EXTENSIONS:
        image = decode_heif_image(path)
        if image is None or image.isNull():
            raise ValueError(f"无法读取 HEIC/HEIF 图片：{path}")
    else:
        reader = QImageReader(str(path))
        reader.setAutoTransform(True)
        image = reader.read()
        if image.isNull():
            raise ValueError(f"无法读取图片：{reader.errorString() or path}")

    width, height = image.width(), image.height()
    metadata = ImageMetadata(
        camera_model=None,
        file_format=labels.get(suffix, suffix.lstrip(".").upper()),
        output_profile="图像内嵌色彩",
        width=width,
        height=height,
    )
    return image, metadata


def read_raster_preview(path: str | Path, max_size: QSize) -> QImage | None:
    """Decode a screen-sized raster preview only when the codec scales natively.

    Qt may otherwise decode the whole JPEG and resize afterward. In that case
    this skips the preview pass and lets the normal full-resolution read run.
    """
    source = Path(path)
    if source.suffix.lower() in HEIF_EXTENSIONS:
        if max_size.isEmpty():
            return None
        return decode_heif_image(source, max_size)
    reader = QImageReader(str(source))
    reader.setAutoTransform(True)
    if not reader.supportsOption(QImageIOHandler.ImageOption.ScaledSize):
        return None

    source_size = reader.size()
    if source_size.isEmpty() or max_size.isEmpty():
        return None
    longest_source = max(source_size.width(), source_size.height())
    longest_target = max_size.width()
    if longest_source <= longest_target:
        return None

    factor = longest_target / longest_source
    target_size = QSize(
        max(1, round(source_size.width() * factor)),
        max(1, round(source_size.height() * factor)),
    )
    reader.setScaledSize(target_size)
    preview = reader.read()
    return None if preview.isNull() else preview


def extract_embedded_preview(
    path: str | Path, *, min_long_edge: int = 800
) -> QImage | None:
    """Return the camera JPEG embedded in a RAW file, ready to display.

    The preview lets the viewer paint the frame while LibRaw demosaics the
    full-resolution image. Any failure simply means "no preview available";
    the regular decode still runs.
    """
    source = Path(path)
    if source.suffix.lower() not in RAW_EXTENSIONS or not source.is_file():
        return None
    try:
        with rawpy.imread(str(source)) as raw:
            thumb = raw.extract_thumb()
    except Exception:
        return None

    try:
        if thumb.format == rawpy.ThumbFormat.JPEG:
            buffer = QBuffer()
            buffer.setData(bytes(thumb.data))
            buffer.open(QIODevice.OpenModeFlag.ReadOnly)
            reader = QImageReader(buffer, b"JPG")
            reader.setAutoTransform(True)
            image = reader.read()
            buffer.close()
        else:
            bitmap = np.ascontiguousarray(thumb.data)
            if bitmap.ndim != 3 or bitmap.shape[2] != 3:
                return None
            height, width, _ = bitmap.shape
            image = QImage(
                bitmap.data,
                width,
                height,
                int(bitmap.strides[0]),
                QImage.Format.Format_RGB888,
            ).copy()
    except Exception:
        return None
    if image is None or image.isNull():
        return None
    # Tiny thumbnails would only paint a blurry stand-in; wait for the decode.
    # Sharpness scoring opts into smaller previews via min_long_edge=1.
    if max(image.width(), image.height()) < min_long_edge:
        return None
    return image


def read_raw_half_preview(path: str | Path) -> QImage | None:
    """Render a half-size RAW image through the same colour pipeline.

    Feeds the floating decode card's miniature scan animation with real RAW
    pixels (camera white balance, sRGB, auto brightness matching the full
    decode). LibRaw's ``half_size`` path skips the expensive demosaic.
    """
    source = Path(path)
    if source.suffix.lower() not in RAW_EXTENSIONS or not source.is_file():
        return None
    try:
        with rawpy.imread(str(source)) as raw:
            rgb = raw.postprocess(
                rawpy.Params(
                    demosaic_algorithm=None,
                    half_size=True,
                    use_camera_wb=True,
                    use_auto_wb=False,
                    output_color=rawpy.ColorSpace.sRGB,
                    output_bps=8,
                    no_auto_bright=False,
                )
            )
    except Exception:
        return None
    if rgb.ndim != 3 or rgb.shape[2] != 3:
        return None
    height, width, _ = rgb.shape
    return QImage(
        rgb.data,
        width,
        height,
        int(rgb.strides[0]),
        QImage.Format.Format_RGB888,
    ).copy()


def load_image(
    path: str | Path,
    *,
    output_bps: int = 8,
    read_paired_metadata: bool = True,
) -> LoadedImage:
    """Load one supported image into an RGB NumPy array and detect its pair."""
    source = Path(path).expanduser()
    if not source.is_file():
        raise FileNotFoundError(f"找不到文件：{source}")
    if not is_supported_image(source):
        raise ValueError(f"不支持的图片格式：{source.suffix or source.name}")

    raster_image = None
    if source.suffix.lower() in RAW_EXTENSIONS:
        rgb, metadata = decode_raw_with_metadata(source, output_bps=output_bps)
    elif source.suffix.lower() in RASTER_EXTENSIONS:
        raster_image, metadata = _read_raster(source)
        rgb = None
    else:
        raise ValueError(f"不支持的图片格式：{source.suffix}")

    paired = find_paired_file(source)
    if (
        read_paired_metadata
        and source.suffix.lower() in RASTER_EXTENSIONS
        and paired is not None
        and paired.suffix.lower() in RAW_EXTENSIONS
    ):
        # A camera JPEG usually has no usable EXIF here; the RAW twin carries
        # camera, lens, and exposure values that keep the info bar complete.
        try:
            raw_metadata = read_raw_metadata(paired)
        except Exception:
            raw_metadata = None
        if raw_metadata is not None:
            metadata = replace(
                metadata,
                camera_model=raw_metadata.camera_model,
                iso=raw_metadata.iso,
                shutter_seconds=raw_metadata.shutter_seconds,
                aperture=raw_metadata.aperture,
                focal_length_mm=raw_metadata.focal_length_mm,
                lens=raw_metadata.lens,
            )
    return LoadedImage(source.resolve(), rgb, metadata, paired, raster_image)
