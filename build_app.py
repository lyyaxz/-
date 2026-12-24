# -*- coding: utf-8 -*-
"""可复现构建入口。"""
from pathlib import Path
import PyInstaller.__main__

root = Path(__file__).resolve().parent
PyInstaller.__main__.run([
    str(root / "CampusAuthApp.spec"),
    "--noconfirm", "--clean",
    "--distpath", str(root / "dist"),
    "--workpath", str(root / "build"),
])
print("输出：%s" % (root / "dist" / "CampusAuthApp.exe"))
