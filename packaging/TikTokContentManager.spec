# PyInstaller spec for TikTok Content Manager (one-folder Windows build).
# Build with:  powershell -ExecutionPolicy Bypass -File packaging\build.ps1
# -*- mode: python ; coding: utf-8 -*-
import re
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files
from PyInstaller.utils.win32.versioninfo import (FixedFileInfo, StringFileInfo, StringStruct, StringTable,
                                                 VarFileInfo, VarStruct, VSVersionInfo)

ROOT = Path(SPECPATH).parent
NAME = "TikTokContentManager"
VERSION = re.search(r'APP_VERSION = "([\d.]+)"', (ROOT / "config" / "settings.py").read_text()).group(1)
nums = tuple(int(x) for x in VERSION.split(".")) + (0,) * (4 - len(VERSION.split(".")))

datas = [
    (str(ROOT / "assets"), "assets"),
    *collect_data_files("customtkinter"),               # themes and fonts
    *collect_data_files("emoji"),                       # emoji database
    *collect_data_files("imageio_ffmpeg", subdir="binaries"),  # bundled ffmpeg.exe
]

a = Analysis(
    [str(ROOT / "app.py")],
    pathex=[str(ROOT)],
    datas=datas,
    hiddenimports=["services.self_test"],
    excludes=["pytest", "_pytest", "tests", "matplotlib", "numpy", "IPython"],
    noarchive=False,
)
pyz = PYZ(a.pure)

version_info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=nums, prodvers=nums),
    kids=[
        StringFileInfo([StringTable("040904B0", [
            StringStruct("ProductName", "TikTok Content Manager"),
            StringStruct("FileDescription", "TikTok Content Manager"),
            StringStruct("FileVersion", VERSION),
            StringStruct("ProductVersion", VERSION),
            StringStruct("OriginalFilename", f"{NAME}.exe"),
        ])]),
        VarFileInfo([VarStruct("Translation", [1033, 1200])]),
    ],
)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=NAME,
    icon=str(ROOT / "assets" / "app.ico"),
    version=version_info,
    console=False,      # windowed app: no terminal window
    upx=False,          # UPX-packed files trigger more antivirus false positives
)
coll = COLLECT(exe, a.binaries, a.datas, name=NAME, upx=False)
