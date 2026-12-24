#!/bin/zsh
# Rungs 17 and 19 -- never measured on 2026-09-24 (their levels aborted when a battery change
# made the FTX's CAT unreadable and the power interlock fail-closed).
#
# The 2026-09-25 bench is ~17.6 dB hotter than 2026-09-24, so reproducing those depths by
# LOWERING DRIVE would push the transmitter below its characterised linear region (the knee
# sweep only covers peak >= 0.01, and at 0.0092 the 8-PSK rung 3 collapsed to 0/16 while BPSK
# survived -- a distortion signature). Attenuate at the RECEIVER instead: the IC-7300's 20 dB
# pad measures 21.6 dB here (rung 16 @ 0.012: +6.05 dB without, -15.6 dB with), which puts the
# bench ~4 dB colder than 2026-09-24 with the transmitter still at a characterised drive.
#
# REQUIRES: ic7300 ATT = 20. Verified at the top of the run.
set -u
PY=../../../.venv/bin/python
OUT=${OUTDIR:-/private/tmp/claude-501/-Users-user-Dev-fractor/fdb2a3eb-c3ce-4c1b-9037-cf10fc400feb/scratchpad/finish}
mkdir -p $OUT
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 TX=ftx1f RX=ic7300 OUTDIR=$OUT

$PY -c "
from bench_rigs import Rig
r=Rig('ic7300'); a=r.q('l','ATT')
print(f'ic7300 ATT = {a}')
assert a == '20', f'ATT must be 20 for this run, got {a!r}'
print('attenuator confirmed')" || exit 1

run() { echo "===== rung=$1 peak=$2  (floor $3) ====="; $PY -u rung_trials.py --rung $1 --peak $2 --per-key 1 --blocks 12 || echo "!! rung $1 peak $2 FAILED"; }

# rung 19, floor -10.0 -> expect about -8.5 / -12.9 / -16.4
for p in 0.025 0.015 0.010; do run 19 $p -10.0; done
# rung 17, floor -17.0 -> expect about -14.0 / -17.4 / -20.5
for p in 0.015 0.010 0.007; do run 17 $p -17.0; done

echo "######## RUNGS 17+19 COMPLETE"
$PY -c "
from bench_rigs import Rig
for n in ('ftx1f','ic7300'):
    r=Rig(n); print(f'{n}: ptt={r.q(\"t\")} unkey_verified={r.unkey_verified()}')"
