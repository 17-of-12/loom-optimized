#!/usr/bin/env bash
# w19a-debug-installarm.sh — reproduce install_arm's support-pin comparison verbatim.
set -u
WORK="/home/austinsr/w18d-__TS__"
PIN_KL_SUPPORT="program/storage.loom:5ca4b9c6e294b13fb2c9e7d8819ca3b1a7e1a813a62dd23254808a6ad25cf793
program/prepare.loom:aa8d5185fca6a0e05e67c29f482282ab16f4b9ac0881daf97fbc1ad2ec34b946
program/control.loom:3d9ac16a7ddc308f792a976df86b7ae89d38fd1353b1bf7f696d43525aca3af9
program/service.loom:b1c75c8e73e247da31266c74129bcfdb54f79f34e1766527727fd501185815f7
model.json:ea19784b8eef95dc51fec8863ebc96aaa962bb6eb9de4093447e63ec203458d5"
sha_of() { sha256sum "$1" 2>/dev/null | cut -c1-64; }
for f in program/prepare.loom program/control.loom program/service.loom \
         program/storage.loom model.json; do
  g=$(sha_of "$WORK/stage/pkg-a/$f")
  echo "$PIN_KL_SUPPORT" | grep -q "^$f:" || { echo "NOPINROW $f"; continue; }
  want=$(echo "$PIN_KL_SUPPORT" | grep "^$f:" | cut -d: -f2)
  if [ "$g" = "$want" ]; then echo "OK   $f $g"; else echo "DIFF $f g=$g want=$want"; fi
done