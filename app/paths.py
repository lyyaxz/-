# -*- coding: utf-8 -*-
"""开发/打包统一的资源与运行目录。

打包资源只读；脚本、profile、配置和日志在首次运行时复制到
%LOCALAPPDATA%\\CampusAuthApp，升级只覆盖程序文件，不覆盖用户配置。
"""
from __future__ import annotations
import os
import sys
import shutil
from pathlib import Path

APP_DIR_NAME = "CampusAuthApp"


def resource_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent.parent


def runtime_root() -> Path:
    base = os.environ.get("LOCALAPPDATA")
    if not base:
        base = str(Path.home() / "AppData" / "Local")
    return Path(base) / APP_DIR_NAME


def watchdog_dir() -> Path:
    return runtime_root() / "campus_watchdog"


def config_path() -> Path:
    return watchdog_dir() / "config.json"


def pause_path() -> Path:
    return watchdog_dir() / "autologin.paused"


def ensure_runtime() -> Path:
    """部署可写副本，返回脚本目录。失败时抛带中文说明的异常。"""
    src = resource_root() / "campus_watchdog"
    dst = watchdog_dir()
    if not src.is_dir():
        raise RuntimeError("缺少 campus_watchdog 程序目录：%s" % src)
    dst.mkdir(parents=True, exist_ok=True)

    # 程序脚本与标定文件可以升级；凭据、配置、日志和浏览器数据不覆盖。
    protected = {"config.json", "flag_key.bin", "campus_watchdog.pid",
                 "campus_watchdog.heartbeat", "autologin.paused"}
    for item in src.rglob("*"):
        rel = item.relative_to(src)
        if any(part in {"__pycache__", ".idea", "_debug", "_edge_auth_profile"}
               for part in rel.parts):
            continue
        target = dst / rel
        if item.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            continue
        if item.suffix.lower() in {".log", ".pid", ".heartbeat", ".pcapng"}:
            continue
        if item.name in protected and target.exists():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        # 仅在内容不同或目标缺失时写入，避免每次启动都改动文件时间。
        if not target.exists() or item.read_bytes() != target.read_bytes():
            shutil.copy2(item, target)

    config = dst / "config.json"
    if not config.exists():
        shutil.copy2(src / "config.json", config)
    sys.path.insert(0, str(dst))
    return dst


def script_path(name: str) -> Path:
    return ensure_runtime() / name


def open_in_explorer(path: Path) -> None:
    os.startfile(str(path))  # type: ignore[attr-defined]
