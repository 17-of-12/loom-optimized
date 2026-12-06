#!/usr/bin/env bash
# run.sh — dev-side driver for the split128 card window (strix-play).
#
#   ./run.sh stage        tar the card tree + patched.llm + fixtures counts -> box
#   ./run.sh <phase> [n]  run a runner.py phase on the box, streaming output
#   ./run.sh pull         pull data/ + work/dumps back to the repo (for gate/report)
#
# Phases: preflight stop fixtures build pilot mat gate_e gate_s perkernel timing restore status
set -euo pipefail
cd "$(dirname "$0")/../.."
W=apu-moe-split128-20261205
BOX_HOST="austinsr@192.168.6.143"
BOX_DIR="\$HOME/${W}"
SSH="ssh -o StrictHostKeyChecking=no ${BOX_HOST}"

cmd="${1:-help}"
case "$cmd" in
  stage)
    echo "staging ${W}/card -> ${BOX_HOST}:${BOX_DIR}"
    cp -f "${W}/../apu-prefill-gemm-20261203/work/ours.llm" "${W}/work/ours.llm"
    tar czf /tmp/moe128-stage.tgz \
      "${W}/card" "${W}/work/patched.llm" "${W}/work/ours.llm" \
      "${W}/work/fixture_f1_counts.json" "${W}/work/fixture_f2_counts.json" \
      "${W}/PLAN.md"
    scp -o StrictHostKeyChecking=no /tmp/moe128-stage.tgz "${BOX_HOST}:/tmp/"
    $SSH "mkdir -p ${BOX_DIR} && tar xzf /tmp/moe128-stage.tgz -C ${BOX_DIR} && \
          rm -f /tmp/moe128-stage.tgz && \
          echo 'staged:' && ls -la ${BOX_DIR} ${BOX_DIR}/card | head -30"
    ;;
  pull)
    mkdir -p "${W}/data" "${W}/work/dumps"
    $SSH "tar czf /tmp/moe128-data.tgz -C ${BOX_DIR} data work/dumps work/moe128.loom"
    scp -o StrictHostKeyChecking=no "${BOX_HOST}:/tmp/moe128-data.tgz" /tmp/ 2>/dev/null
    tar xzf /tmp/moe128-data.tgz -C "${W}"
    rm -f /tmp/moe128-data.tgz
    echo "pulled data/ + work/dumps/ -> ${W}/"
    ;;
  help|status)
    $SSH "python3 ${BOX_DIR}/card/runner.py status"
    ;;
  *)
    # long-running phase: stream, generous timeout
    $SSH "timeout 7200 python3 ${BOX_DIR}/card/runner.py ${cmd} ${2:-}"
    ;;
esac
