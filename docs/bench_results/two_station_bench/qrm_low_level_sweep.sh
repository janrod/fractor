#!/bin/zsh
# Bracket the carrier threshold FROM BELOW, and re-establish the interferer-off baseline.
#
# Two defects in the first sweep, both mine. (1) It had no interferer-OFF arm, so a collapse
# could be the bench rather than the carrier -- exactly the error that cost this session a day
# earlier, committed again one experiment later. (2) The control collapsed at EVERY level tried
# (gain 12, 15, 17, 20), so the ladder never bracketed the threshold: with no level at which the
# control survives, "whiten did not help" has no regime to be true in.
#
# This starts with a clean session (the attribution baseline, re-measured on the night rather
# than inherited from 40 minutes ago) and then walks UP from a gain that should do nothing --
# gain 0 measured +0.1 dB of noise rise, gain 10 measured +1.2 dB.
#
# Falsifier unchanged and still written first: whitening earns its row only if there is a level
# where it delivers and the control does not. If the control goes straight from delivering to
# collapsed with no level in between, then the carrier threshold is sharper than the 3 dB grid
# and neither front end can be judged on this bench without a finer step.
set -u
D=/private/tmp/claude-501/-Users-user-Dev-fractor/fdb2a3eb-c3ce-4c1b-9037-cf10fc400feb/scratchpad
PY=../../../.venv/bin/python
PEAK=${PEAK:-0.083}
$PY -c "
from bench_rigs import Rig
a=Rig('ic7300').q('l','ATT'); assert a=='20', a; print(f'ic7300 ATT = {a}')" || exit 1

sid=430
run () {   # $1 gain ("none"), $2 label, $3 WHITEN
  local g=$1 lbl=$2 w=$3 pid=""
  echo "######## gain $g  $lbl (WHITEN=$w)  session=$sid"
  if [[ $g != none ]]; then
    $PY hackrf_interferer.py --mode pulse --on-s 2.0 --off-s 0.50 \
        --duration 200 --tx-gain $g > $D/qrmlo_${g}_$lbl.log 2>&1 &
    pid=$!
    sleep 2
  fi
  DRY=0 INIT=ftx1f RESP=ic7300 TX_PEAK_FTX1F=$PEAK TX_PEAK_IC7300=0.03 TIMEOUT_S=170 \
    WHITEN=$w MSG_FILE=$D/msgs/rand_3k.txt SESSION_ID=$sid MAX_BURST=16 \
    MAX_KEYDOWNS=120 BOTH_WAYS=0 $PY -u two_station_exchange.py 2>&1 \
    | grep -E "session:|wall " | sed "s/^/  [g$g $lbl] /"
  if [[ -n $pid ]]; then
    kill -TERM $pid 2>/dev/null; wait $pid 2>/dev/null
    while pgrep -qx hackrf_transfer; do sleep 1; done
  fi
  sid=$((sid+1))
}

run none clean   0        # the attribution baseline -- must deliver 3072 B or nothing else counts
for g in 4 8 10; do
  run $g control 0
  run $g whiten  1
done
run none clean2  0        # and again at the end: did the bench hold for the whole sweep?

echo "######## QRM LOW SWEEP COMPLETE"
$PY -c "
from bench_rigs import Rig
for n in ('ftx1f','ic7300'):
    r=Rig(n); print(f'{n}: ptt={r.q(\"t\")} unkey_verified={r.unkey_verified()}')"
pgrep -xl hackrf_transfer || echo "no hackrf_transfer running (clean)"
