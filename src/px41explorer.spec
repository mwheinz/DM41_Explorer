# -*- mode: python ; coding: utf-8 -*-
#
# PX41_Explorer's build (#103). Run via `./build.sh px41` from this
# directory (src/), not `pyinstaller` directly: build.sh regenerates
# dm41version.py first and clears out any previous build. The rest is as in
# dm41explorer.spec, which explains it.

import os
import platform

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ICON_BY_OS = {
    "Windows": "../resources/MyIcon.ico",
    "Darwin": "../resources/MyIcon.icns",
}
ICON_PATH = ICON_BY_OS.get(platform.system())
icon = ICON_PATH if ICON_PATH and os.path.exists(ICON_PATH) else None

a = Analysis(
    ["gui/px41/app.py"],
    pathex=["."],
    binaries=[],
    # The XROM libraries, as in dm41explorer.spec; and pymcuprog's data
    # files (logging.yaml).
    datas=[("memory/xroms/*.json", "memory/xroms")] + collect_data_files("pymcuprog"),
    # pymcuprog loads each chip's device model by name at run time
    # (deviceinfo.getdeviceinfo() and importlib), so static analysis never
    # sees them. Without them the app starts, and only a flash fails. px41/
    # updi.py imports pymcuprog only when used, so its modules are listed
    # too. --smoke-test loads the AVR128DA's models from the bundle, so a
    # build missing them fails in CI (#103).
    hiddenimports=["dm41version"] + collect_submodules("pymcuprog"),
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
    name="px41explorer",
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
    name="px41explorer",
)
app = BUNDLE(
    coll,
    name="PX41_Explorer.app",
    icon=icon,
    # Its own identifier, so macOS keeps it apart from DM41_Explorer (its
    # preferences file is its own already: ~/.px41_explorer.json).
    bundle_identifier="io.github.mwheinz.px41explorer",
    info_plist={
        "CFBundleDocumentTypes": [
            {
                "CFBundleTypeName": "PX-41CX Memory Dump",
                "CFBundleTypeRole": "Editor",
                "LSHandlerRank": "Owner",
                "CFBundleTypeExtensions": ["px41"],
            },
            {
                # It opens DM41 states too, but they're DM41_Explorer's.
                "CFBundleTypeName": "DM41 Memory State",
                "CFBundleTypeRole": "Editor",
                "LSHandlerRank": "Alternate",
                "CFBundleTypeExtensions": ["dm41", "d41"],
            },
        ],
    },
)
