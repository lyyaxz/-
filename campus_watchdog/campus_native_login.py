# -*- coding: utf-8 -*-
"""
校园网 Portal 认证 —— 原生输入版（V2.0）

为什么存在这个脚本
------------------
抓包逐字节对比结论：自动 POST 与真人成功 POST 的 26 个请求头（顺序、
字段、值）、URL 结构、表单参数、Cookie 结构（JSESSIONID 32 / NS 109 /
NT 556）已完全一致，服务端仍返回 400（瑞数网关 Connection: close 空页），
而真人返回 200（Tomcat 业务响应）。即瑞数动态防护在 **JS 运行环境与行为
指纹层** 识别了自动化浏览器，并把判定加密进 FSSBBIl1UgzbN7NT token；
HTTP 层没有任何可修的差异。

本脚本彻底放弃"控制浏览器"这一层：普通 Edge + Windows SendInput/SetCursorPos
产生 isTrusted=true 的真实键鼠事件，验证码用截屏裁剪 + ddddocr 识别，
表单位置用 OpenCV 从截屏动态定位（品红按钮 + 亮色椭圆边框）。

V2.0 改造（对应开发文档）
  G1 凭据：删除明文 USERNAME/PASSWORD，补输时从 cred_store 读取。
  G2 桌面：run(ip, mode) 支持 isolated/foreground 两种模式，独立桌面失败可降级。
  G3 自适应：locate() 参数来自 profile，HSV 失败时模板匹配回退，双失败存调试图。
  G4 退出码：0 成功/在线，1 失败，3 凭据缺失，5 定位失败，6 桌面不可用。

参数：--wlanuserip=<ip>  由 watchdog 标志文件提供
      --force            兼容占位（重试用尽后 guard 会再带此参数跑一轮）
      --profile=<name>   显式指定 profile（优先级最高）
"""
import os
import re
import sys
import time
import random
import ctypes
import subprocess
from ctypes import wintypes

ctypes.windll.user32.SetProcessDPIAware()   # 所有坐标使用物理像素
import numpy as np
import cv2
from PIL import ImageGrab
import win32gui
import win32con

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import cred_store
import profile_loader
import desktop_auth

LOG = os.path.join(BASE, "campus_native.log")
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
PORTAL = ("http://218.200.239.185:8888/portalserver/scunioncmccgxsd44.jsp"
          "?wlanuserip={ip}&wlanacname=")
PROBE = "http://www.baidu.com/"
MAX_RETRY = 6
CFG = profile_loader.load_config()

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32
# 显式声明 64 位句柄类型：ctypes 默认 restype 是 c_int，会把 HDC/HBITMAP 截断
user32.GetDC.restype = wintypes.HDC
user32.GetDC.argtypes = [wintypes.HWND]
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
user32.PrintWindow.restype = wintypes.BOOL
user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
user32.MoveWindow.restype = wintypes.BOOL
user32.MoveWindow.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_int,
                              ctypes.c_int, ctypes.c_int, wintypes.BOOL]
user32.ShowWindow.restype = wintypes.BOOL
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetSystemMetrics.restype = ctypes.c_int
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.GetDIBits.restype = ctypes.c_int
gdi32.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT,
                            wintypes.UINT, ctypes.c_void_p, ctypes.c_void_p,
                            wintypes.UINT]
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.DeleteDC.argtypes = [wintypes.HDC]

# 本次认证在独立桌面里拉起的 Edge 进程（pid），退出时统一回收
_SPAWNED = []
# 独立桌面输入：AttachThreadInput 的目标线程 id（0 表示未附着）
_ISO_ATTACH = [0]
_ISO_POS = [None]       # 独立桌面内上一次鼠标位置（屏幕坐标），用于生成移动轨迹

kernel32 = ctypes.windll.kernel32
kernel32.GetCurrentThreadId.restype = wintypes.DWORD
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.c_void_p]
user32.AttachThreadInput.restype = wintypes.BOOL
user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
user32.SetActiveWindow.restype = wintypes.HWND
user32.SetActiveWindow.argtypes = [wintypes.HWND]
user32.SetFocus.restype = wintypes.HWND
user32.SetFocus.argtypes = [wintypes.HWND]
user32.ScreenToClient.restype = wintypes.BOOL
user32.ScreenToClient.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
user32.PostMessageW.restype = wintypes.BOOL
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP = 0x0200, 0x0201, 0x0202
WM_CHAR, WM_KEYDOWN, WM_KEYUP = 0x0102, 0x0100, 0x0101


# ==================== 日志 ====================
def log(msg):
    line = "[%s] %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg)
    print(line, flush=True)
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def _hmac8(h):
    """只记录 HMAC 前 8 位用于排查（开发文档 6.4）。"""
    return (h or "")[:8]


# ==================== Windows 原生输入 ====================
ULONG_PTR = ctypes.c_ulonglong if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_ulong

class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG),
                ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("dwExtraInfo", ULONG_PTR)]

class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD),
                ("wParamH", wintypes.WORD)]

class INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]

class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", INPUTUNION)]

INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP = 0x0002, 0x0004
KEYEVENTF_KEYUP = 0x0002
VK_SHIFT, VK_CONTROL, VK_RETURN, VK_F5, VK_TAB = 0x10, 0x11, 0x0D, 0x74, 0x09


def _send(inp):
    return user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


def key_down(vk):
    i = INPUT(); i.type = INPUT_KEYBOARD
    i.u.ki = KEYBDINPUT(vk, 0, 0, 0, 0)
    return _send(i)


def key_up(vk):
    i = INPUT(); i.type = INPUT_KEYBOARD
    i.u.ki = KEYBDINPUT(vk, 0, KEYEVENTF_KEYUP, 0, 0)
    return _send(i)


def key_press(vk, hold=None):
    key_down(vk)
    time.sleep(hold if hold is not None else random.uniform(0.08, 0.15))
    key_up(vk)


def _in_isolated_desktop():
    return desktop_auth.current_desktop_handle() is not None


def _screen_to_client(hwnd, x, y):
    pt = wintypes.POINT(int(x), int(y))
    user32.ScreenToClient(wintypes.HWND(hwnd), ctypes.byref(pt))
    return pt.x, pt.y


def _lp(x, y):
    return ((y & 0xFFFF) << 16) | (x & 0xFFFF)


def _post_move_to(hwnd, tx, ty, steps=None):
    """向认证窗口投递一串 WM_MOUSEMOVE，模拟真人移动轨迹（仅独立桌面用）。"""
    ox, oy = _ISO_POS[0] or (tx - 240, ty - 160)
    steps = steps or random.randint(8, 14)
    for k in range(1, steps + 1):
        px = int(ox + (tx - ox) * k / steps + random.uniform(-1.5, 1.5))
        py = int(oy + (ty - oy) * k / steps + random.uniform(-1.5, 1.5))
        cx, cy = _screen_to_client(hwnd, px, py)
        user32.PostMessageW(hwnd, WM_MOUSEMOVE, 0, _lp(cx, cy))
        time.sleep(random.uniform(0.008, 0.02))
    _ISO_POS[0] = (tx, ty)


def _post_click(x, y):
    """独立桌面的鼠标点击：PostMessage WM_LBUTTONDOWN/UP。

    为什么不用 SendInput（开发文档 3.2 的原始设计）：
    实测 Windows 只把 SendInput 的事件投给「输入桌面」，非输入桌面上的
    线程调用 SendInput 不会报错，但事件全部落到用户当前桌面（还会真的
    移动用户的鼠标），认证窗口永远收不到。非输入桌面的输入只能靠
    PostMessage 直接投递到该桌面里的目标窗口。
    """
    hwnd = _portal_hwnd()
    if not hwnd:
        log("[WARN] _post_click: 认证窗口不存在")
        return False
    _post_move_to(hwnd, int(x), int(y))
    cx, cy = _screen_to_client(hwnd, x, y)
    lp = _lp(cx, cy)
    time.sleep(random.uniform(0.08, 0.25))
    user32.PostMessageW(hwnd, WM_LBUTTONDOWN, 0x0001, lp)
    time.sleep(random.uniform(0.06, 0.14))
    user32.PostMessageW(hwnd, WM_LBUTTONUP, 0, lp)
    return True


def _post_type(text):
    hwnd = _portal_hwnd()
    if not hwnd:
        log("[WARN] _post_type: 认证窗口不存在")
        return False
    for ch in text:
        if not user32.PostMessageW(hwnd, WM_CHAR, ord(ch), 1):
            log("[WARN] WM_CHAR 投递失败 %r" % ch)
            return False
        time.sleep(random.uniform(0.08, 0.2))
    return True


def mouse_click(x, y):
    """先分步移动光标（产生真实 mousemove 轨迹），再按下/抬起左键。

    独立桌面模式走 PostMessage（SendInput 只能到输入桌面，见 _post_click）。
    """
    if _in_isolated_desktop():
        _post_click(x, y)
        return
    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    cx, cy = pt.x, pt.y
    steps = random.randint(8, 16)
    for k in range(1, steps + 1):
        user32.SetCursorPos(int(cx + (x - cx) * k / steps),
                            int(cy + (y - cy) * k / steps))
        time.sleep(random.uniform(0.008, 0.022))
    time.sleep(random.uniform(0.08, 0.25))
    i = INPUT(); i.type = INPUT_MOUSE
    i.u.mi = MOUSEINPUT(0, 0, 0, MOUSEEVENTF_LEFTDOWN, 0, 0)
    _send(i)
    time.sleep(random.uniform(0.06, 0.14))
    i = INPUT(); i.type = INPUT_MOUSE
    i.u.mi = MOUSEINPUT(0, 0, 0, MOUSEEVENTF_LEFTUP, 0, 0)
    _send(i)


def type_text(s):
    """用真实虚拟键逐字符输入（VkKeyScanW + Shift），非 VK_PACKET 注入。

    独立桌面模式改为 WM_CHAR 投递（同一输入框已验证可见字符生效）。
    """
    if _in_isolated_desktop():
        _post_type(s)
        return
    for ch in s:
        r = user32.VkKeyScanW(ord(ch))
        vk = r & 0xFF
        shift = (r >> 8) & 1
        if vk == 0xFF:
            log("[WARN] 无法映射字符 %r，跳过" % ch)
            continue
        if shift:
            key_down(VK_SHIFT)
        key_press(vk)
        if shift:
            key_up(VK_SHIFT)
        time.sleep(random.uniform(0.10, 0.22))   # 真人级击键间隔


def clear_and_type(x, y, text):
    """点击输入框 -> 清空 -> 逐字符输入。独立桌面用 PostMessage 版（见 _post_click）。"""
    if _in_isolated_desktop():
        hwnd = _portal_hwnd()
        if not hwnd:
            log("[WARN] clear_and_type: 认证窗口不存在")
            return
        _post_click(x, y)
        time.sleep(random.uniform(0.15, 0.3))
        for _ in range(40):          # WM_CHAR 退格清空（够覆盖已自动填充/上次残留）
            user32.PostMessageW(hwnd, WM_CHAR, 0x08, 1)
            time.sleep(0.012)
        time.sleep(random.uniform(0.1, 0.2))
        _post_type(text)
        return
    mouse_click(x, y)
    time.sleep(random.uniform(0.15, 0.35))
    key_down(VK_CONTROL)
    key_press(0x41)          # Ctrl+A
    key_up(VK_CONTROL)
    time.sleep(random.uniform(0.08, 0.2))
    type_text(text)


# ==================== 截屏与视觉定位 ====================
def grab():
    """抓取当前桌面图像。返回 BGR numpy 数组。

    foreground 模式：直接抓输入桌面（原 V1.0 行为）。
    isolated 模式：认证线程在独立桌面，ImageGrab 只能抓主桌面，所以用
    PrintWindow 抓认证窗口再贴回桌面坐标系；抓不到时返回黑图（让定位失败
    走重试/降级），绝不回退抓主桌面——否则会误把用户自己的窗口当认证页。
    """
    if desktop_auth.current_desktop_handle() is not None:
        for _ in range(3):
            im = _grab_auth_window()
            if im is not None:
                return im
            time.sleep(0.3)
        log("[WARN] 独立桌面窗口抓图失败")
        return np.zeros((user32.GetSystemMetrics(1), user32.GetSystemMetrics(0), 3),
                        dtype=np.uint8)
    return cv2.cvtColor(np.array(ImageGrab.grab()), cv2.COLOR_RGB2BGR)


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG),
                ("biHeight", wintypes.LONG), ("biPlanes", wintypes.WORD),
                ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD)]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


def _portal_hwnd():
    """当前线程桌面上标题含"校园宽带"的认证窗口句柄（没有则 None）。"""
    for h in desktop_auth.enum_desktop_windows():
        try:
            if "校园宽带" in win32gui.GetWindowText(h):
                return h
        except Exception:
            pass
    return None


def _grab_auth_window():
    """在独立桌面上用 PrintWindow 抓认证窗口，贴回桌面坐标系。

    返回 BGR 图像；窗口不存在或抓到黑图时返回 None（由调用方重试）。
    """
    try:
        target = _portal_hwnd()
        if not target:
            return None
        W = user32.GetSystemMetrics(0)
        H = user32.GetSystemMetrics(1)
        left, top, right, bottom = win32gui.GetWindowRect(target)
        ww, wh = max(1, right - left), max(1, bottom - top)

        screen_dc = user32.GetDC(None)
        mem_dc = gdi32.CreateCompatibleDC(screen_dc)
        bitmap = gdi32.CreateCompatibleBitmap(screen_dc, ww, wh)
        if not screen_dc or not mem_dc or not bitmap:
            raise ctypes.WinError(ctypes.get_last_error())
        old = gdi32.SelectObject(mem_dc, bitmap)
        ok = user32.PrintWindow(target, mem_dc, 2)  # PW_RENDERFULLCONTENT

        bi = BITMAPINFO()
        bi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bi.bmiHeader.biWidth = ww
        bi.bmiHeader.biHeight = -wh       # top-down
        bi.bmiHeader.biPlanes = 1
        bi.bmiHeader.biBitCount = 24
        bi.bmiHeader.biCompression = 0    # BI_RGB
        buf = ctypes.create_string_buffer(ww * wh * 3)
        got = gdi32.GetDIBits(mem_dc, bitmap, 0, wh, buf,
                              ctypes.byref(bi), 0)
        gdi32.SelectObject(mem_dc, old)
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(mem_dc)
        user32.ReleaseDC(None, screen_dc)
        if not ok or not got:
            return None
        win = np.frombuffer(buf, dtype=np.uint8, count=ww * wh * 3).reshape(wh, ww, 3)
        if float(win.mean()) < 8:      # 抓到黑图说明该桌面尚未合成
            return None
        canvas = np.zeros((H, W, 3), dtype=np.uint8)
        x0, y0 = max(0, left), max(0, top)
        x1, y1 = min(W, x0 + ww), min(H, y0 + wh)
        if x1 > x0 and y1 > y0:
            canvas[y0:y1, x0:x1] = win[0:y1 - y0, 0:x1 - x0]
        return canvas
    except Exception as e:
        log("[WARN] _grab_auth_window: %r" % e)
        return None


def _find_button_hsv(im, profile):
    """颜色路径定位品红按钮，返回 (bx,by,bw,bh) 或 None。参数来自 profile。"""
    H, W = im.shape[:2]
    a = profile["anchor"]
    hsv = cv2.cvtColor(im, cv2.COLOR_BGR2HSV)
    mag = cv2.inRange(hsv, np.array(a["hsv_low"]), np.array(a["hsv_high"]))
    n, lab, st, cen = cv2.connectedComponentsWithStats(mag)
    cands = []
    for i in range(1, n):
        x, y, w, h, area = st[i]
        if (area > a["min_area"] and w > a["min_width"]
                and y > H * a["min_y_ratio"]):
            cands.append((area, x, y, w, h))
    if not cands:
        return None
    _, bx, by, bw, bh = max(cands)
    return bx, by, bw, bh


def _find_button_template(im, profile):
    """模板匹配回退：多尺度 matchTemplate 找按钮。参数来自 profile。"""
    name = profile.get("_name") or ""
    pdir = profile.get("_dir") or os.path.join(profile_loader.PROFILES_DIR, name)
    tpl_path = os.path.join(pdir, "button.png")
    if not os.path.isfile(tpl_path):
        log("[LOC] 模板不存在 %s，跳过模板匹配" % tpl_path)
        return None
    tpl = cv2.imread(tpl_path, cv2.IMREAD_GRAYSCALE)
    if tpl is None:
        return None
    gray = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
    eq_src = cv2.equalizeHist(gray)
    eq_tpl = cv2.equalizeHist(tpl)
    th, tw = eq_tpl.shape[:2]
    best_val, best_box = -1.0, None
    for scale in profile.get("template_scales", [1.0]):
        t = eq_tpl if abs(scale - 1.0) < 1e-6 else cv2.resize(
            eq_tpl, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        if t.shape[0] > eq_src.shape[0] or t.shape[1] > eq_src.shape[1]:
            continue
        res = cv2.matchTemplate(eq_src, t, cv2.TM_CCOEFF_NORMED)
        _, mx, _, mloc = cv2.minMaxLoc(res)
        if mx > best_val:
            best_val = mx
            best_box = (mloc[0], mloc[1], t.shape[1], t.shape[0])
    threshold = float(profile.get("template_match_threshold", 0.82))
    if best_val < threshold or best_box is None:
        log("[LOC] 模板匹配最高得分 %.3f < 阈值 %.2f" % (best_val, threshold))
        return None
    log("[LOC] 模板匹配得分 %.3f" % best_val)
    return best_box


def _derive_form(im, button, profile):
    """由按钮位置推导三个输入框、验证码区域与 scale（V1.0 算法，参数外置）。"""
    H, W = im.shape[:2]
    bx, by, bw, bh = button
    a, f, c = profile["anchor"], profile["fields"], profile["captcha"]
    scale = bw / float(a["base_button_width"])
    cx = bx + bw / 2.0

    x0 = int(cx - f["roi_left"] * scale)
    x1 = int(cx + f["roi_right"] * scale)
    x0, x1 = max(0, x0), min(W, x1)
    roi = im[:, x0:x1]
    b, g, r = roi[:, :, 0], roi[:, :, 1], roi[:, :, 2]
    bright_min = f["bright_min"]
    bright = ((r > bright_min) & (g > bright_min) & (b > bright_min)).astype(np.uint8)
    rowsum = bright.sum(axis=1)
    row_th = f["row_threshold"] * scale
    rows = [i for i, v in enumerate(rowsum) if v > row_th]
    segs = []
    for y in rows:
        if segs and y - segs[-1][-1] <= 3:
            segs[-1].append(y)
        else:
            segs.append([y])
    # 只保留按钮上方一段（排除浏览器工具栏）
    segs = [s for s in segs if by - 900 * scale < (s[0] + s[-1]) / 2 < by]
    if len(segs) < 6:
        return None
    peaks = [max(rowsum[t] for t in s) for s in segs]
    mx = max(peaks)
    max_thick = f.get("max_border_thickness", 5)
    segs = [s for s, p in zip(segs, peaks)
            if p > mx * f["peak_ratio"] and len(s) <= max_thick]
    if len(segs) < 6:
        return None
    segs = segs[-6:]           # 3 个输入框的上下边框
    fields = []
    for k in range(0, 6, 2):
        top, bot = segs[k][0], segs[k + 1][-1]
        fields.append((int(x0 + (x1 - x0) * 0.44), (top + bot) // 2, top, bot))
    line = bright[segs[0][0]]
    xs = np.where(line > 0)[0]
    left = x0 + int(xs.min()) if len(xs) else int(cx - f["roi_left"] * scale)
    right = x0 + int(xs.max()) if len(xs) else int(cx + f["roi_right"] * scale)

    top3, bot3 = fields[2][2], fields[2][3]
    cap = (int(right + c["offset_left"] * scale), int(top3 + c["pad_top"] * scale),
           int(right + c["offset_right"] * scale), int(bot3 + c["pad_bottom"] * scale))
    return {
        "btn": (int(cx), int(by + bh / 2)),
        "btn_box": (bx, by, bw, bh),
        "fields": fields,
        "captcha": cap,
        "field_x": (left, right),
        "scale": scale,
        "locate_path": "hsv",   # 由调用方按实际路径覆盖
    }


def locate(im, profile):
    """定位登录表单：HSV 优先，失败回退模板匹配，双失败存调试图。"""
    button = _find_button_hsv(im, profile)
    path = "hsv"
    if button is None:
        log("[LOC] HSV 定位失败，尝试模板匹配")
        button = _find_button_template(im, profile)
        path = "template"
    if button is None:
        _save_debug_frame(im)
        log("LOCATE_FAIL: 两条定位路径均失败，已保存调试图")
        return None
    L = _derive_form(im, button, profile)
    if L is None:
        _save_debug_frame(im)
        log("LOCATE_FAIL: 已找到锚点但表单推导失败，已保存调试图")
        return None
    L["locate_path"] = path
    if path == "template":
        log("LOCATE_TEMPLATE_USED: 模板匹配接管成功")
    return L


def _save_debug_frame(im):
    """双路径失败时保存调试图到 _debug/，只保留最近 20 张。"""
    try:
        d = os.path.join(BASE, "_debug")
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, "locate_fail_%s.png" % time.strftime("%Y%m%d_%H%M%S"))
        cv2.imwrite(path, im)
        files = sorted(f for f in os.listdir(d) if f.startswith("locate_fail_"))
        for old in files[:-20]:
            try:
                os.remove(os.path.join(d, old))
            except Exception:
                pass
        log("[DEBUG] 调试图已保存 %s" % path)
    except Exception as e:
        log("[DEBUG] 调试图保存失败 %r" % e)


def field_white_count(im, f, xr, profile):
    """统计输入框内近白色像素数，判断账号密码是否已自动填充。参数来自 profile。"""
    p = profile["prefill"]
    x0, x1 = xr
    top, bot = f[2], f[3]
    roi = im[top + p["inner_margin_y"]:bot - p["inner_margin_y"],
             x0 + p["inner_margin_x"]:x1 - p["inner_margin_right"]]
    if roi.size == 0:
        return 0
    mx = roi.max(axis=2).astype(int)
    mn = roi.min(axis=2).astype(int)
    return int(((mx > 170) & ((mx - mn) < 60)).sum())


def recognize_captcha(im, box, profile):
    """裁剪验证码图 -> ddddocr 识别。参数（upscale/length）来自 profile。"""
    x0, y0, x1, y1 = box
    x0, y0 = max(0, x0), max(0, y0)
    crop = im[y0:y1, x0:x1]
    if crop.size == 0:
        return None
    up = int(profile["captcha"].get("upscale", 2))
    crop = cv2.resize(crop, None, fx=up, fy=up, interpolation=cv2.INTER_CUBIC)
    try:
        import ddddocr
        ocr = ddddocr.DdddOcr(show_ad=False)
        ok, buf = cv2.imencode(".png", crop)
        raw = ocr.classification(buf.tobytes())
    except Exception as e:
        log("[OCR] 识别异常: %r" % e)
        return None
    clean = re.sub(r"[^0-9A-Za-z]", "", raw or "").upper()
    log("[OCR] raw=%r clean=%r" % (raw, clean))
    need = int(profile["captcha"].get("length", 4))
    if len(clean) < need:
        return None
    return clean[:need]


# ==================== 网络判定 / 窗口 ====================
def online():
    import urllib.request
    import urllib.error
    try:
        req = urllib.request.Request(PROBE, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=10) as r:
            return "218.200.239.185" not in r.geturl()
    except urllib.error.HTTPError as e:
        return "218.200.239.185" not in (e.geturl() or "")
    except Exception:
        return False


def _enum_windows_in_thread():
    """枚举当前线程桌面的窗口标题；独立桌面模式只枚举该桌面。"""
    out = []
    if desktop_auth.current_desktop_handle() is not None:
        for h in desktop_auth.enum_desktop_windows():
            out.append((h, win32gui.GetWindowText(h)))
        return out
    def cb(h, l):
        if win32gui.IsWindowVisible(h):
            l.append((h, win32gui.GetWindowText(h)))
        return True
    win32gui.EnumWindows(cb, out)
    return out


def portal_windows():
    """列出当前线程桌面上标题含"校园宽带"的认证窗口。"""
    return [h for h, title in _enum_windows_in_thread() if "校园宽带" in title]


def _detach_input():
    """解除与认证窗口线程的输入附着（独立桌面模式收尾用）。"""
    tid = _ISO_ATTACH[0]
    if tid:
        try:
            user32.AttachThreadInput(kernel32.GetCurrentThreadId(), tid, False)
        except Exception:
            pass
        _ISO_ATTACH[0] = 0


def focus_edge():
    found = portal_windows()
    if not found:
        return False
    h = found[0]
    if _in_isolated_desktop():
        # 非输入桌面没有"前台窗口"概念，GetForegroundWindow 恒为 0；
        # 要让 PostMessage 的鼠标/键盘消息被当作对活动窗口的输入，
        # 需先把本线程输入队列附到 Edge UI 线程上，再 SetActiveWindow/SetFocus。
        try:
            cur = kernel32.GetCurrentThreadId()
            tid = user32.GetWindowThreadProcessId(wintypes.HWND(h), None)
            if tid and tid != cur and _ISO_ATTACH[0] != tid:
                _detach_input()
                if user32.AttachThreadInput(cur, tid, True):
                    _ISO_ATTACH[0] = tid
            user32.SetActiveWindow(wintypes.HWND(h))
            user32.SetFocus(wintypes.HWND(h))
        except Exception as e:
            log("[WARN] focus_edge(isolated): %r" % e)
        return True
    try:
        win32gui.SetForegroundWindow(h)
    except Exception:
        pass
    return True


def close_portal_windows():
    """只关闭当前线程桌面的认证窗口，避免误关用户自己打开的页面。"""
    for h in portal_windows():
        try:
            win32gui.PostMessage(h, win32con.WM_CLOSE, 0, 0)
        except Exception:
            pass


def _fit_window(hwnd):
    """把认证窗口铺满整屏，使页面布局与参考 profile 一致（不依赖浏览器记忆尺寸）。"""
    try:
        W = user32.GetSystemMetrics(0)
        H = user32.GetSystemMetrics(1)
        user32.ShowWindow(hwnd, 5)   # SW_SHOW
        user32.MoveWindow(hwnd, 0, 0, W, H, True)
        time.sleep(0.3)
        left, top, right, bottom = win32gui.GetWindowRect(hwnd)
        log("[WINDOW] 认证窗口已铺满 %dx%d (rect=%d,%d,%d,%d)"
            % (W, H, left, top, right, bottom))
    except Exception as e:
        log("[WARN] _fit_window 失败: %r" % e)


def _kill_spawned():
    """回收本次在独立桌面里拉起的 Edge 进程树，避免窗口残留导致桌面无法关闭。"""
    pids = [p for p in _SPAWNED if p]
    _SPAWNED.clear()
    for pid in pids:
        try:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=15)
        except Exception as e:
            log("[WARN] 结束 Edge 进程 %s 失败: %r" % (pid, e))


def open_portal(ip, mode="foreground", profile_dir=None):
    """打开认证页。isolated 模式：
    - 附加独立用户数据目录（开发文档 3.4）
    - 用 lpDesktop 把 Edge 直接创建在独立桌面上（子进程默认会继承父进程主桌面）
    """
    url = PORTAL.format(ip=ip)
    log("[EDGE] 打开认证页 (mode=%s): %s" % (mode, url))
    args = [EDGE]
    if mode == "isolated":
        udir = os.path.join(BASE, profile_dir or CFG.get("isolated_profile_dir",
                                                          "_edge_auth_profile"))
        args += ["--user-data-dir=" + udir, "--no-first-run",
                 "--no-default-browser-check", "--hide-crash-restore-bubble",
                 "--disable-features=msEdgeStartupBoost"]
    args += ["--new-window", url]
    try:
        if mode == "isolated":
            pid = desktop_auth.spawn_on_current_desktop(args)
            _SPAWNED.append(pid)
            log("[EDGE] 独立桌面进程 pid=%s" % pid)
        else:
            subprocess.Popen(args)
    except Exception as e:
        log("[EDGE] 启动失败: %r" % e)
        return False
    fitted = None
    for i in range(20):
        time.sleep(2)
        h = _portal_hwnd()
        if not h:
            continue
        if h != fitted:
            fitted = h
            _fit_window(h)
            time.sleep(0.6)
        focus_edge()
        time.sleep(0.6)
        if locate(grab(), ACTIVE_PROFILE) is not None:
            log("[READY] 登录表单已渲染 (wait=%ds)" % ((i + 1) * 2))
            return True
    log("[FAIL] 认证页未在 40 秒内渲染出登录表单")
    return False


def refresh_page():
    """F5 真实键盘刷新，拿新验证码 + 新瑞数挑战。

    独立桌面模式：SendInput 到不了该桌面，改为向认证窗口投递 F5 的
    WM_KEYDOWN/WM_KEYUP（Chromium 窗口过程会把它当作正常按键处理）。
    """
    focus_edge()
    if _in_isolated_desktop():
        hwnd = _portal_hwnd()
        if not hwnd:
            return False
        scan = 0x3F  # F5 扫描码
        user32.PostMessageW(hwnd, WM_KEYDOWN, VK_F5, 1 | (scan << 16))
        time.sleep(random.uniform(0.08, 0.15))
        user32.PostMessageW(hwnd, WM_KEYUP, VK_F5,
                            1 | (scan << 16) | (1 << 24) | (1 << 30) | (1 << 31))
    else:
        key_press(VK_F5)
    for i in range(12):
        time.sleep(2)
        if locate(grab(), ACTIVE_PROFILE) is not None:
            return True
    return False


# ==================== 主流程 ====================
ACTIVE_PROFILE = None   # 由 run() 注入，供 open_portal/refresh_page 使用
CODE_RENDER_FAIL = 7    # 独立桌面模式：认证窗口/登录表单未能渲染（可降级重试）


def _run(ip, mode):
    """单次认证主流程。返回退出码：
    0 成功 / 1 失败 / 3 凭据缺失 / 5 定位失败 / 6 桌面不可用 / 7 页面未渲染。
    """
    if not ip:
        log("[FAIL] 缺少 wlanuserip")
        return 1
    if online():
        log("[OK] 当前已在线，无需认证")
        return 0
    if not open_portal(ip, mode=mode,
                       profile_dir=CFG.get("isolated_profile_dir")):
        return CODE_RENDER_FAIL

    locate_fail_streak = 0
    for attempt in range(1, MAX_RETRY + 1):
        log("=== 第 %d/%d 次尝试 ===" % (attempt, MAX_RETRY))
        if attempt > 1 and not refresh_page():
            log("[WARN] 刷新后表单未出现，重新打开认证页")
            if not open_portal(ip, mode=mode,
                               profile_dir=CFG.get("isolated_profile_dir")):
                break
        focus_edge()
        time.sleep(random.uniform(0.6, 1.4))
        im = grab()
        L = locate(im, ACTIVE_PROFILE)
        if not L:
            locate_fail_streak += 1
            log("[FAIL] 视觉定位失败（连续 %d 次）" % locate_fail_streak)
            if locate_fail_streak >= 3:
                log("LOCATE_FAIL: 连续三次定位失败，暂停本轮")
                return 5
            time.sleep(3)
            continue
        locate_fail_streak = 0
        log("[LOC] path=%s btn=%s fields=%s captcha=%s scale=%.2f"
            % (L["locate_path"], L["btn"], [f[:2] for f in L["fields"]],
               L["captcha"], L["scale"]))

        code = recognize_captcha(im, L["captcha"], ACTIVE_PROFILE)
        if not code:
            log("[RETRY] 验证码识别失败")
            continue

        f = L["fields"]
        x_in = int((L["field_x"][0] + L["field_x"][1]) / 2)
        # 真人成功抓包证实 Edge"记住账号密码"会自动填充；仅在不足时补输。
        # V2.0：补输凭据来自 cred_store，不再从源码常量读取（G1）。
        n0 = field_white_count(im, f[0], L["field_x"], ACTIVE_PROFILE)
        n1 = field_white_count(im, f[1], L["field_x"], ACTIVE_PROFILE)
        log("[PREFILL] 账号像素=%d 密码像素=%d" % (n0, n1))
        prefill = ACTIVE_PROFILE["prefill"]
        need_u = n0 < prefill["username_white_min"]
        need_p = n1 < prefill["password_white_min"]
        if need_u or need_p:
            try:
                username, password = cred_store.get_portal_credential()
            except cred_store.CredentialMissing as e:
                log("CREDENTIAL_MISSING: %s" % e)
                return 3
            if need_u:
                log("[PREFILL] 账号未自动填充，从凭据管理器补输入")
                clear_and_type(x_in, f[0][1], username)
                time.sleep(random.uniform(0.3, 0.7))
            if need_p:
                log("[PREFILL] 密码未自动填充，从凭据管理器补输入")
                clear_and_type(x_in, f[1][1], password)
                time.sleep(random.uniform(0.3, 0.7))
            # 用完即丢弃局部引用
            username = password = None
        clear_and_type(x_in, f[2][1], code)
        time.sleep(random.uniform(0.5, 1.2))

        # 提交前补一段真人级鼠标移动，让瑞数行为采集完整
        for _ in range(4):
            user32.SetCursorPos(random.randint(1200, 2300), random.randint(700, 1300))
            time.sleep(random.uniform(0.08, 0.25))

        bx, by = L["btn"]
        mouse_click(bx, by)
        log("[SUBMIT] 已点击登录按钮，等待网络恢复...")

        for _ in range(8):
            time.sleep(5)
            if online():
                log("[OK] 校园网认证成功，网络已恢复")
                return 0
        log("[RETRY] 本次提交未生效 (code=%s)" % _hmac8(code))
        if online():
            return 0

    log("[FAIL] %d 次尝试均失败" % MAX_RETRY)
    return 1


def _isolated_entry(ip):
    """独立桌面工作线程入口：无论成功失败都回收该桌面上的 Edge 进程。"""
    try:
        return _run(ip, "isolated")
    finally:
        _detach_input()
        close_portal_windows()
        time.sleep(0.4)
        _kill_spawned()
        _ISO_POS[0] = None


def run(ip, mode=None, profile_name=None):
    """认证入口。mode=None 时取 config.auth_desktop。返回退出码。

    isolated：在独立桌面执行 _run；创建/窗口失败或页面未渲染时
              按 fallback_to_foreground 降级到前台模式重试一次。
    foreground：原 V1.0 行为，结束后恢复原前台窗口。
    """
    global ACTIVE_PROFILE
    ACTIVE_PROFILE = profile_loader.load_profile(name=profile_name, config=CFG)
    mode = mode or CFG.get("auth_desktop", "foreground")
    log("[MODE] auth_desktop=%s profile=%s(%s)"
        % (mode, ACTIVE_PROFILE["_name"], ACTIVE_PROFILE["_source"]))

    fallback = bool(CFG.get("fallback_to_foreground", True))

    if mode == "isolated":
        try:
            rc = int(desktop_auth.run_on_isolated_desktop(_isolated_entry, ip))
        except desktop_auth.DesktopLocked as e:
            log("DESKTOP_LOCKED: %s，本轮跳过，等待解锁事件" % e)
            return 6
        except (desktop_auth.DesktopCreateFail, desktop_auth.DesktopNoWindow) as e:
            log("%s: %s" % (e.reason, e.detail))
            if not fallback:
                log("[MODE] 不允许降级，本轮跳过")
                return 6
            log("[MODE] 降级到 foreground 重试一次")
        except Exception as e:
            log("ISOLATED_AUTH_FAIL: 独立桌面执行异常 %r" % e)
            if not fallback:
                return 6
            log("[MODE] 降级到 foreground 重试一次")
        else:
            log("[CLEANUP] 独立桌面已关闭")
            if rc != CODE_RENDER_FAIL:
                return rc
            if not fallback:
                log("[MODE] 独立桌面未渲染出认证页，且不允许降级，本轮跳过")
                return 6
            log("[MODE] 独立桌面未渲染出认证页，降级到 foreground 重试一次")

    # foreground 模式 / isolated 降级路径
    try:
        prev_fg = win32gui.GetForegroundWindow()
    except Exception:
        prev_fg = None
    try:
        return int(_run(ip, "foreground"))
    finally:
        close_portal_windows()
        if prev_fg and win32gui.IsWindow(prev_fg):
            try:
                win32gui.SetForegroundWindow(prev_fg)
            except Exception:
                pass
        log("[CLEANUP] 认证窗口已关闭，前台已恢复")


def _parse_args(argv):
    ip, profile_name = "", None
    for a in argv:
        if a.startswith("--wlanuserip="):
            ip = a.split("=", 1)[1]
        elif a.startswith("--profile="):
            profile_name = a.split("=", 1)[1]
    return ip, profile_name


if __name__ == "__main__":
    ip, profile_name = _parse_args(sys.argv[1:])
    sys.exit(run(ip, profile_name=profile_name))
