#!/bin/zsh
# Does the operator's body move the bench? ABAB, because the drift is slow and monotonic.
#
# The coupling between the two dummy loads is leakage across a table, and the operator sits
# between them. At 28.58 MHz a seated person is ~0.17 wavelength of lossy dielectric in the
# near field -- enough to absorb and, where the path has several partly-cancelling
# contributions, enough to put a deep null in it.
#
# Two observations to separate. The slow one: the link lost ~2.5 dB over the evening, measured
# on the HIGH-SNR direction where the estimator is not near its own noise. That is equally
# consistent with thermal, supply sag, or a person who sat down and stayed. The sharp one: a
# single key-down at -15.6 dB between neighbours at +1.5 dB. Thermal cannot do that; a moving
# absorber can.
#
# ABAB alternation is the point -- it cancels any monotonic drift, so whatever difference
# survives is the body and not the hour.
#
# Falsifier: if SEATED and AWAY agree inside their own block-to-block spread (which was 0.8 dB
# when the bench was healthy), the operator is not the mechanism and the drift is thermal or
# supply -- which makes it an equipment question, not a procedure one.
set -u
PY=../../../.venv/bin/python
PEAK=${PEAK:-0.083}
say () { print -P "\n%B>>> $1%b"; }

for round in 1 2; do
  say "ROUND $round of 2 -- SIT AT THE TABLE as you normally would, then press Enter"
  read -r _
  TX=ftx1f RX=ic7300 $PY -u rung_trials.py --rung 8 --blocks 4 --peak $PEAK --gap-s 2 2>&1 \
    | grep -E "SNR@4k|= [0-9]+%" | sed 's/^/  [SEATED] /'
  say "ROUND $round of 2 -- now STAND WELL CLEAR of the table (a couple of metres), then press Enter"
  read -r _
  TX=ftx1f RX=ic7300 $PY -u rung_trials.py --rung 8 --blocks 4 --peak $PEAK --gap-s 2 2>&1 \
    | grep -E "SNR@4k|= [0-9]+%" | sed 's/^/  [AWAY]   /'
done

say "DONE -- 8 blocks seated, 8 away, interleaved"
$PY -c "
from bench_rigs import Rig
for n in ('ftx1f','ic7300'):
    r=Rig(n); print(f'{n}: ptt={r.q(\"t\")} unkey_verified={r.unkey_verified()}')"
