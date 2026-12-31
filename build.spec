# -*- mode: python ; coding: utf-8 -*-
"""Lightweight onedir PyInstaller build for RawSift on Windows."""

import sys
import tempfile
from pathlib import Path

from PyInstaller.utils.hooks import collect_dynamic_libs

project_dir = Path(SPECPATH).resolve()
sys.path.insert(0, str(project_dir))
from app import __version__ as APP_VERSION

_version_parts = [
    int(part) for part in APP_VERSION.split(".") if part.isdigit()
][:4]
_version_parts += [0] * (4 - len(_version_parts))
_version_tuple = tuple(_version_parts)
_version_file = (
    Path(tempfile.gettempdir()) / f"RawSift-{APP_VERSION}-version.txt"
)
_version_file.write_text(
    f"""VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={_version_tuple},
    prodvers={_version_tuple},
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo(
      [
        StringTable(
          '040904B0',
          [
            StringStruct('FileDescription', 'RawSift'),
            StringStruct('FileVersion', '{APP_VERSION}'),
            StringStruct('InternalName', 'RawSift'),
            StringStruct('OriginalFilename', 'RawSift.exe'),
            StringStruct('ProductName', 'RawSift'),
            StringStruct('ProductVersion', '{APP_VERSION}')
          ]
        )
      ]
    ),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
""",
    encoding="utf-8",
)
icon_file = project_dir / "app_icon.ico"
if not icon_file.is_file():
    raise FileNotFoundError(
        f"Prepare a Windows .ico file before building: {icon_file}"
    )

# rawpy installs raw_r.dll (and its OpenMP runtime) inside its package.
# Collect package DLLs explicitly so the LibRaw backend survives freezing.
rawpy_binaries = collect_dynamic_libs("rawpy")

# pillow-heif ships its compiled extension and libheif DLL at site-packages
# root; bundle both so HEIC/HEIF decoding works in the frozen build.
import pillow_heif as _pillow_heif_module

_site_packages = Path(_pillow_heif_module.__file__).resolve().parent.parent
heif_binaries = [
    (str(path), ".")
    for pattern in ("_pillow_heif*.pyd", "libheif*.dll")
    for path in sorted(_site_packages.glob(pattern))
]
binaries = rawpy_binaries + heif_binaries

excludes = [
    "matplotlib",
    "scipy",
    "pandas",
    "IPython",
    "notebook",
    "pytest",
    "tkinter",
    "cv2",
    "PyQt5",
    "PyQt6",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    "PySide6.QtMultimedia",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "win32com",
]

a = Analysis(
    [str(project_dir / "main.py")],
    pathex=[str(project_dir)],
    binaries=binaries,
    datas=[
        (str(icon_file), "."),
        (str(project_dir / "assets"), "assets"),
    ],
    hiddenimports=[
        "rawpy._rawpy",
        "_pillow_heif",
        "pillow_heif",
        "pillow_heif.as_plugin",
        "pillow_heif.HeifImagePlugin",
        "PIL.Image",
        "PIL.ImageOps",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=1,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="RawSift",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=True,
    icon=str(icon_file),
    version=str(_version_file),
)
collection = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="RawSift",
)
