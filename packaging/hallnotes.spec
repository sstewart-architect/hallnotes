# PyInstaller recipe for Hallnotes.app. Build with packaging/build_mac.sh, which sets HALLNOTES_FFMPEG_SRC.
import os
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

import hallnotes

ffmpeg_src = os.environ["HALLNOTES_FFMPEG_SRC"]
notice = os.environ["HALLNOTES_FFMPEG_NOTICE"]

a = Analysis(
    ["hallnotes_app.py"],
    pathex=[],
    binaries=[(ffmpeg_src, ".")],
    datas=collect_data_files("hallnotes") + [(notice, ".")],
    hiddenimports=collect_submodules("uvicorn") + collect_submodules("hallnotes"),
    excludes=["numba", "llvmlite", "tkinter", "pytest", "IPython", "PyQt5", "PyQt6", "PySide2", "PySide6"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="Hallnotes", console=False,
          target_arch=os.environ.get("HALLNOTES_ARCH") or None)
coll = COLLECT(exe, a.binaries, a.datas, name="Hallnotes")
app = BUNDLE(
    coll,
    name="Hallnotes.app",
    icon=os.path.join(SPECPATH, "hallnotes.icns"),   # the tab icon's bronze H: tools/make_icon.py
    bundle_identifier="io.github.sstewart-architect.hallnotes",
    version=hallnotes.__version__,
    info_plist={
        "CFBundleDisplayName": "Hallnotes",
        "CFBundleShortVersionString": hallnotes.__version__,
        "NSHighResolutionCapable": True,
        "LSMinimumSystemVersion": "11.0",
        "NSHumanReadableCopyright": "Copyright (C) 2026 Scott Allen Stewart. GPL-3.0-or-later.",
    },
)
