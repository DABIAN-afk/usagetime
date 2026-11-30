# -*- mode: python ; coding: utf-8 -*-
a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=[('图标.png', '.'), ('THIRD_PARTY_NOTICES.md', '.'),
           ('UPSTREAM.md', '.'), ('SOURCE_CODE.md', '.'),
           ('SOURCE-CODE-INDEX.json', '.'), ('LICENSES', 'LICENSES')],
    hiddenimports=['win32gui', 'win32process', 'win32api',
                   'win32com.client', 'pythoncom', 'psutil'],
    hookspath=[], hooksconfig={}, runtime_hooks=[],
    excludes=['matplotlib', 'numpy', 'pandas', 'scipy', 'pytest', 'unittest',
              'tkinter', 'PyQt5', 'PyQt6', 'PySide2', 'PIL.ImageQt',
              'PIL.ImageTk', 'win32ui', 'pywin', 'pydoc', 'IPython'],
    noarchive=False,
)
# Wallpaper files are now runtime input, so retain Pillow AVIF decoding too.
# The QWidget application installs no QTranslator. Preserve English and Chinese
# catalogues; the other catalogues are not loaded by any existing app path.
import re
a.datas = [entry for entry in a.datas
           if not ('/translations/' in entry[0].replace('\\', '/')
                   and entry[0].endswith('.qm'))
           or re.search(r'_(?:zh|en)(?:_[A-Za-z]+)?\.qm$', entry[0])]

pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [], exclude_binaries=True,
    name='UsageTracker', debug=False, bootloader_ignore_signals=False,
    strip=False, upx=False, console=False,
    disable_windowed_traceback=False, icon='app.ico',
)
coll = COLLECT(
    exe, a.binaries, a.datas, strip=False, upx=False, name='UsageTracker',
)
