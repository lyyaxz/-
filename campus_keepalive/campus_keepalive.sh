#!/bin/sh
# =============================================================================
# 校园网心跳保活脚本（纯心跳版）
# 部署位置: /root/campus_keepalive/campus_keepalive.sh
# 运行方式: crontab 每 2 分钟执行一次
#
# 逻辑:
#   1. 每 2 分钟 curl 跟随重定向探测多个外网地址；探测流量本身即维持
#      BRAS / NAT 会话活跃，降低空闲踢线概率
#   2. HTTP 200 且最终 URL 未被劫持到 portalserver -> 在线，静默退出
#   3. 掉线 -> 只写日志，不在此处重认证
#      瑞数动态防护已使纯 curl 的 GET/POST 认证失效（返回挑战页 ~3.5KB），
#      且在离线窗口与 Windows 侧认证并发。掉线重认证现由 Windows 侧
#      campus_watchdog + campus_guard + campus_native_login 负责。
#
# 兼容: busybox ash（POSIX sh），无 bashism
# =============================================================================

CONF="/root/campus_keepalive/keepalive.conf"
LOG="/root/campus_keepalive/keepalive.log"
PIDFILE="/tmp/campus_keepalive.pid"

# ---------- 读取配置 ----------
if [ -f "$CONF" ]; then
    . "$CONF"
else
    echo "missing config: $CONF" >&2
    exit 1
fi

PROBE_URLS="${PROBE_URLS:-http://www.baidu.com/ http://www.msftconnecttest.com/connecttest.txt}"
PROBE_TIMEOUT="${PROBE_TIMEOUT:-10}"
LOG_MAX_KB="${LOG_MAX_KB:-512}"

UA="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"

# ---------- 工具函数 ----------

log() {
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" >> "$LOG"
}

# 日志轮转：超过上限清空
rotate_log() {
    if [ -f "$LOG" ]; then
        sz=$(wc -c < "$LOG" 2>/dev/null | tr -d ' ')
        [ -n "$sz" ] && [ "$sz" -gt $((LOG_MAX_KB * 1024)) ] 2>/dev/null && : > "$LOG"
    fi
}

# 单实例保护
lock_check() {
    if [ -f "$PIDFILE" ]; then
        pid=$(cat "$PIDFILE" 2>/dev/null)
        if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
            exit 0
        fi
    fi
    echo $$ > "$PIDFILE"
}

cleanup() {
    rm -f "$PIDFILE"
}

# 探测单个 URL：输出 "code final_url"
probe_one() {
    curl -s -L -m "$PROBE_TIMEOUT" -o /dev/null \
         -w '%{http_code} %{url_effective}' \
         -A "$UA" "$1" 2>/dev/null
}

# 探测外网：0=在线 1=掉线
probe() {
    for u in $PROBE_URLS; do
        out=$(probe_one "$u")
        code=${out%% *}
        final=${out#* }
        case "$final" in
            *portalserver*)
                # 被劫持到认证页 -> 掉线
                ;;
            *)
                if [ "$code" = "200" ]; then
                    return 0
                fi
                ;;
        esac
    done
    return 1
}

# ---------- 主流程 ----------

lock_check
rotate_log
trap cleanup EXIT

if probe; then
    # 在线：静默成功（心跳探测流量已发出，会话保持活跃）
    exit 0
fi

log "OFFLINE_DETECTED, re-auth handled by Windows watchdog/guard"
exit 1
