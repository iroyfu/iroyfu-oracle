#!/bin/bash
SCRIPT="/usr/local/bin/auto-keepalive.sh"
PANEL_SCRIPT="/opt/roy-panel/auto-keepalive.sh"
LOCK="/var/lock/auto-keepalive.lock"
LOG="/var/log/keepalive-events.jsonl"
HEALTH_LOG="/var/log/keepalive-health.log"
AUTO_FIX=0
CRON_MODE=0

for arg in "$@"; do
[ "$arg" = "--fix" ] && AUTO_FIX=1
[ "$arg" = "--cron" ] && CRON_MODE=1 && AUTO_FIX=1
done

alert_msg() {
local ts
ts="$(date '+%Y-%m-%d %H:%M:%S')"
echo "[$ts] [ALERT] $1" | tee -a "$HEALTH_LOG"
}

if [ "$CRON_MODE" -eq 0 ]; then
echo "=== 1. 脚本与解释器检查 ==="
head -n 1 "$SCRIPT" 2>/dev/null || echo "缺失 $SCRIPT"
bash -n "$SCRIPT" 2>/dev/null && echo "语法: OK" || echo "语法: 失败"
if [ -f "$PANEL_SCRIPT" ]; then
cmp -s "$SCRIPT" "$PANEL_SCRIPT" && echo "面板同步: 一致" || echo "面板同步: 有差异"
fi
echo "=== 2. 锁与进程检查 ==="
ps aux | grep -E "stress-ng|auto-keepalive" | grep -v grep || echo "当前无活跃保活/压测进程"
fi

if ! bash -n "$SCRIPT" >/dev/null 2>&1; then
alert_msg "auto-keepalive.sh 语法校验失败"
fi

if [ -f "$PANEL_SCRIPT" ] && ! cmp -s "$SCRIPT" "$PANEL_SCRIPT"; then
alert_msg "/usr/local/bin/auto-keepalive.sh 与 /opt/roy-panel/auto-keepalive.sh 存在差异"
fi

ACTIVE_PROCS=$(ps aux | grep -E "stress-ng|auto-keepalive" | grep -v grep || true)

if [ -f "$LOCK" ]; then
HOLDER=$(fuser "$LOCK" 2>/dev/null | tr -s ' ')
if [ -n "$HOLDER" ]; then
[ "$CRON_MODE" -eq 0 ] && echo "锁状态: 占用中 (PID:$HOLDER)"
else
[ "$CRON_MODE" -eq 0 ] && echo "锁状态: 发现无主残留锁 ($LOCK)"
if [ "$AUTO_FIX" -eq 1 ]; then
  rm -f "$LOCK"
  alert_msg "清理了无主残留锁 $LOCK"
else
  echo "提示: 可执行 sudo keepalive-check.sh --fix 清理"
fi
fi
else
[ "$CRON_MODE" -eq 0 ] && echo "锁状态: 无锁文件"
fi

if [ -f "$LOG" ] && [ -s "$LOG" ]; then
LAST_TIME=$(tail -n 1 "$LOG" | sed -n 's/.*"time":"\([^"]*\)".*/\1/p')
if [ -n "$LAST_TIME" ]; then
LAST_EPOCH=$(date -d "$LAST_TIME" +%s 2>/dev/null || echo 0)
NOW_EPOCH=$(date +%s)
AGE_SEC=$((NOW_EPOCH - LAST_EPOCH))
if [ "$AGE_SEC" -gt 2700 ] && [ -z "$ACTIVE_PROCS" ]; then
  alert_msg "距最近一条事件已 ${AGE_SEC}s（超45分钟）且无活跃压测进程，最近记录: $LAST_TIME"
fi
fi
fi

if [ "$CRON_MODE" -eq 0 ]; then
echo "=== 3. Cron 与最新事件日志 ==="
grep -i "auto-keepalive" /var/log/syslog 2>/dev/null | tail -n 3 || journalctl -u cron -n 5 --no-pager 2>/dev/null || true
tail -n 3 "$LOG" 2>/dev/null || echo "无事件日志"
echo "=== 4. 样本与 P95 估算 ==="
for f in /var/log/sysstat/sa[0-9]*; do
[ -f "$f" ] && LC_ALL=C sar -u -f "$f" 2>/dev/null
done | awk '($2=="all" || $3=="all") && $1!="Average:" {
u=100-$NF; n++; a[n]=u
if(u<5) b1++; else if(u<15) b2++; else if(u<20) b3++; else b4++
}
END {
if(n>0) {
  asort(a)
  idx=int(n*0.95)+1; if(idx>n) idx=n
  printf "总样本:%d | <5%%:%d | 5-15%%:%d | 15-20%%:%d | >=20%%:%d | 估算P95:%.2f%%\n", n, b1+0, b2+0, b3+0, b4+0, a[idx]
} else print "无 sar 样本"
}'
echo "=== 5. 最近自检告警 ==="
tail -n 5 "$HEALTH_LOG" 2>/dev/null || echo "暂无告警记录"
fi



write_health_json() {

local syntax_ok="false" panel_sync="true" lock_stale="false" age_sec=-1 last_alert="" now_str

now_str="$(date '+%Y-%m-%d %H:%M:%S')"

bash -n "$SCRIPT" >/dev/null 2>&1 && syntax_ok="true"

if [ -f "$PANEL_SCRIPT" ] && ! cmp -s "$SCRIPT" "$PANEL_SCRIPT"; then

panel_sync="false"

fi

if [ -f "$LOCK" ] && [ -z "$(fuser "$LOCK" 2>/dev/null | tr -s ' ')" ]; then

lock_stale="true"

fi

if [ -f "$LOG" ] && [ -s "$LOG" ]; then

LAST_TIME=$(tail -n 1 "$LOG" | sed -n 's/.*"time":"\([^"]*\)".*/\1/p')

if [ -n "$LAST_TIME" ]; then

  LAST_EPOCH=$(date -d "$LAST_TIME" +%s 2>/dev/null || echo 0)

  [ "$LAST_EPOCH" -gt 0 ] && age_sec=$(( $(date +%s) - LAST_EPOCH ))

fi

fi

[ -f "$HEALTH_LOG" ] && last_alert=$(tail -n 1 "$HEALTH_LOG" | sed 's/"/\\"/g')

cat <<JSON > /var/log/keepalive-health.json

{"checked_at":"$now_str","syntax_ok":$syntax_ok,"panel_sync":$panel_sync,"lock_stale":$lock_stale,"age_sec":$age_sec,"last_alert":"$last_alert"}

JSON

}

write_health_json

