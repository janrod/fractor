# 2t's C3: the capture ring decides as `main` (2026-12-12 morning)

Evidence class: `stack-sim` (lockstep, phase C's 33 cell-seeds, the Mac mini alone). The capture ring is BACKLOG 2t
([PRD](../reference/prd_capture_ring_2026-12-12.md) §5 C3: decision-identical to `main` on every cell). Registered
before each run in `~/fractor-bench-data/2026-12-12_2t/c3_registration.txt` (C3 at 06:58, C3' as an amendment at 07:51).

## C3: one pair of 33 differed

`main` `758dd3fd` against `build/2t-capture-ring` `487e8c93`, the harness B's (it serves the callback stream `main`
opens beside the blocking stream 2t opens). 32 pairs identical; MPM 10 seed 2 differed at key-down 9: the responder's
DISCONNECT keyed at 61.74 s on 2t against 59.52 s on `main`, the same 140 824 samples, delivery identical. So C3
fired by its letter, and the registration required a trace before a verdict.

The trace: the initiator's own disconnect, the end of its linger, is timed by the wall clock and lockstep does not
sequence it. It landed one 10 ms block apart (43.63 s on `main`, 43.64 s on 2t). `stacksim/medium.py` drew every
unkeyed receiver's noise from one shared generator in station order, so the initiator's departure one block later
gave the responder's last window one more block of the shared stream: different noise for the rest of the run. In
2t's arm the responder's last window found a third crawl detection in that noise, its ceiling ran 2.22 s longer, and
the DISCONNECT keyed 2.22 s later. Neither the receiver nor the capture ring decided differently on equal input. The
same departure race shows between two pre-2t trees (A13's L5 arms, [record](a13_l5_2026-12-12.md)).

The fix is the harness's: each receiving station draws its own noise stream every block, seeded by the medium's seed
and the station's name, so no other station's presence, departure or key-down moves it
(`fix/medium-noise-per-station` `d1524875`, a test pins it; blast radius 307 passed). Every lockstep run's noise
changes with it, so absolute goodputs before and after it do not compare; pairs run on the same harness do.

## C3': 33 of 33 identical under the fixed harness

`main` + the fix (`d1524875`) against 2t + the fix (`d969890a`), the harness B's, 07:56–08:08.

| cells | pairs | result |
|---|---|---|
| WGN 20, 10, 0, −2 | 12 | identical |
| MPG 15, 10, 5 | 9 | identical |
| MPM 15, 10 | 6 | identical |
| MPP 15, 10 | 6 | identical |

Every pair identical, none void (`lockstep_diff` exit 0). C3 holds on the fixed harness: where nothing stalls, the
capture ring changes no decision. C4 (the bench, one strong and one deep session each way with the watchdog) remains,
and waits on the bench path that went dark at about 05:40 ([record](watchdog_lock_width_bench_2026-12-12.md)).

Raw: the mini's `~/fractor-bench-data/2026-12-12_c3/` (C3) and `~/fractor-bench-data/2026-12-12_c3p/` (C3').
