# Plan: first Fractor transmission over an ionospheric path

Written 2026-09-21 after the station was proven to radiate. Supersedes the
receiver selection in `runbook_active_sounding.md` §Targets for this session only;
the procedure there still stands.

## What is established, and how

Everything below was measured today, not assumed. Evidence class `real-HF`
unless marked.

| fact | value | how |
|---|---|---|
| station radiates | yes | FT8 QSO with BA3KY (ON40, 2678 km), plus PSKReporter reports across JA/HL/BY/VR/UA0/KL7/W6 |
| **our signal at 2678 km, 40 W** | **−25 dB** | BA3KY's FT8 report, four consecutive decodes at −25 |
| PA output | 7.96 W at the 10 W setting | `RFPOWER_METER_WATTS` under key |
| antenna match | SWR 1.00 | rig meter under key |
| dial control | verified by readback | `tune_and_verify` |
| detector floor, 30 s key | **−26 dB**, 0/20 false positives | `detect_tone` sweep, `sim` |
| detector floor, 6 s key | −22 dB | same sweep, `sim` |

**The link budget is the whole plan.** A BA3KY-class receiver hears us at −25 dB
and the detector needs −26 dB at a 30 s key. That is **1 dB of margin**, so the
presence test is not optional and the key-down cannot be short.

## Receiver selection — the thing that went wrong last time

The 2026-09-21 fan-out (Philippines 3244 km, Thailand 4590 km, Fairbanks 5665 km,
Adelaide, UK) was chosen for geographic spread and **never checked against the
live footprint**. PSKReporter showed the 40 W footprint running north, west and
east — Korea, NE China, Hong Kong, Vladivostok, Magadan, Alaska, and the whole
North American west coast — and *not one report* from the Philippines or
Thailand. Four receivers reported silence and it meant nothing.

Rules now:

1. **Choose receivers where PSKReporter currently shows reports**, not by distance
   bins. Run an FT8 CQ first; it costs two minutes and it is the control.
2. **A hung receiver is not a quiet one.** `sapporo` and `korea` block forever
   rather than refusing (full, or IQ not permitted). They are reported as such.
3. The public KiwiSDR directory is **behind a CAPTCHA**, so `kiwi_directory.py`
   returns nothing and new receivers must be hand-added.

In-roster and in-footprint right now: **fairbanks** only. Hong Kong and a North
American west-coast receiver need adding before the session; both regions are
dense with reports at 40 W.

## Sequence

Nothing keys until the step before it passed.

1. **Close WSJT-X.** It holds `/dev/tty.usbserial-0003`, the same hardware the
   station opens as `cu.`. `port_holders()` now refuses and names it. Sharing the
   port is the silent failure: PTT asserts, timings look right, no RF.
2. **Move off 14.074.** It is the FT8 watering hole and is in `KEEP_OUT`. The
   session dial is **14.118 MHz** (14 MHz 狭帯域の全電波型式, 2798 Hz occupied).
3. **Presence test — 30 s tone at 40 W.**
   ```
   python3 scripts/run_active_sounding.py --preflight-only --i-have-the-owner-gate \
       --freq-hz 14118000 --rf-power 0.40 --preflight-seconds 30 \
       --receivers fairbanks,<hk>,<w6>
   ```
   Gate: at least one receiver reports HEARD. If none do, raise to `--rf-power
   1.0` (+4 dB) and repeat once. If still none, stop — the fault is receiver
   selection, not the station, and another key-down will not find it.
4. **Sounding session** at the same dial and power, only after step 3 passes.

## Stop conditions

- Any receiver reporting `never delivered data` is **excluded**, not counted as a
  negative.
- A detection at the 6 s setting is a stronger result than one at 30 s; do not
  lengthen the key to rescue a marginal reading without saying so.
- Never change frequency inside a keyed session (`RPRT -9`, stuck PTT, 2026-09-21).

## What this does not answer

Detecting a carrier is not decoding a waveform. Rung 8 needs far more than
presence, and the delay-spread extraction (`prd_channel_sounding.md` §7.3) needs
the frames to demodulate. Step 4 is where that is tested; step 3 only proves the
path exists.
