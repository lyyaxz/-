# -*- coding: utf-8 -*-
"""无界面后台 worker：watchdog / guard / auth。

打包后 guard 仍通过同一 exe 启动子进程，避免把 exe 当 Python 解释器调用。
"""
from __future__ import annotations
import runpy
import sys
from .paths import script_path


def run_worker(kind: str, args: list[str]) -> int:
    if kind == "selftest":
        return _security_ocr_selftest()
    scripts = {
        "watchdog": "campus_watchdog.py",
        "guard": "campus_guard.py",
        "auth": "campus_native_login.py",
        "calibrate": "calibrate_profile.py",
    }
    if kind not in scripts:
        print("未知 worker：%s" % kind, file=sys.stderr, flush=True)
        return 2
    path = script_path(scripts[kind])
    sys.path.insert(0, str(path.parent))
    sys.argv = [str(path)] + list(args)
    # 原脚本内的 sys.exit() 会原样成为本进程退出码。
    runpy.run_path(str(path), run_name="__main__")
    return 0


def _security_ocr_selftest() -> int:
    """在打包进程内真实加载 DPAPI、OpenCV、ddddocr 与 onnxruntime。"""
    import time
    from .paths import ensure_runtime
    directory = ensure_runtime()
    sys.path.insert(0, str(directory))
    import cred_store
    key = cred_store.get_flag_key()
    line = cred_store.make_flag_line(time.strftime("%Y-%m-%d %H:%M:%S"),
                                     "100.96.169.128", key)
    assert cred_store.verify_flag(line, key)[0]
    assert not cred_store.verify_flag(line + "0", key)[0]
    import cv2
    import numpy as np
    import ddddocr
    image = np.full((48, 160, 3), 255, dtype=np.uint8)
    cv2.putText(image, "A1b2", (12, 35), cv2.FONT_HERSHEY_SIMPLEX,
                1.0, (0, 0, 0), 2, cv2.LINE_AA)
    ok, buf = cv2.imencode(".png", image)
    assert ok
    raw = ddddocr.DdddOcr(show_ad=False).classification(buf.tobytes())
    assert isinstance(raw, str)
    print("SECURITY_AND_OCR_SELFTEST_OK", flush=True)
    return 0
