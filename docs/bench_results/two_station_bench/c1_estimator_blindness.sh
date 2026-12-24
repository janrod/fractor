#!/bin/zsh
# Can a healthy SNR report coexist with dying frames on REAL radios? The C1 signature.
#
# This is the one C1 question the bench can answer and the simulator cannot: protosim models
# protocol behaviour, not the gap SNR estimator, so estimator blindness is invisible to it.
#
# The mechanism (modem/snr.py, split_baud.py): the gap estimator measures noise ONLY in the lead
# silence -- 0.3 s coherent (LEAD_SILENCE_S) -- and grown_noise_gap STOPS the moment it meets
# interferer energy. So the phase of a pulsed interferer decides what the receiver believes:
#
#   VISIBLE arm  (--off-s 0.15, SHORTER than the 0.3 s lead): the OFF gap can never contain the
#                whole lead silence, so the estimator always meets interferer energy, measures it
#                as noise, and the SNR report falls honestly with delivery.
#   BLIND arm    (--off-s 0.50, LONGER than the lead): an OFF period can span the entire 0.3 s
#                lead, so on those key-downs the gap is quiet while the payload is jammed. The
#                interferer is never measured, and S = P - sigma^2 even CREDITS its power to
#                signal. The report should stay healthy while frames die.
#                The pulse free-runs against the transmission, so the phase is uncontrolled and
#                only a FRACTION of key-downs land that way -- which is the point: partial,
#                un-modelled loss with a healthy SNR reading is exactly the C1 condition.
#
# If the BLIND arm shows a healthy peer_snr with 0 B delivered and the VISIBLE arm shows the
# report falling, the fade-cliff signature is reproduced on hardware and C1's premise -- that SNR
# cannot see this failure -- is measured rather than argued. If BOTH reports fall, the premise is
# wrong on this bench and C1's trigger would have SNR evidence to work with after all.
#
# Interference is bounded by hackrf_interferer.py: band-plan interlock, bench-dial gate, the
# firmware -n stop, a watchdog and a fail-closed terminate. Bench radios key normally at 5 W.
set -u
D=/private/tmp/claude-501/-Users-user-Dev-fractor/fdb2a3eb-c3ce-4c1b-9037-cf10fc400feb/scratchpad
PY=../../../.venv/bin/python
PEAK=${PEAK:-0.083}
GAIN=${GAIN:-20}
DUR=${DUR:-240}
$PY -c "
from bench_rigs import Rig
a=Rig('ic7300').q('l','ATT'); assert a=='20', a; print(f'ic7300 ATT = {a}')
for n in ('ftx1f','ic7300'):
    r=Rig(n); print(f'  {n}: freq={r.q(\"f\")} ptt={r.q(\"t\")}')" || exit 1

sid=400
run_arm () {   # $1 = label, $2 = off_s ("none" for no interferer)
  local label=$1 off=$2 pid=""
  echo "######## ARM $label  off-s=$off  peak=$PEAK  session=$sid"
  if [[ $off != none ]]; then
    $PY hackrf_interferer.py --mode pulse --on-s 2.0 --off-s $off \
        --duration $DUR --tx-gain $GAIN > $D/interf_$label.log 2>&1 &
    pid=$!
    sleep 2
  fi
  DRY=0 INIT=ftx1f RESP=ic7300 TX_PEAK_FTX1F=$PEAK TX_PEAK_IC7300=0.03 TIMEOUT_S=$((DUR-30)) \
    MSG_FILE=$D/msgs/rand_3k.txt SESSION_ID=$sid MAX_BURST=16 MAX_KEYDOWNS=120 BOTH_WAYS=0 \
    $PY -u two_station_exchange.py 2>&1 | grep -E "session:|wall |PTT down" | sed "s/^/  [$label] /"
  if [[ -n $pid ]]; then
    # Stop the interferer as soon as the SESSION ends, rather than waiting out its full duration.
    # A collapsed session ends early (52 s against a 240 s interferer, measured 2026-09-25), and
    # waiting leaves the bench jammed for minutes -- which then contaminates the next arm's own
    # baseline. --duration stays the fail-closed upper bound; this is the normal-path stop.
    kill -TERM $pid 2>/dev/null
    wait $pid 2>/dev/null
    echo "  [$label] interferer stopped; $(tail -1 $D/interf_$label.log)"
    # Do not start the next arm until the carrier is really down.
    while pgrep -qx hackrf_transfer; do sleep 1; done
  fi
  sid=$((sid+1))
}

run_arm clean   none
run_arm visible 0.15
run_arm blind   0.50

echo "######## C1 BLINDNESS COMPLETE"
$PY -c "
from bench_rigs import Rig
for n in ('ftx1f','ic7300'):
    r=Rig(n); print(f'{n}: ptt={r.q(\"t\")} unkey_verified={r.unkey_verified()}')"
pgrep -xl hackrf_transfer || echo "no hackrf_transfer running (clean)"
