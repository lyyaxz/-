# -*- coding: utf-8 -*-
"""
desktop_auth.py —— V2.0 独立桌面认证模块（G2）

核心思想（开发文档 3.2）：
    在一个会话内新建桌面对象 campus-auth，把认证线程切到该桌面，
    Edge 认证窗口、截图定位、SendInput 输入全部发生在新桌面上；
    主线程始终留在原桌面，全程不调用 SwitchDesktop，输入桌面不变，
    用户在主桌面上看到的内容完全不变。

对外接口：
    run_on_isolated_desktop(fn, *args, **kwargs)
        在新桌面上执行 fn（通常是 native_login._run），返回 fn 的返回值。
        任何一步失败抛 DesktopAuthError（带 reason 属性），由调用方决定是否降级。

    is_input_desktop_locked() -> bool
        输入桌面是否处于锁屏/屏保（名称非 Default/Winlogon），用于跳过认证。

    enum_desktop_windows() -> list[int]
        枚举当前线程桌面的顶层窗口句柄（按桌面限定，避免误关用户窗口）。

降级相关异常由调用方 campus_native_login 处理：
    DesktopCreateFail / DesktopNoWindow / DesktopLocked
"""
import os
import ctypes
import subprocess
import threading
import time
from ctypes import wintypes

BASE = os.path.dirname(os.path.abspath(__file__))
DESKTOP_LOG = os.path.join(BASE, "desktop_auth.log")

DESKTOP_NAME = "campus-auth"
GENERIC_ALL = 0x10000000
DESKTOP_READOBJECTS = 0x0001
READ_CONTROL = 0x00020000

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

user32.CreateDesktopW.restype = wintypes.HANDLE
user32.CreateDesktopW.argtypes = [wintypes.LPCWSTR, wintypes.LPVOID, wintypes.LPVOID,
                                  wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID]
user32.OpenDesktopW.restype = wintypes.HANDLE
user32.OpenDesktopW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
user32.SetThreadDesktop.argtypes = [wintypes.HDWP]
user32.GetThreadDesktop.restype = wintypes.HDWP
user32.GetThreadDesktop.argtypes = [wintypes.DWORD]
user32.CloseDesktop.argtypes = [wintypes.HDWP]
user32.OpenInputDesktop.restype = wintypes.HDWP
user32.OpenInputDesktop.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
user32.GetUserObjectInformationW.argtypes = [wintypes.HANDLE, ctypes.c_int,
                                             wintypes.LPVOID, wintypes.DWORD,
                                             ctypes.POINTER(wintypes.DWORD)]
kernel32.GetCurrentThreadId.restype = wintypes.DWORD


class DesktopAuthError(Exception):
    """独立桌面认证失败，reason 供降级判定。"""

    def __init__(self, reason, detail=""):
        super().__init__("%s: %s" % (reason, detail))
        self.reason = reason
        self.detail = detail


class DesktopCreateFail(DesktopAuthError):
    def __init__(self, detail=""):
        super().__init__("DESKTOP_CREATE_FAIL", detail)


class DesktopNoWindow(DesktopAuthError):
    def __init__(self, detail=""):
        super().__init__("DESKTOP_NO_WINDOW", detail)


class DesktopLocked(DesktopAuthError):
    def __init__(self, detail=""):
        super().__init__("DESKTOP_LOCKED", detail)


def _log(event, detail=""):
    line = "[%s] %s: %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), event, detail)
    try:
        with open(DESKTOP_LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


# 线程本地：记录子线程所在桌面，供 native_login.window 枚举/截图使用
_tls = threading.local()


def current_desktop_handle():
    """返回当前线程桌面句柄（子线程内为 campus-auth，否则 None）。"""
    return getattr(_tls, "desktop", None)


def _input_desktop_name():
    """返回当前输入桌面名称（Default / Winlogon / Screen-saver ...）。"""
    h = user32.OpenInputDesktop(0, False, READ_CONTROL)
    if not h:
        return None
    try:
        buf = ctypes.create_unicode_buffer(256)
        needed = wintypes.DWORD()
        UOI_NAME = 2
        ok = user32.GetUserObjectInformationW(h, UOI_NAME, buf,
                                              ctypes.sizeof(buf),
                                              ctypes.byref(needed))
        return buf.value if ok else None
    finally:
        user32.CloseDesktop(h)


def is_input_desktop_locked():
    """锁屏/屏保判定：输入桌面非 Default 即视为不可用（开发文档 3.6）。"""
    name = _input_desktop_name()
    if name is None:
        return True
    return name.lower() not in ("default",)


ENUMWINDOWSPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


def enum_desktop_windows():
    """枚举当前线程桌面上的可见顶层窗口句柄。"""
    out = []

    def cb(hwnd, lparam):
        if user32.IsWindowVisible(hwnd):
            out.append(hwnd)
        return True

    callback = ENUMWINDOWSPROC(cb)
    # EnumDesktopWindows 作用于当前线程桌面；先确保线程已切到目标桌面
    user32.EnumDesktopWindows(None, callback, 0)
    return out


user32.GetProcessWindowStation.restype = wintypes.HANDLE


class _STARTUPINFOW(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD), ("lpReserved", wintypes.LPWSTR),
        ("lpDesktop", wintypes.LPWSTR), ("lpTitle", wintypes.LPWSTR),
        ("dwX", wintypes.DWORD), ("dwY", wintypes.DWORD),
        ("dwXSize", wintypes.DWORD), ("dwYSize", wintypes.DWORD),
        ("dwXCountChars", wintypes.DWORD), ("dwYCountChars", wintypes.DWORD),
        ("dwFillAttribute", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
        ("wShowWindow", wintypes.WORD), ("cbReserved2", wintypes.WORD),
        ("lpReserved2", ctypes.c_void_p), ("hStdInput", wintypes.HANDLE),
        ("hStdOutput", wintypes.HANDLE), ("hStdError", wintypes.HANDLE),
    ]


class _PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [("hProcess", wintypes.HANDLE), ("hThread", wintypes.HANDLE),
                ("dwProcessId", wintypes.DWORD), ("dwThreadId", wintypes.DWORD)]


kernel32.CreateProcessW.restype = wintypes.BOOL
kernel32.CreateProcessW.argtypes = [
    wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.c_void_p, ctypes.c_void_p,
    wintypes.BOOL, wintypes.DWORD, ctypes.c_void_p, wintypes.LPCWSTR,
    ctypes.POINTER(_STARTUPINFOW), ctypes.POINTER(_PROCESS_INFORMATION)]
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]


def _uoi_name(handle):
    buf = ctypes.create_unicode_buffer(256)
    needed = wintypes.DWORD()
    ok = user32.GetUserObjectInformationW(handle, 2, buf,
                                          ctypes.sizeof(buf),
                                          ctypes.byref(needed))
    return buf.value if ok else None


def current_desktop_full_name():
    """返回当前线程桌面的完整名，如 'WinSta0\\campus-auth'。"""
    hdesk = user32.GetThreadDesktop(kernel32.GetCurrentThreadId())
    dname = _uoi_name(hdesk) if hdesk else None
    if not dname:
        return None
    hws = user32.GetProcessWindowStation()
    ws = (_uoi_name(hws) if hws else None) or "WinSta0"
    return "%s\\%s" % (ws, dname)


def spawn_on_current_desktop(args, cwd=None):
    """把子进程直接创建在当前线程桌面上，返回 pid。

    为什么不用 subprocess：CreateProcess 的 lpDesktop 为空时子进程继承的是
    **父进程**的桌面（总是主桌面 Default），SetThreadDesktop 只影响调用线程，
    结果 Edge 窗口落在用户主桌面而独立桌面里空无一物。必须显式用
    STARTUPINFO.lpDesktop 指定线程所在桌面，窗口才会出现在独立桌面上。
    """
    desktop = current_desktop_full_name()
    if not desktop:
        raise DesktopCreateFail("无法取得当前线程桌面名")
    si = _STARTUPINFOW()
    si.cb = ctypes.sizeof(_STARTUPINFOW)
    si.lpDesktop = desktop
    pi = _PROCESS_INFORMATION()
    cmdline = ctypes.create_unicode_buffer(subprocess.list2cmdline(args))
    ok = kernel32.CreateProcessW(args[0], cmdline, None, None, False, 0,
                                 None, cwd, ctypes.byref(si), ctypes.byref(pi))
    if not ok:
        err = ctypes.get_last_error()
        raise OSError(err, "CreateProcessW 失败 (desktop=%s, err=%d)" % (desktop, err))
    try:
        return int(pi.dwProcessId)
    finally:
        kernel32.CloseHandle(pi.hThread)
        kernel32.CloseHandle(pi.hProcess)


def run_on_isolated_desktop(fn, *args, **kwargs):
    """在新桌面上执行 fn，返回 fn 的返回值。全程不切换输入桌面。

    步骤（开发文档 3.3）：
        1. 记录当前线程桌面 hOld = GetThreadDesktop(GetCurrentThreadId())
        2. hNew = CreateDesktopW("campus-auth", ..., GENERIC_ALL, ...)
        3. 新线程：SetThreadDesktop(hNew) -> fn(*args) -> flush -> SetThreadDesktop(hOld)
        4. 主线程 join 新线程 -> CloseDesktop(hNew)
    """
    if is_input_desktop_locked():
        _log("DESKTOP_LOCKED", "输入桌面=%r，本轮不认证" % _input_desktop_name())
        raise DesktopLocked("输入桌面非 Default，等待解锁")

    h_old = user32.GetThreadDesktop(kernel32.GetCurrentThreadId())
    h_new = user32.CreateDesktopW(DESKTOP_NAME, None, None, 0, GENERIC_ALL, None)
    if not h_new:
        err = ctypes.get_last_error()
        _log("DESKTOP_CREATE_FAIL", "GetLastError=%d" % err)
        raise DesktopCreateFail("GetLastError=%d" % err)

    result = {"value": None, "error": None}

    def worker():
        try:
            if not user32.SetThreadDesktop(h_new):
                raise DesktopCreateFail("SetThreadDesktop 失败 GetLastError=%d"
                                        % ctypes.get_last_error())
            _tls.desktop = h_new
            result["value"] = fn(*args, **kwargs)
        except BaseException as e:  # 子进程/认证逻辑的任何异常都回传
            result["error"] = e
        finally:
            _tls.desktop = None
            try:
                user32.SetThreadDesktop(h_old)
            except Exception:
                pass

    t = threading.Thread(target=worker, name="campus-auth-desktop", daemon=False)
    try:
        t.start()
        t.join()
    finally:
        try:
            user32.CloseDesktop(h_new)
        except Exception:
            pass

    if result["error"] is not None:
        raise result["error"]
    return result["value"]
