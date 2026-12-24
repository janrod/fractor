#!/bin/zsh
# Session D: a MARGINAL link, which is the only way to reach the ARQ recovery path.
#
# Sessions A/B/C all delivered 100% with retx=0 -- A and B because the prose payload compressed
# 9.1x into a couple of frames, and C because even ~20 frames at +27 dB peer SNR never lost one.
# Selective repeat, retransmission and the chase/ack-clear path (H3b) can only run when a frame
# actually fails, so the link has to sit near a rung's floor rather than 27 dB above it.
#
# Lever: drop the INITIATOR's drive only. The responder keeps its level, so ACKs still get
# through and the session can make progress while DATA frames fail -- which is the asymmetry
# the 2026-09-24 robust-establish run hit by accident and that produced its most useful finding.
set -u
D=/private/tmp/claude-501/-Users-user-Dev-fractor/fdb2a3eb-c3ce-4c1b-9037-cf10fc400feb/scratchpad
PY=../../../.venv/bin/python
$PY -c "
from bench_rigs import Rig
a=Rig('ic7300').q('l','ATT'); print(f'ic7300 ATT = {a}'); assert a=='20', a" || exit 1

# 0.15 -> 0.02 is -17.5 dB on the initiator, which should put DATA near the coherent rungs' floors
# while the responder's ACKs stay strong.
for peak in 0.02 0.012; do
  echo "######## SESSION D -- 3 kB incompressible, initiator tx-peak $peak (marginal)"
  DRY=0 INIT=ftx1f RESP=ic7300 TX_PEAK_FTX1F=$peak TX_PEAK_IC7300=0.03 TIMEOUT_S=1200 \
    MSG_FILE=$D/msgs/rand_3k.txt SESSION_ID=204 MAX_BURST=16 MAX_KEYDOWNS=150 BOTH_WAYS=0 \
    $PY -u two_station_exchange.py || echo "!! session D peak $peak FAILED"
done

echo "######## SESSION D COMPLETE"
$PY -c "
from bench_rigs import Rig
for n in ('ftx1f','ic7300'):
    r=Rig(n); print(f'{n}: ptt={r.q(\"t\")} unkey_verified={r.unkey_verified()}')"
