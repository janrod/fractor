#!/bin/zsh
# Session F: force MULTIPLE rung changes mid-session, and give H6 a chance to fire.
#
# Every session on 2026-09-24/25 reported rung_changes=1 -- only the initial climb off the anchor.
# The ladder has never been observed walking more than one step on this bench, so rate control
# under a MOVING channel is untested, and H6 (a burst built before a rung drop raising into the
# session loop) cannot fire without a drop mid-burst.
#
# drive_step.py exists for exactly this: it watches the initiator's forensic JSONL and drops the
# CoreAudio output level after the Nth DATA burst, which moves the responder's measured SNR and
# makes its next rate report a DIFFERENT rung. It restores the level on any exit path and verifies
# the restore by readback.
set -u
D=/private/tmp/claude-501/-Users-user-Dev-fractor/fdb2a3eb-c3ce-4c1b-9037-cf10fc400feb/scratchpad
LOG=/Users/user/fractor-bench-data/two_station_exchange/A_ftx1f_init.jsonl
PY=../../../.venv/bin/python
$PY -c "
from bench_rigs import Rig
a=Rig('ic7300').q('l','ATT'); print(f'ic7300 ATT = {a}'); assert a=='20', a" || exit 1

echo "baseline FTX codec level: $(./codec_level get 'USB Audio Device')"
# Step the initiator's codec DOWN mid-session so the responder must command a lower rung.
$PY -u drive_step.py --log $LOG --codec "USB Audio Device" --step-db -30 --delay 0.5 \
    --nth-data 1 --timeout 600 --record $D/drive_step_record.jsonl &
STEPPER=$!

echo "######## SESSION F -- 3 kB, drive stepped -30 dB after the first DATA burst"
DRY=0 INIT=ftx1f RESP=ic7300 TX_PEAK_FTX1F=0.15 TX_PEAK_IC7300=0.03 TIMEOUT_S=600 \
  MSG_FILE=$D/msgs/rand_3k.txt SESSION_ID=220 MAX_BURST=16 MAX_KEYDOWNS=120 BOTH_WAYS=0 \
  $PY -u two_station_exchange.py || echo "!! session F FAILED"

wait $STEPPER 2>/dev/null
echo "restored FTX codec level: $(./codec_level get 'USB Audio Device')"
echo "######## SESSION F COMPLETE"
$PY -c "
from bench_rigs import Rig
for n in ('ftx1f','ic7300'):
    r=Rig(n); print(f'{n}: ptt={r.q(\"t\")} unkey_verified={r.unkey_verified()}')"
