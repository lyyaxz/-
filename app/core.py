# -*- coding: utf-8 -*-
"""配置、探测、日志与进程状态。界面之外的功能尽量保持可直接测试。"""
from __future__ import annotations

import csv
import io
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from .paths import ensure_runtime, watchdog_dir, config_path, pause_path

APP_WATCHDOG_TASK = "CampusAuthApp-Watchdog"
APP_GUARD_TASK = "CampusAuthApp-Guard"
LEGACY_TASKS = ("CampusAuthWatchdog", "CampusAuthGuard")
CREATE_NO_WINDOW = 0x08000000


def _hidden_kwargs() -> dict[str, Any]:
    return {"creationflags": CREATE_NO_WINDOW} if os.name == "nt" else {}


def app_command(worker: str | None = None, extra: list[str] | None = None,
                background: bool = False) -> list[str]:
    """返回启动当前应用或其 worker 的命令。background 用于无窗口计划任务。"""
    if getattr(sys, "frozen", False):
        cmd = [sys.executable]
    else:
        main = Path(__file__).resolve().parent.parent / "main.py"
        executable = Path(sys.executable)
        if background:
            pythonw = executable.with_name("pythonw.exe")
            executable = pythonw if pythonw.exists() else executable
        cmd = [str(executable), str(main)]
    if worker:
        cmd += ["--worker", worker]
    if extra:
        cmd += ["--"] + extra
    return cmd


class ConfigStore:
    DEFAULTS = {
        "probe_interval": 120,
        "event_driven": True,
        "event_debounce": 10,
        "bras_settle_wait": 45,
        "guard_interval": 60,
        "flag_ttl": 900,
        "allow_legacy_flag": 0,
        "auth_desktop": "isolated",
        "isolated_profile_dir": "_edge_auth_profile",
        "fallback_to_foreground": True,
        "active_profile": "scunioncmccgxsd44-v1",
        "template_match_threshold": 0.82,
        "log_max_bytes": 524288,
    }

    def load(self) -> dict[str, Any]:
        data = dict(self.DEFAULTS)
        try:
            with config_path().open("r", encoding="utf-8") as f:
                user = json.load(f)
            if isinstance(user, dict):
                data.update(user)
        except FileNotFoundError:
            pass
        except Exception as e:
            raise ValueError("配置文件无法读取：%s" % e) from e
        return data

    def save(self, values: dict[str, Any]) -> None:
        current = self.load()
        current.update(values)
        interval = int(current["probe_interval"])
        settle = int(current["bras_settle_wait"])
        if not 30 <= interval <= 3600:
            raise ValueError("探测周期应在 30～3600 秒之间")
        if not 0 <= settle <= 300:
            raise ValueError("BRAS 等待时间应在 0～300 秒之间")
        if current["auth_desktop"] not in {"isolated", "foreground"}:
            raise ValueError("认证桌面模式无效")
        threshold = float(current["template_match_threshold"])
        if not 0.5 <= threshold <= 0.99:
            raise ValueError("模板匹配阈值应在 0.50～0.99 之间")
        path = config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(".json.tmp")
        temp.write_text(json.dumps(current, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8")
        os.replace(temp, path)


def _watchdog_module():
    ensure_runtime()
    import campus_watchdog as W
    return W


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        return bool(_watchdog_module().pid_alive(pid))
    except Exception:
        return False


def watchdog_status() -> dict[str, Any]:
    directory = watchdog_dir()
    pid_file = directory / "campus_watchdog.pid"
    hb_file = directory / "campus_watchdog.heartbeat"
    pid = 0
    try:
        pid = int(pid_file.read_text(encoding="utf-8").strip())
    except Exception:
        pass
    alive = pid_alive(pid)
    heartbeat_age = None
    heartbeat_text = "无记录"
    try:
        heartbeat_age = max(0, int(time.time() - hb_file.stat().st_mtime))
        heartbeat_text = hb_file.read_text(encoding="utf-8").strip()
    except Exception:
        pass
    healthy = alive and heartbeat_age is not None and heartbeat_age <= 900
    return {"pid": pid, "alive": alive, "healthy": healthy,
            "heartbeat_age": heartbeat_age, "heartbeat": heartbeat_text}


def terminate_watchdog() -> tuple[bool, str]:
    """停止本应用 PID 文件记录的 watchdog，兼容 onefile 的引导/工作双进程。

    先核对进程映像，防止过期 PID 被系统复用后误停其他程序。
    """
    status = watchdog_status()
    pid = int(status["pid"] or 0)
    if not pid or not status["alive"]:
        return True, "应用看门狗未运行"
    if os.name != "nt":
        return False, "仅支持 Windows"
    import ctypes
    from ctypes import wintypes
    k = ctypes.windll.kernel32
    h = k.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED_INFORMATION
    if not h:
        return False, "无法打开应用看门狗进程"
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(buf))
        image = ""
        if k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            image = buf.value
    finally:
        k.CloseHandle(h)
    name = Path(image).name.lower()
    allowed = {"campusauthapp.exe"} if getattr(sys, "frozen", False) else {"python.exe", "pythonw.exe", "campusauthapp.exe"}
    if name not in allowed:
        return False, "PID 对应的是 %s，已拒绝停止" % (name or "未知程序")
    h = k.OpenProcess(0x0001, False, pid)  # PROCESS_TERMINATE
    if not h:
        return False, "没有停止看门狗所需的权限"
    try:
        if not k.TerminateProcess(h, 0):
            return False, "TerminateProcess 调用失败"
    finally:
        k.CloseHandle(h)
    return True, "应用看门狗已停止（PID %d）" % pid


def probe_snapshot(include_wan: bool = True) -> dict[str, Any]:
    """执行一次真实网络探测。可能耗时数十秒，应放在工作线程中。"""
    W = _watchdog_module()
    result: dict[str, Any] = {"checked_at": time.strftime("%Y-%m-%d %H:%M:%S")}
    try:
        result["mt5000"] = bool(W.mt5000_reachable())
    except Exception:
        result["mt5000"] = False
    try:
        result["online"] = bool(W.probe_online())
    except Exception:
        result["online"] = False
    result["portal"] = None
    if not result["online"]:
        try:
            result["portal"] = bool(W.portal_reachable())
        except Exception:
            result["portal"] = False
    result["wan_ip"] = ""
    result["campus_wan"] = False
    if include_wan and result["mt5000"]:
        try:
            ip = W.get_wlanuserip() or ""
            result["wan_ip"] = ip
            result["campus_wan"] = bool(W.is_campus_wan_ip(ip)) if ip else False
        except Exception as e:
            result["wan_error"] = str(e)
    if result["online"]:
        result["state"] = "online"
        result["summary"] = "网络在线"
    elif not result["mt5000"]:
        result["state"] = "not_campus"
        result["summary"] = "非校园网环境，不执行认证"
    elif result["portal"] is False:
        result["state"] = "net_down"
        result["summary"] = "链路不可达，认证无意义"
    else:
        result["state"] = "need_auth"
        result["summary"] = "校园网掉线，需要认证"
    return result


def credential_username() -> str | None:
    """只返回账号供界面显示，不返回或记录密码。"""
    ensure_runtime()
    import cred_store
    try:
        username, _ = cred_store.get_portal_credential()
        return username
    except Exception:
        return None


def save_credential(username: str, password: str) -> None:
    ensure_runtime()
    import cred_store
    cred_store.set_portal_credential(username.strip(), password)


def delete_credential() -> bool:
    ensure_runtime()
    import cred_store
    return bool(cred_store.delete_portal_credential())


def is_paused() -> bool:
    return pause_path().exists()


def set_paused(paused: bool) -> None:
    path = pause_path()
    if paused:
        path.write_text(time.strftime("%Y-%m-%d %H:%M:%S"), encoding="utf-8")
    else:
        try:
            path.unlink()
        except FileNotFoundError:
            pass


LOG_FILES = {
    "看门狗日志": "campus_watchdog.log",
    "认证调度日志": "campus_guard.log",
    "原生认证日志": "campus_native.log",
    "凭据与密钥日志": "cred_store.log",
    "页面标定日志": "profile_loader.log",
}


def log_path(label: str) -> Path:
    return watchdog_dir() / LOG_FILES.get(label, label)


def tail_text(path: Path, max_bytes: int = 128 * 1024) -> str:
    try:
        size = path.stat().st_size
        with path.open("rb") as f:
            if size > max_bytes:
                f.seek(size - max_bytes)
            data = f.read()
        return data.decode("utf-8", errors="replace")
    except FileNotFoundError:
        return ""
    except Exception as e:
        return "[日志读取失败] %s" % e


def recent_events(limit: int = 200) -> list[str]:
    lines: list[str] = []
    for name in ("campus_watchdog.log", "campus_guard.log", "campus_native.log"):
        text = tail_text(watchdog_dir() / name, 48 * 1024)
        lines.extend(x for x in text.splitlines() if x.strip())
    lines.sort(key=lambda x: x[:21])
    return lines[-limit:]


def last_auth_result() -> str:
    for line in reversed(recent_events(500)):
        if "校园网认证成功" in line or "GUARD_LOGIN" in line or "OFFLINE_DETECTED" in line:
            return line
    return "暂无认证记录"


def run_schtasks(args: list[str], timeout: int = 25) -> tuple[bool, str]:
    try:
        r = subprocess.run(["schtasks.exe"] + args, capture_output=True,
                           timeout=timeout, **_hidden_kwargs())
        output = (r.stdout or b"").decode("mbcs", errors="replace").strip()
        error = (r.stderr or b"").decode("mbcs", errors="replace").strip()
        text = output or error
        return r.returncode == 0, text
    except Exception as e:
        return False, str(e)


def task_status(name: str) -> dict[str, Any]:
    ok, text = run_schtasks(["/Query", "/TN", name, "/FO", "CSV", "/NH"])
    if not ok:
        return {"name": name, "exists": False, "status": "未安装", "next_run": "—"}
    try:
        row = next(csv.reader(io.StringIO(text)))
        return {"name": name, "exists": True,
                "next_run": row[1] if len(row) > 1 else "—",
                "status": row[2] if len(row) > 2 else "已安装"}
    except Exception:
        return {"name": name, "exists": True, "status": "已安装", "next_run": "—"}


def all_task_status() -> list[dict[str, Any]]:
    return [task_status(n) for n in (APP_WATCHDOG_TASK, APP_GUARD_TASK) + LEGACY_TASKS]


def start_task(name: str) -> tuple[bool, str]:
    return run_schtasks(["/Run", "/TN", name])


def stop_task(name: str) -> tuple[bool, str]:
    return run_schtasks(["/End", "/TN", name])


def set_legacy_tasks(enabled: bool) -> tuple[bool, str]:
    messages = []
    ok_all = True
    for name in LEGACY_TASKS:
        if not enabled:
            stop_task(name)
        ok, msg = run_schtasks(["/Change", "/TN", name,
                                "/ENABLE" if enabled else "/DISABLE"])
        ok_all = ok_all and ok
        messages.append("%s：%s" % (name, msg))
    return ok_all, "\n".join(messages)
