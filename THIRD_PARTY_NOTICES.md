# Third-party software notices

UsageTime uses third-party software. Each component remains under its own copyright and license; a license covering this application's source does not relicense the dependencies. The full texts and copyright notices are in `LICENSES/`. Upstream application attribution is recorded in `UPSTREAM.md`.

## Runtime components

| Component | Version / scope | License and included notice |
| --- | --- | --- |
| CPython | 3.12.14 interpreter and standard library | Python Software Foundation / historical Python licenses; `CPython-3.12.14-LICENSE.txt`, `CPython-3.12.14-HISTORY-AND-LICENSE.rst` |
| PySide6 Essentials / Shiboken6 | 6.8.3 bindings and runtime | LGPL-3.0-only selected for this distribution; full LGPL/GPL texts and original notices under `Qt-6.8.3/pyside/` |
| Qt | 6.8.3; QtCore, QtGui, QtWidgets, QtNetwork, QtSvg and included plugins | LGPL-3.0 selected for the shipped open-source libraries; full texts and third-party notices under `Qt-6.8.3/` |
| Pillow | 12.3.0 | HPND/Pillow license and bundled dependency licenses, all retained in `Pillow-12.3.0-LICENSE.txt` |
| psutil | 7.2.2 | BSD-3-Clause; `psutil-7.2.2-LICENSE.txt` |
| pywin32 | 312 | Original permissive licenses and bundled component notices under `pywin32-312/` |
| OpenSSL | 3.6.4 (verified in the released DLL version resources) | Apache-2.0; `OpenSSL-3.6.4-LICENSE.txt`. Copyright 1998-2026 The OpenSSL Authors. All rights reserved. |
| SQLite | 3.53.1 | Public domain; `SQLite-PUBLIC-DOMAIN.html` |
| libffi | libffi-8.dll (ABI 8); exact package version is not embedded | MIT; `libffi-project-LICENSE.txt`. The license text is from upstream v3.4.4; binary patch version has not been inferred from that tag. |
| Mesa / LLVM | Mesa 11.2.2 / LLVM 3.6.2 in `opengl32sw.dll` | Mesa MIT and component licenses; LLVM University of Illinois/NCSA and component licenses. See `Mesa-11.2.2-*` and `LLVM-3.6.2-*`. |
| Microsoft VC runtime / Universal CRT | Versions vary by included DLL and build | Proprietary Microsoft redistribution terms and copyright notices. See the Microsoft Distributable Code section in `CPython-runtime-LICENSE.txt` and https://visualstudio.microsoft.com/license-terms/vs2022-cruntime/ . These DLLs are not placed under the application's open-source license. |

The component versions above identify the release build inputs. Extra license texts for other versions or upstream tools may remain in the notice collection as a conservative superset; their presence does not assert that those versions or tools are included in the executable.

## Qt library rights and third-party code

Qt, PySide6 and Shiboken6 are used under LGPL version 3. You may replace the dynamically loaded libraries with modified compatible builds, and reverse engineering for debugging modifications to these libraries is permitted. The corresponding source archive URLs, versions, source module mapping, checksums and replacement instructions are provided in `SOURCE_CODE.md`. No additional commercial Qt license is claimed.

The Qt source includes other third-party code. The original attribution fields are consolidated in `LICENSES/Qt-6.8.3/THIRD-PARTY-ATTRIBUTIONS.txt` and `.json`, with the referenced copyright-bearing license files retained at their original source-relative paths. This collection deliberately includes a source-module superset, including notices applicable only to upstream build tools, tests, examples or other platforms; inclusion of a notice does not assert that every component is used by this Windows program. It includes, among others, FreeType, HarfBuzz, PCRE2, libpng, libjpeg, zlib, Unicode data, MD4C, image scaling/rasterization code, XSVG, libtiff and libwebp. QtImageFormats and the Mesa/LLVM software renderer have their own notices in addition to QtBase and QtSvg.

Pillow's installed license bundle retains its own bundled image/font/compression component copyright notices and license texts. CPython's source license, its historical documentation, and the runtime distribution's additional notices are retained separately because external-library builds may differ from CPython's default Windows build configuration.

## Packaging and build tools

PyInstaller 6.22.3 includes its GPL license plus the bootloader exception in `PyInstaller-6.22.3-COPYING.txt`; the exception permits distribution of a bundled application under terms chosen by the application author, subject to dependency licenses. The hooks collection 2026.8 and supporting build dependencies have their original notices retained in `PyInstaller-hooks-contrib-2026.8-LICENSE.txt`, `pywin32-ctypes-0.2.3-LICENSE.txt`, `altgraph-0.17.5-LICENSE.txt`, `pefile-2024.8.26-LICENSE.txt`, `packaging-26.3/` and `setuptools-84.2.0-LICENSE.txt`. Listing a build-tool notice does not assert the complete tool is embedded in the executable.

Original copyright and permission statements are preserved in the supplied license files. No warranty is added by this notice.
