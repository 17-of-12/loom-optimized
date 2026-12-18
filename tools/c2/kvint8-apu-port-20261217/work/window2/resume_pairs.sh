#!/usr/bin/env bash
set -u
cd "$(dirname "$0")"
echo "=== resume start $(date -u +%FT%TZ) pairs 8..16 ==="
for i in 8 9 10 11 12 13 14 15 16; do
  echo "=== pair $i $(date -u +%FT%TZ) ==="
  python3 driver.py --mode ssh pair --series S1 --index "$i" || { echo "pair $i failed rc=$?"; break; }
done
echo "=== final rollback $(date -u +%FT%TZ) ==="
python3 driver.py --mode ssh rollback || echo "rollback failed rc=$?"
python3 driver.py --mode ssh restore-check || echo "restore-check failed rc=$?"
python3 analyze.py --records records/records.jsonl --plan plan.json
echo "=== resume done $(date -u +%FT%TZ) ==="
