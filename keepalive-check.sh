
#!/bin/bash

SCRIPT="/usr/local/bin/auto-keepalive.sh"

PANEL_SCRIPT="/opt/roy-panel/auto-keepalive.sh"

LOCK="/var/lock/auto-keepalive.lock"

LOG="/var/log/keepalive-events.jsonl"

HEALTH_LOG="/var/log/keepalive-health.log"

AUTO_FIX=0

CRON_MODE=0

STALE_SEC=2700  # 45 分钟超时阈值



for arg in "$@"; do

  [ "$arg" = "--fix" ] && AUTO_FIX=1

  [ "$arg" = "--cron" ] && CRON_MODE=1 && AUTO_FIX=1

done



alert_msg() {

  local ts

  ts="$(date '+%Y-%m-%d %H:%M:%S')"

  echo "[$ts] [ALERT] $1" | tee -a "$HEALTH_LOG"

}



# 计算最近一条事件距今秒数（提前计算，供锁死锁判定共用）

AGE_SEC=""

LAST_TIME=""

if [ -f "$LOG" ] && [ -s "$LOG" ]; then

  LAST_TIME=$(tail -n 1 "$LOG" | sed -n 's/.*"time":"\([^"]*\)".*/\1/p')

  if [ -n "$LAST_TIME" ]; then

    LAST_EPOCH=$(date -d "$LAST_TIME" +%s 2>/dev/null || echo 0)

    NOW_EPOCH=$(date +%s)

    [ "$LAST_EPOCH" -gt 0 ] && AGE_SEC=$((NOW_EPOCH - LAST_EPOCH))

  fi

fi



if [ "$CRON_MODE" -eq 0 ]; then

  echo "=== 1. 脚本与解释器检查 ==="

  head -n 1 "$SCRIPT" 2>/dev/null || echo "缺失 $SCRIPT"

  bash -n "$SCRIPT" 2>/dev/null && echo "语法: OK" || echo "语法: 失败"

  if [ -f "$PANEL_SCRIPT" ]; then

    cmp -s "$SCRIPT" "$PANEL_SCRIPT" && echo "面板同步: 一致" || echo "面板同步: 有差异"

  fi

  echo "=== 2. 锁与进程检查 ==="

  ps aux | grep -E "stress-ng|auto-keepalive|trace-collector" | grep -v grep || echo "当前无活跃保活/压测/采集进程"

fi



if ! bash -n "$SCRIPT" >/dev/null 2>&1; then

  alert_msg "auto-keepalive.sh 语法校验失败"

fi



if [ -f "$PANEL_SCRIPT" ] && ! cmp -s "$SCRIPT" "$PANEL_SCRIPT"; then

  alert_msg "/usr/local/bin/auto-keepalive.sh 与 /opt/roy-panel/auto-keepalive.sh 存在差异"

fi



ACTIVE_PROCS=$(ps aux | grep -E "stress-ng|auto-keepalive|trace-collector" | grep -v grep || true)



# 锁检测与双重门槛死锁自愈

if [ -f "$LOCK" ]; then

  HOLDER=$(fuser "$LOCK" 2>/dev/null | tr -s ' ' | xargs || true)

  if [ -n "$HOLDER" ]; then

    HOLDER_INFO=$(ps -o pid=,etimes=,args= -p $HOLDER 2>/dev/null | tr '\n' '; ' || true)

    [ "$CRON_MODE" -eq 0 ] && echo "锁状态: 占用中 (PID:$HOLDER) -> $HOLDER_INFO"



    for pid in $HOLDER; do

      ETIME=$(ps -o etimes= -p "$pid" 2>/dev/null | tr -d ' ' || echo 0)

      CMD=$(ps -o args= -p "$pid" 2>/dev/null || true)

      if [ -n "$AGE_SEC" ] && [ "$AGE_SEC" -gt "$STALE_SEC" ] && [ "${ETIME:-0}" -gt "$STALE_SEC" ]; then

        case "$CMD" in

          *trace-collector.py*|*auto-keepalive.sh*)

            if [ "$AUTO_FIX" -eq 1 ]; then

              alert_msg "自动回收卡死占锁进程 PID=$pid (运行${ETIME}s, 事件超时${AGE_SEC}s): $CMD"

              kill -TERM "$pid" 2>/dev/null || true

              sleep 3

              if kill -0 "$pid" 2>/dev/null; then

                kill -KILL "$pid" 2>/dev/null || true

                alert_msg "PID=$pid 未响应 TERM，已执行 KILL 兜底"

              fi

            else

              alert_msg "检测到疑似死锁占锁进程 PID=$pid (运行${ETIME}s, 事件超时${AGE_SEC}s): $CMD（可执行 --fix 自动回收）"

            fi

            ;;

          *)

            alert_msg "锁 $LOCK 被未知进程长期占用 PID=$pid (运行${ETIME}s, 事件超时${AGE_SEC}s): $CMD"

            ;;

        esac

      fi

    done



    # 若回收后锁已无人占用，顺手清理残留锁文件

    if [ "$AUTO_FIX" -eq 1 ]; then

      AFTER_HOLDER=$(fuser "$LOCK" 2>/dev/null | tr -s ' ' | xargs || true)

      if [ -z "$AFTER_HOLDER" ]; then

        rm -f "$LOCK"

      fi

    fi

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



if [ -n "$AGE_SEC" ] && [ "$AGE_SEC" -gt "$STALE_SEC" ] && [ -z "$ACTIVE_PROCS" ]; then

  alert_msg "距最近一条事件已 ${AGE_SEC}s（超45分钟）且无活跃压测/采集进程，最近记录: $LAST_TIME"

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

  } END {

    if(n>0){

      print "样本总数:", n, "区间[<5% / 5-15% / 15-20% / >=20%]:", b1+0, b2+0, b3+0, b4+0

    } else {

      print "暂无 sysstat 样本"

    }

  }'

fi

