# -*- coding: utf-8 -*-
"""PyInstaller 打包配置。执行：python build_app.py"""
from pathlib import Path
from PyInstaller.building.api import EXE, PYZ
from PyInstaller.building.build_main import Analysis
from PyInstaller.building.datastruct import Tree
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

ROOT = Path(SPECPATH).resolve()  # PyInstaller 提供的 spec 所在目录

datas = [
    (str(ROOT / "campus_watchdog"), "campus_watchdog"),
    (str(ROOT / "assets" / "app.ico"), "assets"),
]
datas += collect_data_files("ddddocr")
binaries = collect_dynamic_libs("onnxruntime")

hiddenimports = [
    "win32api", "win32con", "win32cred", "win32crypt", "win32event",
    "win32gui", "win32process", "win32security", "win32timezone",
    "win32com", "win32com.client", "pythoncom", "pywintypes",
    "ntsecuritycon", "paramiko", "cv2", "numpy", "PIL.ImageGrab",
    "ddddocr", "onnxruntime",
]

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["playwright", "matplotlib", "PyQt5", "PyQt6"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas, [],
    name="CampusAuthApp",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    icon=str(ROOT / "assets" / "app.ico"),
    version=str(ROOT / "app" / "version_info.txt"),
)
