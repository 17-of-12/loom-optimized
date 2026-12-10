#!/bin/bash
df -h /home/austinsr | tail -1
sha256sum /home/austinsr/loom-decks/inkling-apu-smoke-arm-fp8.json /home/austinsr/loom-decks/inkling-apu-smoke-arm-fp4.json
du -sh /home/austinsr/models/Inkling-apu-smoke-arm-fp4 /home/austinsr/models/Inkling-apu-smoke-arm-fp8 2>/dev/null
nproc; free -g | head -2
