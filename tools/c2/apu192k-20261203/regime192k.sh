#!/bin/bash
# regime192k.sh <tag> <out-dir> [delay_s] [interval_s] — window-local regime sampler for apu192k-20261203.
#
# Same sampled fields and the same output format as the harness's ~/apuprof/regime.sh
# (--- timestamp / loadavg / kfd_clients / sclk / gpu_busy / gtt_used_bytes), with two properties
# the window needs and the harness version does not give:
#   * it writes into the window directory instead of hardcoding ~/apuprof/regime-<tag>.log, so the
#     arm's record and its regime evidence land in one place (attempt 2 of the window lost the
#     B1 log to a duplicate sampler and had to merge two samplers' output);
#   * it takes its first sample after `delay_s` (default 12 s), so the sample set describes the
#     regime the block was measured under. The attempt-2 verdict was VOID_REGIME because every
#     block's first sample was taken in the second the server started, while the APU was still at
#     its idle clock (704-773 MHz) — 1-2 bad samples out of 15 pushed B2/B3 under the 90% rule
#     while the workload itself never had a co-tenant (kfd_clients is 1 in every sample).
#   * the duration is not hardcoded: the sampler is killed by the arm script when the measurement
#     ends, so the log ends with the block.
set -u
TAG="$1"; OUT="${2:-/home/austinsr/apu192k-20261203}"; DELAY="${3:-12}"; INTERVAL="${4:-30}"
FILE="$OUT/regime-$TAG.log"
{
  echo "regime $TAG start $(date -u +%FT%TZ) (sampler: first sample after ${DELAY}s, every ${INTERVAL}s)"
  sleep "$DELAY"
  while :; do
    echo "--- $(date -u +%FT%TZ)"
    echo "loadavg: $(cut -d' ' -f1-3 /proc/loadavg)"
    echo "kfd_clients: $(ls -l /proc/[0-9]*/fd 2>/dev/null | grep -c kfd)"
    echo "sclk: $(grep '\*' /sys/class/drm/card0/device/pp_dpm_sclk 2>/dev/null | tr -d ' ')"
    echo "gpu_busy: $(cat /sys/class/drm/card0/device/gpu_busy_percent 2>/dev/null)"
    echo "gtt_used_bytes: $(cat /sys/class/drm/card0/device/mem_info_gtt_used 2>/dev/null)"
    sleep "$INTERVAL"
  done
} > "$FILE" 2>&1
