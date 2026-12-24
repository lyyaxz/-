# -*- coding: utf-8 -*-
"""
campus_guard 守护进程（V2.0）
由计划任务 CampusAuthGuard 每 guard_interval 秒（默认 60）调用一次：
- 消费 need_login.flag：验签（G1）→ 二次守门 → 认证互斥 → 执行认证
- 检查 watchdog 进程是否存活（pid 文件 + 进程句柄 + 心跳新鲜度）
- 任一不满足 -> 重新拉起 watchdog（pythonw 无窗口）

V2.0 改造：
  G1 读标志后验签，非法/过期标志删除或保留并记录对应事件；
  G4 认证互斥体，防止上一轮认证未结束就并发启动下一轮；
  按退出码（0/1/2/3/4/5/6）分类处理，凭据缺失/定位失败不重试。
"""
import os
import sys
import time
import json
import subprocess

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import cred_store

PIDFILE = os.path.join(BASE, "campus_watchdog.pid")
HB_FILE = os.path.join(BASE, "campus_watchdog.heartbeat")
WATCHDOG = os.path.join(BASE, "campus_watchdog.py")
GUARD_LOG = os.path.join(BASE, "campus_guard.log")
FLAG = os.path.join(BASE, "need_login.flag")
AUTH_LOG = os.path.join(BASE, "campus_autologin.log")
AUTOLOGIN = os.path.join(BASE, "campus_native_login.py")
CONFIG_PATH = os.path.join(BASE, "config.json")
PAUSE_FILE = os.path.join(BASE, "autologin.paused")  # Windows 应用“暂停自动认证”开关

DEFAULTS = {
    "flag_ttl": 900,
    "allow_legacy_flag": 0,
    "auth_desktop": "isolated",
    "active_profile": "scunioncmccgxsd44-v1",
}
CFG = dict(DEFAULTS)


def load_config():
    global CFG
    cfg = dict(DEFAULTS)
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            user = json.load(f)
        if isinstance(user, dict):
            cfg.update({k: v for k, v in user.items() if k in DEFAULTS})
    except Exception:
        pass
    CFG = cfg


def log(msg):
    line = "[%s] %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg)
    try:
        with open(GUARD_LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def pid_alive(pid):
    """Windows 下可靠的进程存活检查。禁止 os.kill(pid, 0)：实测会误杀目标。"""
    import ctypes
    k = ctypes.windll.kernel32
    h = k.OpenProcess(0x1000, False, pid)
    if not h:
        return False
    try:
        code = ctypes.c_ulong(0)
        if not k.GetExitCodeProcess(h, ctypes.byref(code)):
            return False
        return code.value == 259
    finally:
        k.CloseHandle(h)


def watchdog_alive():
    if os.path.exists(PIDFILE):
        try:
            pid = int(open(PIDFILE, encoding="utf-8").read().strip())
            if not pid_alive(pid):
                return False
        except Exception:
            return False
    try:
        if time.time() - os.path.getmtime(HB_FILE) > 900:
            return False
    except Exception:
        return False
    return True


def relaunch():
    try:
        if getattr(sys, "frozen", False):
            # 打包为 CampusAuthApp.exe 后，由应用入口启动 watchdog worker。
            cmd = [sys.executable, "--worker", "watchdog"]
        else:
            pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
            if not os.path.exists(pythonw):
                pythonw = sys.executable
            cmd = [pythonw, WATCHDOG]
        subprocess.Popen(
            cmd, cwd=BASE,
            creationflags=subprocess.DETACHED_PROCESS
            | subprocess.CREATE_NEW_PROCESS_GROUP | 0x00000008,
            close_fds=True,
        )
        log("watchdog relaunched")
        return True
    except Exception as e:
        log("relaunch FAILED: %r" % e)
        return False


# ==================== G4：认证互斥锁 ====================
def acquire_auth_mutex():
    """命名互斥体（跨进程）：None 表示上一轮认证仍在进行。"""
    try:
        import win32event
        import win32api
        import winerror
        h = win32event.CreateMutex(None, False, "Global\\CampusAuthRunning")
        if win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS:
            return None
        return h
    except Exception as e:
        log("AUTH_MUTEX_UNAVAILABLE: %r（退化为无互斥）" % e)
        return False   # 非 None 的特殊值：允许继续但无法互斥


def _release_mutex(h):
    if h:
        try:
            import win32api
            win32api.CloseHandle(h)
        except Exception:
            pass


def _drop_flag(reason):
    try:
        os.remove(FLAG)
    except Exception:
        pass
    log("LOGIN_FLAG_DISCARDED: %s" % reason)


def _verify_flag_line(content):
    """验签。返回 (ip, ok)；不 ok 时已记录事件并处理标志。"""
    ttl = int(CFG.get("flag_ttl", 900))
    if cred_store.is_v1_flag(content):
        if int(CFG.get("allow_legacy_flag", 0)) == 1:
            ip = content.strip().split("|")[1]
            log("LOGIN_FLAG_LEGACY: 过渡期接受 v1 无签名标志 ip=%s" % ip)
            return ip, True
        _drop_flag("v1 无签名标志且 allow_legacy_flag=0")
        log("LOGIN_FLAG_INVALID: format (legacy not allowed)")
        return "", False
    try:
        key = cred_store.get_flag_key()
    except cred_store.FlagKeyUnavailable as e:
        # 密钥不可用：保留标志，本轮不认证，等待人工处理
        log("FLAG_KEY_UNAVAILABLE: %s，保留标志等待人工处理" % e)
        return "", False
    ok, reason = cred_store.verify_flag(content, key, ttl=ttl)
    ip = ""
    parts = content.strip().split("|")
    if len(parts) >= 3:
        ip = parts[2]
    if ok:
        return ip, True
    if reason == "expired":
        _drop_flag("标志超有效期 ttl=%ds" % ttl)
        log("LOGIN_FLAG_EXPIRED: ts 距当前超过 %ds" % ttl)
    else:
        _drop_flag("验签失败 reason=%s" % reason)
        mac = parts[4] if len(parts) >= 5 else ""
        log("LOGIN_FLAG_INVALID: reason=%s hmac8=%s" % (reason, _hmac8(mac)))
    return "", False


def _hmac8(mac):
    return (mac or "")[:8]


def run_pending_login(ignore_pause=False):
    """由 guard 执行认证（验签 → 二次守门 → 互斥 → 子进程）。"""
    if os.path.exists(PAUSE_FILE) and not ignore_pause:
        log("APP_PAUSED: 自动认证已由 Windows 应用暂停")
        return
    if not os.path.exists(FLAG):
        return
    try:
        content = open(FLAG, encoding="utf-8").read().strip()
    except Exception as e:
        log("LOGIN_FLAG_READ_FAIL: %r" % e)
        return

    ip, ok = _verify_flag_line(content)
    if not ok:
        return

    # 二次守门：flag 写入后环境可能已变，仍校园网 + 仍掉线才认证
    try:
        import campus_watchdog as W
        if not W.mt5000_reachable() or not W.is_campus_wan_ip(ip):
            reason = "非校园网环境"
        elif W.probe_online():
            reason = "网络已恢复在线（可能用户手动认证过）"
        else:
            reason = ""
        if reason:
            _drop_flag("%s (ip=%s)" % (reason, ip or "n/a"))
            return
    except Exception as e:
        log("CAMPUS_ENV_CHECK_FAIL: %r（保守跳过本轮认证）" % e)
        return
    try:
        os.remove(FLAG)
    except Exception as e:
        log("LOGIN_FLAG_REMOVE_FAIL: %r" % e)
        return

    mutex = acquire_auth_mutex()
    if mutex is None:
        log("LOGIN_SKIPPED: previous round still running")
        return
    try:
        log("LOGIN_FLAG_CONSUMED ip=%s" % (ip or "n/a"))
        rc = _launch_auth(ip, "round1: native Edge")
        if rc == 1:
            time.sleep(10)
            rc = _launch_auth(ip, "round2: native Edge (force)", force=True)
        elif rc == 3:
            log("CREDENTIAL_MISSING: 不重试，等待人工写入凭据")
        elif rc == 5:
            log("LOCATE_FAIL: 本轮定位失败，不盲目重试")
        elif rc == 6:
            log("AUTH_SKIPPED: 桌面锁定或不可用，等待解锁事件")
        # rc==0 / rc==2 静默结束
    finally:
        _release_mutex(mutex)


def _launch_auth(ip, tag, force=False):
    """启动认证子进程，返回退出码。"""
    if getattr(sys, "frozen", False):
        cmd = [sys.executable, "--worker", "auth", "--"]
    else:
        python = os.path.join(os.path.dirname(sys.executable), "python.exe")
        if not os.path.exists(python):
            python = sys.executable.replace("pythonw.exe", "python.exe")
        cmd = [python, "-u", AUTOLOGIN]
    env = dict(os.environ, PYTHONUNBUFFERED="1")
    args = ["--wlanuserip=" + ip] if ip else []
    if force:
        args.insert(0, "--force")
    with open(AUTH_LOG, "a", encoding="utf-8") as f:
        f.write("\n===== %s =====\n" % time.strftime("%Y-%m-%d %H:%M:%S"))
        f.write("[MODE] %s (guard, auth_desktop=%s)\n"
                % (tag, CFG.get("auth_desktop")))
    try:
        r = subprocess.run(
            cmd + args, cwd=BASE,
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, timeout=600, env=env,
            creationflags=0x08000000)
        out, rc = (r.stdout or b""), r.returncode
    except subprocess.TimeoutExpired as e:
        out, rc = (e.stdout or b""), -9
        log("GUARD_LOGIN_TIMEOUT[%s]: 超过 600s" % tag)
    except Exception as e:
        log("GUARD_LOGIN_ERROR[%s]: %r" % (tag, e))
        return 1
    text = (out.decode("utf-8", errors="replace")
            .replace("\r\n", "\n").replace("\r", "\n"))
    with open(AUTH_LOG, "a", encoding="utf-8") as f:
        if text:
            f.write(text if text.endswith("\n") else text + "\n")
        f.write("[SUBPROCESS] guard %s exit=%d bytes=%d\n" % (tag, rc, len(out)))
    log("GUARD_LOGIN[%s]: exit=%d out_bytes=%d" % (tag, rc, len(out)))
    # 认证成功刷新 MT5000 的 conntrack / DNS
    if rc == 0:
        try:
            import campus_watchdog as W
            W.refresh_mt5000_network()
        except Exception as e:
            log("GUARD_REFRESH_FAIL: %r" % e)
    return rc


def manual_login():
    """Windows 应用“立即认证”：沿用签名标志、二次守门与互斥，不拉起 watchdog。"""
    import campus_watchdog as W
    if W.probe_online():
        print("[OK] 当前已在线，无需认证", flush=True)
        return 0
    env_ok, why, ip = W.campus_environment()
    if not env_ok:
        print("[SKIP] %s" % why, flush=True)
        return 2
    if os.path.exists(FLAG):
        run_pending_login(ignore_pause=True)
        if W.probe_online():
            return 0
    if not os.path.exists(FLAG):
        if not W.write_flag(ip):
            print("[FAIL] 无法写入认证标志", flush=True)
            return 4
        run_pending_login(ignore_pause=True)
    ok = W.probe_online()
    print("[OK] 认证成功" if ok else "[FAIL] 本轮认证未恢复网络", flush=True)
    return 0 if ok else 1


def main_cli(argv=None):
    """保留原有无参数行为；应用可指定单次执行模式。"""
    args = list(sys.argv[1:] if argv is None else argv)
    load_config()
    if "--manual-login" in args:
        return manual_login()
    if "--pending-only" in args:
        run_pending_login(ignore_pause="--ignore-pause" in args)
        return 0
    if "--check-only" in args:
        return 0 if watchdog_alive() else 4
    run_pending_login()
    if watchdog_alive():
        return 0
    log("watchdog dead (process or heartbeat stale), relaunching")
    relaunch()
    return 0


if __name__ == "__main__":
    sys.exit(main_cli())
