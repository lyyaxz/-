# -*- coding: utf-8 -*-
"""应用入口与单实例通信。"""
from __future__ import annotations

import os
import sys


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--worker" in argv:
        i = argv.index("--worker")
        if i + 1 >= len(argv):
            return 2
        kind = argv[i + 1]
        rest = argv[i + 2:]
        if rest and rest[0] == "--":
            rest = rest[1:]
        from .worker import run_worker
        return run_worker(kind, rest)

    if "--version" in argv:
        from . import __version__
        print(__version__)
        return 0

    # Qt 只在交互界面分支导入，后台 worker 保持轻量。
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QFont
    from PySide6.QtNetwork import QLocalServer, QLocalSocket
    from PySide6.QtWidgets import QApplication, QMessageBox

    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "GongZhihao.CampusAuthApp.2.0")
        except Exception:
            pass

    app = QApplication(sys.argv[:1])
    app.setApplicationName("CampusAuthApp")
    app.setApplicationDisplayName("校园网自动重连")
    app.setOrganizationName("CampusAuth")
    app.setQuitOnLastWindowClosed(False)
    app.setFont(QFont("Microsoft YaHei UI", 10))

    server_name = "CampusAuthApp-GUI-7f3a91c2"
    probe = QLocalSocket()
    probe.connectToServer(server_name)
    if probe.waitForConnected(250):
        probe.write(b"show")
        probe.flush()
        probe.waitForBytesWritten(250)
        return 0
    QLocalServer.removeServer(server_name)
    server = QLocalServer()
    if not server.listen(server_name):
        QMessageBox.warning(None, "校园网自动重连", "单实例服务启动失败：%s" % server.errorString())
        return 1

    from .ui import MainWindow, QSS
    app.setStyleSheet(QSS)
    try:
        window = MainWindow()
    except Exception as e:
        QMessageBox.critical(None, "启动失败", str(e))
        return 1

    def activate_existing():
        socket = server.nextPendingConnection()
        if socket:
            socket.readAll()
            socket.disconnectFromServer()
        window.show_main_no_probe()

    server.newConnection.connect(activate_existing)
    window.show()
    return app.exec()
