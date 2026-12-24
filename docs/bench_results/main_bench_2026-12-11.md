# `main` on the bench: strong and deep both ways (2026-12-11 morning, `RF-bench`)

**Owner:** "It's ok, run the bench" (2026-12-09); the rigs powered on at the bench 06:48 after the remote power-on
failed (both rigs' CAT silent, the FTX-1F's USB absent, as 2026-12-10 14:53). **Driver and data:**
`~/fractor-bench-data/2026-12-11_main` (`m.zsh`, its header the registration, written 06:45 before any key-down, with
dated amendments; `leg2.sh`, `score.py`, `tone_snr4k.py` from the morning's `2026-12-11_bench`). Tree on both stations
`main` `2a9eabca` (option C merged; `0dfeeecf` at registration, moved before any key-down), 0 dirty, read back before
each session. 28.580 MHz into dummy loads; the FTX-1F on external power (12.11 V throughout); the bench-b's display
held awake (`caffeinate -dimsu`, 2af). Both station machines idle (load 2-5) apart from the stations.

Purpose: `main` had not flown as a whole since the 2026-12-05 night (`c554a33e`): 2ad, D2, the drive-model merge, the
night branches, 2ae, the config refusals and option C were unflown together.

## Results

| session | init | level IC->FTX / FTX->IC (dB@4k, tone) | bytes | result | key-downs / retx | data rungs | longest overlap |
|---|---|---|---|---|---|---|---|
| s460 | IC | +15.5 / +14.7 | 20480 | bit-exact, 101 s | 5 / 0 | 10, 11, 13 | 0.02 s |
| s461 | FTX | +15.5 / +14.7 | 20480 | bit-exact, 102 s | 4 / 0 | 2 | 0.00 s |
| s462 | IC | -11.4 / -16.2 | 6144 | bit-exact, 1074 s | 12 / 2 | 14, 7, 6 | 0.00 s |
| s463 | FTX | -11.4 / -16.2 | 6144 | initiator done in 968 s, every block acknowledged; bit-exactness unread (driver) | 14 / 2 | 14 | 0.00 s |
| s464 | FTX | -10.5 / -15.7 | 6144 | bit-exact, 854 s | 13 / 1 | 14 | 0.00 s |

- **S1-S3 and D1-D3 hold** on every session read: delivered bit-exact within the cap, 0 tracebacks, PTT 0 on both rigs
  after each, no key-down overlap past 0.02 s; 0 capture or output xruns, 0 false detected-ACK drops.
- **s460 flew rung 11**, a Doppler-gated rung, so the station measured a Doppler on air.
- **Levels.** setS10 read about 5 dB lower than on 2026-12-05 (+19.8 / +21.0), as the morning's tone check read. The
  2026-12-05 deep settings (setE) read -12.6 / about -20 dB@4k, so D was re-levelled by drive only (FTX 0.05 -> 0.15,
  IC 0.004 -> 0.008, ATT unchanged) to the 2026-12-05 deep point before any deep key-down (amendment in `m.zsh`).
  `tone_snr4k.py` read the -20 dB FTX tone as nan: its time finder misses a tone below the noise, and its 1400-1600 Hz
  peak search locks the IC-7300's 1472 Hz receiver spur; the reading was taken at 1512 Hz with the spur excluded.
- **s463, a driver defect.** The responder heard the DISCONNECT (-16.8 dB), acknowledged it and lingered by design (four
  windows and the closing ID, 183-200 s on s411, s413 and s462). Its first linger window ran to `overflow` (111 s), so
  `leg2.sh`'s ~120 s responder wait sent SIGTERM before the responder printed what it received. The wait was made a
  parameter and s464 re-flew s463 once as registered, with the wait at 140 polls: the responder closed itself.
- **The responder's slot check reads EXCEEDS** on s460-s462 (worst span 1.16-1.81 s against 0.99-1.09 s). It is an
  end-of-session advisory print; 6 of 13 responders printed it on 2026-12-10 too, none on 2026-12-05. No overlap
  followed from it here.

## A 2t lead: the Mac mini's capture drops blocks under its own deep decodes

The capture ADC-gap counters (2t's instrument, 2026-12-06) fired only on the Mac mini (the IC-7300), and mostly in
windows where its station spent 16-43 CPU-seconds decoding:

| capture | windows with gaps / all | gaps per gap window | rx_cpu_s of those windows |
|---|---|---|---|
| s462 initiator (mini) | 10 / 12 | 1-8, the longest 92 ms | 4-41 s; seven of the eight windows at 16-41 s carry 4-8 |
| s463 responder (mini) | 6 / 16 | 1-4, the longest 46 ms | 32-43 s on four of six |
| s464 responder (mini) | 3 / 16 | 1-2, the longest 31 ms | 28, 33 and 12 s |
| s462 responder, s463/s464 initiator (bench-b) | 0 / 43 | - | up to 18 s |

On the 2026-12-10 AGC bench (mostly strong) the same counters read 0-6 gaps a session. This is a hypothesis, not a
cause: the gaps coincide with the station's heavy decode windows on one machine, and 2t's s334 loss was a 1024-sample
block missing from the same rig's capture mid rung-14 frame. Every session here delivered.

Rigs powered off at 08:08 (PTT 0, then `set_powerstat 0` on both; neither answers a CAT read).
