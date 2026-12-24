#!/bin/zsh
# Session G: LONG transfers across the partial-loss window.
#
# 2026-09-25 bracketed the window to ~1.5 dB: peak 0.09 (+3.0 dB) clean and complete, peak 0.08
# (+1.5 dB) collapse with retx=40 and 0 B delivered. Nothing has yet run INSIDE it -- a link that
# loses frames and still completes, which is the only configuration that exercises selective
# repeat and the chase/ack-clear path (H3b) to completion.
#
# 8 kB high-entropy payload (6268 B on the wire, ~52 frames at rung 8's k=972, ~1.4 min of pure
# airtime) so the session is long enough for real burst structure and a large turnaround sample.
set -u
D=/private/tmp/claude-501/-Users-user-Dev-fractor/fdb2a3eb-c3ce-4c1b-9037-cf10fc400feb/scratchpad
PY=../../../.venv/bin/python
$PY -c "
from bench_rigs import Rig
a=Rig('ic7300').q('l','ATT'); print(f'ic7300 ATT = {a}'); assert a=='20', a
for n in ('ftx1f','ic7300'):
    r=Rig(n); print(f'  {n}: freq={r.q(\"f\")} ptt={r.q(\"t\")} RFPOWER={r.q(\"l\",\"RFPOWER\")}')" || exit 1

sid=240
for peak in 0.095 0.087 0.083; do
  echo "######## SESSION G -- 8 kB, initiator tx-peak $peak"
  DRY=0 INIT=ftx1f RESP=ic7300 TX_PEAK_FTX1F=$peak TX_PEAK_IC7300=0.03 TIMEOUT_S=1800 \
    MSG_FILE=$D/msgs/rand_8k.txt SESSION_ID=$sid MAX_BURST=16 MAX_KEYDOWNS=250 BOTH_WAYS=0 \
    $PY -u two_station_exchange.py || echo "!! peak $peak FAILED"
  sid=$((sid+1))
done

echo "######## SESSION G COMPLETE"
$PY -c "
from bench_rigs import Rig
for n in ('ftx1f','ic7300'):
    r=Rig(n); print(f'{n}: ptt={r.q(\"t\")} unkey_verified={r.unkey_verified()}')"
