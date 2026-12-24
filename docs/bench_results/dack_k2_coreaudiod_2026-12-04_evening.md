# The coreaudiod restart's second mode, and the detected ACK at s366's depth (2026-12-04 evening, `RF-bench`)

**Owner, 2026-12-04 18:39:** "bench available and McMini should be back, resumed"; 19:40 "Yes" to the restart probe
then block K2; 22:48 "keep going, shut down the radios at the end". **Driver and data:**
`~/fractor-bench-data/2026-12-04_dack` (`e.zsh`, its header the registration, written 18:42 before any key-down;
`probe2.py`, `ds3pp.py`, `tone_at.py`). Tree on both stations `ec860a2c` (`main`: 2ac + 2ab `07fe70a6`), 0 dirty.
28.580 MHz into dummy loads; IC-7300 on the Mac mini (rebooted ~10:38, its tmux session recreated by the owner
18:57), FTX-1F on the bench-b. Rigs powered off at 23:02 (PTT 0 on both).

## Block CA2: a coreaudiod restart under a session (BACKLOG 2ab's live check)

s385, the IC-7300 initiating, 20480 B at the strong level; the owner's armed loop restarted `coreaudiod` 40 s into
the initiator (pid 1865 -> 48981, 19:00:19).

- **V void by its letter**: the mini's station logged no recovery (`cap_pa_reinits` 0, `cap_stall_reopens` 0), so
  CA1-CA3 have nothing to judge. Stopped at 190 s; H holds (PTT 0 on both).
- **Why no recovery fired**: from the restart on, the held capture kept calling back but delivered about 97% exact
  zeros at about -106 dBFS (the window-1 dump, every half second 22600-23950 of 24000 samples exact zero), where the
  codec read -49.7 dBFS at 18:57. 2ab's fix recovers only a card that stops calling back for 2 s, so the station
  sat deaf for the rest of the session. The morning's s381 met the other mode (callbacks stopped, the reopen
  -9986). **2ab stays open**: a daemon restart can leave a live stream carrying silence.
- A fresh process after the restart records live audio (the tone check at 19:12: FTX->IC +21.7 dB@4k).
- The opening CONNECT (19:00:08, before the restart) was not heard by the FTX-1F's idle responder, though the
  IC-7300's drive ramp moved its ALC; no dump of that window, so it is untraced (fresh first calls 9 of 10 on
  2026-11-29). The two-way tone check was skipped before s385 (the mini's reboot had also cleared
  `/tmp/link_check_ftx.py`); it passed both ways afterwards (IC->FTX +17.8, FTX->IC +21.7 dB@4k).
- **The probe** (`probe2.py`: the codec held open, callbacks, RMS and the exact-zero fraction every second) was
  armed three times (19:41, 19:52, 20:25); no restart came, and its question is open.

## Block K2: the detected ACK at s366's depth

Levelled by tone 20:28 (the weak tone found at the strong check's frequency, `tone_at.py`): IC 0.004 / FTX 0.05
(ATT 20 / 12) read IC->FTX -13.3, FTX->IC -18.7 dB@4k. The IC-7300 cannot go lower: at power 0 it still read -13.9.
So FTX->IC sat at the aim and IC->FTX ~5 dB above it. 3072 B, cap 1800 s, every window dumped.

| session | init | FTX->IC / IC->FTX median (dB@4k) | result | key-downs | retx | data rungs | dACKs keyed / heard | max overlap |
|---|---|---|---|---|---|---|---|---|
| s386 | IC | -18.4 / -14.0 | delivered by the initiator's ACKs, 661 s; bit-exactness unrecorded (I stopped the responder in its close linger) | 9 | 0 | 14, 5 | 3 / 3 | 0.00 s |
| s387 | FTX | -18.6 / -14.1 | capped 1800 s (3 kB at rung 5's 10 bps needs ~2460 s) | 43 | - | 5, 6 | 27 / 26 | 0.00 s |
| s388 | IC | -18.5 / -14.3 | bit-exact, 765 s | 10 | 1 | 14, 5 | 4 / 3 | 0.00 s |
| s389 | FTX | -19.2 / -14.6 | capped 1800 s | 44 | - | 5, 6 | 28 / 27 | 0.00 s |

0 capture or output xruns and 0 tracebacks on every session; X2, S1 and B3 hold; PTT 0 after each. Against s366's
0 of 7 at this depth (offset unremoved), `main` with 2ac heard 59 of 62.

**DS3'' fires by its letter**: 42 counted, 40 heard, the interval [42, 42] (`ds3pp_K2.txt`); 20 ACKs fall outside
the count (no heard robust frame from the keyer in either adjacent window), 19 of them heard. Traced, the misses split
by keyer:

- **The IC-7300's two misses are 2z.** s387 window 12 and s389 window 11 (the second, counted) each hold a clear
  code (replay statistic 694 and 715 against 510, about -21.7 dB@4k); the live detector found it twice per window and
  the false-ACK check dropped both times (`false_dack` at ~14 s and ~44 s; `reply_at_s` null, so not the late
  check). Each window opens on 60 ms at about -86 dBFS, the FTX-1F's receiver recovering from its own key-down:
  s380's mechanism on the other rig. Replayed through the check's arithmetic at both check times (the code placed at
  the replay's lag, its nominal 12.7 s length), `main`'s floor reads -52.3 / -51.7 dBFS and drops both codes (1.55x /
  1.32x in power against the 1.3 bar); `fix/2z-quiet-leadin`'s reads -51.2 / -50.9 and keeps both (1.20x / 1.10x).
- **The FTX-1F's miss (s388 window 6) was under the threshold.** Replayed at the station's measured 14.2 Hz
  offset, the window's best statistic is 493.5 at lag 1.04 s, where the heard codes sit (threshold 509.7 at the
  3 s search). Its heard neighbours cleared by +0.2% (510.8), +6% and +15%; s386's three by +2% to +14%.
- **DS3'''s drive model is what fired.** The replay reads each code's own strength, calibrated on synthetic codes
  (-27/-25/-23/-21 dB@4k read back -26.6/-24.9/-23.0/-21.0). The FTX-1F's codes arrived 5.6-8.2 dB below its robust
  frames (s386 6.2-7.0, s388 5.6-8.4), not the 3.9 dB the rule assumed under its 0.15 peak cap
  ([`dack_offradio_2026-12-04.md`](dack_offradio_2026-12-04.md), "The drive the rigs keyed"); the IC-7300's
  (uncapped) 7.4-7.9 dB, about 1 dB over the 6.63 constant. At the measured arrivals the 200-trial curve puts the
  FTX-1F's codes at P 0.1-0.95, where the rule read P 1.000. Its re-registration is the owner's.

**What it shows for 2aa:** at s366's depth (robust frames near -18.5 dB@4k) the 24576-chip code arrives at about
-24 to -26.5 dB@4k, at the detector's edge: of the FTX-1F's 7 codes here, one cleared by 0.2% and one missed. That
is the outside-design keying option A was built to remove; the uncapped gap on these rigs is ~1 dB larger still.

## Not done

- The coreaudiod probe (needs the owner's restart).
- s386's bit-exactness (the responder stopped before printing; a responder prints its payload only on its own close).

## Addendum 2026-12-05 22:08: s360's form is the quiet lead-in (BACKLOG 2z closed)

Dated addendum, nothing above edited. BACKLOG 2z kept s360 (2026-12-01 evening) open as a separate form, "a lift of ~4%
against a 1.3 bar". Replayed off the radios (`sim` on `RF-bench` audio): s360's window 4 (the FTX-1F's, offset -12.1 Hz)
opens on 90 ms at -86 dBFS before a -51 dBFS band, the receiver recovering from its own key-down: the lead-in form of
s380, s387 and s389. On the pre-fix tree (`ec860a2c`) the check drops the true code at all three live check times
(5.86, 14.06, 44.12 s) and on 54 of 90 plausible (lag 0.5-1.4 s, length 2.12-4.23 s) pairs; on `main` `c554a33e`,
which carries `fix/2z-quiet-leadin`, on 0 of 90. A higher floor (the median of the quiet blocks) was swept as a
candidate and not taken: it is not needed for s360 and it weakens the 2026-11-26 false case's rejection at -6 to -4 dB
in band (false codes dropped 0.00-0.57 against 0.13-1.00, synthetic bands, 60 trials a point).
