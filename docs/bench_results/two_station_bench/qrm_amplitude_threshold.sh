#!/bin/zsh
# Find the carrier threshold with the knob that HAS resolution here: digital amplitude.
#
# --tx-gain has no usable resolution on this bench. Gain 0 couples +0.1 dB (nothing) and gain 4
# already collapses the link, so every level from 4 to the 20 dB cap is "dead" and the sweep
# never bracketed anything. --amplitude is a separate digital backoff (default 0.70) that reaches
# well below tx-gain 0, so it can find the edge that gain cannot. It also needs no extra transmit
# power from the radios, which are capped by the operator at ~5 W.
#
# Control arms only: there is no point pairing whiten against a control that is dead everywhere.
# Find the amplitude where the control goes from delivering to collapsed FIRST; the whiten
# comparison belongs at that edge and nowhere else.
#
# Falsifier: if there is no amplitude at which the control partially delivers -- if it steps
# straight from 3072 B to 0 B between two adjacent points a factor of 3 apart -- then the carrier
# threshold really is a cliff, and the honest conclusion is that a CW interferer cannot produce
# the partial-loss regime this bench needs, whatever the knob.
set -u
D=/private/tmp/claude-501/-Users-user-Dev-fractor/fdb2a3eb-c3ce-4c1b-9037-cf10fc400feb/scratchpad
PY=../../../.venv/bin/python
PEAK=${PEAK:-0.083}
$PY -c "
from bench_rigs import Rig
a=Rig('ic7300').q('l','ATT'); assert a=='20', a; print(f'ic7300 ATT = {a}')" || exit 1

sid=440
run () {   # $1 amplitude ("none" = no interferer), $2 label, $3 WHITEN
  local a=$1 lbl=$2 w=$3 pid=""
  echo "######## amp $a  $lbl (WHITEN=$w)  session=$sid"
  if [[ $a != none ]]; then
    $PY hackrf_interferer.py --mode pulse --on-s 2.0 --off-s 0.50 --tx-gain 0 \
        --amplitude $a --duration 200 > $D/qrmamp_${a}_$lbl.log 2>&1 &
    pid=$!
    sleep 2
  fi
  DRY=0 INIT=ftx1f RESP=ic7300 TX_PEAK_FTX1F=$PEAK TX_PEAK_IC7300=0.03 TIMEOUT_S=170 \
    WHITEN=$w MSG_FILE=$D/msgs/rand_3k.txt SESSION_ID=$sid MAX_BURST=16 \
    MAX_KEYDOWNS=120 BOTH_WAYS=0 $PY -u two_station_exchange.py 2>&1 \
    | grep -E "session:|wall " | sed "s/^/  [a$a $lbl] /"
  if [[ -n $pid ]]; then
    kill -TERM $pid 2>/dev/null; wait $pid 2>/dev/null
    while pgrep -qx hackrf_transfer; do sleep 1; done
  fi
  sid=$((sid+1))
}

run none clean 0
for a in 0.02 0.06 0.20; do
  run $a control 0
done
run none clean2 0

echo "######## QRM AMPLITUDE THRESHOLD COMPLETE"
$PY -c "
from bench_rigs import Rig
for n in ('ftx1f','ic7300'):
    r=Rig(n); print(f'{n}: ptt={r.q(\"t\")} unkey_verified={r.unkey_verified()}')"
pgrep -xl hackrf_transfer || echo "no hackrf_transfer running (clean)"
