#!/bin/zsh
# Two blocks per rung at the SAME drive used in the 2026-09-24 run, to test whether that run is
# internally consistent or carries a rung-dependent error.
#
# A UNIFORM offset across all rungs = a benign power/coupling change between sessions.
# A DIFFERENTIAL offset = something rung-specific was wrong, and the earlier run is suspect.
set -u
PY=../../../.venv/bin/python
OUT=${OUTDIR:-/private/tmp/claude-501/-Users-user-Dev-fractor/fdb2a3eb-c3ce-4c1b-9037-cf10fc400feb/scratchpad/slice}
mkdir -p $OUT
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 TX=ftx1f RX=ic7300 OUTDIR=$OUT

run() {  # run <rung> <peak> <per_key>
  echo "===== SLICE rung=$1 peak=$2 perkey=$3 ====="
  $PY -u rung_trials.py --rung $1 --peak $2 --per-key $3 --blocks 2 || echo "!! rung $1 peak $2 FAILED"
}

# coherent: 8-frame bursts at peak 0.20, matching Phase B's top level
for r in 8 7 6 5 4 3 2 1 0; do run $r 0.20 8; done
# crawl/mid: single frame, each at its own 2026-09-24 reference drive
run 16 0.012 1
run 18 0.010 1
run 20 0.025 1
run 21 0.025 1
run 19 0.015 1
run 17 0.010 1

echo "######## SLICE COMPLETE"
$PY -c "
from bench_rigs import Rig
for n in ('ftx1f','ic7300'):
    r=Rig(n); print(f'{n}: ptt={r.q(\"t\")} unkey_verified={r.unkey_verified()}')"
