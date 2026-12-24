# -*- coding: utf-8 -*-
"""
中国移动校园网 Portal 自动化登录（服务版 v2）
修复：
- 认证页是 frameset 结构，登录表单在子 frame 中 —— 所有操作定位到子 frame
- 使用系统真实 Chrome + 完整 UA + 反检测注入（实测可渲染，验证码 OCR 成功）
- 支持"已在线"快速返回
"""
import sys
import os
import re
import time
from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

BASE = os.path.dirname(os.path.abspath(__file__))
if BASE not in sys.path:
    sys.path.insert(0, BASE)

# V2.0（G1）：账号密码不再以明文常量存放，改由 cred_store 从 Windows 凭据管理器读取。
# 本文件为已停用的 Playwright 存档脚本，保留仅作技术参考；
# 惰性读取避免在未配置凭据或未装依赖时影响 import。
def _credentials():
    import cred_store
    return cred_store.get_portal_credential()


def _cred(key):
    u, p = _credentials()
    return u if key == "username" else p


# ==================== 配置 ====================
CONFIG = {
    # 探测地址：掉线时访问它会被 BRAS 劫持到 Portal 认证页（校园网专用探测网关）
    "probe_url": "http://192.168.1.1",

    # 认证服务器特征（出现在被劫持后的 URL 中）
    "portal_host_keyword": "218.200.239.185",

    # --force 调试模式用：直接打开的认证页 URL 模板（wlanuserip 为占位符，
    # 实际值由命令行参数 --wlanuserip= 动态传入；生产路径不经过此处，
    # 由 wait_for_portal 从 BRAS 重定向 URL 自动提取真实 wlanuserip）
    "portal_url_template": "http://218.200.239.185:8888/portalserver/scunioncmccgxsd44.jsp?wlanuserip={wlanuserip}&wlanacname=",

    # V2.0（G1）：明文凭据已删除，运行时通过 _credentials() 从凭据管理器读取。

    # 验证码参数
    "captcha_len": 4,
    "captcha_charset": "alnum",     # alnum / digit / alpha
    "max_captcha_retry": 8,

    # 超时
    "timeout_ms": 20000,
    "key_element_wait_ms": 30000,   # 等子 frame 表单渲染的超时（瑞数挑战较慢）

    # 成功/失败判定（注意认证成功页按钮是"下 线"带空格）
    "success_keywords": ["下线", "下 线", "注销", "在线时长", "您已经在线", "剩余流量",
                         "登录成功", "认证成功"],
    "fail_keywords":   ["验证码错误", "密码错误", "账号不存在", "认证失败", "用户不存在"],
}
# ==============================================


# -------- OCR --------
_ocr = None


def get_ocr():
    global _ocr
    if _ocr is None:
        import ddddocr
        _ocr = ddddocr.DdddOcr(show_ad=False)
    return _ocr


# -------- 反检测注入（实测该配置下认证页可正常渲染）--------

ANTI_DETECT_JS = """
// 隐藏 webdriver 特征
Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
Object.defineProperty(navigator, 'languages',  { get: () => ['zh-CN','zh','en'] });
Object.defineProperty(navigator, 'plugins',   { get: () => [1,2,3,4,5] });
Object.defineProperty(navigator, 'platform',  { get: () => 'Win32' });

// 伪装 Chrome runtime
window.chrome = { runtime: {} };
"""


# -------- 子 frame 定位 --------

def get_login_frame(page):
    """找到含登录表单的子 frame（认证页为 frameset 结构）"""
    for f in page.frames:
        if f is page.main_frame:
            continue
        try:
            if f.query_selector("input[type='password'], input[type='text']"):
                return f
        except Exception:
            continue
    return None


# -------- 页面加载 --------

def wait_for_portal(page):
    """
    访问探测地址 192.168.1.1。返回 (state, frame)：
    - ("online", None): 未被劫持（在线时该地址不可达/超时）-> 判定在线
    - ("portal", frame): 被 BRAS 302 到 Portal 且子 frame 表单渲染完成
    - ("netfail", None): 网络层失败，放弃本轮
    """
    print(f"[PROBE] 访问探测地址: {CONFIG['probe_url']}")
    for attempt in range(2):
        try:
            page.goto(CONFIG["probe_url"], wait_until="domcontentloaded",
                      timeout=CONFIG["timeout_ms"])
            break
        except Exception as e:
            print(f"[WARN] goto 失败 ({attempt + 1}/2): {type(e).__name__}: {str(e)[:120]}")
            if attempt == 0:
                # 可能是路由器刚重启/网络未就绪，等待后重试
                print("[WARN] 等待 30 秒后重试（覆盖路由器重启窗口）")
                time.sleep(30)
            else:
                # 在线时 192.168.1.1 不可达（BRAS 不劫持），超时属正常
                print("[INFO] 探测地址不可达，视为在线（BRAS 未劫持）")
                return "online", None

    final_url = page.url
    print(f"[PROBE] 最终 URL: {final_url}")

    page.wait_for_timeout(2000)

    if CONFIG["portal_host_keyword"] not in final_url:
        print(f"[INFO] 未被劫持到 Portal，判定已在线")
        return "online", None

    # 等子 frame 表单渲染（瑞数挑战通常 2-10 秒）
    deadline = time.time() + CONFIG["key_element_wait_ms"] / 1000.0
    frame = None
    while time.time() < deadline:
        frame = get_login_frame(page)
        if frame:
            print("[READY] 检测到登录表单（子 frame 渲染完成）")
            return "portal", frame
        page.wait_for_timeout(2000)

    print("[WARN] 子 frame 表单渲染超时，尝试整页刷新")
    try:
        page.screenshot(path="_debug_blank.png")
        print("[DIAG] 已保存截图 _debug_blank.png")
    except Exception:
        pass
    page.reload(wait_until="domcontentloaded")
    page.wait_for_timeout(8000)
    frame = get_login_frame(page)
    if frame:
        return "portal", frame
    print("[ERROR] 刷新后表单仍未渲染，放弃本轮")
    return "portal", None


# -------- 验证码识别（操作子 frame）--------

def find_captcha_img(frame):
    dom_selectors = [
        "#randomimage",
        "img[src*='captcha']",  "img[src*='verify']",
        "img[src*='code']",     "img[src*='auth']",
        "img[src*='rand']",     "img[src*='CheckCode']",
        "img[id*='captcha']",   "img[id*='verify']",
        "img[id*='code']",      "img[id*='auth']",
        "img[class*='captcha']","img[class*='verify']",
        "#captchaImg", "#verifyImg", "#codeImg", "#authImg",
    ]
    for sel in dom_selectors:
        try:
            el = frame.query_selector(sel)
            if el and el.is_visible():
                print(f"[CAPTCHA] DOM 匹配成功: {sel}")
                return el
        except Exception:
            continue

    try:
        captcha_input = frame.query_selector(
            "input[placeholder*='验证码'], input[name*='captcha'], "
            "input[name*='verify'], input[name*='code'], "
            "#captcha, #verifyCode, #code, input[id*='captcha']"
        )
        if captcha_input:
            sib_js = """inp => {
                let el = inp.parentElement;
                if (!el) return null;
                let img = el.querySelector('img');
                if (img) return img;
                let next = el.nextElementSibling;
                while (next) {
                    img = next.querySelector('img');
                    if (img) return img;
                    next = next.nextElementSibling;
                }
                return null;
            }"""
            handle = captcha_input.evaluate_handle(sib_js)
            if handle and handle.as_element():
                print("[CAPTCHA] 相对定位成功 (输入框相邻图片)")
                return handle.as_element()
    except Exception:
        pass

    try:
        imgs = frame.query_selector_all("img")
        candidates = []
        for img in imgs:
            try:
                box = img.bounding_box()
                if box and 40 <= box["width"] <= 220 and 20 <= box["height"] <= 100:
                    candidates.append((abs(box["width"] * box["height"] - 4500), img))
            except Exception:
                continue
        if candidates:
            candidates.sort(key=lambda x: x[0])
            print("[CAPTCHA] 尺寸启发式匹配")
            return candidates[0][1]
    except Exception:
        pass

    print("[WARN] 所有策略均未定位到验证码图片")
    return None


def recognize_captcha(frame):
    img_el = find_captcha_img(frame)
    if not img_el:
        return None

    # 等图片真实加载完成（刷新后立即截图会拿到半图，OCR 结果变垃圾）
    try:
        frame.wait_for_function(
            "el => el.complete && el.naturalWidth > 0", arg=img_el,
            timeout=5000)
    except Exception:
        print("[WARN] 验证码图片加载等待超时，仍尝试截图")

    try:
        raw_bytes = img_el.screenshot()
        # 保存最近一次验证码截图供诊断
        try:
            with open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                   "captcha_last.png"), "wb") as _cf:
                _cf.write(raw_bytes)
        except Exception:
            pass
    except Exception as e:
        print(f"[WARN] 验证码截图失败: {e}")
        return None

    try:
        text = get_ocr().classification(raw_bytes)
    except Exception as e:
        print(f"[WARN] OCR 调用失败: {e}")
        return None

    print(f"[OCR] 原始结果: '{text}'")

    charset = CONFIG["captcha_charset"]
    if charset == "digit":
        cleaned = re.sub(r"\D", "", text)
    elif charset == "alpha":
        cleaned = re.sub(r"[^a-zA-Z]", "", text)
    else:
        cleaned = re.sub(r"[^a-zA-Z0-9]", "", text)

    print(f"[OCR] 清洗后:   '{cleaned}'")

    if len(cleaned) != CONFIG["captcha_len"]:
        print(f"[OCR] 长度不符 (期望 {CONFIG['captcha_len']}, 实际 {len(cleaned)})，丢弃")
        return None

    return cleaned


def refresh_captcha(frame):
    """换一张新验证码：优先用 JS 强制刷新 src（加时间戳破缓存）"""
    try:
        frame.evaluate("""() => {
            const img = document.querySelector('#randomimage') ||
                        document.querySelector("img[src*='rand']");
            if (img) { img.src = img.src.split('?')[0] + '?t=' + Date.now(); }
        }""")
        time.sleep(2)
        return True
    except Exception:
        pass

    try:
        img_el = find_captcha_img(frame)
        if img_el:
            img_el.click()
            time.sleep(2)
            return True
    except Exception:
        pass

    for sel in [
        "a:has-text('看不清')", "a:has-text('换一张')",
        "span:has-text('看不清')", "span:has-text('换一张')",
        "#refreshCaptcha", "#changeCaptcha",
    ]:
        try:
            el = frame.query_selector(sel)
            if el and el.is_visible():
                el.click()
                time.sleep(2)
                return True
        except Exception:
            continue

    return False


# -------- 表单填写（操作子 frame）--------

def fill_input(frame, selectors, value, label):
    """人类化输入：逐字符 type + 随机延迟，对抗瑞数行为风控"""
    import random
    for sel in selectors:
        try:
            el = frame.query_selector(sel)
            if el and el.is_visible():
                # 先点击聚焦（模拟用户点进输入框）
                el.click()
                time.sleep(random.uniform(0.2, 0.6))
                # 清空（模拟 Ctrl+A + Delete 或多次退格）
                try:
                    el.press("Control+a")
                    el.press("Backspace")
                except Exception:
                    el.fill("")
                time.sleep(random.uniform(0.15, 0.4))
                # 逐字符输入，随机延迟（模拟真人打字节奏）
                for ch in value:
                    el.type(ch, delay=random.randint(80, 260))
                    # 偶尔停顿（模拟思考）
                    if random.random() < 0.08:
                        time.sleep(random.uniform(0.2, 0.5))
                actual = el.input_value()
                print(f"[FILL] {label}: '{actual}'  [{sel}] (humanized)")
                return True
        except Exception:
            continue
    print(f"[WARN] 未找到 {label}")
    return False


def dump_form_structure(frame):
    """诊断：打印表单元素真实属性，用于适配选择器"""
    try:
        info = frame.evaluate("""() => {
            const out = [];
            document.querySelectorAll('input').forEach(el => {
                out.push({tag:'input', type:el.type, id:el.id, name:el.name,
                          placeholder:el.placeholder, class:String(el.className).slice(0,60)});
            });
            document.querySelectorAll('img').forEach(el => {
                const src = el.src || '';
                if (src.includes('rand') || src.includes('code') || src.includes('captcha') || src.includes('verify')) {
                    const r = el.getBoundingClientRect();
                    out.push({tag:'IMG-cap', id:el.id, src:src.slice(-70),
                              size: Math.round(r.width)+'x'+Math.round(r.height), visible: r.width>0});
                }
            });
            document.querySelectorAll('button, a, div, span, input[type=button], input[type=image]').forEach(el => {
                const t = (el.innerText || '').trim();
                const hasClick = !!el.onclick || !!el.getAttribute('onclick');
                if (t && (t.includes('登录') || t.includes('Login'))) {
                    out.push({tag:el.tagName, id:el.id, class:String(el.className).slice(0,60), text:t.slice(0,20), onclick:hasClick});
                }
                if (hasClick && el.id) {
                    out.push({tag:el.tagName+'-onclick', id:el.id, text:t.slice(0,20)});
                }
            });
            return out;
        }""")
        print("[DIAG] 表单结构:")
        for item in info:
            print("   ", item)
    except Exception as e:
        print(f"[DIAG] dump 失败: {e}")


def fill_and_submit(frame, username, password, captcha_text, remember=True):
    import random
    # 瑞数动态防护会采集鼠标轨迹等行为数据写入 FSSBBIl1UgzbN7NT token；
    # Playwright 的 click/type 只产生"瞬移"点击和按键，没有 mousemove，
    # 生成的 token 偏短（实测 343 字符 vs 真人抓包 500~1000），服务器以 400 拒绝。
    # 提交前补一段拟人的鼠标移动，增加行为指纹完整度。
    try:
        pg = frame.page
        for _ in range(6):
            pg.mouse.move(random.randint(200, 1000), random.randint(150, 650),
                          steps=random.randint(4, 12))
            time.sleep(random.uniform(0.08, 0.3))
    except Exception:
        pass
    fill_ok = True
    fill_ok = fill_input(frame, [
        "input[name='username']",   "input[name='userName']",
        "input[name='user']",       "input[name='account']",
        "#username", "#userName", "#account",
        "input[placeholder*='账号']",
        "input[placeholder*='用户名']",
        "input[placeholder*='手机号']",
        "input[type='text']:visible",
    ], username, "账号") and fill_ok

    fill_ok = fill_input(frame, [
        "input[name='password']",   "input[name='pwd']",
        "input[name='passWord']",   "#password", "#pwd",
        "input[type='password']:visible",
    ], password, "密码") and fill_ok

    # 关键修正：抓包证实提交时 password 字段（passwordIn_1）值为占位符文本
    # "请输入上网密码"，而不是空值。页面 JS 读取该字段拼装 POST 参数，
    # 为空会导致服务器返回空页拒绝认证。
    try:
        frame.evaluate("""() => {
            const el = document.querySelector('#passwordIn_1');
            if (el) {
                el.value = '\u8bf7\u8f93\u5165\u4e0a\u7f51\u5bc6\u7801';
                el.dispatchEvent(new Event('input', {bubbles: true}));
                el.dispatchEvent(new Event('change', {bubbles: true}));
            }
        }""")
        print("[FILL] 已设置 passwordIn_1 占位符值（模拟真实浏览器提交）")
    except Exception as e:
        print(f"[FILL] passwordIn_1 设置失败: {e}")

    fill_ok = fill_input(frame, [
        "#ps", "input[name='psNum']",
        "input[name='captcha']",    "input[name='verifyCode']",
        "input[name='code']",       "input[name='authCode']",
        "#captcha", "#verifyCode", "#code",
        "input[placeholder*='验证码']",
    ], captcha_text, "验证码") and fill_ok

    if not fill_ok:
        print("[DIAG] 有输入框未匹配，dump 表单结构:")
        dump_form_structure(frame)

    if remember:
        for sel in [
            "#autocheckbox",
            "input[name='remember']", "input[name='rememberMe']",
            "#remember", "#rememberMe",
            "input[type='checkbox']:visible",
        ]:
            try:
                el = frame.query_selector(sel)
                if el and el.is_visible():
                    if not el.is_checked():
                        el.check()
                    print("[FILL] 已勾选 记住账号密码")
                    break
            except Exception:
                continue

    # 瑞数 NT token 随行为采集周期增长：真人成功抓包为 535 字符（页面停留约
    # 50 秒），脚本提交过快时只有 96~343 字符，被瑞数以 400 拒绝。
    # 点击前持续模拟鼠标/键盘行为驱动瑞数 JS 采集，等 token 成熟再提交。
    try:
        _ctx = frame.page.context
        _deadline = time.time() + 45
        while time.time() < _deadline:
            _nt_len = 0
            try:
                for _c in _ctx.cookies("http://218.200.239.185:8888/"):
                    if _c["name"] == "FSSBBIl1UgzbN7NT":
                        _nt_len = len(_c.get("value", ""))
                        break
            except Exception:
                pass
            if _nt_len >= 450:
                print(f"[TOKEN] 瑞数 NT token 已成熟: {_nt_len} 字符")
                break
            for _ in range(3):
                frame.page.mouse.move(random.randint(200, 1000),
                                      random.randint(150, 650),
                                      steps=random.randint(4, 12))
                time.sleep(random.uniform(0.1, 0.35))
            try:
                frame.page.keyboard.press("Shift")
            except Exception:
                pass
            time.sleep(2)
        else:
            print("[TOKEN] 等待 45 秒 NT 仍未达 450，按现状提交")
    except Exception as e:
        print(f"[WARN] token 等待异常: {e}")

    # 剥离 Tomcat URL 重写进 form.action 的 ;jsessionid=XXX。
    # 真人成功提交的 URL 是 unionautologin.do?brasip=...（无 ;jsessionid=），
    # 脚本用全新 context 首次请求无 JSESSIONID cookie 时会被 Tomcat 重写，
    # 瑞数视此为异常特征。这里在**页面内**改 DOM，不启用 CDP Fetch/route，
    # 保证 POST 由浏览器原生发起、头部与真人逐字节一致。
    try:
        _fixed = frame.evaluate("""() => {
            let n = 0;
            for (const f of document.forms) {
                let a = f.getAttribute('action') || '';
                if (a.includes(';jsessionid=')) {
                    const b = a.replace(/;jsessionid=[^?&]+/, '');
                    f.setAttribute('action', b);
                    n++;
                }
            }
            // 部分页面把提交 URL 存在 JS 变量里，兜底改写常见全局
            for (const k of ['loginUrl', 'submitUrl', 'actionUrl', 'formUrl']) {
                if (typeof window[k] === 'string' && window[k].includes(';jsessionid=')) {
                    window[k] = window[k].replace(/;jsessionid=[^?&]+/, '');
                    n++;
                }
            }
            return {n: n, actions: Array.from(document.forms).map(f => f.getAttribute('action')).slice(0, 5)};
        }""")
        print(f"[FIX] 页面内剥离 form.action 的 ;jsessionid=: 改写 {_fixed['n']} 处, actions={_fixed['actions']}")
    except Exception as e:
        print(f"[WARN] 页面内剥离 ;jsessionid= 失败: {type(e).__name__}: {str(e)[:120]}")

    for sel in [
        "#login_btn",
        "button:has-text('确认登录')", "button:has-text('登录')",
        "button:has-text('Login')",   "input[type='submit']",
        "input[value*='登录']",       "input[type='image']",
        "img[src*='login']",          "img[src*='btn']",
        "#loginBtn", "#submitBtn",
        "a:has-text('确认登录')",     "a:has-text('登录')",
        ".login-btn", ".submit-btn", ".btn-login",
    ]:
        try:
            el = frame.query_selector(sel)
            if el and el.is_visible():
                # 人类化点击：填完表单先停顿，再悬停按钮，再点击
                import random
                time.sleep(random.uniform(0.8, 2.0))
                try:
                    el.hover()
                    time.sleep(random.uniform(0.2, 0.6))
                except Exception:
                    pass
                el.click()
                print(f"[CLICK] 登录按钮 [{sel}]")
                return True
        except Exception:
            continue

    print("[WARN] 未找到登录按钮，dump 表单结构:")
    dump_form_structure(frame)
    return False


# -------- 结果判定 --------

def verify_network_in_browser(page):
    """在浏览器中访问外网验证认证是否真实生效（终极判定）"""
    for u in ("http://www.baidu.com/", "http://www.msftconnecttest.com/connecttest.txt"):
        try:
            page.goto(u, wait_until="domcontentloaded", timeout=10000)
            if "218.200.239.185" not in page.url:
                print(f"[NET] 浏览器访问 {u} 成功，未被劫持 -> 认证已生效")
                return True
            print(f"[NET] 浏览器访问 {u} 仍被劫持")
        except Exception as e:
            print(f"[NET] 浏览器访问 {u} 失败: {type(e).__name__}")
    return False


def check_result(frame, page=None):
    """判定登录结果。判定优先级：
    1. frame URL 离开 unionautologin 登录页（如跳到 scunlcnmcxgx.do 成功页）-> success
    2. 成功关键词（"您已经在线"、"下 线"等）-> success
    3. 失败关键词 / 密码框仍在 -> fail
    4. 空页（抓包证实 POST 被瑞数以 400 Bad Request 拒绝，响应体为空）-> retry
    5. 其他 -> unknown（dump 诊断内容）
    """
    time.sleep(6)   # 等提交结果页渲染

    def inspect():
        try:
            content = frame.content()
            url = frame.url
        except Exception:
            return "unknown"
        # URL 强信号：成功页是 scunlcnmcxgx.do 等页面，不在 unionautologin 上
        if "unionautologin" not in url:
            print(f"[RESULT] SUCCESS — frame 已离开登录页: {url[:130]}")
            return "success"
        for kw in CONFIG["fail_keywords"]:
            if kw in content:
                print(f"[RESULT] FAIL — 失败关键词: {kw}")
                return "fail"
        for kw in CONFIG["success_keywords"]:
            if kw in content:
                print(f"[RESULT] SUCCESS — 成功关键词: {kw}")
                return "success"
        # 抓包证实：自动化提交被瑞数拦截时服务器返回 400 Bad Request + 空 chunked body，
        # 浏览器把 frame 显示成 <html><head></head><body></body></html>。
        # 这不是"结果未知"，而是明确的提交被拒：应立刻重载认证页换全新 token+验证码重试，
        # 而不是干等 3 分钟（原逻辑让 max_captcha_retry 形同虚设，每轮只提交一次）。
        stripped = re.sub(r"\s+", "", content or "")
        if stripped.lower() in ("<html><head></head><body></body></html>", "<html></html>", "<html><body></body></html>", ""):
            print("[RESULT] REJECTED — 服务器返回空页(400)，判定提交被瑞数/验证码拒绝")
            return "retry"
        try:
            if frame.query_selector("input[type='password']") is not None:
                print("[RESULT] FAIL — 密码框仍在（登录页未离开）")
                return "fail"
        except Exception:
            pass
        return "unknown"

    result = inspect()
    if result == "unknown":
        # 页面可能还在加载，再等 5 秒复查
        time.sleep(5)
        result = inspect()
    if result == "unknown":
        # 诊断 dump：看提交后页面到底显示了什么
        try:
            print("[DIAG] 主页面 URL:", page.url if page else "?")
            print("[DIAG] frame URL:", frame.url)
            fc = frame.content()
            print("[DIAG] frame 内容 (前 1200 字):", fc[:1200].replace("\n", " "))
        except Exception as e:
            print("[DIAG] dump 失败:", e)
    print(f"[RESULT] FINAL: {result} url={frame.url}")
    return result


# -------- 浏览器启动 --------

def launch_browser(p):
    """抓包对比结论：唯一成功的 POST 来自真人 Edge 158（UA 带 Edg/158.0.0.0），
    脚本用 Chrome 的 5 次提交全部被瑞数以 400 拒绝。瑞数把浏览器指纹
    （UA / Accept-Language / 头部特征）与 FSSBBIl1UgzbN7N token 绑定校验，
    因此必须优先使用系统真实 Edge，与手动认证时的环境一致。"""
    browser_args = [
        "--disable-blink-features=AutomationControlled",
        "--disable-infobars",
        "--no-sandbox",
        "--disable-setuid-sandbox",
        "--disable-extensions",
        "--disable-dev-shm-usage",
    ]
    try:
        print("[BROWSER] 尝试使用系统 Edge（与真人成功抓包一致）")
        return p.chromium.launch(headless=False, channel="msedge", args=browser_args)
    except Exception as e:
        print(f"[BROWSER] Edge 启动失败({type(e).__name__})，回退 Chrome")
    try:
        return p.chromium.launch(headless=False, channel="chrome", args=browser_args)
    except Exception:
        print("[BROWSER] 系统 Chrome 启动失败，回退自带 Chromium")
        return p.chromium.launch(headless=False, args=browser_args)


# -------- 主流程 --------

def run_login(force_portal=False, force_ip=None):
    """返回 True=在线或登录成功，False=登录失败。
    force_portal=True 时跳过在线检测，直接打开认证页（调试用，
    需配合 force_ip 指定 wlanuserip；生产路径由重定向动态获取）"""
    with sync_playwright() as p:
        browser = launch_browser(p)

        ctx = browser.new_context(
            viewport={"width": 1280, "height": 800},
            # 抓包对比：成功提交 UA = "...Chrome/158.0.0.0 Safari/537.36 Edg/158.0.0.0"
            # 失败提交 UA = "...Chrome/158.0.0.0 Safari/537.36"（脚本手工覆盖值）。
            # 手工覆盖 UA 会让 navigator.userAgent/UA 头与 Edge 的其余指纹不一致，
            # 瑞数校验 token 与指纹绑定关系时以 400 拒绝。改为使用 Edge 原生 UA。
            timezone_id="Asia/Shanghai",
            # 关键（抓包逐字节对比结论）：不要传 locale，也不要用
            # extra_http_headers / user_agent 覆盖任何请求头。
            # 真人成功提交的 POST 头顺序为
            #   Host, Connection, Content-Length, Cache-Control,
            #   Upgrade-Insecure-Requests, Content-Type, User-Agent(Edg/158),
            #   Origin, Accept, Referer, Accept-Encoding,
            #   Accept-Language(zh-CN,zh;q=0.9,...), Cookie
            # 系统 Edge 原生生成的头与之逐字段、逐顺序完全一致；
            # 传 locale="zh-CN" 会把 Accept-Language 压成单值并把
            # navigator.languages 压成 ['zh-CN']，extra_http_headers 会把
            # 该头插到 Origin 之后改变顺序 —— 两者都破坏瑞数指纹一致性。
        )
        # 注意：不注入反检测 JS。实测注入会破坏认证页渲染（瑞数检测/页面JS冲突）。

        # ============ 根因修复（capture_guard_e2e 抓包结论）============
        # 真人成功 POST(f=116) 头：Cache-Control: max-age=0，无 Pragma -> 200
        # f=1204/2242 及自动流程全部 33 个 POST：
        #   Pragma: no-cache + Cache-Control: no-cache -> 400
        # `route.continue_()` 走 CDP Fetch 域重放请求，Chromium 会给被接管
        # 的请求加上 no-cache 头；瑞数把请求头指纹与 FSSBBIl1UgzbN7N token
        # 绑定校验，指纹一变即 400。且上面那个正则把 unionautologin.do 的
        # GET 也一并接管了（36 个 GET 同样带 no-cache），连行为采集都被破坏。
        # 结论：**绝对不要用 ctx.route / CDP Fetch 接管任何请求**。
        # ;jsessionid= 改由页面内 JS 直接改 form.action 剥离（不经过网络层）。

        # 注入"记住账号密码"cookie（抓包证实自动登录依赖 username_2/pwd_2）
        try:
            ctx.add_cookies([
                {"name": "username_2", "value": _cred("username"),
                 "url": "http://218.200.239.185:8888/"},
                {"name": "pwd_2", "value": _cred("password"),
                 "url": "http://218.200.239.185:8888/"},
            ])
            print("[COOKIE] 已注入记住凭证 cookie")
        except Exception as e:
            print(f"[COOKIE] 注入失败: {e}")

        page = ctx.new_page()
        page.set_default_timeout(CONFIG["timeout_ms"])

        # 捕获提交的 POST 参数（诊断：与成功抓包对比定位差异）
        def _on_request(req):
            if "unionautologin" in req.url and req.method == "POST":
                print("[POST] 提交请求 URL:", req.url[:180])
                print("[POST] 提交参数:", req.post_data)
                try:
                    print("[POST] 请求头 Cookie:", req.headers.get("cookie", "")[:300])
                except Exception:
                    pass

        page.on("request", _on_request)

        post_status = {"code": None}

        def _on_response(resp):
            try:
                if "unionautologin" in resp.url and resp.request.method == "POST":
                    post_status["code"] = resp.status
                    print(f"[POST-RESP] status={resp.status} url={resp.url[:180]}")
            except Exception:
                pass

        page.on("response", _on_response)

        try:
            if force_portal:
                if not force_ip:
                    print("[FORCE] 缺少 wlanuserip，请用 --wlanuserip=<ip> 参数指定")
                    browser.close()
                    return False
                portal_url = CONFIG["portal_url_template"].format(wlanuserip=force_ip)
                print(f"[FORCE] 直接打开认证页: {portal_url}")
                # goto 容错：掉线瞬间网络抖动时等待重试
                for _goto_attempt in range(2):
                    try:
                        page.goto(portal_url, wait_until="domcontentloaded",
                                  timeout=CONFIG["timeout_ms"])
                        break
                    except Exception as e:
                        print(f"[WARN] 认证页 goto 失败 ({_goto_attempt + 1}/2): "
                              f"{type(e).__name__}: {str(e)[:120]}")
                        if _goto_attempt == 0:
                            print("[WARN] 等待 30 秒后重试")
                            time.sleep(30)
                        else:
                            print("[FAIL] 认证页不可达，放弃本轮")
                            browser.close()
                            return False
                page.wait_for_timeout(2000)
                state, frame = "portal", get_login_frame(page)
                if frame is None:
                    # 等待渲染（瑞数挑战较慢）
                    deadline = time.time() + CONFIG["key_element_wait_ms"] / 1000.0
                    while time.time() < deadline:
                        frame = get_login_frame(page)
                        if frame:
                            break
                        page.wait_for_timeout(2000)
                    if frame:
                        print("[READY] 检测到登录表单（子 frame）")
            else:
                state, frame = wait_for_portal(page)

            if state == "online":
                print("[OK] 已在线，无需登录")
                browser.close()
                return True

            if state == "netfail":
                print("[FAIL] 网络层不可用，登录无意义，等下一轮")
                browser.close()
                return False

            if frame is None:
                print("[FAIL] 无法定位登录表单（子 frame）")
                browser.close()
                return False

            # 记住认证页 URL：提交被 400 拒绝后重载它，拿全新瑞数 token + 验证码
            main_portal_url = page.url

            for attempt in range(1, CONFIG["max_captcha_retry"] + 1):
                print(f"\n{'='*40}")
                print(f" 第 {attempt}/{CONFIG['max_captcha_retry']} 次尝试")
                print(f"{'='*40}")

                if attempt > 1:
                    # 提交后页面可能重载/跳转，重新定位子 frame
                    f2 = get_login_frame(page)
                    if f2:
                        frame = f2
                        print("[INFO] 已重新定位子 frame")
                    else:
                        # frame 消失不一定是登录成功（可能跳转到空白/异常页），
                        # 不做乐观判定，交给 watchdog 网络探测裁决
                        print("[INFO] 子 frame 已消失，无法继续，本轮结束")
                        print("[DIAG] 主页面 URL:", page.url)
                        browser.close()
                        return False

                captcha_text = recognize_captcha(frame)
                if not captcha_text:
                    # 同一张图再试一次 OCR（减少刷新频率，避免触发验证码风控）
                    time.sleep(1)
                    captcha_text = recognize_captcha(frame)

                if not captcha_text:
                    print("[RETRY] OCR 两次失败，刷新验证码后重试...")
                    refresh_captcha(frame)
                    continue

                fill_and_submit(
                    frame,
                    _cred("username"),
                    _cred("password"),
                    captcha_text,
                    CONFIG.get("remember", True),
                )

                # 诊断：dump 提交时的 cookies（验证是否缺瑞数 FSSBBIl1UgzbN7N token）
                try:
                    cks = ctx.cookies("http://218.200.239.185:8888/")
                    print("[COOKIES] 提交后浏览器 cookies:")
                    for c in cks:
                        v = c.get("value", "")
                        print(f"   {c['name']}={v[:60]}")
                except Exception as e:
                    print(f"[COOKIES] dump 失败: {e}")

                result = check_result(frame, page)

                if result == "success":
                    print("\n[OK] 校园网登录成功！")
                    page.wait_for_timeout(5000)
                    browser.close()
                    return True

                elif result == "fail":
                    print("[RETRY] 登录失败，刷新验证码重试...")
                    refresh_captcha(frame)
                    continue

                elif result == "retry":
                    # POST 被瑞数以 400 拒绝：原逻辑在此干等 3 分钟然后放弃，
                    # 8 次验证码重试形同虚设。改为重载认证页拿全新 token+验证码，
                    # 立即进入下一次尝试（模拟真人失败后刷新重试）。
                    print(f"[RETRY] 提交被拒 (HTTP {post_status['code']})，重载认证页换新鲜验证码...")
                    # 抓包证实：POST 失败后瑞数 NS/NT token 被服务端作废，
                    # 带旧 token 重载认证页会被 400 拦截 → frame 丢失 → 本轮
                    # 8 次重试实际只跑了 1 次。重载前清掉瑞数 cookie，让服务器
                    # 重新下发挑战页生成全新 token。
                    try:
                        _cks = ctx.cookies("http://218.200.239.185:8888/")
                        _keep = [c for c in _cks
                                 if not c["name"].startswith("FSSBBIl1UgzbN7N")]
                        ctx.clear_cookies()
                        if _keep:
                            ctx.add_cookies(_keep)
                        print("[RETRY] 已清除作废的瑞数 token cookie")
                    except Exception as e:
                        print(f"[WARN] 清理瑞数 cookie 失败: {e}")
                    try:
                        page.goto(main_portal_url, wait_until="domcontentloaded",
                                  timeout=CONFIG["timeout_ms"])
                        page.wait_for_timeout(2500)
                        deadline = time.time() + CONFIG["key_element_wait_ms"] / 1000.0
                        while time.time() < deadline and not get_login_frame(page):
                            page.wait_for_timeout(2000)
                    except Exception as e:
                        print(f"[WARN] 重载认证页失败: {type(e).__name__}: {str(e)[:120]}")
                    post_status["code"] = None
                    continue

                else:
                    # unknown：服务器返回空页/无明确响应
                    # 用浏览器直接验证网络是否真实恢复（终极判定）
                    # BRAS 放行可能延迟，验证窗口 3 分钟
                    print("[INFO] 提交结果未知，浏览器验证网络恢复状态（3 分钟窗口）...")
                    deadline = time.time() + 180
                    while time.time() < deadline:
                        if not browser.is_connected():
                            # 浏览器窗口被外部关闭，继续空转无意义，
                            # 立即放弃本轮，让上层换新鲜验证码重试
                            print("[FAIL] 浏览器已被关闭，放弃本轮验证")
                            return False
                        if verify_network_in_browser(page):
                            print("[OK] 浏览器验证网络已恢复，登录生效")
                            browser.close()
                            return True
                        time.sleep(20)
                    print("[FAIL] 3 分钟内网络未恢复，结束本轮")
                    browser.close()
                    return False

            print("\n[FAIL] 已耗尽全部重试次数，登录失败")
            browser.close()
            return False

        except PWTimeout as e:
            print(f"[ERROR] 页面加载超时: {e}")
            browser.close()
            return False
        except Exception as e:
            import traceback
            print(f"[ERROR] 未预期异常: {e}")
            traceback.print_exc()
            browser.close()
            return False


if __name__ == "__main__":
    force = "--force" in sys.argv
    force_ip = None
    for a in sys.argv:
        if a.startswith("--wlanuserip="):
            force_ip = a.split("=", 1)[1]
    ok = run_login(force_portal=force, force_ip=force_ip)
    sys.exit(0 if ok else 1)
##Fucking China Mobile