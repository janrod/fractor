#!/bin/zsh
# N rounds of the same measurement, back to back, timestamped, with the AirSpy as a reference.
#
# The point is the SHAPE of the variation, not any one round:
#   bimodal (rounds cluster at 0/4 and 4/4)  -> something switching in/out of the path
#   smooth decline                            -> drift (thermal, supply, connector creep)
#   IC-7300 varies while AirSpy holds         -> the fault is the IC-7300 leg, not the shared path
#   both vary together                        -> the shared coupling path or the transmitter
#
# Nothing here asks the operator to do anything, so whatever they do during it is part of the
# measurement rather than a confound in it.
set -u
PY=../../../.venv/bin/python
ROUNDS=${ROUNDS:-10}
BLOCKS=${BLOCKS:-4}
PEAK=${PEAK:-0.083}
echo "# $ROUNDS rounds x $BLOCKS blocks, rung 8, peak $PEAK, ftx1f -> ic7300, AirSpy reference"
for i in $(seq 1 $ROUNDS); do
  line=$(TX=ftx1f RX=ic7300 $PY -u rung_trials.py --rung 8 --blocks $BLOCKS --peak $PEAK \
           --gap-s 1.5 --airspy 2>&1)
  rate=$(print -r -- "$line" | grep -oE '\*\*[0-9]+/[0-9]+ = [0-9]+%\*\*' | head -1 | tr -d '*')
  snr=$(print -r -- "$line"  | grep -oE 'median [-+][0-9.]+' | head -1)
  air=$(print -r -- "$line"  | grep -oE 'AirSpy control: [0-9]+/[0-9]+' | head -1)
  pk=$(print -r -- "$line"   | grep -oE 'RXpk [0-9.]+' | awk '{s+=$2;n++} END{if(n)printf "%.4f",s/n}')
  printf "round %2d  %s  ic7300 %-12s %-14s  %-18s  RXpk %s\n" \
         $i "$(date +%H:%M:%S)" "${rate:-0/$BLOCKS = 0%}" "${snr:-median n/a}" "${air:-AirSpy n/a}" "${pk:-n/a}"
done
echo "# done"
$PY -c "
from bench_rigs import Rig
for n in ('ftx1f','ic7300'):
    r=Rig(n); print(f'{n}: ptt={r.q(\"t\")} unkey_verified={r.unkey_verified()}')"
