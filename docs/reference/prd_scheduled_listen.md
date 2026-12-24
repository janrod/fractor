# PRD — Scheduled listen (predicted-reply acquisition, the sync-cycle middle path)

Status: **PARKED — adversarial review verdict (2026-08-28), tiers 1–3 not built.** The
review found the design unsound as specified: the prediction models a fixed reply delay but
the real delay is a *protocol-path mixture* (normal decode vs anchor rescue vs recovery
windows — deterministic modes seconds apart, not jitter); the recording origin itself
jitters by ~±0.3 s (`sd.rec` has no start timestamp — the 0.3 s PTT allowance exists
because of exactly this), which alone exceeds the proposed window floor; a partial preamble
clamped at the window edge clears CFAR and accepts garbage timing with **no fallback**
(net-negative by ~two orders of magnitude at realistic residual spread); the CFAR reference
degenerates in windows ≤ 2×correlation-span; and the proposed sim gate is vacuous because
the harness has no wall clock. The guard-shrink step is a two-ended protocol change in the
reverted-turnaround's class and must be driven by the slot police's told `worst_span`, not
learned residual quantiles.

**What survives: the passive prediction-residual logger** (an instrument, ungated) — the
station computes the predicted reply time, runs the *unchanged* full-window acquisition,
and logs `(t_actual − t_predicted)` per decode. Built 2026-08-28 (`reply_at_s` /
`reply_pred_s` in the station's rx JSONL). It measures, with no survivor bias, everything
this design guessed at: the record-origin jitter, the reply-path mixture, and the guard
invariant's tail. Revisit only after a field outing's residual distribution exists, under
the review's six named conditions (see the review record in the repo history).

The original design follows, kept for the record.

## 1. Problem

Every turn pays a full-window acquisition even though the protocol *knows* approximately
when the reply comes: the listen window is derived from frame airtime, the turnaround is a
fixed constant, and ARDOP-style auto-timing (`_timing_payload`) already tells each end what
the other needs. The costs of not using that knowledge:

- The acquisition search covers the whole window (~all of `listen_s`) when the reply's
  start is predictable to well under a second — wasted search, and a wider surface for
  false locks.
- The guard (`listen_guard_s` = 1.0 s) is sized for *unknown* reply timing; a predicted
  window could shrink it, shortening every turn.
- The M3b compact ACK died on acquisition: a short frame cannot resolve the Schmidl-Cox
  plateau from a cold start. With timing known to ±100 ms, a short ACK needs far less
  preamble — the blocker is exactly the cold start.

PACTOR solves all three with a synchronous cycle — rejected here deliberately (commodity-OS
audio cannot promise slot determinism; the ladder spans 0.35–5184 s frames; a fixed cycle
forfeits burst adaptivity, our measured 2.16–3.32× (pre-2026-09-06 convention; retired 2026-09-07, `RESULTS.md` §goodput) edge — `model-sim`, i.e. `StatChannel`
plus the airtime `CostModel` rather than the PHY; see `RESULTS.md`'s evidence-class list). The prior-art lesson line offers
the alternative: *"fix the cycle so both ends know it, or measure the turnaround and tell
the peer what you measured."* We already do the telling; this PRD is the using.

## 2. Baseline copied, improvement made

**Baseline:** ARDOP's auto-timing handshake (already copied — the CONNECT carries measured
turnaround, tripled against corruption) and PACTOR's principle that reply timing is a
protocol constant, not a guess. **Improvement:** instead of *trusting* the schedule (hard
cycle, catastrophic on a missed slot), *prefer* it: search the predicted window first, fall
back to the full window on a miss. Graceful degradation is the whole design — on time →
cheap; late → today's behaviour, unchanged.

## 3. Design

### 3.1 The prediction

After a key-down ending at `t_tx_end`, the peer's reply is expected at

```
t_reply = t_tx_end + turnaround_s + peer_processing            (protocol constants)
w       = ±(jitter_margin + |clock_ppm| · elapsed)             (measured, not guessed)
```

`jitter_margin` starts at the measured PTT/audio spread (the field JSONL's `timing` events
give the real distribution per station; first estimate ~±0.4 s) and is **adapted from
observation**: each successful acquisition records `(t_actual − t_predicted)`; the window is
a rolling quantile of those residuals, floored at ±0.2 s. The prediction lives entirely in
the receiver — nothing new on the wire.

### 3.2 The search, three tiers (the escalation pattern again)

1. **Scheduled**: run acquisition with `search_start`/`search_stop` bounding the predicted
   window (the `estimate_cfo_timing` API already has `search_start`; add `search_stop`).
   Cost ∝ window fraction — a ±0.5 s window in an 8 s listen is ~12 % of today's search.
2. **Full-window fallback**: if the scheduled search's CFAR test fails, search the whole
   recording exactly as today. Nothing is ever lost relative to current behaviour; the
   fallback *is* current behaviour.
3. The acquisition gate's tiers (tone subtraction, IDLE CFAR) compose unchanged underneath.

### 3.3 What it unlocks, in order

1. **CPU**: in-session windows drop from ~0.16 s (post-gate) toward ~0.05 s — relevant to
   the weak-hardware goal, marginal on M-series.
2. **Guard shrink** (second step, own gate): with residuals measured on air, `listen_guard_s`
   can come down from 1.0 s toward the observed p99 — every turn shortens. Do **not** bundle
   this into the first build; it changes protocol timing and needs its own field evidence.
3. **Compact ACK revival** (third step, M3b): with timing known to ±100–200 ms, a short ACK
   frame's preamble budget shrinks by the plateau-resolution factor that killed it. Separate
   PRD once (1) and (2) have field data.

## 4. Risks, named

- **Prediction poisoning**: a wrong `clock_ppm` or a peer that re-derives its timing
  mid-session shifts `t_reply`; the scheduled search misses every time and every window
  pays tier 1 + tier 2 (≈ +12 % CPU, no correctness loss). Bounded by construction.
- **The reverted-feature shadow**: the runtime-adaptive turnaround died because it changed
  what both ends *assume*; scheduled listen changes only what one receiver *tries first*.
  That asymmetry is the design's safety argument — state it in review, test it in sim.
- **Burst-length variance**: the peer's burst length is not fixed (adaptive sizing), so
  `t_reply` predicts the *start* of the reply only. The scheduled window bounds
  `search_start/stop` of the preamble search, not the burst extent — the slot-extent bound
  already handles the rest.

## 5. Merge gates

1. Sim: timing-jitter injection sweep (±0…±2 s uniform and Gaussian) — delivered/close/
   key-downs must be **identical to baseline** at every jitter level (the fallback proves
   itself); CPU per window reported alongside.
2. The station sim gate 5/5 byte-identical with scheduled listen armed.
3. Field: one 400 m outing with `--scheduled-listen` on both ends; JSONL records
   predicted-vs-actual residuals; the residual distribution is the evidence for (or
   against) the guard-shrink step.
4. Turn tests green; no wire change (assert: frame format hash unchanged).
