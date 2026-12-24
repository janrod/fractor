# The long-lived station and the trigger's noise reference, 2026-11-25 night (`stack-sim`, `sim`)

Station PRD §8 (`docs/reference/prd_station_ops_2026-11-25.md`, step 3) and a receiver defect it exposed. Branch
`build/station-daemon`, Mac mini (mains, one lane) unless stated. Written as the runs went; the registrations below
were written before the runs they govern.

## 1. Step 3a, the split (falsifier 1, registered in PRD §8 before the code)

Pairs back to back, 755354c (before the split) against ecdf275 (step 3a), 3000 B, cap 1800 s, the phase C cell
definitions. Every valid run bit-exact; two voids (late blocks, mpg10 seed 1, one per arm) re-run by rule.

| cell | seed 1 S/N | seed 2 S/N |
|---|---|---|
| wgn20 | 1963.8 / 1962.1 = 1.001 | 1964.3 / 1960.5 = 1.002 |
| mpg10 | 1190.5 / 1189.2 = 1.001 | 1254.4 / 1254.0 = 1.000 |
| wgn0 | 369.7 / 369.6 = 1.000 | 368.9 / 369.0 = 1.000 |

The goodput clause ("within the cell's seed spread of the pre-split station") fired as written on wgn20: the split's
two runs sit 0.1-0.2% above the pre-split pair's 1960.5-1962.1 bps. Bit-exactness held on all twelve.

## 2. Step 3b, first run (078f3fd, the WIP commit): a defect found

A `--serve` responder answering initiators in turn (`scripts/stacksim/serve_run.py`, wgn20, 1000 B). Sessions 1-2
took 32.3 s and 52.8 s, sessions 3-7 123-305 s, session 5 failed. From session 2 the responder's first idle window
missed the caller's coherent CONNECT: its trigger fired on 56/73 to 274/299 hops (13/36 in session 1) and confirmed
nothing; from session 3 the robust rung-7 CONNECT was missed too; the slot overrun grew 0.5 -> 1.1 s. Each session
built a new link with no noise history while the next caller came up for 10-20 s. In the wall-clock sim a fresh
window waiting 20 s fired on 159 of 173 hops. Two fixes: the station hands the history from session to session
(5c22749), and the reference takes refuted triggers (359c147). The run was stopped at session 8; the before arm
(755354c, `serve` re-running `live()` per session) ran after it.

## 3. Registered before the next runs (2026-11-25 23:52)

**Step 3b, after the fixes (359c147)**, ten sessions as in §2. Wrong if: any of the ten is not delivered bit-exact,
or the responder starts rigctld more than once (F2); any boundary's turnaround (`session.ended_mono` to the next
session's first window opening) is 1 s or more (F3); a session ends without a `ptt_release` verdict, or with one that
is neither `confirmed` nor `assumed` (F4). Also reported, not a falsifier: each session's wall time against the
before arm's.

**The receiver change (359c147 against 5c22749)**, single sessions (`scripts/stacksim/run.py`), the eleven phase C
cells, seed 1, 3000 B, cap 1800 s, pairs back to back. Wrong if the paired goodput geomean is below 0.97, any cell's
ratio is below 0.95, any run is not bit-exact, or the receive CPU per audio second (geomean of the paired ratios) is
above 1.05. Void runs re-run up to three tries and are never scored (`scripts/stacksim/score.py`).

## 4. The slow sessions traced: a collision, not the receiver (2026-11-26 00:20)

The after-fix run (§3, 4fc4eca) slowed as §2's did: sessions 2-4 took 123-325 s. The before arm (755354c, `serve`
re-running `live()` per session) slowed the same way: sessions 1-6 took 32, 53, 304, 303, 94 and 44 s; rigctld started
5 times; the boundaries read 7.4-7.5 s, against §2's 6.7 s, both including the 5.9 s closing ID. The cause, from a
2-session dump run on the laptop (window `B_win_1` of session 2, replayed with `scripts/fd_replay.py`, the medium's
key-down log alongside):

- the responder's last data key-down ended at 29.9 s; it lingered four listen windows (about 14 s), then keyed its
  closing CW ID, 43.95-49.84 s;
- the next initiator connected to the medium at 47.44 s and keyed its coherent CONNECT at 47.62-50.04 s, into that
  ID: its listen-before-talk had heard no audio yet and fails open;
- the responder, keyed, heard none of it; the initiator's robust CONNECTs followed, and sessions ran long.

So the driver dialled at the previous initiator's exit, while the responder was still closing. The trigger's high rate
in long fresh windows is real, but it is a CPU cost of PN confirmations, not the misses §2 blamed on it. And 359c147,
justified by those misses, harmed: a robust frame's FSK plateau (median ~0.45) entered the noise reference and re-armed
8e9df4e's second look on the robust frame's hops (43 re-judged triggers, none a detection). It is reverted (7ecdb5b);
the noise history handed between sessions (5c22749) stays.

Two owner items. A station dialling right after a session ended elsewhere keys into that station's closing ID: copy
the incumbents' listen before the first call (Pat waits while the modem reports `BUSY ON`, which the TNC now reports).
And a fresh station's trigger fires on most hops of a long idle window: a CPU question for the real-time budget
(BACKLOG 4c).

**Re-registered before the next run (2026-11-26 00:25).** Step 3b's F2-F4 as written in §3, on 9f9d4ef (7ecdb5b's tree
plus the driver change): the driver dials each session after the responder has recorded the last one's end (its linger
and closing ID), as a host dials after a close. Ten sessions, wgn20, 1000 B, the Mac mini. The §3 receiver grid is
withdrawn: the change it was to measure is reverted.

## 5. Registered before the run: the daemon branch on single sessions (2026-11-26 00:23)

The whole of `build/station-daemon` at 27d793c (3a, 3b, the rung-rate memo, the session-end stamp, the dump names, the
PTT and BUSY lines, the cost table; 359c147 reverted) against 755354c (its base: the config file and the switch
clean-up), single sessions (`scripts/stacksim/run.py`), the eleven phase C cells, seed 1, 3000 B, cap 1800 s, pairs
back to back on the Mac mini. Wrong if the paired goodput geomean is below 0.97, any cell's ratio is below 0.95, any
run is not bit-exact, or the receive CPU per audio second (geomean of paired ratios) is above 1.05. Voids re-run up to
three tries and are never scored (`scripts/stacksim/score.py`).

## 6. Step 3b's falsifiers, held (2026-11-26 00:27, `stack-sim`)

As re-registered in §4, on e28e7fe (9f9d4ef plus the dump names, which touch no delivery), ten sessions, wgn20, 1000 B,
the Mac mini. All held:

| falsifier | result |
|---|---|
| F2, bring-up once | 10 of 10 sessions delivered bit-exact; rigctld started once; 10 `bring_up_kept` records |
| F3, listening again at once | every boundary 0.64-0.71 s, `session.ended_mono` to the next window's opening (9 boundaries) |
| F4, every session ends safe | every `ptt_release` verdict `confirmed` (11: ten session ends and the service's stop) |

Sessions took 32.1-32.5 s each, the initiator's own process start included. The medium logged 7 late blocks over the
run: the turnaround reads the station's own clock and the rest are logical, so the run stands for F2-F4, and it would be
void as a goodput comparison.

**The TNC, dialled as a host dials** (`scripts/stacksim/tnc_dial.py`, two TNCs as behind two Pats; the laptop while
the gate ran, so the timings are indicative). Dial 1, cold: 10.8 s from `CONNECT` to the TNC's first `PTT ON`. Dial 2,
on the kept bring-up: 0.66 s, inside the station PRD's 5 s (§5 falsifier 1, whose bar is the bench on both rigs). Both
dials delivered 1000 B bit-exact to the far host. A dial made before the far station's session had ended keyed into its
closing ID (20.6 s to `CONNECTED`, against 5.0 s), item 4f again.

Found on the way: a stream caller to a plain `--serve` station is acknowledged at the ARQ level (the caller's host sees
`BUFFER 0`) and never delivered. A stream never sends the message completion marker the plain station waits for, and
nothing in the CONNECT tells either end what the other is. An owner item (BACKLOG 4g).

## 7. §5's grid: fired on two cells (2026-11-26 01:16, the Mac mini)

Ten of the eleven pairs in, wgn0 running (daemon over base, delivery goodput, seed 1): wgn20 1.029, mpg10 1.000, wgnm2
**0.835**, wgn10 1.000, mpg15 1.000, mpg5 0.999, mpm15 0.994, mpm10 0.953, mpp15 1.010, mpp10 **0.887**. The falsifier
as registered ("any cell's ratio below 0.95") fired, on wgnm2 and mpp10, and the verdict stays fired.

The single-session code paths of the two trees are meant to be decision-identical. The differences are start-up
timing: the daemon head builds 0.46 s faster per session, which shifts the two stations relative to each other. That is
a hypothesis, not a finding. The single-seed spread on these cells is wide: the voided first tries read 192.7 (wgnm2)
and 879.9 (mpp10), and the base's own mpp15 tries read 1959.2, 1962.5 and 1943.8.

**Registered before it runs (01:16):** seeds 2 and 3 on wgnm2 and mpp10, both arms, pairs back to back, the same
rules. Reported beside seed 1 to characterise the fire, not to re-score it. If the daemon arm's median over the three
seeds sits below 0.95 of the base's on either cell, the regression is treated as real and traced before any merge.

## 8. The TNC dialled as a host, measured (2026-11-26 01:32, the laptop, `stack-sim`)

`scripts/stacksim/tnc_dial.py` on 3afbe7e, two TNCs (the Pat-to-Pat configuration), wgn20, 1000 B a dial, the laptop
quiet (no other lane; the medium logged no late block). TNC A started rigctld once over the three dials.

| dial | `CONNECT` to the first `PTT ON` | to `CONNECTED` | delivered |
|---|---|---|---|
| 1, cold (A's bring-up) | 10.86 s | 15.12 s | 1000 B bit-exact |
| 2, the kept bring-up | 0.64 s | 4.91 s | 1000 B bit-exact |
| 3, the kept bring-up | 0.64 s | 4.91 s | 1000 B bit-exact |

On the medium a dial into a running station keys within 0.64 s, inside the station PRD's 5 s (§5 falsifier 1). That
falsifier's bar is the bench on both rigs, where the cold bring-up runs 24-41 s (s305/s306).

## 9. What a fresh station's trigger lock-in costs, measured (2026-11-26 01:42, `sim`)

7ecdb5b's message put this at "~4% of a 20 s window", unmeasured. Measured now: a fresh station (no noise history), its
first idle window with the caller's rung-3 CONNECT 20 s in at +18 dB@4k (the wall-clock channel), process time on the
laptop (Apple M2 Max), three seeds:

| seed | PN confirmations | their CPU | the window's receive CPU | share of real time (~21 s of audio) |
|---|---|---|---|---|
| 1 | 159 | 1.41 s | 2.28 s | 6.7% |
| 2 | 35 | 0.26 s | 0.66 s | 1.2% |
| 3 | 68 | 0.51 s | 1.06 s | 2.4% |

The CONNECT was heard every time. The confirmations are 39-62% of that window's receive CPU. On a machine several times
slower than this laptop that is a real-time-budget item (BACKLOG 4c), not a correctness one.

## 10. The mpp10 fire, seeds 2-3 and the trace (2026-11-26 02:04)

§7's seeds, the one scorer, every run bit-exact; a void try (late blocks) re-run by the usual rule:

| cell | arm | seed 1 | seed 2 | seed 3 | median |
|---|---|---|---|---|---|
| wgnm2 | base (N) | 192.3 | 160.2 | 32.4 | 160.2 |
| wgnm2 | daemon (D) | 160.6 | 161.5 | 160.1 | 160.6 |
| mpp10 | base (N) | 1031.9 | void (3 tries, 2-5 late blocks each) | 910.4 | 971.2 (two seeds) |
| mpp10 | daemon (D) | 915.7 | 1249.0 | 423.9 | 915.7 |

wgnm2 clears: 1.003 of the base's median. mpp10 does not: 915.7 / 971.2 = 0.943, under §7's 0.95, so by the rule
registered there the regression is treated as real and traced before any merge. The base's own wgnm2 seed 3 (32.4)
shows how wide one seed reads on these cells.

What the seed-3 pair shows (both logs and medium timelines read): both arms sent the CONNECT and the same 18-frame
rung-2 DATA burst. The base lost 2 of them and finished on one rung-13 resend; the daemon lost 3, then its next turn
went detected ACK, KEEPALIVE, a missed DATA decode and more turns. Before the first frame the two timelines already
differ: B reached the medium at 11.54 s (N) and 11.46 s (D), A at 14.01 s and 14.38 s, so B ran alone for a different
number of blocks, and the medium's one noise generator (`lockstep_2026-11-26.md`, the correction) draws a different
sequence from then on. That is a candidate cause, not a finding.

**Registered before it runs (02:04), the trace:** lockstep removes both the start-up timing and the decode latency
(`lockstep_2026-11-26.md`), so it compares the two trees' decisions alone. The lockstep harness (`build/lockstep`
f9f66e5's `stacksim/` and `scripts/stacksim/`, which touch no station code) runs over the base's station code (755354c)
and over the daemon's (f9f66e5, whose station code is 27d793c's), mpp10, seeds 1-3, 3000 B, the laptop. If any seed's
medium key-down log or delivery differs between the two trees, the daemon changed a decision on this cell and the
regression is a code regression, to be found before any merge. If all three are identical, the two trees decide alike
on mpp10 and §7's fire is the realisation spread of real-time stack-sim; the verdict still stands as fired, and the
merge is the owner's call on that evidence.

**The trace's result (02:12):** the two trees decide alike on mpp10. Lockstep, the laptop, every run bit-exact:

| seed | base (755354c) | daemon (27d793c's station code) | medium key-down logs | rate decisions |
|---|---|---|---|---|
| 1 | 552.8 bps, 22 key-downs | 552.8 bps, 22 | identical | identical |
| 2 | 1240.4, 16 | 1240.4, 16 | identical | identical |
| 3 | 956.7, 20 | 956.7, 20 | identical | identical |

"Rate decisions" compares every adaptation row field but its time, which the lockstep runner mis-mapped (fixed,
`lockstep_2026-11-26.md`, the fifth defect; seed 2 re-run after the fix is byte-identical). So §7's mpp10 fire is the
real-time realisation spread, not a decision the daemon changed: in real time the same code read 423.9 to 1249.0 bps
across three seeds. The verdict stays as registered, fired. Whether a fire traced to the realisation spread blocks the
merge is the owner's call. A per-path noise generator would not have made this pair comparable: its first DATA burst keyed 0.21 s apart in the two runs, measured from the path's first block (`lockstep_2026-11-26.md`, checked 02:13); lockstep would.

## 11. `PENDING`, read in Pat's driver before building it (2026-11-26 02:19, research)

The station PRD's §2 item 2 copies VARA's status lines, `PENDING` among them. Pat's VARA driver
(github.com/n8jja/Pat-Vara, `vara/vara.go`, `handleCmd`) matches `PENDING` and `CANCELPENDING` and does nothing
("// nothing to do"); no subscriber in `conn.go`, `listener.go` or `transport.go` reads either. The one status line it
waits on before dialling is `BUSY` (`waitIfBusy`, polled every 300 ms, only when a busy handler is set), built here
(6986b90); `PTT ON/OFF` keys the rig only when Pat owns the PTT. So `PENDING` changes nothing for the alpha's host and
is not built; a host that reads it would reopen it.

## 12. Every keying path, held: two interlock holes found and fixed (2026-11-26 02:35, `sim`)

Writing the station PRD's §5 falsifier 2 for the long-lived station (a test: a session keys on the published 20 m
channel, the operator retunes, nothing keys afterwards; it holds, and fails with the kept bring-up's per-session gate
deleted) turned up two holes in the order of the bring-up's gates, both older than tonight (83860d9e, 2026-09-28):

1. **A multiband antenna's ATU tune ran before the band plan.** The antenna interlock tunes on the first key-down of a
   band, and it ran ahead of the preflight's band-plan check. On 14.074 MHz, which is on 20 m so the antenna check
   passes it, a `multiband` station radiated a tune carrier in FT8's sub-band and then refused. The shipped rig
   (`HamlibRig`) reaches this whenever `FRACTOR_ANTENNA_BAND=multiband`; no flight so far declared it (the bench runs
   `dummy`, the sky flights one band), and the IC-705 with its mAT-705 and wire would have been the first.
2. **A rig that reads its dial back but gives no preflight report skipped the band plan.** Only test rigs are built
   so (`HamlibRig` has both), and one test keyed three data bursts at 14.050 MHz, CW-exclusive, without failing.

Fixed in 625fdcb: the band plan runs on the read-back dial before any tune or key-down. With it the held station keeps
one antenna guard for its bring-up, so it tunes once per band and not every session, as the guard was designed (3b had
made one per session). Three tests fail on the code before the fix. Hole 1 is on main too; its fix is separable from
the daemon's merge (the guard-per-bring-up half is 3b's), the owner's call.

## 13. No rigctld outlives a held station (2026-11-26 02:57, `stack-sim`)

At 02:53 the laptop held three orphaned Dummy rigctlds (`-m 1 -r /dev/null`, parent 1), started between about 00:47
and 01:00, the hour of §4's serve and TNC runs and the driver races fixed then (an initiator orphaned at stop). Killed,
then on the current head one TNC dial and two `serve` sessions ran, and no rigctld survived either (`pgrep`, 3 s after
each driver exited). Not traced to a run, so not proven to be the drivers; the held station's teardown leaves none
on these two paths.
