# The decode worker, step (b): its falsifiers (2026-11-26, `stack-sim`)

Dated record; not edited after the fact. BACKLOG 4c, `prd_realtime_budget_2026-11-25.md` §9 (design and falsifiers
written 06:02, before the code); owner GO on the seam 2026-11-26. Built on `build/4c-worker` (6f4aece): one decode
worker owns the link, the poll keeps reading and detecting while a decode is pending, on self-clocked captures only.

## Registered before it runs (2026-11-26 06:16): falsifier 1, nothing lost (lockstep)

The phase C grid, seeds 1-3, 3000 B, lockstep with the compute model (the Mac mini's table), on the bench-b, each
tree under its own harness (step (b)'s harness hooks the queue's internals, which step (a)'s tree does not have, so
`lockstep_diff.py`'s one overlay cannot run both): step (a) with the model (`build/lockstep-turnaround` 223d778, decodes
inline) against step (b) (6f4aece, the worker). Wrong if any cell-seed delivers fewer bytes on step (b) or is not
bit-exact. Goodput is reported beside it, not judged here; falsifier 2 (real time on the Mac mini) judges it.

**The result (2026-11-26 06:37): holds.** All 33 cell-seeds delivered all 3000 B, bit-exact, on both trees. Goodput,
reported, not judged here: step (b) read 0.992-0.997 of step (a) on 26 cell-seeds, lower on five (mpg10 s1 0.726,
wgnm2 s1 0.536, mpg5 s2 0.711, mpp15 s2 0.742, mpp10 s1 0.788), higher on two (wgnm2 s2 and s3, 1.198); geomean
0.952. Traced on wgn20 seed 1 (a 0.992 cell): two of four replies keyed 0.09-0.10 s later on step (b). The loop waited
for a pending decode by advancing the capture a whole poll (0.1 s) between looks, so a decode that finished early in a
poll was seen at its end. Fixed in the next commit (a 20 ms pace while a decode is pending): wgn20 seed 1 then reads
1905.1 against step (a)'s 1906.6 (0.999). The large swings are not traced; a 0.1 s shift moves every later frame against
the noise, which at -3 dB@4k moves decodes either way (wgnm2 lost on seed 1 and gained on seeds 2 and 3). Falsifier 1
re-runs on the fixed revision.

**On the fixed revision (5fe930f, 2026-11-26 06:46): holds.** The same grid and rule on the bench-b (step (a)'s arm
reused: the same revision on the same machine, lockstep deterministic within it). All 33 cell-seeds delivered, bit-exact.
Goodput against step (a): 0.994-1.006 on 30 cell-seeds; wgnm2 seed 1 0.742 and seeds 2 and 3 1.199 (the cell where
phase C traced the rate selector's rung 8/10 boundary, `frame_driven_phaseC_traces_2026-11-24.md`); mpg5 seed 2
0.965; geomean 1.000. The loop polled through its decodes (24-275 polls a session on the responder). Falsifier 2, real
time on the Mac mini, pairs these trees next.

## Registered before it runs (2026-11-26 06:47): falsifiers 2 and 3, real time on the Mac mini

The phase C grid, seeds 1-3, 3000 B, real-time stack-sim on the fixed card, on the Mac mini, a void run re-run by the
scorer's rule. Step (a)'s arm is the real-time half of the harness's falsifier 2 run already going there
(`build/lockstep-turnaround` 7068a34, decodes inline, `~/fractor-bench-data/f2b_2026-11-26/R_*`); step (b)'s arm
(5fe930f, the worker) runs after it, on the same machine. Falsifier 2: wrong if any cell's median goodput on step (b) is
under 0.95 of step (a)'s, the geomean of the cell medians under 0.97, or any run not bit-exact. Falsifier 3, stated
operationally because no per-reply slot is logged: wrong if, on any cell, the 90th percentile of every reply's latency
(`turn_timing.reply_latency_s`, both stations, three seeds) on step (b) is more than one poll (0.1 s) above step (a)'s.

**Falsifiers 2 and 3: judged on three cells, both hold there; eight cells incomplete (2026-11-26 09:39).** Step (b)'s
arm ran 07:48-09:39 on the Mac mini, under heavy load from another account (`mediaanalysisd` at about 96% CPU and
`coreaudiod` at about 76%, load average 27-34), and step (a)'s arm (06:00-07:35) under similar load: valid runs on both
arms are timed on a busy machine, not a quiet one. Void tries (late blocks) exhausted three tries on eight cells, so only
wgn20, wgn10 and mpp15 have three valid seeds on both arms:

| cell | (a) median | (b) median | b/a | reply latency p90 (a / b) |
|---|---|---|---|---|
| wgn20 | 1871.1 | 1868.4 | 0.999 | 0.567 / 0.523 s |
| wgn10 | 1215.4 | 1213.4 | 0.998 | 0.474 / 0.463 s |
| mpp15 | 1870.8 | 1868.6 | 0.999 | 0.768 / 0.801 s |

On those three both falsifiers hold (geomean 0.999; p90 within 0.04 s). Not judged, for information: the incomplete
cells' paired valid seeds read 0.993-1.029 of step (a) on eleven pairs, with two outliers either way (mpg15 seed 3
0.37, mpg5 seed 1 1.96), the real-time fading spread this harness shows (`station_daemon_2026-11-25.md` §10). Every
valid run on both arms was bit-exact. The eight cells re-run when the mini is quiet before falsifiers 2 and 3 can be
called; the worker is not proposed for merge until then.

## Registered before it runs (2026-11-26 10:14): falsifiers 2 and 3 re-run on the bench-b (owner 2026-11-26)

Owner's call: both arms again, on the bench-b (Apple M1 Pro, on AC, no other user), all eleven cells, seeds 1-3,
3000 B, real time on the fixed card, one lane, a void run re-run up to three tries: step (a)
(`build/lockstep-turnaround` 223d778, decodes inline) and step (b) (`build/4c-worker` 620647d, the worker; its code
is 5fe930f's plus the one-decode check, no behaviour change), alternating arm by arm per cell and seed so the two
share the machine's conditions. The rules exactly as registered at 06:47 (F2: every cell's median at least 0.95, the
geomean at least 0.97, bit-exact; F3: the reply-latency p90 per cell at most 0.1 s above step (a)'s). The mini's
partial result above stays as the record of that run; this run decides.

**Falsifiers 2 and 3 on the bench-b: F2 holds, F3 fired on mpp10 (2026-11-26 12:10).** The run went 10:14-12:08,
all 66 runs bit-exact, two void runs re-run once (`W_mpp10_s3`, `W_wgnm2_s2`, late blocks), every cell three valid
seeds an arm (`stack-sim`, `~/fractor-bench-data/rr_2026-11-26`, scored by `f2w_score.py`):

| cell | (a) median | (b) median | b/a | reply latency p90 (a / b) |
|---|---|---|---|---|
| wgn20 | 1868.3 | 1868.4 | 1.000 | 0.628 / 0.574 s |
| mpg10 | 1213.0 | 1214.3 | 1.001 | 0.462 / 0.430 s |
| wgnm2 | 155.0 | 185.1 | 1.194 | 0.745 / 0.802 s |
| wgn10 | 1214.6 | 1214.9 | 1.000 | 0.481 / 0.515 s |
| mpg15 | 1865.2 | 1862.9 | 0.999 | 1.103 / 0.668 s |
| mpg5 | 513.9 | 511.9 | 0.996 | 0.414 / 0.467 s |
| mpm15 | 1588.8 | 1584.9 | 0.998 | 0.949 / 0.871 s |
| mpm10 | 1207.8 | 1209.6 | 1.001 | 0.583 / 0.566 s |
| mpp15 | 1866.8 | 1864.2 | 0.999 | 0.795 / 0.803 s |
| mpp10 | 890.1 | 888.9 | 0.999 | 0.783 / **2.079 s** |
| wgn0 | 362.8 | 362.6 | 0.999 | 0.359 / 0.426 s |

- **F2 holds:** every cell's median 0.996-1.194 of step (a), the geomean 1.016, every run bit-exact.
- **F3 fired on mpp10,** as written: step (b)'s p90 is 1.30 s above step (a)'s against a 0.1 s bar. Every other cell
  is within 0.1 s or lower.
- **The trace.** The cell has 16 replies an arm, so the p90 is the second-largest. Both arms show the same slow reply,
  on the responder, once in (a) (`R_mpp10_s3`, 2.26 s) and twice in (b) (`W_mpp10_s2` 2.08 s, `W_mpp10_s3` 2.23 s).
  In all three the window resolved 1.52-1.62 s after the peer's burst ended (`burst_end_to_resolve_s`), then decoded in
  0.45-0.68 s (2-3 passes, one slot) and keyed at once. The 1.5 s is before any decode, where the worker does not act,
  so the class predates step (b); step (b) met it once more in three seeds. Not traced further: why the window waits
  1.5 s past the burst's end on `poor` +8.75 dB (a candidate is a missed end frame leaving the window to its ceiling).
- **Merge:** the owner's call (the falsifier fired; the bar does not move).

## The 1.5 s burst-end-to-resolve wait, traced (2026-11-26 22:47)

The three slow replies (`R_mpp10_s3`, `W_mpp10_s2`, `W_mpp10_s3`; `~/fractor-bench-data/rr_2026-11-26/` on the
bench-b) are one event. In each the responder's window holds the initiator's DISCONNECT, one frame on rung 3 (the
anchor), ending 2.26-2.31 s into the window. The coherent detector missed its preamble on `poor` +8.75 dB (the reply
trace's only hit is `efirst`), so the window fell back to the expected first-frame decode. That decode is timed for a
first frame on the commanded rung, rung 13, whose frame is longer: it ran at 3.812 s, 1.52-1.61 s after the DISCONNECT
ended. Its passes run the plan's order, rung 13 first (0.40-0.51 s CPU), the anchor last (0.04-0.06 s), and the anchor's
pass heard it.

So the wait is the expected decode's single timing, not the decode worker. A candidate for the owner (a receiver
behaviour change, not built): when the detector has found nothing, also decode at the anchor's one-frame end, where a
control frame ends. Its cost is one 0.04-0.06 s pass on a window whose detector missed.
