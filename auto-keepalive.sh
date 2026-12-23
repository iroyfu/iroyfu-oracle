
#!/bin/bash

LOCK_FILE="/var/lock/auto-keepalive.lock"

exec 200>"$LOCK_FILE"

flock -n 200 || exit 0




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

print(f"STOP_CPU={float(g('stopCpu', g('max_cpu', 70)))}")

print(f"STOP_MEM={float(g('stopMem', g('max_mem', 85)))}")

print(f"STOP_LOAD={float(g('stopLoad', g('max_load', 2.0)))}")

print(f"TRIG_MIN={int(g('triggerMin', g('wave_min', 21)))}")

print(f"TRIG_MAX={int(g('triggerMax', g('wave_max', 24)))}")

print(f"CAP_SMOOTH={int(g('capSmooth', g('wave_cap', 70)))}")

print(f"CAP_DUAL={int(g('capDual', g('twin_cap', 70)))}")

print(f"CAP_WAVE={int(g('capWave', g('wave_cap', 70)))}")

print(f"CAP_SPIKE={int(g('capSpike', g('peak_cap', 70)))}")

print(f"RANDOM_ROTATE={1 if g('randomRotate', True) else 0}")

print(f"FIXED_MODE='{str(g('mode', '')).strip()}'")

PY

)"



RUN_ID="run_$(date '+%Y%m%d_%H%M%S')_$$"
log_event() {

  local _p3="${P95_3D:-${1:-0}}" _p7="${P95_7D:-${1:-0}}"
  echo "{\"run_id\":\"${RUN_ID}\",\"time\":\"$(date '+%Y-%m-%d %H:%M:%S')\",\"p95\":$1,\"p95_3d\":${_p3},\"p95_7d\":${_p7},\"target\":$2,\"action\":\"$3\",\"detail\":\"${MODE_TAG} $4\"}" >> "$LOG"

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



# --- VPN 流量感知避让与饥饿兜底 ---

VPN_STATE_FILE="/run/keepalive_vpn_state.env"

VPN_LOW_KBPS=200

VPN_HIGH_KBPS=1536

VPN_MAX_DEFER=4

VPN_LAST_MODE="NORMAL"

VPN_LAST_KBPS=0



sample_iface_kbps() {

  local iface r1 t1 r2 t2 dr dt

  iface="$(ip -o route get 1.1.1.1 2>/dev/null | awk '{print $5}')"

  [ -z "$iface" ] && { echo 0; return 0; }

  read -r r1 t1 < <(awk -F'[: ]+' -v i="$iface" '$0 ~ ("^[[:space:]]*"i":") {print $3, $11}' /proc/net/dev 2>/dev/null)

  sleep 2

  read -r r2 t2 < <(awk -F'[: ]+' -v i="$iface" '$0 ~ ("^[[:space:]]*"i":") {print $3, $11}' /proc/net/dev 2>/dev/null)

  [ -z "$r1" ] || [ -z "$r2" ] && { echo 0; return 0; }

  dr=$((r2 - r1)); dt=$((t2 - t1))

  [ "$dr" -lt 0 ] && dr=0; [ "$dt" -lt 0 ] && dt=0

  echo $(( (dr + dt) / 2 / 1024 ))

}



vpn_check_mode() {

  local k1 k2 kbps defer_cnt=0

  [ -f "$VPN_STATE_FILE" ] && . "$VPN_STATE_FILE"

  k1="$(sample_iface_kbps)"

  k2="$(sample_iface_kbps)"

  kbps=$(( k1 > k2 ? k1 : k2 ))

  VPN_LAST_KBPS="$kbps"



  if [ "$k1" -gt "$VPN_HIGH_KBPS" ] && [ "$k2" -gt "$VPN_HIGH_KBPS" ]; then

    defer_cnt=$((defer_cnt + 1))

    if [ "$defer_cnt" -ge "$VPN_MAX_DEFER" ]; then

      printf 'defer_cnt=0
' > "$VPN_STATE_FILE"

      VPN_LAST_MODE="STARVATION"

      return 0

    fi

    printf 'defer_cnt=%d
' "$defer_cnt" > "$VPN_STATE_FILE"

    VPN_LAST_MODE="YIELD"

    return 0

  fi



  printf 'defer_cnt=0
' > "$VPN_STATE_FILE"

  if [ "$kbps" -ge "$VPN_LOW_KBPS" ]; then

    VPN_LAST_MODE="THROTTLE"

  else

    VPN_LAST_MODE="NORMAL"

  fi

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



calc_p95() {

  local days="$1"

  find /var/log/sysstat -maxdepth 1 -name 'sa[0-9]*' -type f -printf '%T@ %p\n' 2>/dev/null | sort -nr | head -n "$days" | awk '{print $2}' | sort | xargs -r -I{} sh -c 'LC_ALL=C sar -u -f "$1" 2>/dev/null || true' _ {} | awk '($2=="all" || $3=="all") && $1!="Average:" {print 100 - $NF}' | sort -n | awk 'NR==1{a[1]=$1} {n++; a[n]=$1} END{if(n==0) print 0; else {idx=int(n*0.95); if(idx<1) idx=1; if(idx>n) idx=n; print a[idx]}}'

}

P95_3D="$(calc_p95 3)"

P95_7D="$(calc_p95 7)"

[ -z "$P95_3D" ] && P95_3D=0

[ -z "$P95_7D" ] && P95_7D=0

P95="$P95_3D"




SPAN=$((TRIG_MAX - TRIG_MIN + 1))

[ "$SPAN" -lt 1 ] && SPAN=1

TARGET=$((TRIG_MIN + RANDOM % SPAN))



guard_system "$P95" "$TARGET"



if [ "$MODE_TAG" = "[手动]" ] || awk -v d3="$P95_3D" -v d7="$P95_7D" -v b="$TARGET" 'BEGIN{exit !((d3 < b) || (d7 < b))}'; then

  if [ "$MODE_TAG" = "[手动]" ]; then

    DELAY=$((5 + RANDOM % 25))

  else

    DELAY=$((RANDOM % 1200))

  fi



  if [ "$RANDOM_ROTATE" -eq 0 ] && [ -n "$FIXED_MODE" ]; then

    case "$FIXED_MODE" in

      smooth) MODE=0 ;;

      dual)   MODE=1 ;;

      wave)   MODE=2 ;;

      spike)  MODE=3 ;;

      *)      MODE=4 ;;

    esac

  else

    MODE=4

  fi



  case "$MODE" in

    0) MNAME="平缓单峰"; CAP="$CAP_SMOOTH" ;;

    1) MNAME="间歇双波峰"; CAP="$CAP_DUAL" ;;

    2) MNAME="温和波动"; CAP="$CAP_WAVE" ;;

    3) MNAME="偶发高尖峰"; CAP="$CAP_SPIKE" ;;

    4) MNAME="随机多峰聚合"; CAP="$CAP_SMOOTH"

       [ "$CAP_DUAL" -gt "$CAP" ] && CAP="$CAP_DUAL"

       [ "$CAP_WAVE" -gt "$CAP" ] && CAP="$CAP_WAVE"

       [ "$CAP_SPIKE" -gt "$CAP" ] && CAP="$CAP_SPIKE" ;;

  esac



  STOP_INT="${STOP_CPU%.*}"

  [ "$CAP" -gt "$STOP_INT" ] && CAP="$STOP_INT"

  [ "$CAP" -lt 20 ] && CAP=20



  log_event "$P95" "$TARGET" "trigger" "计划 ${DELAY}s 后执行 [${MNAME}]"

  sleep "$DELAY"

  guard_system "$P95" "$TARGET"



  if [ "$MODE" -eq 4 ]; then

    SEG_CNT=$((5 + RANDOM % 8))

  else

    SEG_CNT=$((3 + RANDOM % 8))

  fi

  DRIFT=$((RANDOM % 7 - 3))

  SLEEP_IDX=$((2 + RANDOM % (SEG_CNT - 2)))

  PEAK_IDX=$((1 + RANDOM % SEG_CNT))

  [ "$PEAK_IDX" -eq "$SLEEP_IDX" ] && PEAK_IDX=$((SLEEP_IDX + 1))

  LAST_SLEEP=0

  SEG_TYPES=()

  SEG_LOADS=()

  SEG_DURS=()

  DETAIL=""



  for ((i=1; i<=SEG_CNT; i++)); do

    DUR=$((10 + RANDOM % 66))

    IS_SLEEP=0

    if [ $i -gt 1 ] && [ $i -lt $SEG_CNT ] && [ $LAST_SLEEP -eq 0 ] && [ $i -ne $PEAK_IDX ]; then

      if [ "$MODE" -eq 4 ]; then

        if [ $i -eq $SLEEP_IDX ] || [ $((RANDOM % 10)) -lt 3 ]; then

          IS_SLEEP=1

        fi

      elif [ "$MODE" -eq 1 ] && [ $((RANDOM % 10)) -lt 4 ]; then

        IS_SLEEP=1

      elif [ "$MODE" -eq 2 ] && [ $((RANDOM % 10)) -lt 2 ]; then

        IS_SLEEP=1

      fi

    fi



    if [ $IS_SLEEP -eq 1 ]; then

      DUR=$((8 + RANDOM % 48))

      SEG_TYPES+=("sleep")

      SEG_LOADS+=(0)

      SEG_DURS+=("$DUR")

      LAST_SLEEP=1

      SEG_TXT="休眠${DUR}s"

    else

      LAST_SLEEP=0

      if [ "$MODE" -eq 4 ]; then

        if [ $i -eq $PEAK_IDX ] && [ $i -ne $SLEEP_IDX ]; then

          BASE=$((48 + RANDOM % 11))

          DUR=$((12 + RANDOM % 11))

        elif [ $((RANDOM % 2)) -eq 0 ]; then

          BASE=$((20 + RANDOM % 11))

        else

          BASE=$((35 + RANDOM % 14))

        fi

      elif [ "$MODE" -eq 0 ]; then

        BASE=$((22 + RANDOM % 12))

      elif [ "$MODE" -eq 1 ]; then

        BASE=$((25 + RANDOM % 14))

      elif [ "$MODE" -eq 2 ]; then

        BASE=$((20 + RANDOM % 15))

      else

        if [ $i -eq $PEAK_IDX ]; then

          BASE=$((40 + RANDOM % 18))

        else

          BASE=$((20 + RANDOM % 12))

        fi

      fi

      LOAD=$((BASE + DRIFT))

      [ "$LOAD" -lt 15 ] && LOAD=15

      [ "$LOAD" -gt "$CAP" ] && LOAD="$CAP"

      SEG_TYPES+=("load")

      SEG_LOADS+=("$LOAD")

      SEG_DURS+=("$DUR")

      SEG_TXT="${LOAD}%(${DUR}s)"

    fi



    if [ -z "$DETAIL" ]; then

      DETAIL="$SEG_TXT"

    else

      DETAIL="${DETAIL} -> ${SEG_TXT}"

    fi

  done



  log_event "$P95" "$TARGET" "run" "${MNAME}(${NCPU}核): ${DETAIL}"



  RUN_TS="$(TZ=Asia/Shanghai date '+%Y-%m-%d %H:%M:%S')"

  /usr/bin/python3 /opt/roy-panel/trace-collector.py "$RUN_TS" >/dev/null 2>&1 &

  TRACE_PID=$!
  mkdir -p /tmp/keepalive-runs
  RUN_META="/tmp/keepalive-runs/$$.json"
  printf '{"ts":"%s","pid":%d,"trace_pid":%d}\n' "$RUN_TS" "$$" "$TRACE_PID" > "$RUN_META"
cleanup_run() {

    log_event "$P95" "$TARGET" "stop" "任务被中断或终止"
    pkill -P "$$" 2>/dev/null || true

    [ -n "$TRACE_PID" ] && kill -TERM "$TRACE_PID" 2>/dev/null || true

    rm -f "$RUN_META"

  }
  trap 'cleanup_run; exit 143' TERM INT
  trap 'rm -f "$RUN_META"' EXIT

  # 扩大单轮总时长离散度：按 0.55x~1.85x 缩放各段，并偶发长/短轮档位
  _TIER=$((RANDOM % 10))
  for ((i=0; i<${#SEG_DURS[@]}; i++)); do
    _scale=$((55 + RANDOM % 131))
    _d=$((SEG_DURS[$i] * _scale / 100))
    if [ "$_TIER" -lt 2 ]; then
      _d=$((_d * 60 / 100))
    elif [ "$_TIER" -ge 8 ]; then
      _d=$((_d * 145 / 100))
    fi
    if [ "${SEG_TYPES[$i]}" = "sleep" ]; then
      [ "$_d" -lt 5 ] && _d=5
      [ "$_d" -gt 90 ] && _d=90
    else
      [ "$_d" -lt 8 ] && _d=8
      [ "$_d" -gt 120 ] && _d=120
    fi
    SEG_DURS[$i]=$_d
  done



  vpn_check_mode

  if [ "$VPN_LAST_MODE" = "STARVATION" ] && [ "$SEG_CNT" -gt 1 ]; then

    SEG_CNT=1

    SEG_TYPES[0]="load"

    SEG_LOADS[0]=12

    SEG_DURS[0]=15

  fi



  for ((i=0; i<SEG_CNT; i++)); do

    if [ "${SEG_TYPES[$i]}" = "sleep" ]; then

      sleep "${SEG_DURS[$i]}"

    else

      guard_system "$P95" "$TARGET"

      SEG_T="${SEG_LOADS[$i]}"

      REM="${SEG_DURS[$i]}"

      SLICE_IDX=0

      while [ "$REM" -gt 0 ]; do

        if [ $((SLICE_IDX % 3)) -eq 0 ]; then

          vpn_check_mode

        fi

        if [ "$VPN_LAST_MODE" = "YIELD" ]; then

          sleep "$REM"

          break

        fi

        SLICE=$((4 + RANDOM % 4))

        [ "$SLICE" -gt "$REM" ] && SLICE="$REM"

        if [ "$SLICE_IDX" -eq 0 ] && [ "${SEG_DURS[$i]}" -ge 15 ]; then

          CUR_L=$((SEG_T * (65 + RANDOM % 16) / 100))

        elif [ "$REM" -le 7 ] && [ "${SEG_DURS[$i]}" -ge 15 ]; then

          CUR_L=$((SEG_T * (65 + RANDOM % 16) / 100))

        else

          JITTER=$((RANDOM % 13 - 6))

          CUR_L=$((SEG_T + JITTER))

        fi

        [ "$CUR_L" -lt 10 ] && CUR_L=10

        [ "$CUR_L" -gt "$CAP" ] && CUR_L="$CAP"

        /usr/bin/nice -n 19 /usr/bin/stress-ng --cpu "$NCPU" --cpu-load "$CUR_L" --timeout "${SLICE}s" >/dev/null 2>&1

        REM=$((REM - SLICE))

        SLICE_IDX=$((SLICE_IDX + 1))

      done

    fi

  done



  if [ -n "$TRACE_PID" ]; then

    kill -TERM "$TRACE_PID" 2>/dev/null || true

    wait "$TRACE_PID" 2>/dev/null || true

  fi


  log_event "$P95" "$TARGET" "done" "本轮保活执行完成 [${MNAME}]"

else

  log_event "$P95" "$TARGET" "skip" "[跳过-P95达标] 近3天P95(${P95_3D}%) & 近7天P95(${P95_7D}%) 均已达动态阈值(${TARGET}%)"

fi

