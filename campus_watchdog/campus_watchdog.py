# -*- coding: utf-8 -*-
"""
校园网掉线自动重连服务 —— 看门狗（Windows 常驻，V2.0）

职责（开发文档 1.4 不动原则）：
  - 每 probe_interval 秒轻量探测外网（是否被劫持到 Portal），轮询为兜底；
  - 网络状态事件（网卡/IP 变化、睡眠恢复、解锁）到达时立即唤醒一次探测；
  - 掉线且确认处于校园网环境时写 **v2 签名标志**，由 guard 消费执行认证；
  - 非校园网环境（热点/家里宽带/其他路由）一律跳过，不弹窗、不提交凭证；
  - 开机自启由计划任务 CampusAuthWatchdog 负责。

V2.0 改造：
  G1 标志文件加 HMAC-SHA256 签名（cred_store），写前防重入；
  G4 事件触发 + 去抖，wake.wait 替代固定 sleep，周期读 config.json。
"""
import sys
import os
import time
import json
import threading
import subprocess

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import cred_store

LOG = os.path.join(BASE, "campus_watchdog.log")
AUTH_LOG = os.path.join(BASE, "campus_autologin.log")
PIDFILE = os.path.join(BASE, "campus_watchdog.pid")
HB_FILE = os.path.join(BASE, "campus_watchdog.heartbeat")
FLAG = os.path.join(BASE, "need_login.flag")
CONFIG_PATH = os.path.join(BASE, "config.json")

# 内置默认值：config.json 缺失或损坏时与 V1.0 行为一致
DEFAULTS = {
    "probe_interval": 120,
    "event_driven": True,
    "event_debounce": 10,
    "bras_settle_wait": 45,
    "flag_ttl": 900,
    "allow_legacy_flag": 0,
    "log_max_bytes": 524288,
}
PORTAL_KEYWORD = "218.200.239.185"
CAMPUS_GW = "192.168.8.1"         # MT5000 管理地址（校园网专属网关）
CAMPUS_SSH_PORT = 1024
CAMPUS_WAN_NET = "100.64.0.0/10"  # 校园网 BRAS 分配给 MT5000 WAN 的 CGN 段

wake = threading.Event()
_session_hwnd = None      # 电源/会话事件隐藏窗口句柄（测试可 PostMessage）
_last_probe_ts = 0.0
_lock = threading.Lock()
CFG = {}


def load_config():
    """读取统一配置文件，缺项用内置默认值补齐。"""
    global CFG
    cfg = dict(DEFAULTS)
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            user = json.load(f)
        if isinstance(user, dict):
            cfg.update({k: v for k, v in user.items() if k in DEFAULTS})
    except Exception as e:
        log("CONFIG_LOAD_FAIL: %r（使用默认值）" % e)
    CFG = cfg
    return cfg


def log(msg):
    line = "[%s] %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg)
    print(line)
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def rotate_log():
    try:
        if os.path.getsize(LOG) > CFG.get("log_max_bytes", 524288):
            os.remove(LOG)
    except Exception:
        pass


def heartbeat():
    """写心跳文件，供 guard 判定本进程存活。"""
    try:
        with open(HB_FILE, "w", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S"))
    except Exception:
        pass


def probe_online():
    """探测外网。True=在线，False=掉线（被劫持或网络不通）。"""
    import urllib.request
    import urllib.error
    req = urllib.request.Request(
        "http://www.baidu.com/",
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0.0.0"},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return PORTAL_KEYWORD not in resp.geturl()
    except urllib.error.HTTPError as e:
        return PORTAL_KEYWORD not in (e.geturl() or "")
    except Exception:
        return False


def pid_alive(pid):
    """Windows 下可靠的进程存活检查。禁止 os.kill(pid,0)：本机实测会误杀目标。"""
    import ctypes
    k = ctypes.windll.kernel32
    h = k.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    try:
        code = ctypes.c_ulong(0)
        if not k.GetExitCodeProcess(h, ctypes.byref(code)):
            return False
        return code.value == 259           # STILL_ACTIVE
    finally:
        k.CloseHandle(h)


def single_instance():
    if os.path.exists(PIDFILE):
        try:
            pid = int(open(PIDFILE, encoding="utf-8").read().strip())
            if pid_alive(pid):
                return False
        except Exception:
            pass
    try:
        with open(PIDFILE, "w", encoding="utf-8") as f:
            f.write(str(os.getpid()))
        return True
    except Exception:
        return True


def refresh_mt5000_network():
    """登录后刷新 MT5000 连接跟踪与 DNS（原逻辑不变）。"""
    import paramiko
    try:
        c = paramiko.SSHClient()
        c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        k = paramiko.Ed25519Key.from_private_key_file(
            r"C:\Users\Xz\.ssh\mt5000_ed25519")
        c.connect("192.168.8.1", port=1024, username="root", pkey=k,
                  timeout=10, allow_agent=False, look_for_keys=False)
        _, out, err = c.exec_command(
            "conntrack -F 2>/dev/null; /etc/init.d/dnsmasq restart > /dev/null 2>&1; "
            "echo REFRESHED", timeout=30)
        o = out.read().decode(errors="replace").strip()
        c.close()
        log("MT5000_NET_REFRESH: %s" % o)
        return "REFRESHED" in o
    except Exception as e:
        log("MT5000_REFRESH_FAIL: %r" % e)
        return False


def portal_reachable():
    """认证服务器 TCP 8888 可达性。"""
    import socket
    try:
        s = socket.create_connection(("218.200.239.185", 8888), timeout=6)
        s.close()
        return True
    except Exception:
        return False


def get_wlanuserip():
    """从 MT5000 获取 wlanuserip（原逻辑不变）。"""
    import paramiko
    import re
    try:
        c = paramiko.SSHClient()
        c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        k = paramiko.Ed25519Key.from_private_key_file(
            r"C:\Users\Xz\.ssh\mt5000_ed25519")
        c.connect("192.168.8.1", port=1024, username="root", pkey=k,
                  timeout=10, allow_agent=False, look_for_keys=False)
        _, out, _ = c.exec_command(
            "u=$(curl -s -L -m 8 -o /dev/null -w '%{url_effective}' "
            "-A 'Mozilla/5.0 Chrome/131' http://www.baidu.com/ 2>/dev/null | "
            "sed -n 's/.*wlanuserip=\\([^&]*\\).*/\\1/p'); "
            "if [ -n \"$u\" ]; then echo $u; else "
            "ip addr show eth1 | grep 'inet ' | awk '{print $2}' | cut -d/ -f1; fi",
            timeout=25)
        ip = out.read().decode(errors="replace").strip()
        c.close()
        if re.match(r"^\d{1,3}(\.\d{1,3}){3}$", ip):
            log("WLANUSERIP=%s (from MT5000)" % ip)
            return ip
        log("WLANUSERIP_INVALID: %r" % ip)
    except Exception as e:
        log("GET_WLANIP_SSH_FAIL: %r" % e)
    return None


def mt5000_reachable():
    """本机是否接在 MT5000 后面（校园网环境最强判据）。"""
    import socket
    try:
        s = socket.create_connection((CAMPUS_GW, CAMPUS_SSH_PORT), timeout=3)
        s.close()
        return True
    except Exception:
        return False


def is_campus_wan_ip(ip):
    import ipaddress
    try:
        return ipaddress.IPv4Address(ip) in ipaddress.IPv4Network(CAMPUS_WAN_NET)
    except Exception:
        return False


def campus_environment():
    """三重守门：MT5000 在线 + WAN 属校园网段（Portal 劫持由主循环保证）。"""
    if not mt5000_reachable():
        return False, "MT5000(%s:%d) 不可达，非校园网环境" % (CAMPUS_GW, CAMPUS_SSH_PORT), ""
    ip = get_wlanuserip()
    if not ip or not is_campus_wan_ip(ip):
        return False, "WAN 地址 %r 不属校园网 %s 段" % (ip, CAMPUS_WAN_NET), ip or ""
    return True, "MT5000 在线且 WAN=%s 属校园网段" % ip, ip


# ==================== G4：网络状态事件触发 ====================
def _input_desktop_name():
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    u.OpenInputDesktop.restype = wintypes.HANDLE
    h = u.OpenInputDesktop(0, False, 0x00020000)
    if not h:
        return None
    try:
        buf = ctypes.create_unicode_buffer(256)
        need = wintypes.DWORD()
        ok = u.GetUserObjectInformationW(h, 2, buf, ctypes.sizeof(buf),
                                         ctypes.byref(need))
        return buf.value if ok else None
    finally:
        u.CloseDesktop(h)


def _on_event(kind):
    """事件到达：去抖后唤醒主循环的一次探测。"""
    global _last_probe_ts
    debounce = float(CFG.get("event_debounce", 10))
    now = time.monotonic()
    with _lock:
        if now - _last_probe_ts < debounce:
            log("EVENT_DEBOUNCED: %s 在 %.0fs 去抖窗口内合并" % (kind, debounce))
            return
        _last_probe_ts = now
    log("EVENT_WAKE: %s" % kind)
    wake.set()


def _wmi_event_listener():
    """WMI 事件：网卡连接状态变化 / IP 地址变化。失败则退化为纯轮询。

    注意：WMI 订阅线程必须各自 pythoncom.CoInitialize 并独立连接，
    否则 ExecNotificationQuery 会抛 CO_E_NOTINITIALIZED（0x800401F0）。
    """
    queries = [
        ("NET_ADAPTER",
         "SELECT * FROM __InstanceModificationEvent WITHIN 2 WHERE "
         "TargetInstance ISA 'Win32_NetworkAdapter' AND "
         "TargetInstance.NetConnectionStatus <> PreviousInstance.NetConnectionStatus"),
        ("IP_CHANGE",
         "SELECT * FROM __InstanceModificationEvent WITHIN 2 WHERE "
         "TargetInstance ISA 'Win32_NetworkAdapterConfiguration' AND "
         "TargetInstance.IPEnabled = True"),
    ]

    def sub(kind, query):
        try:
            import pythoncom
            pythoncom.CoInitialize()
        except Exception:
            pythoncom = None
        try:
            import win32com.client
            locator = win32com.client.Dispatch("WbemScripting.SWbemLocator")
            svc = locator.ConnectServer(".", "root\\cimv2")
            src = svc.ExecNotificationQuery(query)
            log("EVENT_SUB_READY[%s]" % kind)
            while True:
                src.NextEvent()
                _on_event(kind)
        except Exception as e:
            log("EVENT_SUB_END[%s]: %r" % (kind, e))
        finally:
            if pythoncom is not None:
                try:
                    pythoncom.CoUninitialize()
                except Exception:
                    pass

    try:
        for kind, q in queries:
            threading.Thread(target=sub, args=(kind, q),
                             name="wmi-" + kind, daemon=True).start()
        log("EVENT_LISTENER: WMI 订阅已启动")
    except Exception as e:
        log("EVENT_LISTENER_UNAVAILABLE: %r（退化为纯轮询）" % e)


def _session_event_listener():
    """电源恢复(WMPOWERBROADCAST) 与解锁(WTS_SESSION_UNLOCK)：隐藏窗口消息循环。

    要点：
      - 用隐藏的普通顶层窗口（不是 message-only）：WM_POWERBROADCAST 是广播消息，
        HWND_MESSAGE 窗口收不到；
      - 用 ctypes 定义 WNDCLASSW/WNDPROC（wintypes 没有 WNDCLASS）。
    """
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    k32 = ctypes.windll.kernel32
    WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT,
                                 wintypes.WPARAM, wintypes.LPARAM)

    class WNDCLASSW(ctypes.Structure):
        _fields_ = [
            ("style", wintypes.UINT),
            ("lpfnWndProc", WNDPROC),
            ("cbClsExtra", ctypes.c_int),
            ("cbWndExtra", ctypes.c_int),
            ("hInstance", wintypes.HINSTANCE),
            ("hIcon", wintypes.HICON),
            ("hCursor", wintypes.HANDLE),
            ("hbrBackground", wintypes.HBRUSH),
            ("lpszMenuName", wintypes.LPCWSTR),
            ("lpszClassName", wintypes.LPCWSTR),
        ]

    def wndproc(hwnd, msg, wparam, lparam):
        try:
            WM_POWERBROADCAST = 0x0218
            PBT_APMRESUMEAUTOMATIC = 0x0012
            PBT_APMRESUMESUSPEND = 0x0007
            WM_WTSSESSION_CHANGE = 0x02B1
            WTS_SESSION_UNLOCK = 0x0008
            if msg == WM_POWERBROADCAST and wparam in (PBT_APMRESUMEAUTOMATIC,
                                                       PBT_APMRESUMESUSPEND):
                _on_event("PBT_APMRESUMEAUTOMATIC")
            elif msg == WM_WTSSESSION_CHANGE and wparam == WTS_SESSION_UNLOCK:
                _on_event("WTS_SESSION_UNLOCK")
        except Exception:
            pass
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    user32.DefWindowProcW.restype = ctypes.c_ssize_t
    user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT,
                                      wintypes.WPARAM, wintypes.LPARAM]
    user32.RegisterClassW.argtypes = [ctypes.c_void_p]
    user32.RegisterClassW.restype = ctypes.c_ushort
    user32.CreateWindowExW.restype = ctypes.c_void_p
    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
    user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND,
                                   wintypes.UINT, wintypes.UINT]
    user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]

    proc = WNDPROC(wndproc)
    hinst = k32.GetModuleHandleW(None)
    wc = WNDCLASSW()
    wc.lpfnWndProc = proc
    wc.hInstance = hinst
    wc.lpszClassName = "CampusWatchdogEvent"
    atom = user32.RegisterClassW(ctypes.byref(wc))
    if not atom:
        err = ctypes.GetLastError()
        if err != 1410:   # ERROR_CLASS_ALREADY_EXISTS
            raise ctypes.WinError(err)
    hwnd = user32.CreateWindowExW(
        0, "CampusWatchdogEvent", "campus-watchdog-events", 0,
        0, 0, 0, 0, None, None, hinst, None)
    if not hwnd:
        raise ctypes.WinError(ctypes.GetLastError())
    global _session_hwnd
    _session_hwnd = hwnd
    try:
        wts_ok = ctypes.windll.wtsapi32.WTSRegisterSessionNotification(
            wintypes.HWND(hwnd), 0)
    except Exception as e:
        wts_ok = 0
        log("WTS_REGISTER_FAIL: %r" % e)
    log("EVENT_LISTENER: 电源/会话事件窗口已注册 (hwnd=0x%x wts=%s)"
        % (hwnd, bool(wts_ok)))
    msg = wintypes.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        user32.TranslateMessage(ctypes.byref(msg))
        user32.DispatchMessageW(ctypes.byref(msg))


def event_listener():
    """事件监听总入口（线程）；两类订阅互相独立，任一失败不影响另一类。"""
    if CFG.get("event_driven", True):
        _wmi_event_listener()
        threading.Thread(target=_session_event_listener,
                         name="session-event", daemon=True).start()
    else:
        log("EVENT_LISTENER: event_driven=false，纯轮询模式")


# ==================== G1：写签名标志 ====================
def write_flag(ip):
    """写 v2 签名标志；标志已存在则不重复写（防重入，开发文档 5.2）。"""
    if os.path.exists(FLAG):
        log("LOGIN_FLAG_SKIP: 标志已存在，避免重复写入")
        return False
    try:
        key = cred_store.get_flag_key()
    except cred_store.FlagKeyUnavailable as e:
        log("FLAG_KEY_UNAVAILABLE: %s，本轮不写标志" % e)
        return False
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    line = cred_store.make_flag_line(ts, ip, key)
    try:
        with open(FLAG, "w", encoding="utf-8") as f:
            f.write(line)
        # 只记录 HMAC 前 8 位
        log("LOGIN_FLAG_SIGNED: ip=%s hmac8=%s" % (ip, _hmac8(line.split("|")[4])))
        return True
    except Exception as e:
        log("LOGIN_FLAG_WRITE_FAIL: %r" % e)
        return False


def _hmac8(mac):
    return (mac or "")[:8]


def _input_desktop_locked():
    try:
        name = _input_desktop_name()
        return name is not None and name.lower() != "default"
    except Exception:
        return False


# ==================== 主循环 ====================
def main():
    if not single_instance():
        log("another instance running, exit")
        return
    load_config()
    rotate_log()
    interval = int(CFG.get("probe_interval", 120))
    log("watchdog started, interval=%ds event_driven=%s"
        % (interval, CFG.get("event_driven", True)))
    event_listener()

    while True:
        heartbeat()
        try:
            if probe_online():
                pass    # 在线，静默
            elif not portal_reachable():
                log("OFFLINE_NET_DOWN (portal unreachable), skip login this round")
            elif not mt5000_reachable():
                log("SKIP_NOT_CAMPUS (MT5000 unreachable), skip login this round")
            elif _input_desktop_locked():
                log("DESKTOP_LOCKED: 输入桌面非 Default，本轮不认证，等待解锁事件")
            else:
                log("OFFLINE_DETECTED (portal reachable), waiting %ss for BRAS to settle"
                    % CFG.get("bras_settle_wait", 45))
                time.sleep(int(CFG.get("bras_settle_wait", 45)))
                refresh_mt5000_network()
                heartbeat()
                env_ok, why, wlanip = campus_environment()
                if not env_ok:
                    log("SKIP_NOT_CAMPUS: %s" % why)
                elif write_flag(wlanip):
                    log("CAMPUS_ENV_OK: %s" % why)
                    log("LOGIN_FLAG_WRITTEN ip=%s (guard will run login)" % wlanip)
        except Exception as e:
            log("CYCLE_ERROR: %r" % e)
        with _lock:
            _last_probe_ts = time.monotonic()
        wake.wait(timeout=interval)   # 事件可提前唤醒；无事件退化为轮询
        wake.clear()


if __name__ == "__main__":
    main()
