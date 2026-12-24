# The alpha tree on the bench: 6 m strong, 10 m weak, Pat (2026-11-28)

Dated record; not edited after the fact. Evidence class `RF-bench`. Driver `refly.zsh` (its header registers the
falsifiers before any key-down). Owner 2026-11-28: "Run both 50mhz strong and 28mhz weak paths".

**Tree.** `merge/alpha-fixes-1128` @ `ff6e570f`: main `39522c1e` + 4h (`effd9749`) + 4i (`d0ca1198`) + 4j (`98e3604e`),
blast radius 2063 passed on the exact tree; detached on both stations. Unflown before today: the decode worker (4c step
b), the false detected-ACK fix, 4h/4i/4j, a 20 kB strong leg and Pat on the frame-driven receiver.

**Setup.** IC-7300 (Mac mini) and FTX-1F (bench-b) into dummy loads; shipped defaults, no `--doppler`, drive
calibration default-on. The mini's coreaudiod restarted by the owner at 09:15:45 (it ran 142% CPU; 110–128% again
within a minute).

Strong path 50.535 MHz PKTUSB, IC 35 W PRE 1, FTX 5 W PRE 10. Tone check 09:16–09:17 at IC 10 W: IC→FTX presence
25.2 dB (+18.3 dB@4k), FTX→IC 34.0 dB (+21.0 dB@4k), PASS both ways.

| session | initiator | payload | delivered | span | bursts | retransmits |
|---|---|---|---|---|---|---|
| s307 | IC-7300 | 20000 B text | bit-exact | 73 s | 1 × 6 frames, rung 12 | 0 |
| s308 | FTX-1F | 20000 B text | bit-exact | 84 s | 1 × 6 frames, rung 12 | 0 |
| s311 | IC-7300 | 20000 B random | bit-exact | 146 s | 9/9/9/9/7 frames, rung 12 | 0 |
| s312 | FTX-1F | 20000 B random | bit-exact | 158 s | 9/9/9/9/7 frames, rung 12 | 0 |

The text payload compresses into one burst, so s311–s312 (incompressible, registered 09:25 before they keyed) carry
the turn layer. Every session connected on its first CONNECT, 5.0–5.2 s from it to the first DATA (41.6 s from the
initiator's start, the drive-calibration ramp included).

Pat P2P (JA1CALL on the FTX-1F dials N1CALL on the IC-7300, `fractor_tnc.py`, stream sessions): connected 09:33:31,
PAT EXIT 0 after 191 s (11-21: 402 s), the 5087 B message body in N1CALL's inbox byte-identical to JA1CALL's sent copy.

Weak path 28.580 MHz PKTUSB, IC RFPOWER 0.008 ATT 20 PRE 0, FTX 0.11 ATT 12 PRE 0. Tones 09:37–09:39: IC→FTX
−7.2, FTX→IC −9.2 dB@4k (11-24 −9.4 / −12.2, inside the 3 dB rule at its edge for FTX→IC; 11-25's B5 leg −7.0 / −9.3).


| session | initiator | payload | delivered | span | bursts (initiator) | retransmits |
|---|---|---|---|---|---|---|
| s309 | IC-7300 | 3072 B text | bit-exact | 312 s | CONNECT rung 3 then 7; DATA 1/1/3/2 on rung 7 | 1 (initiator) |
| s310 | FTX-1F | 3072 B text | bit-exact | 292 s | CONNECT rung 3 then 7; DATA 1/3/2 on rung 7 | 0 |

Both stations seeded to a 2.5 s declared turnaround, every window dumped (`FRACTOR_DUMP_ALL_RX=1`), as B5's s305–s306
on the same path (312 / 303 s, [record](b5_bench_2026-11-25.md)).

**The falsifiers, as registered** (`refly.zsh`'s header, before any key-down; S2 added before it keyed):

| falsifier | verdict |
|---|---|
| D, delivery within the cap; Pat exits 0 with the message in the inbox | **holds**: 6 of 6 sessions bit-exact (4 × 20 kB, 2 × 3 kB), Pat byte-identical |
| F1, decode lag per family (median ≤ 1.0 s, p95 ≤ 2.0 s) | **holds**: coherent n 30, median 0.00 s, p95 0.09 s, max 0.36 s; robust n 16, p95 0.34 s, max 0.39 s |
| F4, own-audio windows; key-down overlap > 1 s | **holds**: none; longest overlap 0.02 s |
| H, PTT read-back 0 after every session; no Traceback | **holds**: 12 of 12 read-backs 0; no Traceback in any station or TNC output |

Read beside them, not registered for this run: the first coherent CONNECT connected 4 of 4 on the strong path and 0 of 2
on the weak one (22.5 / 22.9 s to the first DATA, the rung-7 retry), as on every weak leg since 2026-11-24 (BACKLOG 4b).
The strong path's spans are not compared with 11-21's: that was 28.580 MHz at other powers.

What this does not show: a fading or ionospheric path (the dummy loads' coupling is static), rate control under change
(each session held one rung after the opening), and the Pi (both stations are Macs). The rigs were restored at 28.580
MHz (IC 0.0706 PRE 1, FTX 0.5 PRE 10, PTT 0) at 09:58.
