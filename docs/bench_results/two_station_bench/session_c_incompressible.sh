#!/bin/zsh
# Session C: 3 kB of HIGH-ENTROPY payload.
#
# Sessions A and B used repetitive prose, which the station's compressor crushed 3.5-9.1x --
# 3072 B of it goes on the wire as 339 B, so "3 kB" was still a couple of frames and moved in the
# same 3 key-downs as a 29-byte message. That exercises the compressor, not the ARQ machinery.
# rand_3k.txt compresses only 1.26x (3072 -> 2437 B), so it becomes a real multi-frame burst and
# forces selective repeat, repeated ACK cycles and the chase/ack-clear path (H3b).
set -u
D=/private/tmp/claude-501/-Users-user-Dev-fractor/fdb2a3eb-c3ce-4c1b-9037-cf10fc400feb/scratchpad
PY=../../../.venv/bin/python
$PY -c "
from bench_rigs import Rig
a=Rig('ic7300').q('l','ATT'); print(f'ic7300 ATT = {a}'); assert a=='20', a" || exit 1

echo "######## SESSION C -- 3 kB incompressible, burst 16"
DRY=0 INIT=ftx1f RESP=ic7300 TX_PEAK_FTX1F=0.15 TX_PEAK_IC7300=0.03 TIMEOUT_S=1200 \
  MSG_FILE=$D/msgs/rand_3k.txt SESSION_ID=203 MAX_BURST=16 MAX_KEYDOWNS=150 \
  $PY -u two_station_exchange.py || echo "!! session C FAILED"

echo "######## SESSION C COMPLETE"
$PY -c "
from bench_rigs import Rig
for n in ('ftx1f','ic7300'):
    r=Rig(n); print(f'{n}: ptt={r.q(\"t\")} unkey_verified={r.unkey_verified()}')"
