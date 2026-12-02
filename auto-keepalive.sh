
#!/bin/bash



LOCK_FILE="/var/lock/auto-keepalive.lock"

exec 200>"$LOCK_FILE"

flock -n 200 || exit 0

trap 'rm -f "$LOCK_FILE"' EXIT



LOG="/var/log/keepalive-events.jsonl"

MODE_TAG="[自动]"

if [ "${1:-}" = "--manual" ]; then

MODE_TAG="[手动]"

fi



NCPU="$(nproc 2>/dev/null || echo 1)"



log_event() {

local p95="$1" target="$2" action="$3" detail="$4"

echo "{\"time\":\"$(date '+%Y-%m-%d %H:%M:%S')\",\"p95\":${p95},\"target\":${target},\"action\":\"${action}\",\"detail\":\"${MODE_TAG} ${detail}\"}" >> "$LOG"

tail -n 200 "$LOG" > "${LOG}.tmp" 2>/dev/null && mv "${LOG}.tmp" "$LOG" 2>/dev/null

}



P95="$(for f in /var/log/sysstat/sa[0-9]*; do [ -f "$f" ] && LC_ALL=C sar -u -f "$f" 2>/dev/null; done | awk '($2=="all" || $3=="all") && $1!="Average:" {print 100 - $NF}' | sort -n | awk 'NR==1{a[1]=$1} {n++; a[n]=$1} END{if(n==0) print 0; else {idx=int(n*0.95); if(idx<1) idx=1; if(idx>n) idx=n; print a[idx]}}')"

[ -z "$P95" ] && P95=0



TARGET=$((20 + RANDOM % 16))



is_num_lt() {

awk -v a="$1" -v b="$2" 'BEGIN{exit !(a < b)}'

}



if is_num_lt "$P95" "$TARGET"; then

DELAY=$((RANDOM % 600))

MODE=$((RANDOM % 10))

if [ $MODE -lt 5 ]; then

MNAME="平缓山峰"

elif [ $MODE -lt 8 ]; then

MNAME="间歇双波峰"

else

MNAME="偶发高尖峰"

fi



log_event "$P95" "$TARGET" "trigger" "计划 ${DELAY}s 后执行 [${MNAME}]"

sleep "$DELAY"



if [ $MODE -lt 5 ]; then

L1=$((20 + RANDOM % 10)); T1=$((60 + RANDOM % 60))

L2=$((25 + RANDOM % 14)); T2=$((240 + RANDOM % 180))

L3=$((15 + RANDOM % 10)); T3=$((60 + RANDOM % 60))

log_event "$P95" "$TARGET" "run" "平缓山峰(${NCPU}核): ${L1}%(${T1}s) -> ${L2}%(${T2}s) -> ${L3}%(${T3}s)"

/usr/bin/stress-ng --cpu "$NCPU" --cpu-load $L1 --timeout ${T1}s >/dev/null 2>&1

/usr/bin/stress-ng --cpu "$NCPU" --cpu-load $L2 --timeout ${T2}s >/dev/null 2>&1

/usr/bin/stress-ng --cpu "$NCPU" --cpu-load $L3 --timeout ${T3}s >/dev/null 2>&1

elif [ $MODE -lt 8 ]; then

L1=$((30 + RANDOM % 15)); T1=$((90 + RANDOM % 90))

GAP=$((30 + RANDOM % 60))

L2=$((25 + RANDOM % 15)); T2=$((120 + RANDOM % 120))

log_event "$P95" "$TARGET" "run" "间歇双波峰(${NCPU}核): ${L1}%(${T1}s) -> 休眠${GAP}s -> ${L2}%(${T2}s)"

/usr/bin/stress-ng --cpu "$NCPU" --cpu-load $L1 --timeout ${T1}s >/dev/null 2>&1

sleep $GAP

/usr/bin/stress-ng --cpu "$NCPU" --cpu-load $L2 --timeout ${T2}s >/dev/null 2>&1

else

L1=$((25 + RANDOM % 10)); T1=$((60 + RANDOM % 60))

L2=$((50 + RANDOM % 20)); T2=$((90 + RANDOM % 90))

L3=$((20 + RANDOM % 10)); T3=$((60 + RANDOM % 60))

log_event "$P95" "$TARGET" "run" "偶发高尖峰(${NCPU}核): ${L1}%(${T1}s) -> ${L2}%(${T2}s) -> ${L3}%(${T3}s)"

/usr/bin/stress-ng --cpu "$NCPU" --cpu-load $L1 --timeout ${T1}s >/dev/null 2>&1

/usr/bin/stress-ng --cpu "$NCPU" --cpu-load $L2 --timeout ${T2}s >/dev/null 2>&1

/usr/bin/stress-ng --cpu "$NCPU" --cpu-load $L3 --timeout ${T3}s >/dev/null 2>&1

fi

else

log_event "$P95" "$TARGET" "skip" "P95 已达标，本轮跳过"

fi

