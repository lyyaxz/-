# -*- coding: utf-8 -*-
"""
init_credential.py —— V2.0 凭据一次性初始化工具（G1）

用法：
    python init_credential.py

交互流程：
    1) 提示输入校园网账号（回显）
    2) getpass 读入密码（不回显、不入命令行历史）
    3) 调用 cred_store.set_portal_credential 写入 Windows 凭据管理器
    4) 立即读回校验用户名一致，打印结果（不打印密码）

安全约束：
    - 密码不经命令行参数、不写日志、不落明文文件。
    - 首次运行前应先在校园网账号侧修改密码（旧密码已随 V1.0 压缩包泄露）。
"""
import sys
import getpass

import cred_store


def main():
    print("校园网凭据初始化（写入 Windows 凭据管理器）")
    print("目标: %s" % cred_store.TARGET_PORTAL)
    print("提示: 升级前应已在运营商侧修改密码，旧密码视为已泄露。\n")
    try:
        username = input("账号: ").strip()
        password = getpass.getpass("密码: ")
        if not username or not password:
            print("[FAIL] 账号或密码为空，未写入")
            return 2
        confirm = getpass.getpass("再输一次密码: ")
        if password != confirm:
            print("[FAIL] 两次密码不一致，未写入")
            return 2
        cred_store.set_portal_credential(username, password)
        # 读回校验（只读用户名，密码留在局部变量后即丢弃）
        got_user, _ = cred_store.get_portal_credential()
        if got_user != username:
            print("[WARN] 读回用户名不一致，请检查凭据管理器")
            return 1
        print("[OK] 凭据已写入并校验通过（密码未回显、未记录）")
        return 0
    except KeyboardInterrupt:
        print("\n[ABORT] 用户取消")
        return 130
    except Exception as e:
        print("[FAIL] 写入失败: %r" % e)
        return 1


if __name__ == "__main__":
    sys.exit(main())
