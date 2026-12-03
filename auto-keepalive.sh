
#!/bin/bash

LOCK_FILE="/var/lock/auto-keepalive.lock"

exec 200>"$LOCK_FILE"

flock -n 200 || exit 0

trap 'rm -f "$LOCK_FILE"' EXIT



LOG="/var/log/keepalive-events.jsonl"

CFG="/opt/roy-panel/keepalive-config.json"

MODE_TAG="[自动]"

[ "${1:-}" = "--manual" ] && MODE_TAG="[手动]"

NCPU="$(nproc 2>/dev/null || echo 1)"



eval "$(python3 - "$CFG" << 'PY'

import json, sys

c = {}

try:

    with open(sys.argv[1], encoding="utf-8") as f:

        c = json.load(f)

except Exception:

    pass

def g(k, d): return c.get(k, d)

print(f"PAUSED={1 if g('paused', False) else 0}")

print(f"STOP_CPU={float(g('stopCpu', 70))}")

print(f"STOP_MEM={float(g('stopMem', 85))}")

print(f"STOP_LOAD={float(g('stopLoad', 2.0))}")

print(f"TRIG_MIN={int(g('triggerMin', 21))}")

print(f"TRIG_MAX={int(g('triggerMax', 24))}")

print(f"CAP_SMOOTH={int(g('capSmooth', 70))}")

print(f"CAP_DUAL={int(g('capDual', 70))}")

print(f"CAP_WAVE={int(g('capWave', 70))}")

print(f"CAP_SPIKE={int(g('capSpike', 70))}")

print(f"RANDOM_ROTATE={1 if g('randomRotate', True) else 0}")

print(f"FIXED_MODE='{str(g('mode', '')).strip()}'")

PY

)"



log_event() {

  echo "{\"time\":\"$(date '+%Y-%m-%d %H:%M:%S')\",\"p95\":$1,\"target\":$2,\"action\":\"$3\",\"detail\":\"${MODE_TAG} $4\"}" >> "$LOG"

  tail -n 200 "$LOG" > "${LOG}.tmp" 2>/dev/null && mv "${LOG}.tmp" "$LOG" 2>/dev/null

}



get_cpu_usage() {

  local u1 n1 s1 i1 io1 ir1 si1 st1 u2 n2 s2 i2 io2 ir2 si2 st2

  read -r _ u1 n1 s1 i1 io1 ir1 si1 st1 _ < /proc/stat

  sleep 1

  read -r _ u2 n2 s2 i2 io2 ir2 si2 st2 _ < /proc/stat

  awk -v t1="$((u1+n1+s1+i1+io1+ir1+si1+st1))" -v id1="$((i1+io1))" -v t2="$((u2+n2+s2+i2+io2+ir2+si2+st2))" -v id2="$((i2+io2))" 'BEGIN{dt=t2-t1; di=id2-id1; if(dt<=0) print 0; else printf "%.1f", (dt-di)*100/dt}'

}



get_mem_usage() {

  free -m | awk 'NR==2{if($2<=0) print 0; else printf "%.1f", $3*100/$2}'

}



guard_system() {

  local cur_cpu cur_mem cur_load

  cur_cpu="$(get_cpu_usage)"

  if awk -v c="$cur_cpu" -v m="$STOP_CPU" 'BEGIN{exit !(c > m)}'; then

    log_event "$1" "$2" "skip" "[跳过-CPU熔断] 当前整机CPU(${cur_cpu}%)超过上限(${STOP_CPU}%)"

    exit 0

  fi

  cur_mem="$(get_mem_usage)"

  if awk -v c="$cur_mem" -v m="$STOP_MEM" 'BEGIN{exit !(c > m)}'; then

    log_event "$1" "$2" "skip" "[跳过-内存熔断] 当前内存(${cur_mem}%)超过上限(${STOP_MEM}%)"

    exit 0

  fi

  cur_load="$(awk '{print $1}' /proc/loadavg)"

  if awk -v l="$cur_load" -v m="$STOP_LOAD" 'BEGIN{exit !(l > m)}'; then

    log_event "$1" "$2" "skip" "[跳过-负载熔断] 当前负载(${cur_load})超过上限(${STOP_LOAD})"

    exit 0

  fi

}



[ "$PAUSED" -eq 1 ] && [ "$MODE_TAG" = "[自动]" ] && { log_event 0 0 "skip" "[跳过-暂停] 面板已开启暂停保活"; exit 0; }



P95="$(for f in /var/log/sysstat/sa[0-9]*; do [ -f "$f" ] && LC_ALL=C sar -u -f "$f" 2>/dev/null; done | awk '($2=="all" || $3=="all") && $1!="Average:" {print 100 - $NF}' | sort -n | awk 'NR==1{a[1]=$1} {n++; a[n]=$1} END{if(n==0) print 0; else {idx=int(n*0.95); if(idx<1) idx=1; if(idx>n) idx=n; print a[idx]}}')"

[ -z "$P95" ] && P95=0



SPAN=$((TRIG_MAX - TRIG_MIN + 1))

[ "$SPAN" -lt 1 ] && SPAN=1

TARGET=$((TRIG_MIN + RANDOM % SPAN))



guard_system "$P95" "$TARGET"



if [ "$MODE_TAG" = "[手动]" ] || awk -v a="$P95" -v b="$TARGET" 'BEGIN{exit !(a < b)}'; then

  if [ "$MODE_TAG" = "[手动]" ]; then

    DELAY=$((5 + RANDOM % 25))

  else

    DELAY=$((RANDOM % 480))

  fi



  if [ "$RANDOM_ROTATE" -eq 0 ] && [ -n "$FIXED_MODE" ]; then

    case "$FIXED_MODE" in

      smooth) MODE=0 ;;

      dual)   MODE=1 ;;

      wave)   MODE=2 ;;

      spike)  MODE=3 ;;

      *)      MODE=$((RANDOM % 4)) ;;

    esac

  else

    R=$((RANDOM % 10))

    if [ $R -lt 3 ]; then MODE=0

    elif [ $R -lt 6 ]; then MODE=1

    elif [ $R -lt 9 ]; then MODE=2

    else MODE=3

    fi

  fi



  case "$MODE" in

    0) MNAME="平缓单峰"; CAP="$CAP_SMOOTH" ;;

    1) MNAME="间歇双波峰"; CAP="$CAP_DUAL" ;;

    2) MNAME="温和波动"; CAP="$CAP_WAVE" ;;

    3) MNAME="偶发高尖峰"; CAP="$CAP_SPIKE" ;;

  esac



  STOP_INT="${STOP_CPU%.*}"

  [ "$CAP" -gt "$STOP_INT" ] && CAP="$STOP_INT"

  [ "$CAP" -lt 20 ] && CAP=20



  log_event "$P95" "$TARGET" "trigger" "计划 ${DELAY}s 后执行 [${MNAME}]"

  sleep "$DELAY"

  guard_system "$P95" "$TARGET"



  SEG_CNT=$((4 + RANDOM % 5))

  DRIFT=$((RANDOM % 11 - 5))

  PEAK_IDX=$((1 + RANDOM % SEG_CNT))

  LAST_SLEEP=0

  SEG_TYPES=()

  SEG_LOADS=()

  SEG_DURS=()

  DETAIL=""



  for ((i=1; i<=SEG_CNT; i++)); do

    DUR=$((15 + RANDOM % 31))

    IS_SLEEP=0

    if [ $i -gt 1 ] && [ $i -lt $SEG_CNT ] && [ $LAST_SLEEP -eq 0 ]; then

      if [ "$MODE" -eq 1 ] && [ $((RANDOM % 10)) -lt 4 ]; then

        IS_SLEEP=1

      elif [ "$MODE" -ne 1 ] && [ $((RANDOM % 10)) -lt 2 ]; then

        IS_SLEEP=1

      fi

    fi



    if [ $IS_SLEEP -eq 1 ]; then

      LAST_SLEEP=1

      SEG_TYPES+=("sleep")

      SEG_LOADS+=(0)

      SEG_DURS+=("$DUR")

      PART="休眠${DUR}s"

    else

      LAST_SLEEP=0

      case "$MODE" in

        0) BASE=$((22 + RANDOM % 12)) ;;

        1) BASE=$((25 + RANDOM % 14)) ;;

        2) BASE=$((20 + RANDOM % 15)) ;;

        3)

          if [ $i -eq $PEAK_IDX ]; then

            BASE=$((40 + RANDOM % 18))

          else

            BASE=$((20 + RANDOM % 12))

          fi

          ;;

      esac

      LOAD=$((BASE + DRIFT))

      [ "$LOAD" -lt 15 ] && LOAD=15

      [ "$LOAD" -gt "$CAP" ] && LOAD="$CAP"

      SEG_TYPES+=("load")

      SEG_LOADS+=("$LOAD")

      SEG_DURS+=("$DUR")

      PART="${LOAD}%(${DUR}s)"

    fi



    if [ -z "$DETAIL" ]; then

      DETAIL="$PART"

    else

      DETAIL="${DETAIL} -> ${PART}"

    fi

  done



  log_event "$P95" "$TARGET" "run" "${MNAME}(${NCPU}核): ${DETAIL}"



  for ((i=0; i<SEG_CNT; i++)); do

    if [ "${SEG_TYPES[$i]}" = "sleep" ]; then

      sleep "${SEG_DURS[$i]}"

    else

      guard_system "$P95" "$TARGET"

      /usr/bin/nice -n 19 /usr/bin/stress-ng --cpu "$NCPU" --cpu-load "${SEG_LOADS[$i]}" --timeout "${SEG_DURS[$i]}s" >/dev/null 2>&1

    fi

  done

else

  log_event "$P95" "$TARGET" "skip" "[跳过-P95达标] 近7天P95(${P95}%)已达动态阈值(${TARGET}%)"

fi

