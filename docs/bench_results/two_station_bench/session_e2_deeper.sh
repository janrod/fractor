#!/bin/zsh
# Session E2: continue the partial-loss hunt deeper.
#
# Measured on the way down (responder-heard SNR at the initiator's drive):
#   peak 0.12 -> +6.0 dB, 3072 B, retx=0
#   peak 0.10 -> +4.0 dB, 3072 B, retx=0
# ~ -2 dB per 0.02 of drive in this region, and rung 8's floor is 0.0 dB, so the transition
# should be near peak 0.05-0.06. Session D's 0.02 was far past it (session died outright).
set -u
D=/private/tmp/claude-501/-Users-user-Dev-fractor/fdb2a3eb-c3ce-4c1b-9037-cf10fc400feb/scratchpad
PY=../../../.venv/bin/python
$PY -c "
from bench_rigs import Rig
a=Rig('ic7300').q('l','ATT'); print(f'ic7300 ATT = {a}'); assert a=='20', a" || exit 1
sid=230
for peak in 0.06 0.05 0.04 0.03; do
  echo "######## SESSION E2 -- initiator tx-peak $peak"
  DRY=0 INIT=ftx1f RESP=ic7300 TX_PEAK_FTX1F=$peak TX_PEAK_IC7300=0.03 TIMEOUT_S=600 \
    MSG_FILE=$D/msgs/rand_3k.txt SESSION_ID=$sid MAX_BURST=16 MAX_KEYDOWNS=120 BOTH_WAYS=0 \
    $PY -u two_station_exchange.py || echo "!! peak $peak FAILED"
  sid=$((sid+1))
done
echo "######## SESSION E2 COMPLETE"
$PY -c "
from bench_rigs import Rig
for n in ('ftx1f','ic7300'):
    r=Rig(n); print(f'{n}: ptt={r.q(\"t\")} unkey_verified={r.unkey_verified()}')"
