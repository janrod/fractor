#!/bin/zsh
# Close the bracket, with REPEATS -- because the last sweep had n=1 and could not order its points.
#
# State: every point at tx-gain 0 delivers (amplitude 0.02, 0.06, 0.20) and every point from
# tx-gain 4 at amplitude 0.70 upward is dead. The edge is inside that ~15 dB gap. But the retx
# counts inside the surviving band came out 8 / 36 / 9 -- NOT monotonic in amplitude -- because
# the interferer pulse free-runs against the transmission, so the ON/OFF phase against each
# key-down is uncontrolled and differs per session. At n=1 that is phase luck, not a level curve.
#
# So: three repeats per point, and only two points -- amplitude 0.70 and 0.35 at tx-gain 0, which
# is where the edge must be if it is not in the gain step. Report the SPREAD, never a single
# value; `retx` and delivery are the readouts.
#
# Falsifier: if all three repeats at a point disagree as widely as 8 vs 36 did, then a
# free-running interferer cannot hold an operating point at all on this bench, and any future QRM
# arm must gate the interferer to the transmission rather than free-run it.
set -u
D=/private/tmp/claude-501/-Users-user-Dev-fractor/fdb2a3eb-c3ce-4c1b-9037-cf10fc400feb/scratchpad
PY=../../../.venv/bin/python
PEAK=${PEAK:-0.083}
$PY -c "
from bench_rigs import Rig
a=Rig('ic7300').q('l','ATT'); assert a=='20', a; print(f'ic7300 ATT = {a}')" || exit 1

sid=450
run () {   # $1 amplitude ("none"), $2 label
  local a=$1 lbl=$2 pid=""
  echo "######## amp $a  $lbl  session=$sid"
  if [[ $a != none ]]; then
    $PY hackrf_interferer.py --mode pulse --on-s 2.0 --off-s 0.50 --tx-gain 0 \
        --amplitude $a --duration 200 > $D/qrmedge_${a}_$lbl.log 2>&1 &
    pid=$!
    sleep 2
  fi
  DRY=0 INIT=ftx1f RESP=ic7300 TX_PEAK_FTX1F=$PEAK TX_PEAK_IC7300=0.03 TIMEOUT_S=170 \
    MSG_FILE=$D/msgs/rand_3k.txt SESSION_ID=$sid MAX_BURST=16 \
    MAX_KEYDOWNS=120 BOTH_WAYS=0 $PY -u two_station_exchange.py 2>&1 \
    | grep -E "session:|wall " | sed "s/^/  [a$a $lbl] /"
  if [[ -n $pid ]]; then
    kill -TERM $pid 2>/dev/null; wait $pid 2>/dev/null
    while pgrep -qx hackrf_transfer; do sleep 1; done
  fi
  sid=$((sid+1))
}

for i in 1 2 3; do run 0.70 "rep$i"; done
for i in 1 2 3; do run 0.35 "rep$i"; done
run none clean_end

echo "######## QRM EDGE REPEATS COMPLETE"
$PY -c "
from bench_rigs import Rig
for n in ('ftx1f','ic7300'):
    r=Rig(n); print(f'{n}: ptt={r.q(\"t\")} unkey_verified={r.unkey_verified()}')"
pgrep -xl hackrf_transfer || echo "no hackrf_transfer running (clean)"
