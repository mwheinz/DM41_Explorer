# -*- mode: python ; coding: utf-8 -*-
#
# Run via `./build.sh` from this directory (src/), not `pyinstaller`
# directly -- build.sh is what regenerates dm41version.py before pyinstaller
# runs, and it also clears out any previous build/dist first.

import os
import platform

# PyInstaller only honors EXE()/BUNDLE()'s icon= on Windows (.ico) and
# macOS (.icns) -- there's no equivalent for Linux ELF binaries, so Linux
# just gets no icon here. resources/makeicon.sh also builds
# resources/MyIcon.png for that platform, ready to use as a .desktop
# file's Icon= entry whenever this project ships one.
ICON_BY_OS = {
    "Windows": "../resources/MyIcon.ico",
    "Darwin": "../resources/MyIcon.icns",
}
ICON_PATH = ICON_BY_OS.get(platform.system())
icon = ICON_PATH if ICON_PATH and os.path.exists(ICON_PATH) else None

a = Analysis(
    ["gui/app.py"],
    pathex=["."],
    binaries=[],
    # The XROM library files (GitHub issue #51): memory/xrom_library.py reads
    # them from memory/xroms/ next to itself, so they go to that same path
    # in the bundle. The device profiles are built from them at import time,
    # so the app cannot start without them.
    datas=[("memory/xroms/*.json", "memory/xroms")],
    # dm41version.py is generated fresh by build.sh right before this spec
    # runs (see above) -- it's not imported anywhere except
    # gui/common/main_window.py's own `try: from dm41version import
    # APP_VERSION / except ImportError`, so
    # PyInstaller's static analysis won't find it on its own.
    hiddenimports=["dm41version"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=2,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [("O", None, "OPTION"), ("O", None, "OPTION")],
    exclude_binaries=True,
    name="dm41explorer",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=icon,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="dm41explorer",
)
app = BUNDLE(
    coll,
    name="DM41_Explorer.app",
    icon=icon,
    bundle_identifier=None,
    info_plist={
        # "Editor", not "Viewer" (unlike AtomDataExtractor's adv.spec):
        # File > Save State/Save State As... actually write these files,
        # this isn't a read-only viewer.
        "CFBundleDocumentTypes": [
            {
                "CFBundleTypeName": "DM41 Memory State",
                "CFBundleTypeRole": "Editor",
                "LSHandlerRank": "Owner",
                "CFBundleTypeExtensions": ["dm41", "d41"],
            },
            {
                # A PX-41CX memory dump (#82): it opens them, but they're
                # PX41_Explorer's (#103).
                "CFBundleTypeName": "PX-41CX Memory Dump",
                "CFBundleTypeRole": "Editor",
                "LSHandlerRank": "Alternate",
                "CFBundleTypeExtensions": ["px41"],
            },
        ],
    },
)
