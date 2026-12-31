"""Shared image formats and data passed between loaders, workers, and UI."""

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PySide6.QtGui import QImage

RAW_EXTENSIONS = (
    ".raf",
    ".dng",
    ".cr2",
    ".cr3",
    ".nef",
    ".arw",
    ".rw2",
)
JPEG_EXTENSIONS = (".jpg", ".jpeg")
HEIF_EXTENSIONS = (".heic", ".heif")
RASTER_EXTENSIONS = (
    JPEG_EXTENSIONS
    + HEIF_EXTENSIONS
    + (".png", ".tif", ".tiff", ".bmp", ".webp", ".gif")
)
SUPPORTED_EXTENSIONS = RAW_EXTENSIONS + RASTER_EXTENSIONS
# Formats that are camera/phone originals eligible for sharpness scoring.
PHOTO_EXTENSIONS = RAW_EXTENSIONS + JPEG_EXTENSIONS + HEIF_EXTENSIONS

# The order is only used if multiple RAW siblings share one basename.
RAW_EXTENSION_PRIORITY = RAW_EXTENSIONS


@dataclass(frozen=True)
class ImageMetadata:
    """Metadata shared by RAW and ordinary raster image sources."""

    camera_model: str | None
    file_format: str
    output_profile: str
    width: int
    height: int
    iso: float | None = None
    shutter_seconds: float | None = None
    aperture: float | None = None
    focal_length_mm: float | None = None
    lens: str | None = None


@dataclass(frozen=True)
class LoadedImage:
    """Decoded pixels with source metadata and an optional paired file."""

    path: Path
    rgb: np.ndarray | None
    metadata: ImageMetadata
    paired_path: Path | None
    raster_image: QImage | None = None

    @property
    def is_raw(self) -> bool:
        return self.path.suffix.lower() in RAW_EXTENSIONS
