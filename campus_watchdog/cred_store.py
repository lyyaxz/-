# -*- coding: utf-8 -*-
"""
cred_store.py —— V2.0 凭据安全模块（G1）

对外只暴露三个函数，其余模块不得再直接读写凭据或签名密钥：
    get_portal_credential() -> (username, password)   凭据不存在抛 CredentialMissing
    set_portal_credential(username, password) -> None 一次性写入（由 init_credential.py 调用）
    get_flag_key() -> bytes                            返回 32 字节签名密钥

另提供标志文件 v2 的签名/验签实现（供 watchdog 写、guard 读），
集中在同一模块以保证签名规则唯一：
    make_flag_line(ts, ip, key) -> str
    verify_flag(line, key, now=None, ttl=900) -> (bool, reason)

实现要点（对应开发文档 2.2 / 2.3 / 附录 A）：
  - 账号密码存 Windows 凭据管理器：CredWrite/CredRead，
    Type=CRED_TYPE_GENERIC，Persist=CRED_PERSIST_LOCAL_MACHINE。
  - 签名密钥 os.urandom(32) 生成，经 DPAPI CryptProtectData 加密后
    Base64 文本写入 flag_key.bin；解密用 CryptUnprotectData，绑定当前用户。
    解密失败抛 FlagKeyUnavailable，拒绝签名与验签，且不自动重新生成。
  - 任何时候密码都只存在于函数局部变量，不写日志、不写文件、不经命令行。
"""
import os
import re
import time
import base64
import hmac
import hashlib
import datetime

BASE = os.path.dirname(os.path.abspath(__file__))
KEY_FILE = os.path.join(BASE, "flag_key.bin")
KEY_LOG = os.path.join(BASE, "cred_store.log")

TARGET_PORTAL = "campus-network/portal"       # 账号密码（通用凭据）
TARGET_FLAGKEY = "campus-network/flag-hmac"   # 标志签名密钥（DPAPI 加密后落地）

FLAG_VERSION = "2"
FLAG_TS_FORMAT = "%Y-%m-%d %H:%M:%S"
NONCE_RE = re.compile(r"^[0-9a-f]{12}$")
MAC_RE = re.compile(r"^[0-9a-f]{64}$")
CAMPUS_WAN_NET = "100.64.0.0/10"


class CredentialMissing(Exception):
    """凭据管理器中不存在门户凭据（退出码 3）。"""


class FlagKeyUnavailable(Exception):
    """flag_key.bin 不存在或 DPAPI 解密失败，拒绝签名/验签。"""


def _log(event, detail=""):
    line = "[%s] %s: %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), event, detail)
    try:
        with open(KEY_LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


# ==================== 凭据读写 ====================
def get_portal_credential():
    """返回 (username, password)。凭据不存在抛 CredentialMissing。"""
    try:
        import win32cred
    except ImportError as e:
        raise CredentialMissing("pywin32 不可用，无法读取凭据管理器: %r" % e)
    try:
        c = win32cred.CredRead(TARGET_PORTAL, win32cred.CRED_TYPE_GENERIC)
    except Exception as e:
        _log("CREDENTIAL_MISSING", "TargetName=%s (%r)" % (TARGET_PORTAL, e))
        raise CredentialMissing("凭据管理器中无 %s: %r" % (TARGET_PORTAL, e))
    try:
        username = c["UserName"]
        # CredentialBlob 在 CredWrite 时以 UTF-16LE 写入
        blob = c["CredentialBlob"]
        password = blob.decode("utf-16-le") if isinstance(blob, bytes) else str(blob)
    except Exception as e:
        _log("CREDENTIAL_INVALID", "凭据字段解析失败 (%r)" % e)
        raise CredentialMissing("凭据字段解析失败: %r" % e)
    return username, password


def set_portal_credential(username, password):
    """一次性写入门户凭据。由 init_credential.py 交互调用，密码不入命令行。"""
    try:
        import win32cred
    except ImportError as e:
        raise RuntimeError("pywin32 不可用，无法写入凭据管理器: %r" % e)
    if not username or not password:
        raise ValueError("用户名与密码不能为空")
    cred = {
        "Type": win32cred.CRED_TYPE_GENERIC,
        "TargetName": TARGET_PORTAL,
        "UserName": username,
        # pywin32 312 的 CredWrite 要求 Unicode 字符串（内部转 UTF-16LE）；
        # 旧版 pywin32 接受 bytes，失败时回退，保证两种版本都可用。
        "CredentialBlob": password,
        "Persist": win32cred.CRED_PERSIST_LOCAL_MACHINE,
        "Comment": "campus-network portal credential (V2.0)",
    }
    try:
        win32cred.CredWrite(cred, 0)
    except TypeError:
        cred["CredentialBlob"] = password.encode("utf-16-le")
        win32cred.CredWrite(cred, 0)
    _log("CREDENTIAL_SET", "TargetName=%s user_len=%d" % (TARGET_PORTAL, len(username)))


def delete_portal_credential():
    """删除门户凭据（回滚/验证用例用）。"""
    import win32cred
    try:
        win32cred.CredDelete(TARGET_PORTAL, win32cred.CRED_TYPE_GENERIC)
        _log("CREDENTIAL_DELETED", TARGET_PORTAL)
        return True
    except Exception:
        return False


# ==================== 签名密钥（DPAPI） ====================
def _protect(seed):
    # 注意：DPAPI 的 CryptProtectData / CryptUnprotectData 位于 win32crypt，不是 win32security
    import win32crypt
    return win32crypt.CryptProtectData(
        seed, "campus-network/flag-hmac", None, None, None, 0)


def _unprotect(blob):
    import win32crypt
    return win32crypt.CryptUnprotectData(blob, None, None, None, 0)[1]


def _restrict_owner_only(path):
    """设置文件 DACL 为仅当前用户可读写（开发文档 2.3 实现要点）。"""
    try:
        import win32security
        import ntsecuritycon
        import win32api
        sid = win32security.LookupAccountName("", win32api.GetUserName())[0]
        dacl = win32security.ACL()
        dacl.AddAccessAllowedAce(win32security.ACL_REVISION,
                                 ntsecuritycon.GENERIC_ALL, sid)
        sd = win32security.GetFileSecurity(
            path, win32security.DACL_SECURITY_INFORMATION)
        sd.SetSecurityDescriptorDacl(1, dacl, 0)
        win32security.SetFileSecurity(
            path, win32security.DACL_SECURITY_INFORMATION, sd)
    except Exception as e:
        # 权限收紧失败不阻断功能，但记日志便于排障
        _log("FLAG_KEY_ACL_FAIL", "%r" % e)


def get_flag_key():
    """返回 32 字节签名密钥。首次调用生成并 DPAPI 加密保存。

    解密失败（跨用户/跨机器/文件损坏）抛 FlagKeyUnavailable，
    拒绝签名与验签且不自动重建，避免旧标志被误判为合法。
    """
    try:
        import win32crypt  # noqa: F401  仅用于提前判定依赖可用
    except ImportError as e:
        raise FlagKeyUnavailable("pywin32 不可用，无法使用 DPAPI: %r" % e)

    if os.path.exists(KEY_FILE):
        try:
            with open(KEY_FILE, "rb") as f:
                blob = base64.b64decode(f.read().strip())
            key = _unprotect(blob)
            if len(key) != 32:
                raise ValueError("解密后密钥长度 %d != 32" % len(key))
            return key
        except Exception as e:
            _log("FLAG_KEY_UNAVAILABLE", "解密失败，保留文件等待人工处理 (%r)" % e)
            raise FlagKeyUnavailable("flag_key.bin 无法解密: %r" % e)

    # 首次生成
    try:
        seed = os.urandom(32)
        blob = _protect(seed)
        with open(KEY_FILE, "wb") as f:
            f.write(base64.b64encode(blob))
        _restrict_owner_only(KEY_FILE)
        _log("FLAG_KEY_CREATED", "len=32, dpapi protected")
        return seed
    except Exception as e:
        _log("FLAG_KEY_UNAVAILABLE", "生成失败 (%r)" % e)
        raise FlagKeyUnavailable("签名密钥生成失败: %r" % e)


# ==================== 标志文件 v2 签名 / 验签 ====================
def sign_flag(ts, ip, nonce, key):
    """HMAC-SHA256(前四字段拼接) -> 64 位小写十六进制。"""
    msg = "|".join([FLAG_VERSION, ts, ip, nonce]).encode("utf-8")
    return hmac.new(key, msg, hashlib.sha256).hexdigest()


def make_flag_line(ts, ip, key):
    """生成 v2 标志单行文本: 2|时间|ip|nonce|hmac。"""
    import secrets
    nonce = secrets.token_hex(6)   # 12 位小写十六进制
    mac = sign_flag(ts, ip, nonce, key)
    return "|".join([FLAG_VERSION, ts, ip, nonce, mac])


def verify_flag(line, key, now=None, ttl=900, check_campus_net=True):
    """校验 v2 标志。返回 (ok, reason)。

    reason 取值：format / nonce / hmac / expired / ip / ok
    注意：比较摘要必须用 hmac.compare_digest（附录 A）。
    """
    parts = (line or "").strip().split("|")
    if len(parts) != 5 or parts[0] != FLAG_VERSION:
        return False, "format"
    _, ts, ip, nonce, mac = parts
    if not NONCE_RE.match(nonce):
        return False, "nonce"
    if not MAC_RE.match(mac):
        return False, "hmac"
    expect = sign_flag(ts, ip, nonce, key)
    if not hmac.compare_digest(expect, mac.lower()):
        return False, "hmac"
    # 时间戳有效期（防重放）
    try:
        t = datetime.datetime.strptime(ts, FLAG_TS_FORMAT)
        ref = now or datetime.datetime.now()
        if abs((ref - t).total_seconds()) > ttl:
            return False, "expired"
    except Exception:
        return False, "format"
    # wlanuserip 必须属校园网段
    if check_campus_net:
        try:
            import ipaddress
            if ipaddress.IPv4Address(ip) not in ipaddress.IPv4Network(CAMPUS_WAN_NET):
                return False, "ip"
        except Exception:
            return False, "ip"
    return True, "ok"


def is_v1_flag(line):
    """判断是否为 v1 无签名标志（两段：时间|ip）。"""
    parts = (line or "").strip().split("|")
    return len(parts) == 2 and parts[0] != FLAG_VERSION
