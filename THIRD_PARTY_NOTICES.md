# Third-Party Notices (Draft)

**Status: draft for release preparation — not legal advice, and not a
commitment to distribute binary packages.**

RawSift's own source code is licensed under the MIT License (see `LICENSE`).
RawSift uses third-party libraries that are installed separately by the user
or maintainer through `requirements.txt` / `requirements-build.txt`. This
repository currently publishes source code only; an official Windows binary
release is deferred until third-party license obligations are reviewed and
confirmed. The checklist and license texts for a future binary release live
in [`LICENSES/README.md`](LICENSES/README.md).

## Dependency summary

| Component | Verified version in this workspace | License identifier / status | Official source |
|---|---|---|---|
| PySide6 / shiboken6 | 6.12.1 | `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only` (package metadata, SPDX expression); LGPLv3 route requires license text, copyright/source notice, and dynamic-library replacement ability | https://pyside.org/ · Qt licensing: https://www.qt.io/licensing/ |
| rawpy | 0.28.0 | MIT (Copyright (c) 2014 Maik Riechert; `LICENSE` in rawpy dist-info) | https://github.com/letmaik/rawpy |
| LibRaw (bundled in rawpy `raw_r.dll`) | shipped by rawpy 0.28.0 | LGPL-2.1 (`LICENSE.LibRaw` in rawpy dist-info) | https://www.libraw.org/ |
| pillow-heif | 1.9.0 | BSD-3-Clause for source; **Windows binary wheel is distributed as GPLv2 because it bundles libx265 (see its `LICENSES_bundled.txt`) — binary distribution strategy 待人工确认** | https://github.com/bigcat88/pillow_heif |
| libheif | bundled by pillow-heif 1.9.0 wheel (upstream tag referenced as v1.23.7) | LGPL-3.0-only | https://github.com/strukturag/libheif/tree/v1.23.7 |
| libde265 | bundled by pillow-heif 1.9.0 wheel (upstream tag referenced as v1.1.3) | LGPL-3.0-only | https://github.com/strukturag/libde265/tree/v1.1.3 |
| x265 | bundled by pillow-heif 1.9.0 wheel (upstream tag referenced as v4.3) | GPL-2.0-only — **待人工确认（binary wheel distribution）** | https://github.com/Multicorewareinc/x265/tree/4.3 |
| MinGW-w64 runtime | bundled by pillow-heif 1.9.0 Windows wheel | libgcc / libstdc++: GPL-3.0-with-GCC-exception; libwinpthread: MIT and BSD | https://sourceforge.net/projects/mingw-w64/ |
| Pillow | 13.0.0 (transitive dependency) | MIT-CMU (full `LICENSE` includes third-party notices) | https://github.com/python-pillow/Pillow |
| NumPy | 2.4.6 | `BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0` (package metadata; full `LICENSE.txt` includes bundled notices) | https://numpy.org/ |
| PyInstaller | 6.22.3 (build tool) | GPLv2-or-later with a special exception permitting building/distributing non-free programs; bootloader embedded in EXE | https://pyinstaller.org/ |
| Python runtime | 3.11 (Windows build) | PSF License Agreement | https://www.python.org/ |
| pywin32 | 312 (build/install helper) | PSF License | https://github.com/mhammond/pywin32 |
| Microsoft Visual C++ runtime | bundled by Python/PySide6/rawpy wheels if present | Microsoft Visual C++ Redistributable license terms | https://visualstudio.microsoft.com/license-terms/ |

Notes:

- `LICENSE-Expression`/classifier values above were read from the installed
  package metadata in the verified environment; they are recorded here as a
  starting point for human review, not as a substitute for the full license
  texts.
- Version references for bundled libheif/libde265/x265 come from
  `pillow_heif-1.9.0.dist-info/licenses/LICENSES_bundled.txt`, which states
  that pillow-heif binary wheels are GPLv2 due to base library licenses.
- Upstream license texts URLs:
  - LGPL-3.0: https://www.gnu.org/licenses/lgpl-3.0.html
  - LGPL-2.1: https://www.gnu.org/licenses/old-licenses/lgpl-2.1.html
  - GPL-2.0: https://www.gnu.org/licenses/old-licenses/gpl-2.0.html

## Binary distribution checklist (pending human confirmation)

The following items are **not yet completed** and must be resolved before
publishing any binary distribution (e.g. a PyInstaller package):

- [ ] Confirm the license route for `pillow-heif` Windows binary wheels and
      bundled `libx265` (GPLv2) / `libheif` / `libde265` — **待人工确认**.
- [ ] Add the applicable full license texts to `LICENSES/` and to the
      distributed binary package.
- [ ] Provide Qt/PySide6 LGPLv3 notices, copyright/source links, and confirm
      that users can replace/relink the dynamically bundled Qt libraries.
- [ ] Provide LibRaw LGPL-2.1 notice/source availability information.
- [ ] Provide NumPy, Pillow, PyInstaller, Python, pywin32, MinGW runtime, and
      MSVC runtime notices if those components are included in the binary
      package.
- [ ] Review the actual contents of the final binary build because PyInstaller
      hooks may collect additional Qt/Python DLLs beyond the explicit build
      exclusions.

This draft intentionally does not claim that binary licensing obligations have
been satisfied.
