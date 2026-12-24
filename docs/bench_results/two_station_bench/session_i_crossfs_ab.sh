#!/bin/zsh
# F5 done properly: a 2x2 with ONE variable per comparison.
#
# The first F5 attempt moved payload AND ladder at once (3 kB cross-fs vs an 8 kB coherent-only
# reference), so it could attribute nothing. Two cells are already measured:
#
#   8 kB, coherent-only, peak 0.083 -> 8192 B, retx=12, peer_snr=-1.0   (arq_recovery doc)
#   3 kB, cross-fs,      peak 0.083 ->    0 B, retx= 0, peer_snr=None   (F5, session 250)
#
# This fills the other two. The tell that made it worth the bench time: the coherent-only
# COLLAPSE at a LOWER drive (0.08, 3 kB) still had the peer hearing at +1.5 dB with retx=40,
# while the cross-fs run at a HIGHER drive heard nothing and never retransmitted once. Losing
# the link entirely at more drive is not a fade, so the ladder flag is the suspect and these
# two cells separate it from payload length.
#
#   D: 8 kB, cross-fs      -- pairs directly with the retx=12 success. Ladder is the only change.
#   C: 3 kB, coherent-only -- the exact-drive control for the F5 cell. Payload is the only change.
set -u
D=/private/tmp/claude-501/-Users-user-Dev-fractor/fdb2a3eb-c3ce-4c1b-9037-cf10fc400feb/scratchpad
PY=../../../.venv/bin/python
$PY -c "
from bench_rigs import Rig
a=Rig('ic7300').q('l','ATT'); assert a=='20', a; print(f'ic7300 ATT = {a}  (the 20 dB receive pad)')
for n in ('ftx1f','ic7300'):
    r=Rig(n); print(f'  {n}: freq={r.q(\"f\")} ptt={r.q(\"t\")}')" || exit 1

echo "######## CELL D -- 8 kB @ peak 0.083, ALLOW_CROSS_FS=1  (pairs with 8192 B / retx=12)"
DRY=0 INIT=ftx1f RESP=ic7300 TX_PEAK_FTX1F=0.083 TX_PEAK_IC7300=0.03 TIMEOUT_S=1800 \
  ALLOW_CROSS_FS=1 MSG_FILE=$D/msgs/rand_8k.txt SESSION_ID=260 MAX_BURST=16 \
  MAX_KEYDOWNS=250 BOTH_WAYS=0 $PY -u two_station_exchange.py || echo "!! CELL D nonzero"

echo "######## CELL C -- 3 kB @ peak 0.083, coherent-only  (exact-drive control for F5)"
DRY=0 INIT=ftx1f RESP=ic7300 TX_PEAK_FTX1F=0.083 TX_PEAK_IC7300=0.03 TIMEOUT_S=900 \
  MSG_FILE=$D/msgs/rand_3k.txt SESSION_ID=261 MAX_BURST=16 \
  MAX_KEYDOWNS=120 BOTH_WAYS=0 $PY -u two_station_exchange.py || echo "!! CELL C nonzero"

echo "######## 2x2 COMPLETE"
$PY -c "
from bench_rigs import Rig
for n in ('ftx1f','ic7300'):
    r=Rig(n); print(f'{n}: ptt={r.q(\"t\")} unkey_verified={r.unkey_verified()}')"
