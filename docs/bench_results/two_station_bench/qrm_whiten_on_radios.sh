#!/bin/zsh
# Does whiten_qrm survive a REAL carrier on a REAL receiver? First hardware test.
#
# `whiten` and `excise` are built, tested and default OFF, and the reachability register's note is
# that both are measured in `sim` only -- "never against a real receiver's AGC". The bench has
# never had a stimulus that could test them. It does now: the HackRF puts a genuine carrier into
# the IC-7300's front end at +6.5 dB over its noise floor.
#
# The control is already measured (2026-09-25, same drive, same interferer, same rigs): a pulsed
# carrier collapsed the link in BOTH phase arms -- 0 B, no session record, at a drive that
# delivers 3072 B clean. That is the carrier-vs-acquisition regime this repo knows from sim
# (a carrier defeats Schmidl-Cox; the equalizer is not the problem). The control is re-run here
# anyway rather than quoted, because tonight already cost a day's confusion to a bench that moved
# between a reference and its comparison.
#
# Falsifier, written before the run: if WHITEN delivers no more than the control, the sim result
# does not transfer to a real AGC and the register row should say so. If it delivers, this is the
# first evidence the front end is worth wiring on, and the row becomes a ladder/default gate.
set -u
D=/private/tmp/claude-501/-Users-user-Dev-fractor/fdb2a3eb-c3ce-4c1b-9037-cf10fc400feb/scratchpad
PY=../../../.venv/bin/python
PEAK=${PEAK:-0.083}; GAIN=${GAIN:-20}
$PY -c "
from bench_rigs import Rig
a=Rig('ic7300').q('l','ATT'); assert a=='20', a; print(f'ic7300 ATT = {a}')" || exit 1

sid=410
arm () {   # $1 label, $2 WHITEN, $3 EXCISE
  local lbl=$1 w=$2 e=$3 pid=""
  echo "######## ARM $lbl  WHITEN=$w EXCISE=$e  peak=$PEAK gain=$GAIN  session=$sid"
  $PY hackrf_interferer.py --mode pulse --on-s 2.0 --off-s 0.50 \
      --duration 200 --tx-gain $GAIN > $D/qrm_$lbl.log 2>&1 &
  pid=$!
  sleep 2
  DRY=0 INIT=ftx1f RESP=ic7300 TX_PEAK_FTX1F=$PEAK TX_PEAK_IC7300=0.03 TIMEOUT_S=170 \
    WHITEN=$w EXCISE=$e MSG_FILE=$D/msgs/rand_3k.txt SESSION_ID=$sid MAX_BURST=16 \
    MAX_KEYDOWNS=120 BOTH_WAYS=0 $PY -u two_station_exchange.py 2>&1 \
    | grep -E "session:|wall |PTT down" | sed "s/^/  [$lbl] /"
  kill -TERM $pid 2>/dev/null; wait $pid 2>/dev/null
  while pgrep -qx hackrf_transfer; do sleep 1; done
  echo "  [$lbl] interferer down"
  sid=$((sid+1))
}

arm control 0 0
arm whiten  1 0
arm excise  0 1

echo "######## QRM WHITEN COMPLETE"
$PY -c "
from bench_rigs import Rig
for n in ('ftx1f','ic7300'):
    r=Rig(n); print(f'{n}: ptt={r.q(\"t\")} unkey_verified={r.unkey_verified()}')"
pgrep -xl hackrf_transfer || echo "no hackrf_transfer running (clean)"
