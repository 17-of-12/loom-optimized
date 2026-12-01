#!/bin/bash
# Co-tenant + clock sampler. $1 = output file, $2 = interval seconds, $3 = duration seconds.
OUT="$1"; IVAL="${2:-3}"; DUR="${3:-3600}"
EMBED_PID=$(ss -ltnp 2>/dev/null | awk -F'pid=' '/:8086 /{split($2,a,","); print a[1]}' | head -1)
LLAMA_PIDS=$(pgrep -x llama-server | tr '\n' ' ')
echo "ts epoch embed_pid=[$EMBED_PID] llama_pids=[$LLAMA_PIDS]" >> "$OUT"
t0=$(date +%s)
while [ $(($(date +%s) - t0)) -lt "$DUR" ]; do
  {
    echo "== $(date -u +%FT%TZ)"
    timeout 10 rocm-smi --showuse --showclocks --showpower --showtemp 2>/dev/null | grep -E "GPU use|Memory use|GFX Activity|avg clock|Max Clock|Current Memory Clock|Average Graphics Package Power|Temperature" | head -12
    for p in $EMBED_PID $LLAMA_PIDS; do
      [ -n "$p" ] && [ -r /proc/$p/stat ] && echo "proc $p $(awk '{print $1, $14, $15}' /proc/$p/stat 2>/dev/null)"
    done
    grep MemAvailable /proc/meminfo
  } >> "$OUT" 2>&1
  sleep "$IVAL"
done
