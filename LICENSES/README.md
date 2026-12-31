# License Text Checklist (Draft)

This directory is a draft index for third-party license texts. The current
repository publishes RawSift source code only and does not redistribute
third-party binaries. License texts are not copied from local installations
in this draft; they should be added from authoritative upstream sources
before any binary release.

| Component | License text to provide | Upstream / license source | Status |
|---|---|---|---|
| PySide6 / Qt / shiboken6 | LGPL-3.0-only (or selected alternative) | https://pyside.org/ · https://www.qt.io/licensing/ · https://www.gnu.org/licenses/lgpl-3.0.html | 待补 |
| LibRaw (via rawpy) | LGPL-2.1 | https://www.libraw.org/ · https://www.gnu.org/licenses/old-licenses/lgpl-2.1.html | 待补 |
| rawpy | MIT (Copyright (c) 2014 Maik Riechert) | https://github.com/letmaik/rawpy | 待补 |
| libheif | LGPL-3.0-only | https://github.com/strukturag/libheif/tree/v1.23.7 | 待补 |
| libde265 | LGPL-3.0-only | https://github.com/strukturag/libde265/tree/v1.1.3 | 待补 |
| x265 | GPL-2.0-only | https://github.com/Multicorewareinc/x265/tree/4.3 · https://www.gnu.org/licenses/old-licenses/gpl-2.0.html | **待人工确认（binary wheel distribution）** |
| pillow-heif | BSD-3-Clause (source); binary wheel distribution status pending review | https://github.com/bigcat88/pillow_heif | 待人工确认 |
| MinGW-w64 runtime | GPL-3.0-with-GCC-exception (libgcc/libstdc++), MIT/BSD (libwinpthread) | https://sourceforge.net/projects/mingw-w64/ | 待补 |
| Pillow | MIT-CMU (full upstream LICENSE including bundled notices) | https://github.com/python-pillow/Pillow | 待补 |
| NumPy | BSD-3-Clause and bundled third-party notices (see upstream LICENSE.txt) | https://numpy.org/ | 待补 |
| PyInstaller | GPLv2-or-later with special exception | https://pyinstaller.org/ | 待补 |
| Python | PSF License Agreement | https://www.python.org/ | 待补 |
| pywin32 | PSF License | https://github.com/mhammond/pywin32 | 待补 |
| Microsoft Visual C++ runtime | Microsoft Visual C++ Redistributable license terms | https://visualstudio.microsoft.com/license-terms/ | 待补（若发行包包含） |

## Notes

- `pillow-heif` Windows binary wheels bundle `libx265` (GPLv2) and therefore
  their distribution license strategy is marked **待人工确认**. No GPL
  distribution strategy is selected in this draft.
- Source distribution (`v1.0.0`) includes only RawSift source files; users who
  install dependencies via `pip` receive those packages under their own
  upstream terms.
- Before a future binary release, copy the complete applicable license texts
  from upstream sources into this directory and update
  `THIRD_PARTY_NOTICES.md`.
