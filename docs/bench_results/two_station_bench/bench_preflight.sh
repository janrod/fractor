#!/bin/zsh
# Read-only bench preflight for the FTX-1F <-> IC-7300 two-station bench. Run before ANY keyed session.
# No PTT, no writes. Exit 0 = PREFLIGHT OK, 1 = findings (do not key), 2 = helper missing.
#
# Every check here is a trap that cost a keyed session on 2026-09-14:
#   - a USB reconnect made the FTX-1F codec the Mac default output at volume 0 + muted  -> keyed, no RF (session 109)
#   - FTX-1F codec at -12 dB overdrove the radio (RF +7.5 dB, IC-7300 SNR 19 -> 12 dB)   (session 110)
#   - IC-7300 RF gain at 0.60 / 0 (the RF/SQL knob overrides a CAT-set RF gain)          (sessions 111, fixA_r2)
#   - IC-7300 squelch closed, clipping receive audio                                     (fixA_s1/s2)
#
# Expected levels are the calibrated bench values; override with env if the bench is re-calibrated:
#   FTX_CODEC_DB (-18.0)  IC_CODEC_DB (-12.0)  RF_MIN (0.9)
HERE=${0:A:h}
TOOL=${CODEC_LEVEL_BIN:-$HERE/codec_level}
[[ -x $TOOL ]] || { echo "codec_level helper missing: cd $HERE && swiftc -O codec_level.swift -o codec_level"; exit 2; }
FTX_CODEC_DB=${FTX_CODEC_DB:--18.0}
IC_CODEC_DB=${IC_CODEC_DB:--12.0}
RF_MIN=${RF_MIN:-0.9}
# CAT ports as bench_rigs.RIGS holds them (kept literal here so the preflight has no Python dependency).
IC_CAT=(-m 3073 -r /dev/cu.usbserial-0003 -s 115200)
FTX_CAT=(-m 1051 -r /dev/cu.usbserial-0002 -s 38400)

fail=0
note() { echo "  !! $1"; fail=1; }
near() { awk -v a="$1" -v b="$2" 'BEGIN{d=a-b; if(d<0)d=-d; exit !(d<=0.5)}'; }

echo "== running stations / rigctld (a leftover holds the serial port and can hold PTT)"
left=$(ps -axo pid,args | grep -E "station_v0_03.py|two_station_exchange.py|rigctld" | grep -v grep)
[[ -n $left ]] && { echo "$left" | cut -c1-120 | sed 's/^/  /'; note "station/rigctld process still running"; }

echo "== Mac default output (must NOT be a radio codec)"
def=$(system_profiler SPAudioDataType 2>/dev/null | grep -B8 "Default Output Device: Yes" | grep -E "^\s+[A-Za-z].*:$" | tail -1 | sed 's/^ *//')
echo "  default output: $def"
[[ $def == *"USB Audio"* ]] && note "a radio codec is the Mac default output (alert sounds would go on air)"

check_codec() {   # name expected_db label
  local out; out=$($TOOL get "$1" 2>&1); local rc=$?
  echo "  $out"
  (( rc == 0 )) || { note "$3 codec '$1' not found (radio powered? USB connected?)"; return; }
  local db; db=$(echo "$out" | sed -E 's/.*ch[0-9]+=(-?[0-9.]+)dB.*/\1/')
  near "$db" "$2" || note "$3 codec output is $db dB, expected $2 dB"
  echo "$out" | grep -q "mute[0-9]*=1" && note "$3 codec is MUTED"
  echo "$out" | grep -q "mute=unknown" && echo "  (no mute control exposed for $3 codec)"
}
echo "== codec output levels"
check_codec "USB Audio Device" "$FTX_CODEC_DB" "FTX-1F"
check_codec "USB Audio CODEC" "$IC_CODEC_DB" "IC-7300"

echo "== IC-7300 CAT: mode passband / RF gain / squelch / PTT"
ic=$(rigctl $IC_CAT m l RF l SQL t 2>&1 | paste -s -d' ' -)
echo "  $ic"
set -- ${=ic}
[[ $1 == PKTUSB ]] || note "IC-7300 mode '$1', expected PKTUSB"
# `num` rejects an empty or non-numeric reply first: awk reads "" as 0, which would pass "squelch open".
num() { [[ $1 =~ '^-?[0-9]+(\.[0-9]+)?$' ]]; }
{ num "$3" && awk -v v="$3" -v m="$RF_MIN" 'BEGIN{exit !(v+0 >= m)}'; } || note "IC-7300 RF gain '$3', expected >= $RF_MIN (knob at max)"
{ num "$4" && awk -v v="$4" 'BEGIN{exit !(v+0 == 0)}'; } || note "IC-7300 squelch '$4', expected 0 (open)"
[[ $5 == 0 ]] || note "IC-7300 PTT reads '$5'"

echo "== FTX-1F CAT: mode passband / squelch (info) / PTT"
ftx=$(rigctl $FTX_CAT m l SQL t 2>&1 | paste -s -d' ' -)
echo "  $ftx"
set -- ${=ftx}
[[ -n $1 ]] || note "FTX-1F CAT did not answer (powered? cable?)"
[[ $1 == PKTUSB ]] || note "FTX-1F mode '$1', expected PKTUSB"
[[ $4 == 0 ]] || note "FTX-1F PTT reads '$4'"

echo
(( fail == 0 )) && echo "PREFLIGHT OK" || echo "PREFLIGHT FINDINGS — do not key"
exit $fail
