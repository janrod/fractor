#!/bin/zsh
# Session E: find the drive that produces PARTIAL frame loss -- the only regime that reaches the
# ARQ recovery path (selective repeat, retransmission, chase/ack-clear H3b).
#
# 2026-09-25 so far: a clean link gave retx=0 in every completed session (A/B/C, 8 directions,
# ~14 kB) because nothing ever failed; cutting the initiator 17.5 dB (session D) killed the
# session outright -- no rate report, no rung change, desync. The recovery path lives between.
#
# Calibration: at initiator peak 0.15 with the IC-7300's 20 dB pad the responder hears +3.5 dB,
# and rung 8 measures ~75% at -0.8 dB, so peak ~0.09 should sit at partial loss. Sweep around it
# and stop at the first non-zero retx.
set -u
D=/private/tmp/claude-501/-Users-user-Dev-fractor/fdb2a3eb-c3ce-4c1b-9037-cf10fc400feb/scratchpad
PY=../../../.venv/bin/python
$PY -c "
from bench_rigs import Rig
a=Rig('ic7300').q('l','ATT'); print(f'ic7300 ATT = {a}'); assert a=='20', a" || exit 1

sid=210
for peak in 0.12 0.10 0.09 0.08; do
  echo "######## SESSION E -- initiator tx-peak $peak (hunting partial loss)"
  DRY=0 INIT=ftx1f RESP=ic7300 TX_PEAK_FTX1F=$peak TX_PEAK_IC7300=0.03 TIMEOUT_S=600 \
    MSG_FILE=$D/msgs/rand_3k.txt SESSION_ID=$sid MAX_BURST=16 MAX_KEYDOWNS=120 BOTH_WAYS=0 \
    $PY -u two_station_exchange.py || echo "!! peak $peak FAILED"
  sid=$((sid+1))
done

echo "######## SESSION E COMPLETE"
$PY -c "
from bench_rigs import Rig
for n in ('ftx1f','ic7300'):
    r=Rig(n); print(f'{n}: ptt={r.q(\"t\")} unkey_verified={r.unkey_verified()}')"
