# UsageTime v0.1.0-beta.1 validation

Validation date: 2026-10-25T21:05:15.251728+08:00. Local environment: Windows-11-10.0.22631-SP0 (x64), Python 3.12.14, PySide6/Shiboken6 6.8.3.

## Passed checks

- All 27 application Python, original artwork/icon and test files match the previously validated local working copy by SHA-256. Publishing changes are documentation and packaging only.
- 77 source tests and 77 tests inside a separate frozen QA executable passed, with no skipped tests.
- 4 locale settings (zh_CN, en_US, de_DE, ja_JP) x 6 scenes = 24 paired pixel/text comparisons passed against the reference package in the same date/hour conditions. Real Chinese/Latin fallback fonts and PNG/ICO probes match.
- Supplemental frozen QA passed: actual tray QAction pause/resume, clear/cancel in isolated data, settings persisted across separate processes, and real Windows EXE icon extraction.
- Production EXE opened its dashboard, repeated launch awakened the existing instance, and the isolated instance exited normally.
- Frozen business code matches the published source; production archives contain no tests/unittest, build tool packages, personal paths, databases or audit artifacts.
- All 123 production DLL/PYD files match the exact current build inputs; both private QA packages contain matching production native files. The retained Windows compatibility runtimes and OpenSSL inputs were traced and their signatures validated.
- Software OpenGL fallback, device/platform/style, SVG, network/TLS, fonts and cryptographic dependencies remain included. Only the previously validated AVIF and unused translation exclusions are applied.
- License texts, attribution and corresponding-source directions accompany the package. Final ZIP contents are checked per-file against the distribution directory.

## Actual runtime versions

Python 3.12.14; PySide6/Shiboken6 6.8.3; Pillow 12.3.0; pywin32 312; psutil 7.2.2; bundled OpenSSL 3.6.4; SQLite 3.53.1.
The bundled OpenSSL version is read from the final DLLs, not inferred from the development interpreter. System redistributable DLL selection can vary between Windows build environments.

## Limits of this prerelease

- The native launch and icon checks use real Windows APIs. The supplemental tray actions use Qt offscreen and do not prove every physical tray interaction.
- All autostart writes were mocked; real HKCU registration/logon was not changed or validated. Test data was isolated from real usage records.
- Tests cover short visits, idle cutoff, pause/stop, failed writes, midnight/hour splitting, sleep and clock changes. A new physical stopwatch run on every supported device was not performed.
- Other Windows versions, GPUs, RDP, VMs, DPI settings and touch devices have not all been tested. The retained compatibility files are not a claim of exhaustive device validation.
- The visual driver fixes fixture date/clock text but some Qt/current-hour behavior uses the system clock; the published result uses a same-date/hour paired run, not a cross-day determinism claim.
- The source build uses locked public Python packages and portable configuration, without an old dist or private audit directory. PE/ZIP timestamps, system DLL selection and other build metadata prevent a byte-for-byte reproducibility promise.
- This is a Windows x64 prerelease; Linux/iOS are not included. No feature or compatibility claim beyond the evidence above is added.

The application's own executable is not signed with a cbb1255 publisher certificate. Dependency binaries retain their original signatures where present. Differences between a former signed Pillow copy and the official Pillow wheel are build provenance differences, not counted as size optimization.
