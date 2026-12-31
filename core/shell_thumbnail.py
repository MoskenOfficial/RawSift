"""Read Windows' cached Explorer thumbnails through the shell API.

The Photos app can swap frames instantly while scrubbing because Explorer's
thumbnail cache already holds decoded previews for files the user has
browsed. `IShellItemImageFactory::GetImage` with `SIIGBF_INCACHEONLY` gives
us the same decoded bitmap in a few milliseconds, without touching the
original JPEG. Uncached files fail fast, and the normal decoder takes over.
"""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from pathlib import Path

from PySide6.QtGui import QImage

_S_OK = 0
_S_FALSE = 1
_RPC_E_CHANGED_MODE = 0x80010106
_COINIT_APARTMENTTHREADED = 0x2

# SIIGBF_BIGGERSIZEOK | SIIGBF_THUMBNAILONLY | SIIGBF_INCACHEONLY
_CACHE_ONLY_FLAGS = 0x01 | 0x08 | 0x10


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class _SIZE(ctypes.Structure):
    _fields_ = [("cx", wintypes.LONG), ("cy", wintypes.LONG)]


class _BITMAP(ctypes.Structure):
    _fields_ = [
        ("bmType", wintypes.LONG),
        ("bmWidth", wintypes.LONG),
        ("bmHeight", wintypes.LONG),
        ("bmWidthBytes", wintypes.LONG),
        ("bmPlanes", wintypes.WORD),
        ("bmBitsPixel", wintypes.WORD),
        ("bmBits", ctypes.c_void_p),
    ]


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", _BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


_IID_ISHELL_ITEM_IMAGE_FACTORY = _GUID(
    0xBCC18B79,
    0xBA16,
    0x442F,
    (ctypes.c_ubyte * 8)(0x80, 0xC4, 0x8A, 0x59, 0xC3, 0x0C, 0x46, 0x3B),
)

if sys.platform == "win32":
    _ole32 = ctypes.windll.ole32
    _shell32 = ctypes.windll.shell32
    _gdi32 = ctypes.windll.gdi32
    _user32 = ctypes.windll.user32

    _shell32.SHCreateItemFromParsingName.argtypes = [
        wintypes.LPCWSTR,
        ctypes.c_void_p,
        ctypes.POINTER(_GUID),
        ctypes.POINTER(ctypes.c_void_p),
    ]
    _shell32.SHCreateItemFromParsingName.restype = ctypes.c_long

    _gdi32.GetObjectW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
    _gdi32.GetObjectW.restype = ctypes.c_int
    _gdi32.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
    _gdi32.CreateCompatibleDC.restype = ctypes.c_void_p
    _gdi32.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    _gdi32.SelectObject.restype = ctypes.c_void_p
    _gdi32.GetDIBits.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.UINT,
        wintypes.UINT,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.UINT,
    ]
    _gdi32.GetDIBits.restype = ctypes.c_int
    _gdi32.DeleteDC.argtypes = [ctypes.c_void_p]
    _gdi32.DeleteObject.argtypes = [ctypes.c_void_p]
    _user32.GetDC.argtypes = [ctypes.c_void_p]
    _user32.GetDC.restype = ctypes.c_void_p
    _user32.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]

    _GetImage = ctypes.WINFUNCTYPE(
        ctypes.c_long,
        ctypes.c_void_p,
        _SIZE,
        ctypes.c_int,
        ctypes.POINTER(wintypes.HBITMAP),
    )
    _Release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)


def _hbitmap_to_qimage(hbitmap_value: int) -> QImage | None:
    if not hbitmap_value:
        return None
    hbitmap = ctypes.c_void_p(hbitmap_value)
    bitmap = _BITMAP()
    if not _gdi32.GetObjectW(hbitmap, ctypes.sizeof(_BITMAP), ctypes.byref(bitmap)):
        return None
    width, height = bitmap.bmWidth, bitmap.bmHeight
    if width <= 0 or height <= 0:
        return None

    screen_dc = _user32.GetDC(None)
    memory_dc = _gdi32.CreateCompatibleDC(screen_dc)
    _gdi32.SelectObject(memory_dc, hbitmap)
    info = _BITMAPINFO()
    info.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
    info.bmiHeader.biWidth = width
    info.bmiHeader.biHeight = -height  # top-down rows
    info.bmiHeader.biPlanes = 1
    info.bmiHeader.biBitCount = 32
    info.bmiHeader.biCompression = 0
    buffer = ctypes.create_string_buffer(width * height * 4)
    try:
        lines = _gdi32.GetDIBits(
            memory_dc, hbitmap, 0, height, buffer, ctypes.byref(info), 0
        )
    finally:
        _gdi32.DeleteDC(memory_dc)
        _user32.ReleaseDC(None, screen_dc)
    if not lines:
        return None

    image = QImage(
        buffer, width, height, width * 4, QImage.Format.Format_ARGB32
    ).copy()
    if image.isNull():
        return None
    # Thumbnails are opaque but sometimes carry an all-zero alpha channel.
    opaque = True
    step_x = max(1, width // 12)
    step_y = max(1, height // 12)
    for y in range(0, height, step_y):
        for x in range(0, width, step_x):
            if (image.pixel(x, y) >> 24) & 0xFF:
                opaque = False
                break
        if not opaque:
            break
    if opaque:
        image = image.convertToFormat(QImage.Format.Format_RGB32)
    return image


def cached_shell_thumbnail(path: str | Path, size: int = 2048) -> QImage | None:
    """Return the Explorer-cached thumbnail for `path`, or None.

    Only cached thumbnails are requested, so this never decodes the source
    file and returns in a few milliseconds when a thumbnail exists. It must
    be called from the thread that will use the result (COM apartment).
    """
    if sys.platform != "win32":
        return None
    source = str(Path(path))
    if not source or not Path(source).is_file():
        return None

    initialized = False
    try:
        result = _ole32.CoInitializeEx(None, _COINIT_APARTMENTTHREADED)
        if result in (_S_OK, _S_FALSE):
            initialized = True
        elif (result & 0xFFFFFFFF) == _RPC_E_CHANGED_MODE:
            # Another apartment mode is already active on this thread; the
            # shell image factory still works from an MTA.
            initialized = False
        else:
            return None

        factory = ctypes.c_void_p()
        hr = _shell32.SHCreateItemFromParsingName(
            source,
            None,
            ctypes.byref(_IID_ISHELL_ITEM_IMAGE_FACTORY),
            ctypes.byref(factory),
        )
        if hr != 0 or not factory:
            return None
        try:
            vtable = ctypes.cast(
                factory, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))
            ).contents
            get_image = _GetImage(vtable[3])
            hbitmap = wintypes.HBITMAP()
            hr = get_image(factory, _SIZE(size, size), _CACHE_ONLY_FLAGS, ctypes.byref(hbitmap))
            if hr != 0 or not hbitmap:
                return None
            try:
                return _hbitmap_to_qimage(hbitmap.value)
            finally:
                _gdi32.DeleteObject(hbitmap)
        finally:
            vtable = ctypes.cast(
                factory, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))
            ).contents
            _Release(vtable[2])(factory)
    except Exception:
        return None
    finally:
        if initialized:
            _ole32.CoUninitialize()
