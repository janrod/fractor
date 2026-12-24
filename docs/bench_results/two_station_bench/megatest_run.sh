#!/bin/zsh
# One megatest BLOCK on the FTX-1F <-> IC-7300 bench: N sessions, each both directions (or one), with the safety
# rails that tonight's retests needed. Dummy loads only. IC-7300 power is asserted by two_station_exchange.py
# (assert_power_safe); the FTX-1F runs 5 W (max 6 W).
#
#   megatest_run.sh BLOCK [N_SESSIONS]
#
# Env (all optional):
#   MT_ROOT       data root            (~/fractor-bench-data/<date>_megatest)
#   MT_SESSION0   first session id     (200; each session uses MT_SESSION0 + i)
#   MT_BOTH_WAYS  1 = both directions per session (default), 0 = INIT->RESP only
#   MT_INIT/MT_RESP  rig names         (ftx1f / ic7300)
#   MT_MSG_FILE   payload              (~/fractor-bench-data/winlink_sized_payload.txt, 3000 B)
#   MT_EXTRA_ENV  extra harness env, e.g. "LEGACY_RX=1" or "TX_PEAK_IC7300=0.2" (space-separated KEY=VAL)
#   MT_DRIVE_STEP_DB  if set, run drive_step.py on the initiator codec with this step (dB, must be below current)
#   MT_DRIVE_STEP_DELAY (0.5)  MT_DRIVE_STEP_NTH (1)
#
# Stops (non-zero exit) on: preflight findings, harness rc != 0 or DANGER, PTT not read back 0 on both rigs,
# IC-7300 RF gain / squelch drift, codec level not restored after a drive step.
setopt pipefail
HERE=${0:A:h}
REPO=${HERE:h:h:h}
PY=$REPO/.venv/bin/python
BLOCK=${1:?usage: megatest_run.sh BLOCK [N_SESSIONS]}
N=${2:-3}
MT_ROOT=${MT_ROOT:-$HOME/fractor-bench-data/$(date +%Y-%m-%d)_megatest}
MT_SESSION0=${MT_SESSION0:-200}
MT_BOTH_WAYS=${MT_BOTH_WAYS:-1}
MT_INIT=${MT_INIT:-ftx1f}
MT_RESP=${MT_RESP:-ic7300}
MT_MSG_FILE=${MT_MSG_FILE:-$HOME/fractor-bench-data/winlink_sized_payload.txt}
IC_CAT=(-m 3073 -r /dev/cu.usbserial-0003 -s 115200)
FTX_CAT=(-m 1051 -r /dev/cu.usbserial-0002 -s 38400)
typeset -A CODEC=(ftx1f "USB Audio Device" ic7300 "USB Audio CODEC")

zsh $HERE/bench_preflight.sh || { echo "preflight failed — not keying"; exit 1; }
SNAP=$(git -C $REPO stash create); [[ -z $SNAP ]] && SNAP=$(git -C $REPO rev-parse HEAD)
git -C $REPO update-ref refs/bench/megatest-$BLOCK-$(date +%Y%m%d-%H%M) $SNAP
cd $HERE

for i in $(seq 1 $N); do
  OUT=$MT_ROOT/${BLOCK}_s$i
  mkdir -p $OUT
  SID=$((MT_SESSION0 + i))
  { echo "block $BLOCK session s$i id $SID  $(date '+%F %T %Z')"
    echo "branch HEAD: $(git -C $REPO rev-parse HEAD) ($(git -C $REPO rev-parse --abbrev-ref HEAD))"
    echo "working-tree snapshot: $SNAP"
    git -C $REPO status --short | sed 's/^/  dirty: /'
    echo "INIT=$MT_INIT RESP=$MT_RESP BOTH_WAYS=$MT_BOTH_WAYS MSG=$MT_MSG_FILE EXTRA=[$MT_EXTRA_ENV] DRIVE_STEP=[${MT_DRIVE_STEP_DB:-}]"
    for c in ${(v)CODEC}; do $HERE/codec_level get "$c" 2>&1; done; } > $OUT/CODE_REF.txt

  ds_pid=""
  if [[ -n ${MT_DRIVE_STEP_DB:-} ]]; then
    $PY $HERE/drive_step.py --log $OUT/A_${MT_INIT}_init.jsonl --codec "${CODEC[$MT_INIT]}" \
      --step-db $MT_DRIVE_STEP_DB --delay ${MT_DRIVE_STEP_DELAY:-0.5} --nth-data ${MT_DRIVE_STEP_NTH:-1} \
      --timeout 900 --record $OUT/drive_step.jsonl > $OUT/drive_step.out 2>&1 &
    ds_pid=$!
  fi

  env DRY=0 BOTH_WAYS=$MT_BOTH_WAYS INIT=$MT_INIT RESP=$MT_RESP SESSION_ID=$SID TAPS=12 \
      TX_PEAK_IC7300=${TX_PEAK_IC7300:-0.45} TX_PEAK_FTX1F=${TX_PEAK_FTX1F:-0.16} \
      MSG_FILE=$MT_MSG_FILE OUTDIR=$OUT TIMEOUT_S=900 ${=MT_EXTRA_ENV} \
      $PY two_station_exchange.py > $OUT/harness_console.txt 2>&1
  rc=$?

  if [[ -n $ds_pid ]]; then
    kill -TERM $ds_pid 2>/dev/null; wait $ds_pid; ds_rc=$?
    echo "  drive_step rc=$ds_rc: $(tail -1 $OUT/drive_step.jsonl 2>/dev/null | cut -c1-160)"
  fi

  echo "=== $BLOCK s$i (session $SID) harness rc=$rc"
  grep -E "PTT down|session:|DANGER|WARNING" $OUT/harness_console.txt | cut -c1-200
  $PY lateness_report.py $OUT > $OUT/lateness_report.txt 2>&1; echo "  lateness_report rc=$?"
  grep -E "^\s*-> " $OUT/lateness_report.txt | cut -c1-200

  f=$(rigctl $FTX_CAT t 2>&1); c=$(rigctl $IC_CAT t 2>&1)
  rs=$(rigctl $IC_CAT l RF l SQL 2>&1 | paste -s -d' ' -)
  echo "  after s$i: PTT ftx1f=$f ic7300=$c  IC-7300 RF SQL=$rs" | tee -a $OUT/CODE_REF.txt
  [[ $f == 0 && $c == 0 ]] || { echo "  PTT NOT VERIFIED DOWN — STOPPING"; exit 3; }
  (( rc == 0 )) && ! grep -q DANGER $OUT/harness_console.txt || { echo "  harness anomaly — stopping"; exit 4; }
  set -- ${=rs}
  awk -v v="$1" 'BEGIN{exit !(v+0 >= 0.9)}' && [[ $2 =~ '^0(\.0+)?$' ]] || { echo "  IC-7300 RF/SQL drift — stopping"; exit 5; }
  if [[ -n ${MT_DRIVE_STEP_DB:-} ]]; then
    zsh $HERE/bench_preflight.sh > $OUT/postflight.txt 2>&1 || { echo "  postflight findings (codec not restored?) — stopping"; cat $OUT/postflight.txt | grep '!!'; exit 6; }
  fi
done
echo "block $BLOCK complete: $N sessions under $MT_ROOT"
