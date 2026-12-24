#!/bin/zsh
# Batch decode-rate campaign across every FEASIBLE ladder rung, FTX-1F -> IC-7300.
#
# Rungs 9-15 (the floor family) are DELIBERATELY EXCLUDED: 162 s per frame at rung 9 rising to
# 5184 s (86 minutes) for ONE frame at rung 15, so twelve trials of rung 15 is 17 hours of
# continuous key-down. ladder_campaign.py skipped them for the same reason in 2026-09-11.
#
# Each rung is swept at peaks bracketing ITS OWN declared floor, using the drive->SNR calibration
# in two_station_bench_map_2026-09-24.md (~-5.6 dB per halving, saturating near -17.5 dB).
# Coherent rungs carry max_burst_frames=64, so they run 8-frame bursts: 8 scored frames per
# key-down, which also exercises the multi-frame burst on real radios.
set -u
PY=../../../.venv/bin/python
OUT=${OUTDIR:-/private/tmp/claude-501/-Users-user-Dev-fractor/fdb2a3eb-c3ce-4c1b-9037-cf10fc400feb/scratchpad/batch}
mkdir -p $OUT
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 TX=ftx1f RX=ic7300 OUTDIR=$OUT

run() {  # run <rung> <per_key> <blocks> <peaks...>
  local rung=$1 pk=$2 blk=$3; shift 3
  for p in "$@"; do
    echo "===== LEVEL rung=$rung peak=$p perkey=$pk blocks=$blk ====="
    $PY -u rung_trials.py --rung $rung --per-key $pk --blocks $blk --peak $p || echo "!! rung $rung peak $p FAILED"
  done
}

echo "######## PHASE A - SNR ceiling probe (how high can this coupling reach?)"
run 8 4 2 0.20 0.12 0.06

echo "######## PHASE B - coherent rungs, 8-frame bursts (floors +16.0 .. 0.0 dB)"
for r in 8 7 4 3 6 2 0 5 1; do run $r 8 8 0.20 0.07 0.025; done

echo "######## PHASE C - crawl/mid rungs, single frame, bracketing each declared floor"
run 20 1 12 0.040 0.025 0.015      # floor -2.0
run 21 1 12 0.025 0.015 0.010      # floor -7.0
run 19 1 12 0.015 0.010 0.0072     # floor -10.0
run 17 1 12 0.010 0.0072 0.006     # floor -17.0
# rung 16 (floor -11.0) and rung 18 (floor -20.0) already have full curves this session.

echo "######## BATCH COMPLETE"
$PY -c "
from bench_rigs import Rig
for n in ('ftx1f','ic7300'):
    r=Rig(n); print(f'{n}: ptt={r.q(\"t\")} unkey_verified={r.unkey_verified()}')"
