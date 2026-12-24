#!/bin/zsh
# Rung 19 intermediate level. 2026-09-25 bracketed its static floor between -13.0 dB (12/12 at
# peak 0.015) and about -16.5 dB (failing at peak 0.010). Peak 0.012 sits between them (~-15 dB)
# and resolves the transition. Optional refinement -- the headline (100% at -13.0, 3 dB below the
# declared -10.0) does not depend on it.
set -u
PY=../../../.venv/bin/python
OUT=${OUTDIR:-/private/tmp/claude-501/-Users-user-Dev-fractor/fdb2a3eb-c3ce-4c1b-9037-cf10fc400feb/scratchpad/finish}
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 TX=ftx1f RX=ic7300 OUTDIR=$OUT
$PY -c "
from bench_rigs import Rig
a=Rig('ic7300').q('l','ATT'); print(f'ic7300 ATT = {a}'); assert a=='20', a" || exit 1
echo "===== rung=19 peak=0.012 (intermediate, ~-15 dB) ====="
$PY -u rung_trials.py --rung 19 --peak 0.012 --per-key 1 --blocks 12
$PY -c "
from bench_rigs import Rig
for n in ('ftx1f','ic7300'):
    r=Rig(n); print(f'{n}: ptt={r.q(\"t\")} unkey_verified={r.unkey_verified()}')"
