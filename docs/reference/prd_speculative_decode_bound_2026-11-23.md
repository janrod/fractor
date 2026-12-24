# PRD — bounding the frame-driven receiver's speculative decodes (plan B3, audit row 5.5)

**Status: Approved 2026-11-24 (owner: GO on B with C, A measured as the baseline, [DECISIONS](../DECISIONS.md)); building on `rx/frame-driven-step12`, behind a switch, off.** Plan
[`frame_driven_completion_plan_2026-11-23.md`](frame_driven_completion_plan_2026-11-23.md) phase B3; the evidence in
[`frame_driven_b1_traces_2026-11-23.md`](../bench_results/frame_driven_b1_traces_2026-11-23.md) §2–3; the receiver's
PRD [`prd_frame_driven_receiver_2026-11-22.md`](prd_frame_driven_receiver_2026-11-22.md).

## 1. The problem, measured (`stack-sim`, step-11 candidate runs)

In session a window decodes speculatively at every reply shape's end (one for each rung's detected ACK, each robust
candidate's frame, each coherent plan rung's frame: about a dozen, 1.3 to 58 s after the opening), each over the
span from the window's opening, one slot per rung of the plan. On a fading channel one such decode costs 2.2–8.6 s
of CPU (mpg10, M2 Max); the base cost is the plan's rungs and rescue passes, not the span (4.2 s at a 1.5 s span,
8.5 s at 13–18 s). A silent window therefore costs its shape count times about 4 s:

- windows silent and 10–60 s past their ceilings on five fading cells (a 3.1 s ceiling ran to 64 s);
- mpg10 s3, one station: 258 s of receive CPU, 239 s of it span decodes, 41 of its 52 failed decodes reply shapes;
  main on the same seed 55.7 s;
- behind real time this starved a confirmed frame's decode until the window overflowed (fixed by ordering, `a2976b0`)
  and a read after a long decode overflowed the arena (fixed, the overflow path). Neither fix bounds the cost.

On a Pi 4 (about 4× slower) the same window is about four times as late.

## 2. What the speculative decodes buy (same runs, 63 runs, 1108 windows)

| | count |
|---|---|
| reply-shape decodes heard / failed | 556 / 733 |
| windows a shape decode heard first | 118: 95 detected ACKs, 23 framed signals (10 rung-3 DISCONNECTs, 7 KEEPALIVEs, 6 DATA bursts on rungs 8, 9, 11) |
| shape decodes after the window's first hit | 394 in 144 windows, all heard again. Replayed on nine of them: 29 of 29 re-reads of the heard frame, no rescue; one rescue exists behind real time (a burst's frame 1, found after its frame 2 was confirmed). The re-reads are fixed as a defect (the cleanup's own rule generalized; record §3), so they are out of this PRD's scope |

A detected ACK has no preamble, so its shape decode is its only path. For the 23 framed signals the logs do not say
whether the detector would have heard them later.

## 3. The baselines

- **The incumbents decode after sync.** Mercury's OFDM receiver demodulates only once its preamble correlator syncs,
  and ARDOP's leader detection has the same shape: a window with no preamble costs the correlator, not the decoder
  ([`prior_art_arq.md`](prior_art_arq.md), "Receive planes"). Mercury writes each mode's decode budget into its timers
  (1.0 s OFDM, 4.5 s MFSK; "How fast the incumbents answer").
- **Main** probes a silent window only on evidence (a co-channel line in the reply gap, a CFAR onset, a latched
  carrier) and never with less than 5 s of arena left (`PROBE_HEADROOM_S`, after a 20 s probe crashed a station in
  2026-10). Its record: probing silence "decoded every short reply window of a clean session".
- **SP-3 §7.1** (BACKLOG 36, built off on `sp3/turbo-budget`, on the old receiver): the first speculative decode of
  a window always starts, later ones are priced per window in CPU seconds.
- **A recorded dead end:** a hopelessness threshold and fewer inner iterations were measured and fail (BACKLOG 36).
  Not proposed.

The frame-driven PRD decodes expected frames ungated on purpose: under fading no preamble threshold separates
decodable bursts (CFAR 23.5–25.4) from noise (27.7). That is its stated deviation from "decode after sync".

## 4. Options

| | what changes | keeps | costs |
|---|---|---|---|
| **A, the incumbents' rule** | speculative decodes only for the shapes no detector can time (the detected ACKs, despread only); framed signals from detection alone | every detected ACK | the 23 framed first hearings (2.1% of windows) unless detection hears them later; the post-hit rescue of a missed frame 1 |
| **B, each shape decodes its own** | a detected-ACK shape runs the despreader; a coherent rung's frame shape that rung; a robust frame shape its rung. One rung a decode instead of the plan | every first-hearing path, each where its own reply would end | a late frame of one rung read at another rung's shape (a cross-rung backstop) |
| **C, merge near ends** | shape ends within 0.5 s of a later one fold into it | everything | up to 0.5 s of resolution latency on an expected frame |
| **D, SP-3's price** | the per-window CPU price of §7.1 on speculative decodes | the first speculative decode of a window | its own falsifiers fired on the old receiver (F5 on its 3 s overrun bar) |

**Recommendation: B with C, measured against A.** B and C keep every path the measurements show is used and cut the
cost by the plan's size and the shape count. A is the baseline the improvement must beat (the standing rule: copy the
incumbents unless built and measured evidence says otherwise). D only if the overrun survives B and C.

## 5. Falsifiers, written before any build

Offline first, on the differential harness's dumped windows (`scripts/fd_replay.py`, unlimited CPU and `--realtime`):

1. **Re-reads against rescues** (an instrument, no verdict): for every shape decode after a window's first hit, the
   decoded frame's on-air start against the first hit's. Reported as counts. **Run 2026-11-23 on nine windows:** 29
   re-reads, 0 rescues; the remaining 45 windows when a machine with room for their dumps is free.
2. **No frame lost (B with C):** every dumped window (about 490) replayed with unlimited CPU hears the same frames as
   the candidate. Wrong if any window loses a frame. A is replayed too and its losses counted, for the owner.
3. **The cost (B with C):** span-decode CPU of silent windows on the fading cells down by at least half. Wrong otherwise.
4. **The session (`stack-sim`):** the phase C grid, F3 and F5 as registered, and no window silent and more than 10 s
   past its ceiling on the five cells of §1. Wrong if any fails.

## 6. The cost side

No wire change. B needs each shape's kind and rung (today `reply_shapes_s` returns durations only). C adds up to 0.5 s
of latency on expected frames. Nothing is foreclosed: the gap and detection paths are unchanged.

## 7. Gate

Owner go/no-go to [`DECISIONS.md`](../DECISIONS.md). Falsifier 1 is an instrument and may run before the gate.
