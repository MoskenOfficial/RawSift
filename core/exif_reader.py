"""Lightweight EXIF summary reader for RAW/JPEG pair comparison hints.

Only a small prefix of each file is read and parsed into a handful of
exposure / white-balance tags; no pixel data is decoded.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
import math
import struct

from models.image_data import HEIF_EXTENSIONS

_PREFIX_BYTES = 128 * 1024

_TAG_MAKE = 0x010F
_TAG_MODEL = 0x0110
_TAG_EXPOSURE_TIME = 0x829A
_TAG_F_NUMBER = 0x829D
_TAG_ISO = 0x8827
_TAG_FOCAL_LENGTH = 0x920A
_TAG_EXPOSURE_BIAS = 0x9204
_TAG_LIGHT_SOURCE = 0x9208
_TAG_LENS_MODEL = 0xA434
_TAG_WHITE_BALANCE = 0xA403
_TAG_EXIF_IFD = 0x8769
_TAG_DATETIME = 0x0132
_TAG_DATETIME_ORIGINAL = 0x9003
_TAG_DATETIME_DIGITIZED = 0x9004
_TAG_OFFSET_TIME = 0x9010
_TAG_OFFSET_TIME_ORIGINAL = 0x9011
_TAG_OFFSET_TIME_DIGITIZED = 0x9012
_TAG_SUBSEC_TIME = 0x9290
_TAG_SUBSEC_TIME_ORIGINAL = 0x9291
_TAG_SUBSEC_TIME_DIGITIZED = 0x9292


@dataclass(frozen=True)
class ExifSummary:
    exposure_time: float | None = None
    f_number: float | None = None
    iso: float | None = None
    exposure_bias: float | None = None
    white_balance: int | None = None
    light_source: int | None = None
    capture_time: float | None = None
    camera_model: str | None = None
    lens: str | None = None
    focal_length_mm: float | None = None


_LIGHT_SOURCES = {
    0: "未知",
    1: "日光",
    2: "荧光灯",
    3: "钨丝灯",
    4: "闪光灯",
    9: "晴天",
    10: "阴天",
    11: "阴影",
    12: "日光荧光灯",
    13: "昼白荧光灯",
    14: "冷白荧光灯",
    15: "白荧光灯",
    17: "标准光A",
    18: "标准光B",
    19: "标准光C",
    20: "D55",
    21: "D65",
    22: "D75",
    23: "D50",
    24: "地平线",
    255: "其他",
}


def _parse_tiff(tiff: bytes) -> dict[int, object]:
    if len(tiff) < 8:
        return {}
    order = ">" if tiff[:2] == b"MM" else "<"
    try:
        magic, ifd0 = struct.unpack(order + "HI", tiff[2:8])
    except struct.error:
        return {}
    if magic != 42:
        return {}
    out: dict[int, object] = {}
    sizes = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 7: 1, 9: 4, 10: 8}

    def read_ifd(offset: int) -> None:
        if offset <= 0 or offset + 2 > len(tiff):
            return
        count = struct.unpack(order + "H", tiff[offset : offset + 2])[0]
        for index in range(min(count, 512)):
            base = offset + 2 + index * 12
            if base + 12 > len(tiff):
                break
            tag, typ, cnt, val = struct.unpack(order + "HHI4s", tiff[base : base + 12])
            size = sizes.get(typ, 1) * cnt
            if size <= 0 or size > 65535:
                continue
            if size > 4:
                sub_offset = struct.unpack(order + "I", val)[0]
                raw = tiff[sub_offset : sub_offset + size]
            else:
                raw = val[:size]
            try:
                if typ == 2:
                    value: object = (
                        raw.split(b"\x00", 1)[0].decode("utf-8", "replace")
                    )
                elif typ == 3:
                    nums = struct.unpack(order + "H" * cnt, raw)
                    value = nums[0] if cnt == 1 else list(nums)
                elif typ == 4:
                    nums = struct.unpack(order + "I" * cnt, raw)
                    value = nums[0] if cnt == 1 else list(nums)
                elif typ in (5, 10):
                    fmt = order + ("II" if typ == 5 else "ii") * cnt
                    nums = struct.unpack(fmt, raw)
                    vals = [
                        nums[i] / nums[i + 1] if nums[i + 1] else 0.0
                        for i in range(0, len(nums), 2)
                    ]
                    value = vals[0] if cnt == 1 else vals
                else:
                    continue
            except (struct.error, ZeroDivisionError):
                continue
            if tag == _TAG_EXIF_IFD:
                if isinstance(value, int):
                    read_ifd(value)
            else:
                out[tag] = value

    read_ifd(ifd0)
    return out


def _jpeg_exif_from_bytes(data: bytes) -> bytes | None:
    if data[:2] != b"\xff\xd8":
        return None
    i = 2
    size = len(data)
    while i + 4 <= size:
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker == 0xFF:
            i += 1
            continue
        if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        if marker == 0xDA:
            break
        length = struct.unpack(">H", data[i + 2 : i + 4])[0]
        if length < 2:
            break
        segment = data[i + 4 : i + 2 + length]
        if marker == 0xE1 and segment.startswith(b"Exif\x00\x00"):
            return segment[6:]
        i += 2 + length
    return None


def _exif_block(path: Path) -> bytes | None:
    if path.suffix.lower() in HEIF_EXTENSIONS:
        try:
            import pillow_heif

            handle = pillow_heif.open_heif(str(path))
            raw = handle.info.get("exif") or b""
        except Exception:
            return None
        if not isinstance(raw, (bytes, bytearray)):
            return None
        raw = bytes(raw)
        if raw.startswith(b"Exif\x00\x00"):
            raw = raw[6:]
        else:
            index = raw.find(b"Exif\x00\x00")
            if index >= 0:
                raw = raw[index + 6 :]
        if raw[:4] in (b"II*\x00", b"MM\x00*"):
            return raw
        return None
    try:
        with open(path, "rb") as handle:
            head = handle.read(96)
            if len(head) >= 92 and head[:15] == b"FUJIFILMCCD-RAW":
                jpeg_offset, jpeg_length = struct.unpack(">II", head[84:92])
                handle.seek(jpeg_offset)
                jpeg = handle.read(min(jpeg_length, _PREFIX_BYTES))
                return _jpeg_exif_from_bytes(jpeg)
            handle.seek(0)
            data = handle.read(_PREFIX_BYTES)
    except OSError:
        return None
    if data[:2] == b"\xff\xd8":
        block = _jpeg_exif_from_bytes(data)
        if block is not None:
            return block
    if data[:4] in (b"II*\x00", b"MM\x00*"):
        return data
    # Other containers (CR3, RW2, ...): look for an embedded Exif header.
    index = data.find(b"Exif\x00\x00")
    if index >= 0:
        return data[index + 6 :]
    return None


def read_exif_summary(path: str | Path) -> ExifSummary | None:
    """Read exposure and white-balance tags from a RAW/JPEG file's EXIF."""
    block = _exif_block(Path(path))
    if not block:
        return None
    tags = _parse_tiff(block)
    if not tags:
        return None

    def as_float(tag: int) -> float | None:
        value = tags.get(tag)
        if isinstance(value, (int, float)):
            return float(value)
        if isinstance(value, (list, tuple)) and value and isinstance(value[0], (int, float)):
            return float(value[0])
        return None

    def as_int(tag: int) -> int | None:
        value = as_float(tag)
        return None if value is None else int(round(value))

    def as_text(tag: int) -> str | None:
        value = tags.get(tag)
        if not isinstance(value, str):
            return None
        text = value.strip().strip("\x00").strip()
        return text or None

    make = as_text(_TAG_MAKE)
    model = as_text(_TAG_MODEL)
    camera_model = model
    if make and model:
        if not model.casefold().startswith(make.casefold()):
            camera_model = f"{make} {model}"
    elif make:
        camera_model = make
    capture_time = _parse_capture_time(tags)
    return ExifSummary(
        exposure_time=as_float(_TAG_EXPOSURE_TIME),
        f_number=as_float(_TAG_F_NUMBER),
        iso=as_float(_TAG_ISO),
        exposure_bias=as_float(_TAG_EXPOSURE_BIAS),
        white_balance=as_int(_TAG_WHITE_BALANCE),
        light_source=as_int(_TAG_LIGHT_SOURCE),
        capture_time=capture_time,
        camera_model=camera_model,
        lens=as_text(_TAG_LENS_MODEL),
        focal_length_mm=as_float(_TAG_FOCAL_LENGTH),
    )


def _parse_capture_time(tags: dict[int, object]) -> float | None:
    """Epoch seconds from DateTimeOriginal (+ sub-second and offset if present)."""
    raw = (
        tags.get(_TAG_DATETIME_ORIGINAL)
        or tags.get(_TAG_DATETIME_DIGITIZED)
        or tags.get(_TAG_DATETIME)
    )
    if not isinstance(raw, str):
        return None
    text = raw.strip().strip("\x00")
    try:
        moment = datetime.strptime(text, "%Y:%m:%d %H:%M:%S")
    except ValueError:
        return None
    offset = (
        tags.get(_TAG_OFFSET_TIME_ORIGINAL)
        or tags.get(_TAG_OFFSET_TIME_DIGITIZED)
        or tags.get(_TAG_OFFSET_TIME)
    )
    if isinstance(offset, str):
        zone = offset.strip()
        try:
            sign = -1 if zone.startswith("-") else 1
            hours, minutes = zone.lstrip("+-").split(":")[:2]
            moment = moment.replace(
                tzinfo=timezone(sign * timedelta(hours=int(hours), minutes=int(minutes)))
            )
        except (ValueError, IndexError):
            pass
    epoch = moment.timestamp()
    subsec = (
        tags.get(_TAG_SUBSEC_TIME_ORIGINAL)
        or tags.get(_TAG_SUBSEC_TIME_DIGITIZED)
        or tags.get(_TAG_SUBSEC_TIME)
    )
    if isinstance(subsec, str):
        digits = "".join(ch for ch in subsec.strip() if ch.isdigit())
        if digits:
            epoch += float("0." + digits)
    return epoch


def read_capture_time(path: str | Path) -> float | None:
    """EXIF capture timestamp in epoch seconds, or None when unavailable."""
    summary = read_exif_summary(path)
    return summary.capture_time if summary is not None else None


def _exposure_measure(summary: ExifSummary | None) -> float | None:
    if summary is None:
        return None
    if not summary.exposure_time or not summary.f_number or not summary.iso:
        return None
    bias = summary.exposure_bias or 0.0
    return math.log2(
        summary.iso * summary.exposure_time / (summary.f_number * summary.f_number)
    ) + bias


def exposure_offset_ev(
    raw: ExifSummary | None, jpeg: ExifSummary | None
) -> float | None:
    """Exposure difference (RAW minus JPEG) in stops."""
    left = _exposure_measure(raw)
    right = _exposure_measure(jpeg)
    if left is None or right is None:
        return None
    return left - right


def format_shutter(seconds: float | None) -> str:
    if not seconds or seconds <= 0:
        return "—"
    if seconds >= 0.5:
        return f"{seconds:g}s"
    return f"1/{round(1.0 / seconds)}s"


def white_balance_label(summary: ExifSummary | None) -> str | None:
    if summary is None:
        return None
    mode = summary.white_balance
    if mode is None:
        return None
    if mode == 0:
        return "自动"
    light = _LIGHT_SOURCES.get(summary.light_source or 0)
    if light and light != "未知":
        return f"手动·{light}"
    return "手动"
