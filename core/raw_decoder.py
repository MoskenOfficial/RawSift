"""RAF decoding through rawpy (LibRaw), independent from the GUI layer."""

from pathlib import Path

import numpy as np
import rawpy

from models.image_data import ImageMetadata, RAW_EXTENSIONS


class RafDecodeError(RuntimeError):
    """Raised when a RAF file cannot be decoded into an RGB image."""


# Keep the old public name for callers that still use the RAF-specific API.
RafMetadata = ImageMetadata


def _read_raf_header(path: Path) -> tuple[str | None, str]:
    """Read RAF identification and camera model without reading its preview."""
    with path.open("rb") as raf_file:
        header = raf_file.read(60)
    if len(header) < 60 or header[:16] != b"FUJIFILMCCD-RAW ":
        return None, "RAF RAW"
    model = header[28:60].split(b"\0", maxsplit=1)[0]
    camera_model = model.decode("ascii", errors="replace").strip() or None
    return camera_model, "Fujifilm RAF RAW"


def _optional_float(value: object) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if np.isfinite(result) and result > 0 else None


def _decode_raf(
    path: str | Path, *, output_bps: int
) -> tuple[np.ndarray, RafMetadata]:
    source = Path(path)
    if source.suffix.lower() != ".raf":
        raise ValueError(f"Expected a .RAF file, got: {source}")
    if output_bps not in (8, 16):
        raise ValueError("output_bps must be either 8 or 16")
    if not source.is_file():
        raise FileNotFoundError(f"RAF file not found: {source}")

    try:
        camera_model, file_format = _read_raf_header(source)
        with rawpy.imread(str(source)) as raw:
            sizes = raw.sizes
            other = raw.other
            lens_data = raw.lens
            lens_make = (getattr(lens_data, "make", "") or "").strip()
            lens_model = (getattr(lens_data, "model", "") or "").strip()
            if lens_make and lens_model.lower().startswith(lens_make.lower()):
                lens = lens_model
            else:
                lens = " ".join(
                    part for part in (lens_make, lens_model) if part
                ) or None
            params = rawpy.Params(
                # PPG demosaics X-Trans roughly 25-30 % faster than LibRaw's
                # default quality while the output stays visually identical.
                demosaic_algorithm=rawpy.DemosaicAlgorithm.PPG,
                half_size=False,
                use_camera_wb=True,
                use_auto_wb=False,
                output_color=rawpy.ColorSpace.sRGB,
                output_bps=output_bps,
                # LibRaw's auto-bright histogram scaling is required for
                # normal camera-like exposure; disabling it left some RAF
                # files much darker than the camera JPEG / Windows viewer.
                no_auto_bright=False,
            )
            metadata = RafMetadata(
                camera_model=camera_model,
                file_format=file_format,
                output_profile=rawpy.ColorSpace.sRGB.name,
                width=int(sizes.width),
                height=int(sizes.height),
                iso=_optional_float(other.iso_speed),
                shutter_seconds=_optional_float(other.shutter_speed),
                aperture=_optional_float(other.aperture),
                focal_length_mm=_optional_float(other.focal_length),
                lens=lens,
            )
            rgb = raw.postprocess(params=params)
    except (OSError, rawpy.LibRawError, ValueError) as exc:
        raise RafDecodeError(f"Could not decode RAF file '{source}': {exc}") from exc

    if rgb.ndim != 3 or rgb.shape[2] != 3:
        raise RafDecodeError(f"Expected a 3-channel RGB image; got shape {rgb.shape}")
    return rgb, metadata


def decode_raf(path: str | Path, *, output_bps: int = 16) -> np.ndarray:
    """Decode a full-resolution RAF to an in-memory RGB NumPy array."""
    rgb, _ = _decode_raf(path, output_bps=output_bps)
    return rgb


def decode_raf_with_metadata(
    path: str | Path, *, output_bps: int = 8
) -> tuple[np.ndarray, RafMetadata]:
    """Decode a RAF and return its RGB array plus detected camera metadata.

    Eight-bit output is suitable for direct screen display. Use 16 bits when
    retaining additional channel precision is more important than memory use.
    """
    return _decode_raf(path, output_bps=output_bps)


def _decode_other_raw(
    path: str | Path, *, output_bps: int
) -> tuple[np.ndarray, ImageMetadata]:
    """Decode non-Fujifilm RAW formats through rawpy/LibRaw defaults."""
    source = Path(path)
    extension = source.suffix.lower()
    if extension not in RAW_EXTENSIONS or extension == ".raf":
        raise ValueError(f"Expected a supported non-RAF RAW file, got: {source}")
    if output_bps not in (8, 16):
        raise ValueError("output_bps must be either 8 or 16")
    if not source.is_file():
        raise FileNotFoundError(f"RAW file not found: {source}")

    try:
        with rawpy.imread(str(source)) as raw:
            sizes = raw.sizes
            other = raw.other
            lens_data = raw.lens
            make = (getattr(lens_data, "make", "") or "").strip()
            model = (getattr(lens_data, "model", "") or "").strip()
            lens = model if model.lower().startswith(make.lower()) and make else " ".join(
                part for part in (make, model) if part
            ) or None
            params = rawpy.Params(
                demosaic_algorithm=None,
                half_size=False,
                use_camera_wb=True,
                use_auto_wb=False,
                output_color=rawpy.ColorSpace.sRGB,
                output_bps=output_bps,
                no_auto_bright=False,
            )
            rgb = raw.postprocess(params=params)
            metadata = ImageMetadata(
                # rawpy's public metadata struct does not expose a camera name.
                camera_model=None,
                file_format=f"{extension[1:].upper()} RAW",
                output_profile=rawpy.ColorSpace.sRGB.name,
                width=int(sizes.width),
                height=int(sizes.height),
                iso=_optional_float(other.iso_speed),
                shutter_seconds=_optional_float(other.shutter_speed),
                aperture=_optional_float(other.aperture),
                focal_length_mm=_optional_float(other.focal_length),
                lens=lens,
            )
    except (OSError, rawpy.LibRawError, ValueError) as exc:
        raise RafDecodeError(f"Could not decode RAW file '{source}': {exc}") from exc

    if rgb.ndim != 3 or rgb.shape[2] != 3:
        raise RafDecodeError(f"Expected a 3-channel RGB image; got shape {rgb.shape}")
    return rgb, metadata


def decode_raw_with_metadata(
    path: str | Path, *, output_bps: int = 8
) -> tuple[np.ndarray, ImageMetadata]:
    """Decode a supported camera RAW into RGB, retaining the Fuji RAF path."""
    source = Path(path)
    if source.suffix.lower() == ".raf":
        return decode_raf_with_metadata(source, output_bps=output_bps)
    return _decode_other_raw(source, output_bps=output_bps)


def read_raw_metadata(path: str | Path) -> ImageMetadata:
    """Read RAW camera/exposure metadata without demosaicing the image."""
    source = Path(path)
    extension = source.suffix.lower()
    if extension not in RAW_EXTENSIONS:
        raise ValueError(f"Expected a supported RAW file, got: {source}")
    if not source.is_file():
        raise FileNotFoundError(f"RAW file not found: {source}")

    camera_model = None
    if extension == ".raf":
        camera_model, file_format = _read_raf_header(source)
    else:
        file_format = f"{extension[1:].upper()} RAW"

    try:
        with rawpy.imread(str(source)) as raw:
            sizes = raw.sizes
            other = raw.other
            lens_data = raw.lens
            make = (getattr(lens_data, "make", "") or "").strip()
            model = (getattr(lens_data, "model", "") or "").strip()
            if make and model.lower().startswith(make.lower()):
                lens = model
            else:
                lens = " ".join(
                    part for part in (make, model) if part
                ) or None
            return ImageMetadata(
                camera_model=camera_model,
                file_format=file_format,
                output_profile=rawpy.ColorSpace.sRGB.name,
                width=int(sizes.width),
                height=int(sizes.height),
                iso=_optional_float(other.iso_speed),
                shutter_seconds=_optional_float(other.shutter_speed),
                aperture=_optional_float(other.aperture),
                focal_length_mm=_optional_float(other.focal_length),
                lens=lens,
            )
    except (OSError, rawpy.LibRawError, ValueError) as exc:
        raise RafDecodeError(
            f"Could not read RAW metadata '{source}': {exc}"
        ) from exc
