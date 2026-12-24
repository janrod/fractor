#!/bin/zsh
# At WHICH interference level does whitening help? The single-level A/B could not say.
#
# At the interferer's 20 dB cap every arm collapses -- control, whiten and excise alike, 0 B in
# all three. That is one point, and `whiten_qrm`'s sim claim is about a RANGE (carrier tolerance
# -3 dB -> <= -15 dB SIR), which one point cannot test. Either the level is simply past everything,
# or whitening does not transfer to a real AGC; a paired ladder separates those.
#
# Paired at each level so any bench drift falls on both arms, and ordered control-then-whiten at
# each rung of the ladder rather than all controls then all whitens.
#
# Falsifier, written first: if there is NO level at which whiten delivers and control does not,
# across a ladder that spans working-to-collapsed, then the sim result does not transfer and both
# reachability rows should carry that. If such a level exists, its width is the result.
set -u
D=/private/tmp/claude-501/-Users-user-Dev-fractor/fdb2a3eb-c3ce-4c1b-9037-cf10fc400feb/scratchpad
PY=../../../.venv/bin/python
PEAK=${PEAK:-0.083}
$PY -c "
from bench_rigs import Rig
a=Rig('ic7300').q('l','ATT'); assert a=='20', a; print(f'ic7300 ATT = {a}')" || exit 1

sid=420
arm () {   # $1 gain, $2 label, $3 WHITEN
  local g=$1 lbl=$2 w=$3 pid=""
  echo "######## gain $g  $lbl (WHITEN=$w)  session=$sid"
  $PY hackrf_interferer.py --mode pulse --on-s 2.0 --off-s 0.50 \
      --duration 200 --tx-gain $g > $D/qrmsw_${g}_$lbl.log 2>&1 &
  pid=$!
  sleep 2
  DRY=0 INIT=ftx1f RESP=ic7300 TX_PEAK_FTX1F=$PEAK TX_PEAK_IC7300=0.03 TIMEOUT_S=170 \
    WHITEN=$w MSG_FILE=$D/msgs/rand_3k.txt SESSION_ID=$sid MAX_BURST=16 \
    MAX_KEYDOWNS=120 BOTH_WAYS=0 $PY -u two_station_exchange.py 2>&1 \
    | grep -E "session:|wall " | sed "s/^/  [g$g $lbl] /"
  kill -TERM $pid 2>/dev/null; wait $pid 2>/dev/null
  while pgrep -qx hackrf_transfer; do sleep 1; done
  sid=$((sid+1))
}

for g in 12 15 17; do
  arm $g control 0
  arm $g whiten  1
done

echo "######## QRM LEVEL SWEEP COMPLETE"
$PY -c "
from bench_rigs import Rig
for n in ('ftx1f','ic7300'):
    r=Rig(n); print(f'{n}: ptt={r.q(\"t\")} unkey_verified={r.unkey_verified()}')"
pgrep -xl hackrf_transfer || echo "no hackrf_transfer running (clean)"
