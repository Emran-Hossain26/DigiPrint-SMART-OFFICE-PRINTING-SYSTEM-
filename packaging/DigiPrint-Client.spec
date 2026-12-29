# -*- mode: python ; coding: utf-8 -*-
# Antivirus-friendly build: one-DIR layout (no self-extracting onefile stub), UPX OFF, windowed, versioned, icon.
from pathlib import Path

ROOT = Path(SPECPATH).parent

a = Analysis(
    [str(ROOT / 'client/main.py')],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[(str(ROOT / s), d) for s, d in [('client/ui/setup_panel.html', 'client/ui')]],
    hiddenimports=['uvicorn.logging', 'uvicorn.loops', 'uvicorn.loops.auto', 'uvicorn.protocols', 'uvicorn.protocols.http',
                   'uvicorn.protocols.http.auto', 'uvicorn.lifespan', 'uvicorn.lifespan.on', 'win32timezone', 'pythoncom',
                   'pywintypes', 'webview.platforms.edgechromium', 'client.virtual_printer'],
    hookspath=[], hooksconfig={}, runtime_hooks=[],
    excludes=['tkinter', 'matplotlib', 'scipy', 'torch', 'cv2', 'pandas', 'IPython', 'pytest'],
    noarchive=False, optimize=0,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name='DigiPrint-Client',
    debug=False, bootloader_ignore_signals=False, strip=False,
    upx=False,                      # UPX-packed binaries are a classic antivirus false-positive trigger
    console=False,
    icon=str(ROOT / 'installer' / 'assets' / 'digiprint.ico'),
    version=str(ROOT / 'packaging' / 'generated' / 'version_client.txt'),
    disable_windowed_traceback=False, argv_emulation=False, target_arch=None, codesign_identity=None, entitlements_file=None,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, upx_exclude=[], name='DigiPrint-Client')
