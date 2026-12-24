# 2ac flown, and a coreaudiod restart under a session (2026-12-04 morning, `RF-bench`)

**Owner, 2026-12-04:** "Ok, go" (DECISIONS 2026-12-04): merge 2ac, then the coreaudiod restart check (BACKLOG 2ab) and
the deep re-fly that re-registers DS3 against `main` + 2ac. **Driver and data:** `~/fractor-bench-data/2026-12-04_dack`
(`d4.zsh`, its header the registration, written 05:15 before any key-down; `probe_ca.py`; `ds3p.py`). Tree on both
stations `1b6c7f10` (`main`: Yr v10 + 2ac `73665751`), 0 dirty. 28.580 MHz into dummy loads; IC-7300 on the Mac mini,
FTX-1F on the bench-b. Rigs powered off at 07:29 (PTT 0 on both).

## Block CA: coreaudiod restarted under a session (BACKLOG 2ab)

s381, the IC-7300 initiating, 20480 B at the strong level. The owner's root command restarted `coreaudiod` on the mini
about 40 s after the initiator started; the daemon respawned at 05:37:26.8.

- **CA1 fired.** The initiator's capture went dead, and its one reopen (the 2026-12-03 fix) failed:
  `PortAudioError('Error opening InputStream: Internal PortAudio error', -9986)`, then `CaptureStalled`, the session
  ended with no key-down. CA2 (bit-exact) fired with it. H holds: PTT 0 on both rigs.
- **The probe** (`probe_ca.py`, nothing keyed, the codec input held open in the mini's tmux, a second restart at
  ~05:52): **A**, the station's reopen on the same index, failed the same way (-9986); **B**, PortAudio re-initialised
  (`sd._terminate(); sd._initialize()`) and the device looked up again by name, found no device on its first try and
  opened the codec (index 4) on its second, about 10 s after the stall. Whether audio flowed after B's open is not
  recorded: the probe printed nothing after the open and was stopped later.
- **What it shows:** the 2026-12-03 reopen covers a stall that leaves the daemon up, not a daemon restart; PortAudio's
  device state is per process and goes stale. The fix's direction: on a failed reopen, re-initialise PortAudio, look
  the card up by name and retry for a bounded time, zero-filling as now; whether B's stream is live is the first thing
  to measure (off the radios). A restart also re-enumerates Continuity devices: the owner's iPhone offered itself as a
  microphone.

## Block K: the detected ACK on robust routes with the offset removed (2ac)

Level set 06:00 by tone (IC 0.008 / FTX 0.10, ATT 20 / 12): tones -13.6 / -15.3 dB@4k (IC->FTX / FTX->IC). Aimed at -17
to -19 in session; the sessions read 2-4 dB above that. 6144 B, every window dumped. s385 was not flown and s384's cap
cut to 1800 s, for the owner's 07:50 wrap (the driver stopped at 06:43 between sessions, s383 running on).

| session | init | IC->FTX / FTX->IC median (dB@4k) | result | key-downs | retx | data rungs | dACKs keyed / heard | max overlap |
|---|---|---|---|---|---|---|---|---|
| s382 | IC | -13.7 / -15.5 | bit-exact, 1372 s | 20 | 2 | 5, 14 | 10 / 10 | 0.00 s |
| s383 | FTX | -13.7 / -15.0 | bit-exact, 981 s | 14 | 3 | 14 | 4 / 4 | 0.00 s |
| s384 | IC | -13.8 / -15.5 | bit-exact, 1072 s | 18 | 1 | 5, 14 | 10 / 9 | 0.00 s |

Every detected ACK was the 24576-chip code (12.7 s). 0 capture or output xruns, 0 false-ACK band drops, 0 tracebacks;
S1, X2 and B3 hold on every session; PTT 0 after each.

**DS3' fired by its letter:** 23 of 24 heard, the expected 23.97, the 90% interval [24, 24] (`ds3p.py`). The arrivals
(-20.4 to -22.2 dB@4k) sit where `arq.dack_curve` reads 1.0 on AWGN, so one miss fires it; that row's 40 of 40 cannot
tell P = 1 from about 0.95, so the bar was finer than its instrument. s384's miss is untraced. The block also does not
reach s366's condition (robust -17 to -19, arrivals -23.6 to -25.6): 0 of 7 there, offset unremoved, against 23 of 24
here, 2-4 dB stronger and offset removed, separates neither cause. 2ac's on-air case at -18 dB stays unflown.
