# Third-Party Notices

RawSift's own source code is licensed under the MIT License (see `LICENSE`).

**This repository distributes source code only and does not include any
third-party binary components.** Users who install dependencies via
`pip install -r requirements.txt` / `requirements-build.txt` receive those
packages from their respective upstream distributions and must comply with
their license terms. The license text checklist for any future binary
packaging lives in [`LICENSES/README.md`](LICENSES/README.md).

This file is a source-release notice and is not legal advice. It makes no
compliance determination about GPL obligations and makes no promise of a
prebuilt binary release.

## Dependency summary

| Component | Verified version in this workspace | License identifier / status | Official source |
|---|---|---|---|
| PySide6 / shiboken6 / Qt | 6.12.1 | `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only` (package metadata, SPDX expression); open-source use via LGPLv3 requires license text, copyright/source notices and the ability to replace the dynamically linked libraries | https://pyside.org/ · https://www.qt.io/licensing/ · https://www.gnu.org/licenses/lgpl-3.0.html |
| rawpy | 0.28.0 | MIT (Copyright (c) 2014 Maik Riechert) | https://github.com/letmaik/rawpy |
| LibRaw | shipped by rawpy 0.28.0 | LGPL-2.1 (`LICENSE.LibRaw` in rawpy dist-info) | https://www.libraw.org/ · https://www.gnu.org/licenses/old-licenses/lgpl-2.1.html |
| libheif | bundled in pillow-heif 1.9.0 Windows wheel (upstream tag referenced as v1.23.7) | LGPL-3.0-only | https://github.com/strukturag/libheif/tree/v1.23.7 |
| libde265 | bundled in pillow-heif 1.9.0 Windows wheel (upstream tag referenced as v1.1.3) | LGPL-3.0-only | https://github.com/strukturag/libde265/tree/v1.1.3 |
| x265 | bundled in pillow-heif 1.9.0 Windows wheel (upstream tag referenced as 4.3) | GPL-2.0-only | https://github.com/Multicorewareinc/x265/tree/4.3 · https://www.gnu.org/licenses/old-licenses/gpl-2.0.html |
| pillow-heif | 1.9.0 | BSD-3-Clause for its source; its Windows binary wheel is distributed under GPLv2 because it bundles x265 (per its `LICENSES_bundled.txt`) | https://github.com/bigcat88/pillow_heif |
| MinGW-w64 runtime | bundled in pillow-heif 1.9.0 Windows wheel | libgcc / libstdc++: GPL-3.0-with-GCC-exception; libwinpthread: MIT and BSD | https://sourceforge.net/projects/mingw-w64/ |
| Pillow | 13.0.0 (transitive dependency) | MIT-CMU (upstream `LICENSE` contains additional bundled notices) | https://github.com/python-pillow/Pillow |
| NumPy | 2.4.6 | `BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0` (package metadata; upstream `LICENSE.txt` contains bundled notices) | https://numpy.org/ |
| PyInstaller | 6.22.3 (build tool) | GPLv2-or-later with a special exception permitting building/distributing non-free programs | https://pyinstaller.org/ |
| Python runtime | 3.11 (Windows build) | PSF License Agreement | https://www.python.org/ |
| pywin32 | 312 (build/install helper) | PSF License | https://github.com/mhammond/pywin32 |
| Microsoft Visual C++ runtime | bundled by Python/PySide6/rawpy wheels when present in a user environment | Microsoft Visual C++ Redistributable license terms | https://visualstudio.microsoft.com/license-terms/ |

## Important notes

- **pillow-heif / x265 (GPLv2):** users who install `pillow-heif` Windows
  binary wheels themselves are responsible for evaluating any applicable
  GPLv2 obligations. This project currently does not package or distribute
  binaries, and the binary release strategy remains **待人工确认**.
- The version values above are the versions verified in the development
  environment; `LICENSE-Expression` / classifier values were read from
  installed package metadata and are recorded for human review, not as a
  substitute for full upstream license texts.
- The libheif/libde265/x265 version references come from
  `pillow_heif-1.9.0.dist-info/licenses/LICENSES_bundled.txt`.
- This repository does not copy third-party license texts from local
  installations. Full texts should be obtained from authoritative upstream
  sources if a binary distribution is ever prepared.

## Binary packaging checklist (pending human confirmation)

The following items are not completed and are not a commitment to publish a
binary package:

- [ ] Confirm the license route for `pillow-heif` Windows binary wheels and
      bundled `libx265` (GPLv2) / `libheif` / `libde265` — **待人工确认**.
- [ ] Decide the binary release strategy — **待人工确认**.
- [ ] If a binary package is ever prepared, add applicable full license texts
      to `LICENSES/` and the package, plus Qt/PySide6 LGPLv3 notices,
      LibRaw LGPL-2.1 source availability information, and notices for
      NumPy, Pillow, PyInstaller, Python, pywin32, MinGW runtime, and MSVC
      runtime components actually bundled.
