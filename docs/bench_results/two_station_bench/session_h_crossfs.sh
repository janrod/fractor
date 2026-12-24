#!/bin/zsh
# F5: re-run the partial-loss / collapse sweep WITH the robust rungs in the ladder.
#
# Every session this harness has run carried rungs 8..0 only: two_station_exchange.py never passed
# --allow-cross-fs, so station_v0_03.py:522-526 filtered the ladder to the anchor's 48 kHz rate and
# the 4 kHz rungs 16-21 were never candidates. A 2026-09-25 write-up concluded "the selector never
# reaches for a robust rung" from those runs; that conclusion was unsupported and is retracted.
#
# THE QUESTION: with a robust rung actually available, does the ladder descend below the anchor
# when frames fail? Drives chosen from the measured sweep -- 0.083 delivered 8 kB with retx=12,
# 0.08 collapsed at retx=40 with 0 B, 0.05 is well past it.
set -u
D=/private/tmp/claude-501/-Users-user-Dev-fractor/fdb2a3eb-c3ce-4c1b-9037-cf10fc400feb/scratchpad
PY=../../../.venv/bin/python
$PY -c "
from bench_rigs import Rig
a=Rig('ic7300').q('l','ATT'); print(f'ic7300 ATT = {a}'); assert a=='20', a
for n in ('ftx1f','ic7300'):
    r=Rig(n); print(f'  {n}: freq={r.q(\"f\")} ptt={r.q(\"t\")}')" || exit 1

sid=250
for peak in 0.083 0.06 0.04; do
  echo "######## F5 -- 3 kB, tx-peak $peak, ALLOW_CROSS_FS=1 (rungs 16-21 in the ladder)"
  DRY=0 INIT=ftx1f RESP=ic7300 TX_PEAK_FTX1F=$peak TX_PEAK_IC7300=0.03 TIMEOUT_S=900 \
    ALLOW_CROSS_FS=1 MSG_FILE=$D/msgs/rand_3k.txt SESSION_ID=$sid MAX_BURST=16 \
    MAX_KEYDOWNS=150 BOTH_WAYS=0 $PY -u two_station_exchange.py || echo "!! peak $peak FAILED"
  sid=$((sid+1))
done
echo "######## F5 COMPLETE"
$PY -c "
from bench_rigs import Rig
for n in ('ftx1f','ic7300'):
    r=Rig(n); print(f'{n}: ptt={r.q(\"t\")} unkey_verified={r.unkey_verified()}')"
