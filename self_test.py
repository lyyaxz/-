# -*- coding: utf-8 -*-
"""无认证、无计划任务变更的可重复自检。--network 追加真实网络探测。"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))


def ok(label):
    print("[PASS] " + label, flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--network", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="campus-auth-test-") as temp:
        os.environ["LOCALAPPDATA"] = temp
        from app.paths import ensure_runtime, watchdog_dir
        from app import core
        from app.tasks import _task_xml

        wd = ensure_runtime()
        assert (wd / "campus_watchdog.py").is_file()
        assert (wd / "campus_native_login.py").is_file()
        ok("运行目录部署")

        store = core.ConfigStore()
        cfg = store.load()
        store.save({"probe_interval": cfg["probe_interval"]})
        assert store.load()["probe_interval"] == cfg["probe_interval"]
        try:
            store.save({"probe_interval": 1})
            raise AssertionError("非法周期未被拒绝")
        except ValueError:
            pass
        ok("配置读写与参数校验")

        import cred_store
        key = cred_store.get_flag_key()
        line = cred_store.make_flag_line(time.strftime("%Y-%m-%d %H:%M:%S"),
                                         "100.96.169.128", key)
        assert cred_store.verify_flag(line, key)[0]
        assert not cred_store.verify_flag(line + "0", key)[0]
        ok("DPAPI 密钥、签名与篡改拒绝")

        core.set_paused(True)
        assert core.is_paused()
        core.set_paused(False)
        assert not core.is_paused()
        ok("应用暂停开关")

        for name, worker in ((core.APP_WATCHDOG_TASK, "watchdog"),
                             (core.APP_GUARD_TASK, "guard")):
            ET.fromstring(_task_xml(name, worker))
        ok("计划任务 XML 结构")

        env = dict(os.environ, PYTHONUNBUFFERED="1")
        result = subprocess.run([sys.executable, str(ROOT / "main.py"),
                                 "--worker", "guard", "--", "--check-only"],
                                cwd=ROOT, env=env, capture_output=True, timeout=45)
        assert result.returncode == 4, result.returncode
        ok("guard worker 单次模式与退出码")

        if args.network:
            snapshot = core.probe_snapshot(include_wan=False)
            assert snapshot["state"] in {"online", "need_auth", "not_campus", "net_down"}
            print("[INFO] 网络探测：%s" % snapshot, flush=True)
            ok("真实网络探测")

        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from PySide6.QtWidgets import QApplication
        from app.ui import MainWindow, QSS
        app = QApplication([])
        app.setStyleSheet(QSS)
        window = MainWindow()
        for timer in (window.local_timer, window.probe_timer,
                      window.task_timer, window.log_timer):
            timer.stop()
        assert window.stack.count() == 5
        for i in range(window.stack.count()):
            window.stack.setCurrentIndex(i)
            app.processEvents()
        window.exiting = True
        window.tray.hide()
        window.close()
        app.processEvents()
        ok("五个界面离屏加载")

    print("\n全部自检通过；未打开认证窗口，未安装或修改任何计划任务。", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
