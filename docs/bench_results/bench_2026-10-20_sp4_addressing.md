# Bench 2026-10-20: SP-4 delivers rung 27 at the linear drive; the addressed CONNECT holds on the radios (2026-10-20)

Dated record; not edited after the fact. Evidence class `RF-bench`. IC-7300 on the laptop, FTX-1F and the AirSpy on the
bench-b, both into close dummy loads, 28.580 MHz PKTUSB, both `--doppler 0.05`, the 20 000-byte message. Main at
c679cdb on both machines. The two-way tone check passed first (IC-7300 → FTX-1F 43.0 dB presence, FTX-1F → IC-7300
38.4 dB). Logs `~/fractor-bench-data/2026-10-20_bench/s171`…`s173` (the responders' under `resp/`).

## Session 171: SP-4 on the bench

The IC-7300 initiator at RFPOWER 0.086 (~9 W), `--calibrate-drive --drive-rule r3`; the FTX-1F responder at 5 W,
`--calibrate-drive` (R1), so both directions advertise bit 6. This repeats session 141's set-up
([`r3_ic7300_power_2026-10-19.md`](r3_ic7300_power_2026-10-19.md)), where R3 left the IC-7300 uncapped.

* **The IC-7300's ramp:** ALC 0.0 / 0.0 / 0.033 / 0.258 at drives 0.020 / 0.030 / 0.045 / 0.066, largest step 0.22 <
  `JUMP` 0.35, so R3 reads it as gradual and uncapped. SP-4 then capped the coherent rungs at R1's linear pick,
  **0.045** ("capped at the linear drive for 64-QAM, SP-4"). The FTX-1F's R1 ramp kept 0.220 (ALC left its floor at
  0.320).
* **Rung 27 at the capped drive:** three bursts (9, 9, 6 frames) at 6750 bps, every frame decoded by the FTX-1F at
  +24.8 / +24.9 / +25.1 dB, none combined. Its decode of a nine-frame burst took 1.77 s on the M1 Pro.
* **The reply after a rung-27 burst was heard every time** (KEEPALIVE +22.8 / detected ACK / KEEPALIVE +23.0 dB). On
  2026-10-19 the IC-7300 missed it after all three bursts at R3's uncapped drive.
* **Delivered 20 000 / 20 000 bytes bit-exact**, 6 initiator key-downs, 0 retransmits.

**A start-up collision, not a decoder fault.** The first CONNECT went unanswered, and the IC-7300 listened out its
98.5 s recovery window before calling again. Merging the two stations' clocks: the IC-7300 keyed that CONNECT at
29.8 s while the FTX-1F was still running its calibration ramp, which ended at 37.3 s. The FTX-1F ramps 8 drive steps
against the IC-7300's 4, so it finished later although it started 9 s earlier. The IC-7300's dumped window holds two
of the FTX-1F's ramp tones and nothing else, and it replays as no frame offline, as it should. Listen-before-talk was on
(the default) and did not hold the CONNECT back. The initiator checks it at `start()`, before any audio has reached
the busy detector, and an un-warmed detector reports clear by design. A `--serve` responder calibrates once at
start-up, long before a caller, so this needs two stations started within seconds of each other, as this bench
script does. It is evidence for P-drive's open condition that the ramp listen before keying.

## Sessions 172 and 173: the addressed CONNECT and the deep-turn flags, two-way

Both stations `--addressed-connect --expected-end-decode --reply-sized-search`, default drive, IC-7300 ~4 W, FTX-1F
5 W, no calibration.

| session | initiator's `--target` | result |
|---|---|---|
| 172 | JA1CALL (the responder) | 20 000 B bit-exact; 12 key-downs each end, 0 retransmits; first CONNECT answered at +22.2 dB |
| 173 | JA1ZZZ (nobody here) | the FTX-1F decoded all three CONNECTs at +25.4 dB and keyed **0** times; the IC-7300 stopped by SIGTERM at 240 s, PTT read 0 on both rigs |

The deep-turn flags cost nothing on a strong path. A DATA window there decodes at the burst's end anyway. The FTX-1F
answered with the detected ACK 6 times, and the IC-7300 heard all 6 with `--reply-sized-search` on: a prompt
reply leaves the window at its 3 s floor. Their fading and two-way-at-depth legs need a weaker path than these dummies
give. (The FTX-1F's one dumped decode miss in 171 is its linger window after the final ACK, which should be empty.)
