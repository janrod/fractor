# BACKLOG 2u built: D2, D3 and D4 on `build/2u-d4`, and their falsifiers (2026-11-29)

Owner GO 2026-11-29 (`DECISIONS.md`) on `prd_deep_rungs_2026-11-29.md`; the research is
`r14_onair_losses_2026-11-29.md`. Falsifiers R1-R9 were registered in the PRD before any run. The branch, on `main`
`b759fd19`:

| commit | what |
|---|---|
| `0c6f8d60` | stack-sim instrument `--erase-after STATION:K:S`: a station's K-th key-down reaches no receiver from S s in (a lost frame whose preamble was heard) |
| `5ca5bafa` | D4: a robust frame located and missed is answered at its end, not at the ceiling, when it is the commanded rung's own geometry, the rung keys one block a turn, its detection started within 5 s of the expected reply start, nothing else is scheduled, and its payload is on the air (`SplitBaudLink.payload_presence`, z >= 10) |
| `a5bf829f` | D3: on a commanded miss, the robust data rungs sharing the detection's preamble length are decoded from it at their own ends (`AdaptiveLink.receive(also_rungs=...)`); D4's presence is measured once, on the commanded miss |
| `6147efb6` | D2: a robust frame whose preamble-timed decode and timing retry both fail is re-timed segment by segment (4 s segments, half a symbol each way of the last), CRC-gated |
| `28ecfdc0` | instrument for R7: `run_turn_blocks_f2.py` measures rung 14's 1458-bit block |

## The discriminator D4 needs

D4 must not end a window on a false detection: the receiver's four tests that pin "a false detection never shortens
the ceiling" fired on a start-time guard alone. `payload_presence` is the z-score of a payload's mean strongest-tone
share against its noise distribution for M tones (H_M / M: 0.127 for 32 tones). On the bench's dumped windows
(`RF-bench` audio): clean rung-14 frames 126 and 138, slipped ones 65, 79 and 81, s333's frame 207 on rung 14's grid,
noise-only spans -1.2 to 1.1. Threshold 10. A shorter geometry's end (a nested correlator's short-control candidate
missed 9 s into a 13 s rung-8 frame in the test) is excluded by requiring the commanded geometry, and trains by
requiring one block a turn.

## Verdicts

| id | for | reading | verdict |
|---|---|---|---|
| R1 | D2 | s334's three slipped whole frames replayed offline with each window's own link: windows 3 and 8 decode (-13.7, -12.4 dB@4k), window 14 does not | holds (2 of 3) |
| R2 | D2, D3, D4 | every dumped window of the day's bench through `scripts/fd_replay.py` on `main` and on the branch: 147 of 176 replay on both (29, in s321, s322 and s329, pair with no `rx` record on either tree); `main`'s replay equals the live receiver on all 147; the branch loses no frame and gains 4 (s333 windows 6, 7 by D3; s334 windows 3, 8 by D2), and resolves 6 windows earlier (those four at 44-102 s against 89-146 s, and s333's caller windows 3 and 4 at 45 s against 53.5 s by D4) | holds |
| R3 | D2 | rungs 7 and 14 through the crawl-surface harness (adaptive, 100 blocks a point, more at the waterfall), static and `moderate`, base `0c6f8d60` against `6147efb6`: rung 7 -13.56 / -11.21, rung 14 -16.56 / -14.41 dB@4k on both trees (a partial read at 20:36 had rung 7 `moderate` 0.32 dB deeper; the full run does not) | holds (every shift 0.00) |
| R4 | D2, D3 | receive CPU over phase C (lockstep, Mac mini) | holds on phase C: 33 pairs, every ratio 1.000; the deep cells' CPU is read with R9 |
| R5 | D3 | s333's windows 6 and 7 through the live receiver | holds: both rung-14 frames decode, at 77.5 and 101.6 s (frame ends about 78 and 102) |
| R6 | D3 | protosim cannot see a receiver change (its link is statistical), so phase C is the measure: the full branch against `main` + the instrument, 33 pairs lockstep | holds: 33 of 33 decision-identical, 66 of 66 bit-exact |
| R9 | D4 | phase C with D4 alone and with the full branch: 33 of 33 decision-identical each, all bit-exact; stack-sim lockstep, the initiator's 4th key-down erased from 12 s, -12.5/-13 dB, seeds 1-4: no overlap on either arm, all 16 bit-exact, the branch 19.5-19.8 bps against 19.0-19.2 (one cell 40.7 on both); in real time: below | phase C and lockstep hold; real time pending |

**Correction (22:30): every real-time run on the Mac mini is void** (the medium reported 10-223 late blocks a run with
three sessions at once; `summary.json` `valid` False, `void_reasons` late_blocks), including the branch-against-base
comparison below and the mini's half of the wide sweep; my overlap scorer had read the late-block count from an event the
medium does not log, so it printed 0. The bench-b's real-time runs are valid (0 late blocks). The figures below that
came from the Mac mini are struck from every comparison; its cells re-run on the bench-b.

**Real time is where the lock lives.** Lockstep stack-sim charges a decode no medium time, so the few seconds the
deep path's ceiling reply misses the caller's window by never appear. In real time (bench-b, the base `0c6f8d60`,
the same erased-frame cells), the stations keyed into each other for 23.2 and 1.8 s (-12.5 dB seed 1), 18.0 s (seed 2)
and 29.1 s (-13 dB seed 1), at 10.1 and 11.1 bps, the third undelivered at its 2400 s cap. Each overlap is D4's
mechanism (a rung-4 DATA frame missed, the responder's reply at its ceiling 52.8 s after the caller's key-up, the
caller's window closing 1.3 s into it). The branch on the same three cells in real time (Mac mini): -12.5 dB seed 1
delivered bit-exact at 40.4 bps in 19 key-downs, no overlap; the other two and the base on the same machine are
running.

## D5: rung 14's 1458-bit block (`build/2u-d5`, `c2aa6d06`, on this branch)

| id | reading | verdict |
|---|---|---|
| R7 | `run_turn_blocks_f2.py --rungs 14` (`passband-sim`, the station receiver, 256 paired seeds a point): the 1458-bit block's FER 0.10 crossing against the 972-bit frame's, static -17.43 / -17.46, good -13.80 / -13.79, moderate -15.58 / -15.53, poor -15.46 / -15.52, flutter -13.53 / -13.91 dB@4k; bytes per turn-second 2.19 -> 2.55 | holds (largest shift +0.38 dB, flutter) |
| R8 | protosim static, 3000 B of text, 16 seeds, D5 against `main`: -12.5 0.951x, -13.0 1.149x, -13.5 1.015x (15 of 16 delivered), -14.0 1.015x, -14.5 1.185x, -15.0 1.185x | fires (-12.5 under 0.97; -13.5 and -14.0 under 1.08) |

At -13.5 dB over 64 seeds D5 stalls 3 sessions (seeds 8, 41, 48) where `main` delivers 64 of 64 (`sim`). Traced on seed 8:
the responder hears every DATA frame but answers on rung 7 (a 4.5 s short-control KEEPALIVE, then its 25.6 s frame),
below rung 7's floor; the caller misses two answers in a row and gives up at 725.6 s (retries 7 > 6, and 180 s without
progress, `TurnConfig.no_progress_s`). With 66 s turns two misses spend the 180 s; the 972-bit frame's 49 s turns leave
a third try, by which the dead-rung ledger moves the reply rung. So D5 is parked: its bytes-per-turn gain is real but
the give-up budget is in seconds, not turns. A candidate (the owner's: a give-up default): `no_progress_s` at least
three full turns of the keying rung.

Rung 14's priced row is today's crawl-surface row moved by R7's paired shift, not F2's absolute FER: F2's harness reads
absolute floors about 1.1 dB deeper (moderate: 972-bit -15.53 there, -14.43 on the crawl surface), rung 4's lesson
(`v8_flip_2026-11-11.md`). The change sits inside frame v9 as a pre-release redefinition; `PROTOCOL.md` §4.2's rule (a
redefined index needs a new frame version) is flagged for the owner.

## The wider real-time sweep (owner 2026-11-29: "widen real time first"), in progress

Eight new cells (-12.5 dB seeds 3-6, -13 dB seeds 2-5), both arms on each, split across the bench-b and the Mac mini,
the same erased frame, real time. A mechanism both arms share, traced on -13 dB seed 4 (base and branch overlapped at
696.6 / 696.9 s for 22.6 / 22.0 s): the caller heard the responder's KEEPALIVE on rung 4 and, by the S2 mirror, keyed
its DATA on rung 4, below rung 4's -12.2 dB floor at -13 dB; the responder's detector located nothing (only the
expected decode at the commanded rung-14 end ran), so D4 cannot answer, and its ceiling reply came 2 s before the
caller's window closed. The mirror moving a station onto a rung below its floor is rate control's (WS-C), not D2-D4's.

**2026-11-30 05:45: three bench-b runs void, re-run two at a time.** The bench-b stopped answering ssh from about
22:15 to 05:40. The three cells then running (base -13 dB seed 2, the branch's -13 dB seed 2 and -12.5 dB seed 4) show
the medium's clock advancing 554 s across 28,175 s of wall time (t 564 to 1118), about 800 late-block events each; they
are void and set aside in `2u_rtwide/void_hang_2026-11-30/`. The machine was not asleep (a `caffeinate` assertion
held); the cause is unknown. The three runs that finished before it are valid (0 late blocks). The thirteen remaining
runs go two at a time, each cell's base and branch together, with the medium's clock and late-block count read every
minute.

**The first set, read 2026-11-30 07:36** (bench-b, real time, every run valid: 0 late blocks, 0 underruns; one frame
erased, the initiator's 4th key-down from 12 s; 3000 B; cap 2400 s). Goodput to delivery, bps, and key-down overlaps
past 0.5 s:

| cell | base `0c6f8d60` | D2-D4 `6147efb6` |
|---|---|---|
| -12.5 dB s3 | 13.8, overlaps 18.1 and 18.2 s | 30.6, none |
| -12.5 dB s4 | 11.0, overlap 29.3 s | 16.2, overlaps 30.1 and 13.4 s |
| -13 dB s2 | undelivered at the cap, overlaps 18.2, 8.1 and 2.3 s | 14.5, none |
| -13 dB s3 | 13.4, none | undelivered at the cap, overlap 28.9 s |

R9's real-time clause as written fires on the branch (overlaps past 1 s on two cells; one session undelivered where the
base delivered). Each branch overlap traced has one mechanism, and it is the one behind every base overlap traced too
(here and on -13 dB seed 4): the responder keys a full-report KEEPALIVE on rung 4, the caller decodes it (-12.7 dB on
s4) and its next DATA goes on rung 4, 0.3-0.8 dB below rung 4's -12.2 dB floor; the responder locates few of those
frames, so D4 cannot answer and the responder replies at its silent ceiling, onto the caller's re-key. On -13 dB s3 the
caller then keyed ten rung-4 turns while the responder's rung-6 replies (its command back to rung 14) went unheard, and
the session ran out of time. The logs do not record whether the caller's rung came from the S2 mirror (whose
`_peer_obeyed` guard should exclude a rung its own report commanded) or from a command; a replay of the dumped windows
would say. Either way a station keys a rung below its floor at -12.5 to -13 dB: rate control's (WS-C), the main cause of
the deep path's collisions on both arms, and (b)'s residual case.

**The whole sweep, read 2026-11-30 13:40** (bench-b, real time, all 22 runs valid: 0 late blocks and 0 underruns,
and the minute log of the medium's clock shows no stall). Goodput to delivery, bps, and key-down overlaps past 0.5 s.
The first set's four rows are above; the base's seeds 1-2 at -12.5 and seed 1 at -13 are `d4_repro_rt`:

| cell | base `0c6f8d60` | D2-D4 `6147efb6` |
|---|---|---|
| -12.5 dB s1 | 10.1, overlaps 23.2 and 1.8 s | 16.2, none |
| -12.5 dB s2 | 11.1, overlap 18.0 s | 13.3, none |
| -12.5 dB s3 | 13.8, overlaps 18.1 and 18.2 s | 30.6, none |
| -12.5 dB s4 | 11.0, overlap 29.3 s | 16.2, overlaps 30.1 and 13.4 s |
| -12.5 dB s5 | 12.0, none | 13.7, none |
| -12.5 dB s6 | 10.3, overlaps 18.1 and 3.4 s | 10.8, overlaps 28.9 and 13.3 s |
| -13 dB s1 | undelivered, overlap 29.1 s | undelivered, overlaps 22.2, 13.4, 8.6, 23.8 and 11.3 s |
| -13 dB s2 | undelivered, overlaps 18.2, 8.1 and 2.3 s | 14.5, none |
| -13 dB s3 | 13.4, none | undelivered, overlap 28.9 s |
| -13 dB s4 | 11.9, none | undelivered, overlap 6.1 s |
| -13 dB s5 | 10.4, overlaps 18.2 and 3.2 s | 13.3, none |

Delivered: base 9 of 11, branch 8 of 11 (the branch loses -13 s3 and s4 where the base delivers, and delivers -13 s2
where the base does not). On the seven cells both deliver, the branch is faster on all seven (1.05-2.22x, geomean
1.38x). Cells with an overlap past 1 s: base 8 of 11 (14 overlaps, about 209 s keyed into each other), branch 5 of 11
(11 overlaps, about 200 s). Median over the 11 with an undelivered session as 0: base 11.0, branch 13.7 bps. R9's real-
time clause fires on the branch as registered (overlaps past 1 s; two sessions lost where the base delivered). R10's
three cells read here without (b): the branch's -13 dB s1 overlaps five times, so D2-D4 alone would fire R10's first
clause; (b) is not built.

**The rung-4 command traced to its source (-13 dB s4, the branch, 13:50).** The responder decoded 22 of 23 rung-14
frames (rx 1-24, -12.8 to -13.2 dB; one `missed_frame` at rx 3). The initiator missed two of its 4.5 s rung-3 detected
ACKs in a row (its windows 23 and 24 ran to the ceiling); the responder's next reply, a full report, was keyed on rung
4, and from its tx 26 the initiator keyed DATA on rung 4. The responder, still listening for rung 14, missed those
(rx 25 `missed_frame`, rx 26 ceiling). Its rung-6 report at tx 28, decoded offline from the initiator's dumped window 28
(`A_slow_2.npy`), commands rung 4 (`cmd_rung` 4, tier 2, report -13.0 dB). A fresh link's map commands rung 14 for any
report from -14 to -12.3 dB and never rung 4, so the command was the dead-rung ledger's move (`AdaptiveLink.
_commanded_for`, BACKLOG 2s): two dark windows within 3 dB of rung 14's floor kill it (`DEAD_AFTER_LOST_NEAR`), and
the move takes the map's best rung slower than 14. That map ranks rung 4 first at every report from -14 to -12.5 dB:
the goodput price gives rung 4 4.50 bps at -13.0 dB (2.76 at -14.0) against rung 5's 2.63 and rung 6's 1.04, 0.8-1.8 dB
below rung 4's -12.2 dB floor (`sim`, the branch's `RateController._rank`). Once there, the responder decoded rung 4
on four turns of six (-12.9 to -13.4 dB), so the command stayed. Two things together, both on `main` and so in both arms:
the ledger kills a rung the peer stopped keying (the dark windows were the peer's own move off rung 14, not the path),
and the dead-rung move ranks a rung below its floor above rung 5 because the price does not charge a lost deep frame
its silent-ceiling turn (CLAUDE.md WS-C, "the price under-values a rung near its floor", C-turn). The step that put
the initiator on rung 4 at tx 26 (its own ledger's move, or the S2 mirror of the rung-4 KEEPALIVE) is not traced: the
responder's tx-25 frame was not dumped.

**2026-12-01 01:30: R9 re-read on 2v, and it holds.** With BACKLOG 2v fixed (owner GO 2026-11-30;
[`rung4_lock_2v_2026-11-30.md`](rung4_lock_2v_2026-11-30.md) on `build/2v-lock`), the 11 cells above re-ran in real time
on the bench-b with 2v in both arms: all 22 runs valid, delivered bit-exact, no key-down overlap, and the frame after
the erased one decoded in every run; phase C 33 of 33 decision-identical to `main` on the merged tree. D2-D4 + 2v against
base + 2v: 11 of 11 delivered on both, goodput geomean 1.25x (0.77-2.65x), median 13.5 against 13.2 bps. R10's three
cells without (b) show no overlap: the residual (b) was designed for did not occur in 22 runs.
