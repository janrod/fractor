#!/bin/zsh
# Second slice: same SNR, not same drive.
#
# The 2026-09-25 bench measures ~17.6 dB hotter than 2026-09-24 (rung 16 at peak 0.012:
# -11.5 dB then, +6.1 dB now -- an UNCLIPPED reading, unlike the coherent rungs which all
# saturated near +19.3 and understated the shift as ~11 dB). Dividing drive by 7.59 restores
# 2026-09-24's operating points, so the DECODE RATES become directly comparable.
#
#   2026-09-24 peak 0.20  (SNR +8.3..+11.4)  ->  2026-09-25 peak 0.026
#   2026-09-24 peak 0.07  (SNR -0.8..+2.5)   ->  2026-09-25 peak 0.0092
#
# The peak-0.07 group is the one that matters: that is where 2026-09-24 produced the
# 75 / 80 / 83 / 100 % split across rungs 8 / 3 / 4 / 6. Reproducing that ordering is the real
# test of whether the earlier run is internally sound.
set -u
PY=../../../.venv/bin/python
OUT=${OUTDIR:-/private/tmp/claude-501/-Users-user-Dev-fractor/fdb2a3eb-c3ce-4c1b-9037-cf10fc400feb/scratchpad/slice2}
mkdir -p $OUT
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 TX=ftx1f RX=ic7300 OUTDIR=$OUT

run() {
  echo "===== SLICE2 rung=$1 peak=$2 perkey=$3  (targets 2026-09-24 peak $4) ====="
  $PY -u rung_trials.py --rung $1 --peak $2 --per-key $3 --blocks 2 || echo "!! rung $1 peak $2 FAILED"
}
# the discriminating group first, in case the session is cut short
for r in 8 7 4 3 6; do run $r 0.0092 8 0.07; done
for r in 8 6 2 0;   do run $r 0.026  8 0.20; done

echo "######## SLICE2 COMPLETE"
$PY -c "
from bench_rigs import Rig
for n in ('ftx1f','ic7300'):
    r=Rig(n); print(f'{n}: ptt={r.q(\"t\")} unkey_verified={r.unkey_verified()}')"
