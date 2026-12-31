"""Rebuild app_icon.ico from the RawSift "Rs" badge.

Run from the project root:

    .\\.venv\\Scripts\\python.exe tools\\make_app_icon.py

The badge follows the classic Adobe application-icon language: a rounded
dark tile with a coloured two-letter mark. The ICO is written as classic
32-bit BGRA frames (not PNG-compressed) so both Windows and PyInstaller read
it without extra dependencies.
"""

import struct
import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication, QImage

PROJECT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_DIR))

from app.icons import badge_image  # noqa: E402

ICON_SIZES = (16, 24, 32, 48, 64, 128, 256)
SUPERSAMPLE = 4


def render_frame(size: int) -> QImage:
    """A rounded dark tile with the "Rs" mark, rendered at high resolution."""
    canvas = size * SUPERSAMPLE
    return badge_image(canvas).scaled(
        size,
        size,
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )


def frame_blob(image: QImage) -> bytes:
    """BITMAPINFOHEADER + bottom-up BGRA pixels + empty 1-bit AND mask."""
    width, height = image.width(), image.height()
    pixels = image.convertToFormat(QImage.Format.Format_ARGB32)
    stride = pixels.bytesPerLine()
    raw = bytes(pixels.constBits())
    xor_data = bytearray()
    for y in range(height - 1, -1, -1):
        xor_data += raw[y * stride : y * stride + width * 4]
    mask_stride = ((width + 31) // 32) * 4
    and_mask = bytes(mask_stride * height)
    header = struct.pack(
        "<IiiHHIIiiII",
        40, width, height * 2, 1, 32, 0,
        len(xor_data) + len(and_mask), 0, 0, 0, 0,
    )
    return header + bytes(xor_data) + and_mask


def write_ico(path: Path, frames: list[QImage]) -> None:
    blobs = [frame_blob(frame) for frame in frames]
    offset = 6 + 16 * len(frames)
    directory = bytearray(struct.pack("<HHH", 0, 1, len(frames)))
    for frame, blob in zip(frames, blobs):
        width, height = frame.width(), frame.height()
        directory += struct.pack(
            "<BBBBHHII",
            0 if width >= 256 else width,
            0 if height >= 256 else height,
            0,
            0,
            1,
            32,
            len(blob),
            offset,
        )
        offset += len(blob)
    path.write_bytes(bytes(directory) + b"".join(blobs))


def main() -> None:
    app = QGuiApplication([])
    frames = [render_frame(size) for size in ICON_SIZES]
    target = PROJECT_DIR / "app_icon.ico"
    write_ico(target, frames)
    preview = PROJECT_DIR / "app_icon_preview.png"
    frames[-1].save(str(preview))
    del app
    print(f"Wrote {target} ({target.stat().st_size} bytes)")
    print(f"Preview {preview}")


if __name__ == "__main__":
    main()
