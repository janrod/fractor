#!/bin/zsh
# F5 with enough n to mean something: does a ladder containing robust rungs change what the
# link does at a drive where ARQ is actually working?
#
# Why this replaces the first two attempts. F5 ran n=1 per drive and read three nulls as a
# ladder finding. Then the 2x2 showed 8 kB SUCCEEDING at the same drive and same flag that
# 3 kB failed at -- so 0.083 is not an operating point, it is a coin flip. The ARQ writeup
# already said so and I did not price it in: "the whole transition from clean to collapse
# happens inside ~1.5 dB", and 0.083 is inside it. A single run there measures the toss.
#
# So: n=5 per arm, ladder the ONLY variable, arms ALTERNATED so that any drift in the bench
# (thermal, battery, AGC settling) falls equally on both rather than loading one end of the
# run. Everything else is pinned -- same drive, same payload, same burst cap, same rigs.
#
# Read `rung_changes` first and `delivered` second: the C1 question is whether the controller
# EVER steps down when robust rungs are reachable, not whether this particular link delivers.
set -u
D=/private/tmp/claude-501/-Users-user-Dev-fractor/fdb2a3eb-c3ce-4c1b-9037-cf10fc400feb/scratchpad
PY=../../../.venv/bin/python
$PY -c "
from bench_rigs import Rig
a=Rig('ic7300').q('l','ATT'); assert a=='20', a; print(f'ic7300 ATT = {a}')" || exit 1
sid=300
for i in 1 2 3 4 5; do
  for arm in cross coh; do
    if [[ $arm == cross ]]; then X=1; else X=0; fi
    echo "######## PAIR $i  arm=$arm  ALLOW_CROSS_FS=$X  session=$sid"
    DRY=0 INIT=ftx1f RESP=ic7300 TX_PEAK_FTX1F=0.083 TX_PEAK_IC7300=0.03 TIMEOUT_S=900 \
      ALLOW_CROSS_FS=$X MSG_FILE=$D/msgs/rand_3k.txt SESSION_ID=$sid MAX_BURST=16 \
      MAX_KEYDOWNS=150 BOTH_WAYS=0 $PY -u two_station_exchange.py 2>&1 \
      | grep -E "session:|wall |PTT down" | sed "s/^/  [$arm] /"
    sid=$((sid+1))
  done
done
echo "######## F5 PAIRED COMPLETE"
$PY -c "
from bench_rigs import Rig
for n in ('ftx1f','ic7300'):
    r=Rig(n); print(f'{n}: ptt={r.q(\"t\")} unkey_verified={r.unkey_verified()}')"
