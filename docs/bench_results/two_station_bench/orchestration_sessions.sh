#!/bin/zsh
# Longer two-station sessions, to exercise the parts of the turn protocol a 29-byte payload
# cannot reach: multi-frame bursts under ARQ, selective repeat, repeated acknowledgement cycles,
# rate adaptation over many turns, and the chase/ack-clear path (H3b).
#
# The 2026-09-24 run delivered 29 B in 3 key-downs with 0 retransmits -- it proved the protocol
# runs, and exercised almost none of it. These carry 1 kB and 3 kB.
#
# The IC-7300's 20 dB attenuator stays ON. It balances the link: the IC-7300 then hears the
# FTX at roughly the 2026-09-24 level while the FTX hears the IC-7300 ~19 dB better than it did,
# so both directions are healthy -- unlike 2026-09-24's 18 dB asymmetry.
set -u
D=/private/tmp/claude-501/-Users-user-Dev-fractor/fdb2a3eb-c3ce-4c1b-9037-cf10fc400feb/scratchpad
PY=../../../.venv/bin/python

$PY -c "
from bench_rigs import Rig
r=Rig('ic7300'); a=r.q('l','ATT')
print(f'ic7300 ATT = {a}')
assert a=='20', f'expected ATT 20, got {a!r}'
for n in ('ftx1f','ic7300'):
    q=Rig(n); print(f'  {n}: freq={q.q(\"f\")} mode={q.q(\"m\")} ptt={q.q(\"t\")} RFPOWER={q.q(\"l\",\"RFPOWER\")}')
" || exit 1

common="DRY=0 INIT=ftx1f RESP=ic7300 TX_PEAK_FTX1F=0.15 TX_PEAK_IC7300=0.03 TIMEOUT_S=900"

echo "######## SESSION A -- 1 kB, burst 16"
env $=common MSG_FILE=$D/msgs/msg_1k.txt SESSION_ID=201 MAX_BURST=16 MAX_KEYDOWNS=80 \
    $PY -u two_station_exchange.py || echo "!! session A FAILED"

echo "######## SESSION B -- 3 kB, burst 16"
env $=common MSG_FILE=$D/msgs/msg_3k.txt SESSION_ID=202 MAX_BURST=16 MAX_KEYDOWNS=120 \
    $PY -u two_station_exchange.py || echo "!! session B FAILED"

echo "######## SESSIONS COMPLETE"
$PY -c "
from bench_rigs import Rig
for n in ('ftx1f','ic7300'):
    r=Rig(n); print(f'{n}: ptt={r.q(\"t\")} unkey_verified={r.unkey_verified()}')"
