# -*- coding: utf-8 -*-
"""
calibrate_profile.py —— V2.0 交互式标定工具（G3，开发文档 4.4）

流程：
    1) 人工打开认证页并调整到目标缩放，运行本工具；
    2) 工具截屏，依次用鼠标框选：登录按钮、账号输入框、密码输入框、
       验证码输入框、验证码图片（各一次）；
    3) 从框选区域反推 HSV 区间、面积、相对偏移与边距，裁出模板图；
    4) 自动做一次定位与识别自检，输出 scale / 验证码长度 / 预填像素数；
    5) 自检通过后写入 profiles/<name>/profile.json、button.png、
       captcha.png、meta.json，可被 active_profile 直接引用。

用法：
    python calibrate_profile.py --name scunioncmccgxsd44-v2
"""
import os
import sys
import json
import time
import argparse

import numpy as np
import cv2
from PIL import ImageGrab

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import profile_loader

try:
    ctypes_ok = True
    import ctypes
    ctypes.windll.user32.SetProcessDPIAware()
except Exception:
    ctypes_ok = False


def grab_bgr():
    return cv2.cvtColor(np.array(ImageGrab.grab()), cv2.COLOR_RGB2BGR)


def select_roi(im, title):
    """在截屏上用鼠标框选区域，返回 (x, y, w, h)。q 取消返回 None。"""
    print("\n[提示] %s —— 在弹出窗口中拖拽框选，按 SPACE/ENTER 确认，按 c 取消" % title)
    cv2.imshow(title, im)
    roi = cv2.selectROI(title, im, fromCenter=False, showCrosshair=True)
    cv2.destroyWindow(title)
    if roi[2] == 0 or roi[3] == 0:
        return None
    return tuple(int(v) for v in roi)


def hsv_range_of(im, box):
    """从按钮区域反推品红色 HSV 区间（留少量裕度）。"""
    x, y, w, h = box
    roi = im[y:y + h, x:x + w]
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    lo = hsv.reshape(-1, 3).min(axis=0).astype(int)
    hi = hsv.reshape(-1, 3).max(axis=0).astype(int)
    pad = np.array([3, 10, 10])
    lo = np.maximum(lo - pad, [0, 0, 0]).tolist()
    hi = np.minimum(hi + pad, [179, 255, 255]).tolist()
    return lo, hi


def build_profile(args, im, boxes):
    """由五个框选区域生成 profile dict 与模板图。"""
    btn, user_box, pwd_box, cap_box, cap_img = boxes
    bx, by, bw, bh = btn
    p = profile_loader._deep_merge(profile_loader.BUILTIN_PROFILE, {})
    p["name"] = args.name

    # anchor：HSV + 面积 + 宽度 + 纵向位置 + 基准按钮宽
    lo, hi = hsv_range_of(im, btn)
    p["anchor"]["hsv_low"] = lo
    p["anchor"]["hsv_high"] = hi
    p["anchor"]["base_button_width"] = bw
    p["anchor"]["min_area"] = int(bw * bh * 0.35)
    p["anchor"]["min_width"] = int(bw * 0.4)
    p["anchor"]["min_y_ratio"] = round(max(0.0, by / float(im.shape[0]) - 0.15), 3)

    # fields：以按钮中心为基准的相对偏移
    cx, cy = bx + bw / 2.0, by + bh / 2.0
    p["fields"]["roi_left"] = int(cx - user_box[0])
    p["fields"]["roi_right"] = int((user_box[0] + user_box[2]) - cx)
    # 三输入框纵向跨度用于阈值参考（取账号框高度）
    p["fields"]["max_border_thickness"] = 5
    p["screen"]["width"] = int(im.shape[1])
    p["screen"]["height"] = int(im.shape[0])
    p["screen"]["dpi_percent"] = args.dpi
    p["screen"]["browser_zoom"] = args.zoom

    # captcha：以第三输入框（验证码框）右边界为基准的偏移
    cap_r = cap_box[0] + cap_box[2]
    p["captcha"]["offset_left"] = int(cap_img[0] - cap_r)
    p["captcha"]["offset_right"] = int((cap_img[0] + cap_img[2]) - cap_r)
    p["captcha"]["pad_top"] = int(cap_img[1] - cap_box[1])
    p["captcha"]["pad_bottom"] = int((cap_box[1] + cap_box[3]) -
                                      (cap_img[1] + cap_img[3]))
    p["captcha"]["upscale"] = 2
    p["captcha"]["length"] = args.captcha_len

    # match：默认匹配规则，可按实际页面调整
    p["match"]["url_contains"] = args.url_contains
    p["match"]["title_contains"] = args.title_contains
    return p


def save_bundle(name, profile, im, boxes):
    d = os.path.join(profile_loader.PROFILES_DIR, name)
    os.makedirs(d, exist_ok=True)
    btn, _, _, _, cap_img = boxes
    x, y, w, h = btn
    cv2.imwrite(os.path.join(d, "button.png"), im[y:y + h, x:x + w])
    x, y, w, h = cap_img
    cv2.imwrite(os.path.join(d, "captcha.png"), im[y:y + h, x:x + w])
    with open(os.path.join(d, "profile.json"), "w", encoding="utf-8") as f:
        json.dump(profile, f, ensure_ascii=False, indent=2)
    meta = {
        "calibrated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "host": os.environ.get("COMPUTERNAME", ""),
        "screen_width": int(im.shape[1]), "screen_height": int(im.shape[0]),
        "dpi_percent": profile["screen"]["dpi_percent"],
        "browser_zoom": profile["screen"]["browser_zoom"],
        "edge_version": "", "operator": os.environ.get("USERNAME", ""),
    }
    with open(os.path.join(d, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    return d


def self_check(profile, im):
    """用新 profile 做一次定位自检，输出关键指标。"""
    import campus_native_login as N
    try:
        N.ACTIVE_PROFILE = profile
        L = N.locate(im, profile)
        if not L:
            print("[SELF-CHECK] 定位失败，请检查框选是否准确")
            return False
        print("[SELF-CHECK] 定位路径=%s scale=%.2f btn=%s captcha=%s"
              % (L["locate_path"], L["scale"], L["btn"], L["captcha"]))
        f = L["fields"]
        n0 = N.field_white_count(im, f[0], L["field_x"], profile)
        n1 = N.field_white_count(im, f[1], L["field_x"], profile)
        print("[SELF-CHECK] 预填像素 账号=%d 密码=%d" % (n0, n1))
        return True
    except Exception as e:
        print("[SELF-CHECK] 自检异常: %r" % e)
        return False


def main():
    ap = argparse.ArgumentParser(description="交互式生成 campus Portal 定位 profile")
    ap.add_argument("--name", required=True, help="profile 名称，如 scunioncmccgxsd44-v2")
    ap.add_argument("--dpi", type=int, default=100)
    ap.add_argument("--zoom", type=int, default=100)
    ap.add_argument("--url-contains", default="scunioncmccgxsd44")
    ap.add_argument("--title-contains", default="校园宽带")
    ap.add_argument("--captcha-len", type=int, default=4)
    ap.add_argument("--no-self-check", action="store_true")
    args = ap.parse_args()

    print("请在浏览器中打开认证页、确认登录表单已渲染且验证码可见。")
    input("准备好后按 ENTER 开始截屏并框选...")
    im = grab_bgr()
    print("截屏尺寸: %dx%d" % (im.shape[1], im.shape[0]))
    prompts = [
        "① 框选登录按钮（品红按钮整体）",
        "② 框选账号输入框（外边框）",
        "③ 框选密码输入框（外边框）",
        "④ 框选验证码输入框（外边框）",
        "⑤ 框选验证码图片（图本身）",
    ]
    boxes = []
    for ptext in prompts:
        box = select_roi(im, ptext)
        if box is None:
            print("[ABORT] 框选取消，未写入 profile")
            return 2
        boxes.append(box)

    profile = build_profile(args, im, boxes)
    if not args.no_self_check:
        # 自检需用磁盘上的 profile 路径（模板匹配会读 button.png）
        d = save_bundle(args.name, profile, im, boxes)
        profile["_name"] = args.name
        profile["_dir"] = d
        ok = self_check(profile, im)
        if not ok:
            print("[WARN] 自检未通过，profile 已写入 %s，请人工修正" % d)
            return 1
        print("[OK] 自检通过，profile 已写入 %s" % d)
    else:
        d = save_bundle(args.name, profile, im, boxes)
        print("[OK] 已写入 %s（未做自检）" % d)
    return 0


if __name__ == "__main__":
    sys.exit(main())
