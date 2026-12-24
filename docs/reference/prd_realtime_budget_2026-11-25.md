# PRD — the receive path's real-time budget, designed as one layer (BACKLOG 4c)

**Status: Approved 2026-11-25** (owner, the gate's questions: a detection loop and a decode worker; a bounded backlog
that keeps the expected frame; all three Fractor improvements, each kept only if it beats the plain copy; the falsifier
bar of §5). Research: [`prior_art_realtime_budget_2026-11-25.md`](prior_art_realtime_budget_2026-11-25.md). Subsumes B4
(the final-decode budget, parked; [PRD](prd_final_decode_budget_2026-11-24.md)). Nothing here is built.

## 1. The layer's job and today's failure

Keep the receiver in real time on the slowest supported machine (the Pi 5, owner 2026-11-22) and answer inside the reply
slot. Today detection and decoding share one thread; the capture grows instead of dropping audio (only the arena overflow
cuts it); a frame's decode cost has no upper bound (passes × leads × sweeps multiply; s285 10.4 s, rung 12 × 9 slots
9.0 s, `stack-sim`); receive CPU is bounded in six units no one adds up; and twice a bound removed another's backstop
(B3's control-frame decodes, today's B5 defect 2; the silent-window overrun that covered a slow final decode). Today's
defect 1 (the detected-ACK search re-searching its window, 2.41x real time on the CM5) was a retrofit of this layer.

## 2. Baseline copied (the control arm)

1. **Detection separate from decoding** (ARDOP's demodulator per capture block, Mercury's always-on decoders, WSJT-X's
   separate decoder process): a detection loop on every block that never waits on a decode, and a decode worker fed by
   a bounded queue in the frame-driven receiver's order.
2. **Per-frame work bounded by design** (Mercury's LDPC caps, 50 MFSK / 100 FreeDV; WSJT-X's fixed passes): every rung's
   decode has a stated worst case (iterations × candidates × slots), asserted by a test.
3. **Decode time in the timers** (ARDOP's repeat interval grown "to provide additional decoding time at remote end";
   Mercury's `D` in every slot and CALL bound): the per-rung decode budget enters the reply slot and the caller's wait
   (with connection setup's measured interval, [PRD](prd_connection_setup_2026-11-25.md)).
4. **A bounded backlog** (Mercury drops stale audio, issue #81; its R4 does not answer a frame older than `D`): at most 2x
   the longest frame of audio queued; past that the oldest speculative work is dropped first and never the frame the
   session expects; a frame decoded past its reply deadline is kept as data and not answered (Fractor's rule R already
   withdraws late replies); every drop logged.
5. **One unit**: CPU seconds on this machine, replacing the six.

## 2a. Where Fractor improves on the baseline

Each is its own switch against the control arm, kept only if it beats the plain copy (§5 item 5).

1. **Deadline-ordered decoding.** The turn layer knows when each reply slot opens, so the worker's queue is ordered by
   deadline: the expected frame first, speculative decodes only in the slack. The incumbents run fixed passes in order.
2. **Decoding that stops at the deadline.** The turbo and LDPC loops iterate until the CRC passes or the frame's deadline
   arrives, not to a fixed cap: more iterations where there is time, fewer on a Pi. WSJT-X bails out of a whole decode
   on the clock; this stops per frame and keeps the best decode so far.
3. **A per-rung cost table per machine**, measured once at bring-up and stored, per rung and receive geometry (B4
   calibrated on the anchor rung only and its bound fired on rung 12, 4 of 82 decodes, the Mac mini).

## 3. What it deletes

SP-3's per-window turbo budget, the anchor slot cap, B3's speculative bound and B4's final budget as separate
mechanisms (each folded into the worker's deadline order and the per-rung table); the arena overflow as the only cut.

## 4. Cost

A threading change in the deployable (the receive path, `arq/streaming_rx.py`, `radio/streaming.py`), the largest
structural change since the frame-driven receiver; Python's GIL bounds what a second thread buys, so the worker's heavy
kernels must release it (NumPy does; the Rust kernels, BACKLOG R1, would). Determinism: a worker thread makes decode
timing machine-dependent; stack-sim must keep measuring timing as a ratio on matched machines. New failure modes: a
dropped backlog losing a frame the schedule misjudged (falsifier 2), a deadline cut losing a frame an unbounded decode
would have heard (falsifier 2).

## 5. Falsifiers (gated 2026-11-25; written in full before any build)

1. **The Pi:** on the CM5, every replayed window ≤ 1.0x real time and the median ≤ 0.5x (the 2026-11-25 weak legs'
   dumped windows at wall speed, and the idle windows s241–s251).
2. **Nothing lost:** no frame lost against the unbounded replay of the same windows, and on the stack-sim grid.
3. **The slot:** every reply keyed inside its declared slot, on the CM5 and the laptop.
4. **No regression:** the stack-sim grid (the bench-b) against the merged receiver: geomean ≥ 0.97, every cell's
   median ≥ 0.95, bit-exact.
5. **Each improvement against the control arm**: the deadline order and the deadline stop on CPU per audio second and
   on frames heard at the Pi's speed; the cost table on reply-slot misses; each kept only if it wins and costs no cell
   more than 0.97x of the copy.

## 6. Build step 1, the stated worst case and the cost table (2026-11-25 night, instruments)

`scripts/rung_cost_table.py` measures each rung's decode on this machine, known-good first, and its worst case over
noise and a frame below its floor; `arq/tests/test_rung_worst_case.py` pins each coherent rung's worst case in
symbol-iterations (§2 item 2). First table, the laptop: [record](../bench_results/rung_cost_table_2026-11-25.md).

## 7. Build step 2, the worker: a plan (2026-11-26 02:16, written overnight, not built)

What exists: the frame-driven poll (`StreamingReceiver._frame_driven_poll`) already keeps a schedule of span decodes,
one entry per frame to decode at its end (`sched`: expected, first, shape, burst, grow), and runs each entry inline on
the thread that reads the capture and runs the detectors. §2 item 1's worker is that schedule run on a second thread:
the poll loop keeps the capture, the detectors and the resolution logic; the worker takes the schedule's entries from a
bounded queue (§2 item 4) and hands back decodes the loop resolves on.

**The lockstep seam (found 2026-11-26).** Lockstep stack-sim holds the medium only while a station's main thread waits
(`stacksim/vclock.py`). A worker's decode would run in wall time while the main thread kept reading audio, so the
medium would advance at lockstep's pace (several times real time) through the decode, and a decode would appear that
many times slower than it is. Lockstep needs to know when the worker is busy, which the station does not expose. The
plan: the queue is one small class (`DecodeQueue`, put/get and a busy flag) the harness wraps, a named seam against the
harness PRD's §8 falsifier 4 ("no station change"), for the owner. With it, lockstep's open decode-cost question (the
lockstep record, "For the owner") gains a concrete third option: the medium charges each queued decode its rung's cost
from §6's table for a named machine, so lockstep runs at a Pi's measured decode speed on any machine and stays
deterministic.

**Order.** (a) The seam and the queue with the worker off (decodes still inline, through the queue): a refactor, so
`scripts/stacksim/lockstep_diff.py` must report every grid cell-seed identical to the tree before it. (b) The worker
on: timing changes by design, so §5's falsifiers 2-4 on stack-sim and falsifier 1 on the CM5. (c) The improvements of
§2a, each against (b). The GIL bounds what (b) buys: NumPy's kernels release it, the Python-level loops do not, so (b)
is measured before (c) is built.

## 8. Step (a), the decode queue with the worker off: the design and its falsifier (2026-11-26 05:37, before the code)

Owner GO 2026-11-26 on the seam (DECISIONS). Read in the code first: a span decode is not a pure function. `AdaptiveLink.
receive` writes about twenty fields (`last_decode_rung`, `last_acq`, the instruments), feeds the Doppler tracker, and keeps
the chase combiners across decodes; the poll loop wraps each decode in `chase_snapshot` and restores it when the decode
hears nothing or a growing burst stops growing. So decodes must run one at a time, in order, on whichever thread owns the
link, and each decode's restore must happen before the next decode starts.

**The design.** `arq/decode_queue.py`: a `DecodeQueue` that runs `SpanDecodeJob`s. A job carries the span, the decode's
arguments, the final-decode budget's units and its restore rule (fixed when it is submitted, from the loop's state then),
and runs as one transaction: snapshot, decode under the budget, restore if the rule says so. Its result carries what the
loop reads after a decode: the frames tuple, the decode's timing (`_last_decode_timing`), the budget's spend, and
`last_acq`. The loop reads those from the result, never from the link. Inline mode, the only mode step (a) builds, runs
the job at submission on the loop's thread; the three call sites in `_frame_driven_poll` submit jobs and take the
result at once. Step (b) adds the one worker thread that owns the link and the loop's waiting for results; the harness
wraps the queue so lockstep holds the medium while a job runs.

**Falsifier, registered now.** Step (a) is a refactor: wrong if `scripts/stacksim/lockstep_diff.py` reports any of the 33
phase C cell-seeds differing between main and the branch (both sides on one machine), or if the receiver tests
(`arq/tests/test_frame_driven_rx.py`, `test_streaming_rx.py`, `test_crawl_burst_detector_rx.py`) do not pass unchanged.

## 9. Step (b), the worker: the design and its falsifiers (2026-11-26 06:02, before the code)

**Read in the code.** Besides its decodes, the poll loop touches the link only for rung geometry (`link.link(r)`,
`anchor`), the report-driven `rx_rung` and `detected_ack_shapes_s`, none of which a decode writes; `_pn_confirm` and
`_known_score` read geometry only; `_fd_noise_ref` is the loop's alone. One write orders against decodes:
`arm_whiten_fallback` arms whitening "for the decodes that follow", so it becomes a queue job, applying to the decodes
submitted after it and to none before.

**The design.** One worker thread owns the link: it runs the queue's jobs one at a time, in submission order (the
baseline; §2a item 1's deadline order comes after, against it). The loop submits a job when a decode falls due and keeps
polling: it reads the capture, runs the detectors and the schedule, but submits no second decode while one is pending.
At each poll it collects a finished result and runs the same post-decode logic step (a) runs inline, on the result. The
capture's arena already holds the window's audio, so a span the worker reads is never overwritten. A window does not
resolve while a decode is pending. In lockstep the queue's `busy` holds the medium while the worker computes, and the
compute model charges the decode's modelled time on the worker, so the loop keeps polling audio during it, the
change the worker exists for.

**Falsifiers** (§5's, as they apply before the CM5): (1) nothing lost: on the phase C grid in lockstep with the compute
model, no cell-seed delivers fewer bytes or loses bit-exactness against step (a); (2) no regression: real-time stack-sim
on the Mac mini, seeds 1-3, every cell's median at least 0.95 of step (a)'s and the geomean at least 0.97; (3) the slot:
no reply keyed later than its declared slot where step (a)'s was inside it, in the same runs; (4) the Pi, on the CM5,
when reachable, as §5 item 1 wrote it. A worker that holds none of (1)-(3) is not merged.

**Found building it (2026-11-26):** the worker runs only on a capture whose clock runs on its own (`self_clocked`: the
sound card, and stack-sim's stand-in behind it). A mock or sim capture's clock is moved by the loop's own `advance`, so
polling it while the worker decoded moved it a poll per look, as fast as the CPU allowed (a station test's window ran
1.66 s of mock time past the burst during one decode); there the decodes run inline, as before. In lockstep the
medium holds while the worker computes, a pending decode's modelled finish caps the main thread's wait, and the main
thread holds at it until the result is posted, so the run stays deterministic (wgn20 seed 1, three runs identical).
