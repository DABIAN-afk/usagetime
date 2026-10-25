# Library source code and replacement rights

**Qt, PySide6 and Shiboken6 are supplied under LGPL version 3 in this Windows distribution. Their corresponding version-matched source code can be obtained without charge using the links below. The source must remain available for recipients for as long as these binaries are offered.**

The application uses separately loaded Qt/PySide/Shiboken DLLs and plugins. You may replace those library files with modified compatible builds. Reverse engineering for debugging modifications to these libraries is permitted. Preserve the DLL names, Python ABI, architecture, module versions and plugin directory layout when replacing them; executable compatibility is a technical requirement, not a restriction on modification. The application source and build inputs are included with the source release so the combined work can be rebuilt with compatible modified libraries.

## Exact Qt / PySide / Shiboken 6.8.3 sources

PySide and Shiboken share the pyside-setup source distribution. QtBase, QtSvg and QtImageFormats supply the Qt modules/plugins included in the Windows package. Each Qt source archive also contains that module's bundled third-party sources and attribution records. These are unmodified upstream library sources; the application fork does not claim to have produced the upstream binary wheels.

- **pyside-shiboken-6.8.3**: PySide6 bindings and libpyside; Shiboken6 runtime and support code
  - Official source archive: https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.8.3-src/pyside-setup-everywhere-src-6.8.3.tar.xz
  - Official archive SHA-256: `d2c896f7f1a6a7ea4c9f98cfe317272fd139703ddf612b86999f09e48aeef0e6`
  - Official checksum/mirror information: https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.8.3-src/pyside-setup-everywhere-src-6.8.3.tar.xz.mirrorlist
  - Verified HTTPS mirror listed by Qt: https://qt.mirror.constant.com/official_releases/QtForPython/pyside6/PySide6-6.8.3-src/pyside-setup-everywhere-src-6.8.3.tar.xz
  - Source tag commit: `3ae6c97953d563c33ff630f259716b01b81aa531`

- **qtbase-6.8.3**: QtCore, QtGui, QtWidgets, QtNetwork, generic/platform/style/TLS plugins, and bundled qtbase third-party sources
  - Official source archive: https://download.qt.io/archive/qt/6.8/6.8.3/submodules/qtbase-everywhere-src-6.8.3.tar.xz
  - Official archive SHA-256: `56001b905601bb9023d399f3ba780d7fa940f3e4861e496a7c490331f49e0b80`
  - Official checksum/mirror information: https://download.qt.io/archive/qt/6.8/6.8.3/submodules/qtbase-everywhere-src-6.8.3.tar.xz.mirrorlist
  - Verified HTTPS mirror listed by Qt: https://qt.mirror.constant.com/archive/qt/6.8/6.8.3/submodules/qtbase-everywhere-src-6.8.3.tar.xz
  - Source tag commit: `c07c2d5a527a644d36e7853d55132ae38921682f`

- **qtsvg-6.8.3**: QtSvg and SVG icon/image plugins
  - Official source archive: https://download.qt.io/archive/qt/6.8/6.8.3/submodules/qtsvg-everywhere-src-6.8.3.tar.xz
  - Official archive SHA-256: `35eb516460f00f264eb504baa253432384351cf23fb9980a5857190e8deef438`
  - Official checksum/mirror information: https://download.qt.io/archive/qt/6.8/6.8.3/submodules/qtsvg-everywhere-src-6.8.3.tar.xz.mirrorlist
  - Verified HTTPS mirror listed by Qt: https://qt.mirror.constant.com/archive/qt/6.8/6.8.3/submodules/qtsvg-everywhere-src-6.8.3.tar.xz
  - Source tag commit: `c75099a75e81df35e7347a65e301bbf1011831a5`

- **qtimageformats-6.8.3**: extra image format plugins including TIFF/WebP
  - Official source archive: https://download.qt.io/archive/qt/6.8/6.8.3/submodules/qtimageformats-everywhere-src-6.8.3.tar.xz
  - Official archive SHA-256: `049bfb99845e4801672aca07c3c4fc4c140f932a3a33faa899419579e33ef1c8`
  - Official checksum/mirror information: https://download.qt.io/archive/qt/6.8/6.8.3/submodules/qtimageformats-everywhere-src-6.8.3.tar.xz.mirrorlist
  - Verified HTTPS mirror listed by Qt: https://qt.mirror.constant.com/archive/qt/6.8/6.8.3/submodules/qtimageformats-everywhere-src-6.8.3.tar.xz
  - Source tag commit: `3b6b1fb96041f1bc85a8f42593bef2ee7bcdca6c`

The source URLs and official checksums above identify the corresponding upstream archives. The listed HTTPS mirror was verified with TLS certificate validation.

## Other source references

- CPython 3.12.14 interpreter/standard library: https://www.python.org/ftp/python/3.12.14/Python-3.12.14.tar.xz ; license: https://github.com/python/cpython/blob/v3.12.14/LICENSE
- OpenSSL 3.6.4: https://github.com/openssl/openssl/tree/openssl-3.6.4
- SQLite: https://sqlite.org/src/ ; public-domain statement: https://sqlite.org/copyright.html
- libffi: https://github.com/libffi/libffi ; the shipped DLL exposes ABI 8 but does not embed a reliable full package version. The included project license was obtained from upstream tag v3.4.4; that tag is a license-text source, not a claim that this binary was proven to be version 3.4.4.
- Mesa 11.2.2 / LLVM 3.6.2 software OpenGL renderer: the `opengl32sw.dll` binary contains those version strings. Qt's renderer download index is https://download.qt.io/development_releases/prebuilt/llvmpipe/windows/ . Mesa license text was obtained from a version-tagged mirror at https://github.com/chaotic-cx/mesa-mirror/tree/mesa-11.2.2 ; LLVM sources and license: https://github.com/llvm/llvm-project/tree/llvmorg-3.6.2/llvm .

## Licenses supplied with the binary

The full LGPL-3.0 and GPL-3.0 texts are provided in `LICENSES/Qt-6.8.3/pyside/LICENSES/` and the Qt module license directories. GPL-2.0, the Qt GPL exception, and original third-party copyright/license files are also retained. The commercial-license reference found in the wheel is preserved as original upstream documentation only; it is not the license selected for this distribution and does not imply a purchased commercial license.

The distributor is responsible for continuing equivalent access to corresponding source if an upstream source server or mirror stops providing it. Keep these source directions with the binary and source releases.
