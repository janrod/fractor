# Bench 2026-12-12 morning: the 2t watchdog, a session under a screen lock, B1's width through the PA (`RF-bench`)

Dated record; not edited after the fact. Evidence class `RF-bench` (2t's C1 `sound-card`): the IC-7300 (Mac mini) and the FTX-1F (bench-b)
into dummy loads at 28.580 MHz, coupled by leakage; the AirSpy HF+ beside the FTX-1F. Tree on both stations `main`
`6e9e0d92`, read back before each session. Registration, amendments and logs:
`~/fractor-bench-data/2026-12-12_bench/` (`b.zsh` holds the registration written 01:02 JST and every amendment with
its time; `blockW.log`, `blockB.log`, `em_rows.txt`).

## What ran

| block | what | result | read |
|---|---|---|---|
| T | setE (IC 0.8 W ATT 20, FTX 1.5 W ATT 12), keyed tone both ways, 05:33 | IC->FTX −13.2, FTX->IC −13.1 dB@4k | valid |
| W | s480 IC initiates, s481 FTX initiates, 6 kB, both stations under the GIL watchdog | 0 of 6144 B each; 0 tracebacks, PTT 0, overlap 0.00 s | W0 holds, W1 a trace (below), W2 fires on delivery only |
| T | tone b (06:17, 06:20, 06:35) | IC->FTX not found three times; FTX->IC −16.2, −17.8, then not found | the path went dark |
| E | B1 (slot 9) against rung 12 through the FTX-1F's PA at drive 0.150, 5 W and 10 W, read on the AirSpy | B1 2620 / 2630 Hz at −26 dB; rung 12 2620-2630 Hz | holds (FTX-1F half) |
| B | s482, the bench-b's screen locked under its responder (after Block E) | 19.5 min locked, the responder alive throughout, no err-35; 0 B (dark path), PTT 0 | B1 no verdict |

## Block W: who holds the capture

The watchdog (a 2 ms sleeper in the station process that logs every thread's stack when it gets the GIL back more than
8 ms late) logged on all four stations (W0). The Mac mini's capture gapped in 9 windows over the two sessions (s480's
initiator 7 of 10 windows, s481's responder 2 of 5); the bench-b in none of 13.

| session, end | gap window | gaps, largest | largest hold in it | the main thread at that hold |
|---|---|---|---|---|
| s480 mini | n=3 | 1, 18.2 ms | 21.9 ms | `crawl_burst_detector._score_group` |
| s480 mini | n=5 | 2, 47.2 ms | 51.5 ms | `streaming._window` (the copy under the window lock) |
| s480 mini | n=6 | 4, 65.8 ms | 70.4 ms | `streaming._window`; the capture callback blocked at `streaming.py:714` |
| s480 mini | n=7 | 2, 77.3 ms | 85.6 ms | `otalink._detect` |
| s480 mini | n=8 | 3, 75.7 ms | 82.1 ms | `streaming._window` |
| s480 mini | n=9 | 2, 70.0 ms | 76.4 ms | `streaming._window`; the callback blocked at `streaming.py:714` |
| s480 mini | n=10 | 7, 68.6 ms | 75 ms | `streaming._window` |
| s481 mini | n=0 | 2, 19.9 ms | 24.3 ms | `streaming._window` |
| s481 mini | n=0 (second) | 1, 12.6 ms | 65.1 ms | `streaming.advance` |

Every gap window holds a hold no shorter than its largest gap less 11 ms (W1's rule), so each names a GIL holder: the
main thread every time, 7 of 9 inside `radio/streaming.py` under the capture's window lock and 2 in pure compute.
Each hold runs a few ms past its gap, as the probe's ([record](capture_gil_2t_2026-12-12.md)) did. This is what the
capture ring ([PRD](../reference/prd_capture_ring_2026-12-12.md)) removes; its GO was conditional on this reading.

Untraced: the bench-b's duplex station logged holds to 43 ms and no gap in 13 windows, where the probe's duplex
stream on the IC-7300's codec dropped at 19 ms holds.

W2 fires on delivery only: both sessions capped or gave up at 0 B. The 05:50 note (before s480's end was read) records
why it is read as the path: s480 connected on rung 6 alone, its frames heard at −23.7 / −17.4 dB@4k against the
tone's −13.2 / −13.1. Neither session left a traceback, a keyed rig or an overlap.

## The path went dark

From about 05:40 the FTX-1F stopped hearing the IC-7300: s480's responder decoded the first CONNECT and nothing after,
and three tone checks found no IC-7300 tone. The IC-7300 radiated: the AirSpy beside the FTX-1F read its carrier 57 dB
above the floor at +1492 Hz (06:23, 0.8 W). The FTX-1F's settings read as set (PKTUSB 28.580, ATT 12, IPO; squelch
0.22, which the driver never sets), its audio carried the receiver's passband shape (44 dB in-band over 5-9 kHz) and
its in-band noise held at −10.5 dB in every capture from 05:41 to 06:21. The reverse leg fell too (−13.1 to −17.8 dB,
then not found). The owner checked the cabling: nothing touched in two hours. So the coupling between the dummy loads
weakened with no setting or cable changed, as the path swung 6-8 dB on 2026-12-05
([record](dack_ds3ppp_survey_2026-12-05.md)), here further; the cause is not found.

## Block E: B1's −26 dB width through the PA

PRD [§7.3](../reference/prd_fast_fading_top_rung_2026-12-09.md) item 3: B1's width through the PA at R3's drive within
20 Hz of rung 12's, on both rigs. The FTX-1F half, at its station's calibrated drive 0.150 (the ramp chose it on s480, s481 and s482), the
tree B1 Step C's `b1-stepc` `8d91209b`, each frame made with the arm's environment (`FRACTOR_FFT_ARM=b1`,
`FRACTOR_FFT_SLOT=9`, the 2026-12-09 rows); A13's `em_make.py` and `em_measure.py` (A1's widths and validity).

| power | rung 12 | B1 (slot 9) | rung 12 | margin |
|---|---|---|---|---|
| 5 W | 2620 Hz | 2620 Hz | 2630 Hz | 48.6-49.3 dB |
| 10 W | 2630 Hz | 2630 Hz | 2620 Hz | 48.8-49.1 dB |

Every block valid, US and JA pass. B1 sits inside rung 12's own spread at both powers, so item 3 holds for the
FTX-1F. The IC-7300's half needs the AirSpy moved (the owner's). The AirSpy's ADC peak read the same at 5 and 10 W
(0.008-0.009): at drive 0.150 the FTX-1F's output sits under both power settings.

A first 5 W B1 block (06:38) is void: it was made without the arm's environment, so slot 9 was the old rung 9 (one
18.2 s frame, 910 Hz at −26 dB); the 06:43 amendment re-keyed the triple in full.

## Block B: a session under a screen lock (2af B1)

[PRD](../reference/prd_output_stall_2026-12-11.md) §4 B1, as registered: the responder exits 5 within 15 s of an AUHAL
err-35 line with PTT 0 on both rigs; a hang past 60 s fires; no err-35 by the session's end is no verdict. s482: the IC-7300
initiates, the FTX-1F (bench-b) responds, 6 kB, run after Block E (06:36 amendment). The station's own
`caffeinate -d -i` kept the bench-b awake; `pmset displaysleepnow` at 06:53:41, 90 s after the responder started,
locked the screen at once, and all 38 readings to 07:13:13 read locked.

Under the lock the responder ran 19.5 min: it logged 32 receive windows, the longest quiet stretch between two entries
150 s (an idle window's length), no err-35, no stall line, no traceback. The initiator gave up after 4 CONNECTs on the
dark path (499 s); the driver ended the responder with SIGTERM at about 07:13, and it exited. PTT 0 on both rigs; 0 of
6144 B, overlap 0.00 s.

**B1: no verdict.** The lock did not break the stream, as on R0 ([record](r0_output_stall_2026-12-11.md)) and unlike
s450 ([record](bench_a6_2af_2026-12-11.md)). The dark path kept the responder from keying, so its playback (where s450
broke, mid key-down) never ran under the lock.

## Rigs

Off at 07:21 (PTT 0, then `set_powerstat 0` on both; the FTX-1F's USB gone, the IC-7300 silent on CAT), after 2t's
C1 ran on both codecs with the rigs on and unkeyed (below). The bench-b's keep-awake stopped.

## 2t C1: the capture ring on both bench codecs (`sound-card`)

[PRD](../reference/prd_capture_ring_2026-12-12.md) §5 C1, its reading registered at 06:54 before any codec run
(`~/fractor-bench-data/2026-12-12_2t/c1_registration.txt`, `c1.py`): the built capture (`build/2t-capture-ring`
`50f0ac4a`; its capture code unchanged in `487e8c93`) against the callback form, 60 s an arm, the main thread holding
the GIL in `sorted()` every 0.2 s; no station running, no PTT, no CAT. A hold loses audio when its deficit (samples
short of the wall clock) exceeds the same codec's no-hold baseline by more than 480, or on any overflow flag. 07:15-07:21.

| codec | arm | hold median / max | received | deficit | overflows |
|---|---|---|---|---|---|
| IC-7300 (Mac mini) | built, no hold | 0.004 / 0.012 s | 0.9990 | 2752 | 0 |
| | built | 0.143 / 0.160 s | 0.9993 | 1987 | 0 |
| | built | 0.538 / 0.614 s | 0.9999 | 328 | 0 |
| | callback | 0.142 / 0.159 s | 0.7457 | 733 299 | 0 |
| | callback | 0.539 / 0.574 s | 0.3411 | 1 898 694 | 0 |
| FTX-1F (bench-b) | built, no hold | 0.003 / 0.011 s | 0.9986 | 3955 | 0 |
| | built | 0.128 / 0.138 s | 0.9992 | 2341 | 0 |
| | built | 0.533 / 0.543 s | 0.9995 | 1586 | 0 |
| | callback | 0.125 / 0.134 s | 0.9519 | 138 818 | 0 |
| | callback | 0.533 / 0.547 s | 0.3452 | 1 887 885 | 0 |

**C1 holds** on both codecs: every built arm sits at or under its baseline (the ring reports 1.454 s, longer than any
hold) with no overflow. The callback form on the same codecs lost 25% and 66% on the IC-7300's, 5% and 65% on the
FTX-1F's, and never raised its overflow flag. Why the FTX-1F's codec lost a fifth as much at 0.1 s holds is not traced.

## What is next

C4, the capture ring on the bench, needs the path back: a tone check first, both legs found, before any session.
B1 of 2af wants a session that keys under the lock (its playback is where s450 broke), so it also waits for the path.
B1's width through the IC-7300 needs the AirSpy at the IC-7300 (the owner's).
