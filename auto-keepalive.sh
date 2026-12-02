
#!/bin/bash

LOCK_FILE="/var/lock/auto-keepalive.lock"

exec 200>"$LOCK_FILE"

flock -n 200 || exit 0

trap 'rm -f "$LOCK_FILE"' EXIT

LOG="/var/log/keepalive-events.jsonl"

MODE_TAG="[自动]"

[ "${1:-}" = "--manual" ] && MODE_TAG="[手动]"

NCPU="$(nproc 2>/dev/null || echo 1)"

MAX_CPU=70



log_event() {

echo "{\"time\":\"$(date '+%Y-%m-%d %H:%M:%S')\",\"p95\":$1,\"target\":$2,\"action\":\"$3\",\"detail\":\"${MODE_TAG} $4\"}" >> "$LOG"

tail -n 200 "$LOG" > "${LOG}.tmp" 2>/dev/null && mv "${LOG}.tmp" "$LOG" 2>/dev/null

}



get_cpu_usage() {

awk '/^cpu / {print $2+$3+$4+$5+$6+$7+$8, $5+$6}' /proc/stat > /tmp/.cpu_stat_1

sleep 1

awk '/^cpu / {print $2+$3+$4+$5+$6+$7+$8, $5+$6}' /proc/stat > /tmp/.cpu_stat_2

paste /tmp/.cpu_stat_1 /tmp/.cpu_stat_2 | awk '{dt=$3-$1; di=$4-$2; if(dt<=0) print 0; else printf "%.1f", (dt-di)*100/dt}'

}



guard_cpu() {

local cur_cpu

cur_cpu="$(get_cpu_usage)"

if awk -v c="$cur_cpu" -v m="$MAX_CPU" 'BEGIN{exit !(c > m)}'; then

log_event "$1" "$2" "skip" "当前整机CPU(${cur_cpu}%)超过上限(${MAX_CPU}%)，熔断跳过"

exit 0

fi

}



P95="$(for f in /var/log/sysstat/sa[0-9]*; do [ -f "$f" ] && LC_ALL=C sar -u -f "$f" 2>/dev/null; done | awk '($2=="all" || $3=="all") && $1!="Average:" {print 100 - $NF}' | sort -n | awk 'NR==1{a[1]=$1} {n++; a[n]=$1} END{if(n==0) print 0; else {idx=int(n*0.95); if(idx<1) idx=1; if(idx>n) idx=n; print a[idx]}}')"

[ -z "$P95" ] && P95=0

TARGET=$((21 + RANDOM % 4))

LOAD1="$(awk '{print $1}' /proc/loadavg)"



if awk -v l="$LOAD1" 'BEGIN{exit !(l > 0.7)}'; then

log_event "$P95" "$TARGET" "skip" "当前负载较高(load=${LOAD1})，跳过本轮"

exit 0

fi



guard_cpu "$P95" "$TARGET"



if awk -v a="$P95" -v b="$TARGET" 'BEGIN{exit !(a < b)}'; then

DELAY=$((RANDOM % 480))

MODE=$((RANDOM % 10))

if [ $MODE -lt 5 ]; then MNAME="平缓山峰"; elif [ $MODE -lt 8 ]; then MNAME="间歇双波峰"; else MNAME="温和波动"; fi

log_event "$P95" "$TARGET" "trigger" "计划 ${DELAY}s 后执行 [${MNAME}]"

sleep "$DELAY"

guard_cpu "$P95" "$TARGET"

if [ $MODE -lt 5 ]; then

L1=$((22 + RANDOM % 6)); T1=$((60 + RANDOM % 30))

L2=$((28 + RANDOM % 8)); T2=$((150 + RANDOM % 90))

L3=$((20 + RANDOM % 6)); T3=$((60 + RANDOM % 30))

log_event "$P95" "$TARGET" "run" "平缓山峰(${NCPU}核): ${L1}%(${T1}s) -> ${L2}%(${T2}s) -> ${L3}%(${T3}s)"

/usr/bin/nice -n 19 /usr/bin/stress-ng --cpu "$NCPU" --cpu-load $L1 --timeout ${T1}s >/dev/null 2>&1

guard_cpu "$P95" "$TARGET"

/usr/bin/nice -n 19 /usr/bin/stress-ng --cpu "$NCPU" --cpu-load $L2 --timeout ${T2}s >/dev/null 2>&1

guard_cpu "$P95" "$TARGET"

/usr/bin/nice -n 19 /usr/bin/stress-ng --cpu "$NCPU" --cpu-load $L3 --timeout ${T3}s >/dev/null 2>&1

elif [ $MODE -lt 8 ]; then

L1=$((26 + RANDOM % 8)); T1=$((75 + RANDOM % 45))

GAP=$((30 + RANDOM % 45))

L2=$((24 + RANDOM % 8)); T2=$((90 + RANDOM % 60))

log_event "$P95" "$TARGET" "run" "间歇双波峰(${NCPU}核): ${L1}%(${T1}s) -> 休眠${GAP}s -> ${L2}%(${T2}s)"

/usr/bin/nice -n 19 /usr/bin/stress-ng --cpu "$NCPU" --cpu-load $L1 --timeout ${T1}s >/dev/null 2>&1

sleep $GAP

guard_cpu "$P95" "$TARGET"

/usr/bin/nice -n 19 /usr/bin/stress-ng --cpu "$NCPU" --cpu-load $L2 --timeout ${T2}s >/dev/null 2>&1

else

L1=$((24 + RANDOM % 6)); T1=$((60 + RANDOM % 30))

L2=$((32 + RANDOM % 7)); T2=$((75 + RANDOM % 45))

L3=$((22 + RANDOM % 6)); T3=$((60 + RANDOM % 30))

log_event "$P95" "$TARGET" "run" "温和波动(${NCPU}核): ${L1}%(${T1}s) -> ${L2}%(${T2}s) -> ${L3}%(${T3}s)"

/usr/bin/nice -n 19 /usr/bin/stress-ng --cpu "$NCPU" --cpu-load $L1 --timeout ${T1}s >/dev/null 2>&1

guard_cpu "$P95" "$TARGET"

/usr/bin/nice -n 19 /usr/bin/stress-ng --cpu "$NCPU" --cpu-load $L2 --timeout ${T2}s >/dev/null 2>&1

guard_cpu "$P95" "$TARGET"

/usr/bin/nice -n 19 /usr/bin/stress-ng --cpu "$NCPU" --cpu-load $L3 --timeout ${T3}s >/dev/null 2>&1

fi

else

log_event "$P95" "$TARGET" "skip" "P95 已达标，本轮跳过"

fi

