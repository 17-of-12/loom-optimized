#!/bin/bash
cd /home/austinsr/models/Inkling-2-Mini-fp8kv
ALLROOTS=$(grep -oE "kernel.def (target\(@\w+\) )?export\(\"[^\"]+\"\)" program/llm.loom | sed -E "s/.*export\(\"([^\"]+)\"\)/@\1/" | grep -v "_rdna4" | tr "\n" " ")
EXCL=" @g_ink_concat_rms @g_ink_rms_norm_q8 @g_ink_rms_norm_plane @g_ink_sconv_stat_c1024 @g_ink_sconv_commit_c1024 @g_ink_sconv_commit_cap_c1024 @g_ink_sconv_dyn_c1024 @g_ink_sconv_stat_c2304 @g_ink_sconv_commit_c2304 @g_ink_sconv_commit_cap_c2304 @g_ink_sconv1_stat_c2304 @g_ink_sconv1_stat_add_c2304 @g_ink_concat_rms_lv @g_ink_rms_norm_plane_lv "
for round in 1 2 3 4 5 6 7 8 9 10 11 12; do
  NEWROOTS=""
  for r in $ALLROOTS; do
    case "$EXCL" in *" $r "*) ;; *) NEWROOTS="$NEWROOTS --root=$r";; esac
  done
  if ~/loom03/bin/loom-compile program/llm.loom --target=amdgpu:gfx1151 --format=amdgpu-hsaco $NEWROOTS --output=/tmp/decode-kernels.hsaco > /tmp/all.log 2>&1; then
    echo "COMPILED round=$round size=$(stat -c%s /tmp/decode-kernels.hsaco)"
    echo "EXCLUDED:${EXCL# }"
    exit 0
  fi
  BAD=$(grep "error \[" /tmp/all.log | grep -oE "export '[^']+'" | sed -E "s/export '//;s/'$//;s/^/@/" | sort -u)
  [ -z "$BAD" ] && { echo "unparseable:"; tail -4 /tmp/all.log; exit 1; }
  echo "round $round excluding: $BAD"
  for b in $BAD; do EXCL="$EXCL $b "; done
done
echo "gave up"; exit 1
