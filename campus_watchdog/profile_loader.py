# -*- coding: utf-8 -*-
"""
profile_loader.py —— V2.0 页面自适应模块（G3）

职责：加载并匹配 profile，把 V1.0 写死在 locate()/field_white_count()/
recognize_captcha() 中的标定参数外置为 JSON 文件。

加载顺序（开发文档 4.2）：
    命令行 --profile 指定 > config.json 的 active_profile
    > 按 match 规则自动匹配 > 内置默认值（V1.0 标定值）

对外接口：
    load_profile(name=None, config=None, config_path=None) -> dict
    list_profiles() -> list[str]
    match_profile(url="", title="") -> str | None
    BUILTIN_PROFILE  —— 与 V1.0 源码一一对应的默认参数
"""
import os
import json
import time

BASE = os.path.dirname(os.path.abspath(__file__))
PROFILES_DIR = os.path.join(BASE, "profiles")
CONFIG_PATH = os.path.join(BASE, "config.json")
PROFILE_LOG = os.path.join(BASE, "profile_loader.log")

# V1.0 内置标定值：不配置 profile 也能运行，行为与原版一致
BUILTIN_PROFILE = {
    "name": "__builtin_v1__",
    "match": {"url_contains": "", "title_contains": "校园宽带"},
    "screen": {"width": 2560, "height": 1600, "dpi_percent": 150, "browser_zoom": 100},
    "anchor": {
        "hsv_low": [155, 110, 120], "hsv_high": [179, 255, 255],
        "min_area": 8000, "min_width": 200, "min_y_ratio": 0.45,
        "base_button_width": 460,
    },
    "fields": {
        "roi_left": 450, "roi_right": 270, "bright_min": 190,
        "row_threshold": 150, "peak_ratio": 0.6, "max_border_thickness": 5,
    },
    "captcha": {
        "offset_left": 70, "offset_right": 345, "pad_top": 5,
        "pad_bottom": 10, "upscale": 2, "length": 4,
    },
    "prefill": {
        "username_white_min": 800, "password_white_min": 150,
        "inner_margin_x": 130, "inner_margin_y": 18, "inner_margin_right": 20,
    },
    "template_match_threshold": 0.82,
    "template_scales": [round(0.8 + 0.05 * i, 2) for i in range(10)],  # 0.80..1.25
}


def _log(event, detail=""):
    line = "[%s] %s: %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), event, detail)
    try:
        with open(PROFILE_LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def load_config(config_path=None):
    """读取 config.json；文件缺失或损坏时返回空 dict（调用方用默认值）。"""
    path = config_path or CONFIG_PATH
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _deep_merge(base, override):
    """用 override 递归覆盖 base，返回新 dict。"""
    out = dict(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def list_profiles():
    """列出 profiles/ 下含 profile.json 的子目录名。"""
    found = []
    try:
        for name in sorted(os.listdir(PROFILES_DIR)):
            if os.path.isfile(os.path.join(PROFILES_DIR, name, "profile.json")):
                found.append(name)
    except Exception:
        pass
    return found


def _read_profile_file(name):
    path = os.path.join(PROFILES_DIR, name, "profile.json")
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return None
        data["_dir"] = os.path.dirname(path)
        return data
    except Exception:
        return None


def match_profile(url="", title=""):
    """按 match 规则匹配 profile；命中多份时取 match 最具体者。

    返回 profile 名称；无命中返回 None。
    """
    best_name, best_score = None, 0
    for name in list_profiles():
        data = _read_profile_file(name)
        if not data:
            continue
        m = data.get("match") or {}
        uc = (m.get("url_contains") or "").strip()
        tc = (m.get("title_contains") or "").strip()
        score = 0
        if uc and uc in (url or ""):
            score += len(uc) * 2
        if tc and tc in (title or ""):
            score += len(tc)
        # 只有任一 match 规则命中才参与候选
        if uc or tc:
            if score > best_score:
                best_name, best_score = name, score
    return best_name


def load_profile(name=None, config=None, config_path=None):
    """按加载顺序解析 profile，返回合并后的 dict（含键 _name/_source）。

    name: 命令行 --profile 显式指定（最高优先级）。
    config: 已解析的 config.json dict；为 None 时内部读取。
    """
    cfg = config if isinstance(config, dict) else load_config(config_path)

    chosen, source = None, "builtin"
    if name:
        chosen, source = name, "cli"
    elif cfg.get("active_profile"):
        chosen, source = cfg["active_profile"], "config"

    data = None
    if chosen:
        data = _read_profile_file(chosen)
        if data is None:
            _log("PROFILE_NOT_FOUND", "%s (source=%s), 回退匹配" % (chosen, source))
            chosen = None
    if chosen is None:
        auto = match_profile()
        if auto:
            data = _read_profile_file(auto)
            chosen, source = (auto, "auto") if data else (None, "builtin")

    if data is None:
        profile = _deep_merge(BUILTIN_PROFILE, {})
        chosen, source = BUILTIN_PROFILE["name"], "builtin"
    else:
        profile = _deep_merge(BUILTIN_PROFILE, data)

    profile["name"] = chosen
    profile["_name"] = chosen
    profile["_source"] = source
    # config 中的模板阈值可覆盖 profile 内同名项
    if "template_match_threshold" in cfg:
        profile["template_match_threshold"] = cfg["template_match_threshold"]
    _log("PROFILE_LOADED", "name=%s source=%s" % (chosen, source))
    return profile
