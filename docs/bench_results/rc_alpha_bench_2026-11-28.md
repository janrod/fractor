# rc-alpha on the bench: 6 m strong, Pat, 10 m weak (2026-11-28 evening)

`RF-bench`. Tree `build/rc-alpha` at `f416f86c` (code `3735174e`: `main` 758deb73 plus 2j/2k's fix,
[rc_alpha_2026-11-28.md](rc_alpha_2026-11-28.md)), detached in `~/Dev/fractor-bench` on both stations. IC-7300 on the
Mac mini, FTX-1F on the bench-b, dummy loads, shipped defaults, no `--doppler`, drive calibration default-on. The
legs and falsifiers D, F1, F4, H and RC1 were written in `~/fractor-bench-data/2026-11-28_bench/refly.zsh` at 16:28,
before any key-down; the owner's go 19:06 ("bench ready"). Bands: the owner's yes for today (50.535 and 28.580 MHz).
Flown 19:07–19:46 JST; rigs parked at 28.580 MHz, PTT 0, the FTX-1F battery 12.25 V.

## Results

| leg | session | path, receiver's SNR | delivered | time | retransmits | this morning's tree (`ff6e570f`) |
|---|---|---|---|---|---|---|
| RCS | s317 IC init | 50.535 MHz, +8…+10 dB@4k | 20000 B random, bit-exact | 197 s | 0 | s311: 146 s at +14…+15 |
| RCS | s318 FTX init | 50.535 MHz | 20000 B random, bit-exact | 199 s | 0 | s312: 158 s |
| RCP | r2 Pat P2P | 50.535 MHz | 5087 B message, exit 0, in N1CALL's inbox, body intact | 186 s | — | r1: 191 s |
| RCW | s319 IC init | 28.580 MHz, −10.7…−11.7 dB@4k | 3072 B, bit-exact | 362 s | 2 | s309: 312 s at −8.6…−10.2 |
| RCW | s320 FTX init | 28.580 MHz, −10.4…−11.5 dB@4k | 3072 B, bit-exact | 335 s | 1 | s310: 292 s at −8.0…−9.6 |

| falsifier | reading over s317–s320 and r2 | verdict |
|---|---|---|
| D delivery | 5 of 5 delivered within cap, bit-exact (Pat's body intact once its CRLF line wrapping is ignored) | holds |
| F1 decode lag | coherent n 28 median 0.01 s, p95 0.26 s; robust n 19 p95 0.34 s; Pat coherent p95 1.01 s | holds |
| F4 ourselves | no own-audio window; longest overlap 0.07 s (r2) | holds |
| H | PTT 0 after every session at both ends; no Traceback | holds |
| RC1 | no coherent control key-down while the data rung was robust | holds, but blind (below) |

## Readings

**The paths were weaker than the morning's**, the code unchanged in what it decided. The tone check at 19:07 read the
strong path 5.5 dB under 09:16 (IC→FTX +12.8 against +18.3 dB@4k) with every rig setting read back identical, and
s317's receiver measured +8…+10 where s311's measured +14…+15, so the map picked rung 11 (6-frame bursts) over rung 12:
197 s against 146 s. On the weak path the tone check sat inside the 3 dB rule (−9.2 / −10.7 against 11-24's −9.4 /
−12.2), the sessions 2 dB under the morning's; s319 and s320 key the same rungs and burst sizes turn for turn as s309
and s310, and each lost one rung-7 decode at its −11.2 dB floor (s319 a reply, s320 one of two frames), one resend
each: the 43–50 s.

**RC1 is blind on these paths.** The control line moved from −5 to +1 dB@4k (`rc_alpha_2026-11-28.md`), so the trees
differ only between those values; the weak path sat near −11 dB and the strong one at +8 or above, outside that band
on both sides. RC1 holding says the new line did not break control at −11 dB; that the line helps between −5 and +1
dB rests on `sim` and `stack-sim` only.

**An instrument defect in RC1's first reading** (fixed 19:33, during s319, before its scoring): the scorer written at
19:10 counted every detected ACK as coherent control, because `dack_phy.transmit` returns `link.anchor` as its rung
(`arq/link.py:369`) and the station logs that label. A detected ACK is a despread code sized for the floor of the
route it replaces: 0.54 s for a coherent route, 4.51 s for rung 7's, 12.70 s for rungs 5/6's. Every weak-path dACK
today (s309, s310, s319, s320) is 4.51 s, robust; the 19:10 reading had called s309/s310's three a control that caught
the old tree, and it was not one. The corrected reading classifies a dACK by its length; RC1's registered statement
did not change.

**E7 on air, once:** s319's responder sent its closing ACK on rung 5 where s309's went on rung 7, after the initiator
resent two frames the responder already held. Read from the logs, not traced to the rule that keyed it.

## What it leaves

The merge of `build/rc-alpha` to `main` is the owner's call. Not covered by any bench leg: the −5…+1 dB@4k band where
the control line moved, a fade, and the −17 dB H-ctl line.
