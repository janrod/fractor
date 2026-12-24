# PRD — the acknowledgement-state clear, and whether Chase can ever pay

**Status: CLOSED NEGATIVE 2026-09-23.** The gate was taken, option B was measured, and it does
not move delivered bytes —
[`chase_ack_clear_2026-09-23.md`](../bench_results/chase_ack_clear_2026-09-23.md). Narrowing the
clear preserves 35 accumulators and turns them into 25 extra combines that deliver **nothing**;
removing the clear entirely (`evict_none`) is **significantly worse** at −5 dB, p = 0.000. §3's
own rule applies: *"If item 1 does not move delivered bytes, close this the way D4 was closed."*

**And §2.1's warning landed on this PRD.** It said *"this is the third consecutive Chase
diagnosis to overturn its predecessor… treat any mechanism proposed here as a hypothesis until
an arm confirms it, **including this one**."* It is now the fourth. The mechanism is that at
these SNRs a combine of two failed looks usually still fails, so **which** accumulators survive
is not the binding constraint — nothing about eviction policy is.

**Where the lever actually is:** a failed frame is short by a median of 2.5% (AWGN) to 9.3%
(fading) of a frame ([`shortfall_distribution_2026-09-23.md`](../bench_results/shortfall_distribution_2026-09-23.md)).
Chase re-adds the *same* codeword; incremental redundancy sends *new* parity and recovers
77–100% of failures for that. `fec.harq.IRReceiver` is built, tested and `parked`.

The original PRD follows unchanged.

Owner: pending. Date: 2026-09-22. Evidence class: `sim` / `passband-sim`.

**What this decides.** `AdaptiveLink.transmit` clears **every** Chase accumulator whenever the
outgoing acknowledgement signature `(ack_seq, seq)` changes (`arq/link.py:897`,
`self._combiners.clear()`, counted by `chase_evictions`). This PRD asks whether that clear
should be **narrowed** rather than total. It is receiver-side state, so no wire change — but
the clear is guarding a **correctness** property, not covering a defect, and narrowing it
trades a guarantee for throughput. That makes it a design gate, not a defect fix.

---

## 1. Research

### 1.1 Chase works, when the repeat survives to be combined

Measured 2026-09-22 on the flown path (`AdaptiveLink` anchor, rung 8, burst 4 × 40 B, 4
looks, 40 paired seeds, AWGN@4k, `docs/bench_results/d4_chase_burst_shape_2026-09-22.md`):

| SNR@4k | shape held | shape changes | no combining |
|---|---|---|---|
| −4.5 | 6360 B | 5880 B | 5880 B |
| **−5.0** | **5880 B** | 640 B | 560 B |
| **−6.0** | **2760 B** | 0 B | 0 B |

At −6 dB the difference between a combiner that can accumulate and one that cannot is
**2760 bytes against zero.** Chase is not a marginal optimisation on this waveform; below the
waterfall it is the difference between delivery and silence.

### 1.2 But the accumulator is usually already gone

The same work classified **2161 real DATA repeats** against what `AdaptiveLink` would
actually do with each. The headline the project has been quoting — repeats are **89–94%
bytes-identical at rung 8, 34–84% at rung 0** — is a precondition, and it is **far from
sufficient**. Once the receiver's own eviction rules are applied, the repeats Chase can
actually stack are:

* **32–49% at rung 8**
* **0–36% at rung 0**

The gap is this clear. It discards **26–90% of repeats that were already bit-identical.**

### 1.3 And `burst_len` — the thing everyone blamed — is not the cause

Of those 2161 repeats, **zero** were blocked by the announced `burst_len` alone with a live
accumulator in the right slot. The reason is structural: **the burst reshapes only when the
receiver received something new, which is exactly what moves its outgoing `(ack_seq, seq)`
and clears every accumulator.** One event, two consequences, so `burst_len` never becomes the
binding constraint. Even with the clear removed, only **5.3%** of evicted repeats differ by
`burst_len` alone. D4 is closed on that evidence (`prd_pedestal_2026-09-21.md` §8).

**So the clear is the whole remaining Chase lever, and nothing else is.**

### 1.4 What the clear is for — and why it is not a defect

Cross-sum prevention. A Chase accumulator holds soft channel observations for **one
codeword**; summing observations of *different* codewords produces confident nonsense, and
the CRC is the only thing standing behind it. When the receiver's frontier advances, what
occupies a given `(rung, slot)` may no longer be what occupied it before, so clearing on the
ack signature is a **sound** conservative rule: it cannot cross-sum because it never keeps
anything across a frontier move.

That is a deliberate correctness choice. It is also **far stronger than it needs to be** —
it discards accumulators whose codeword demonstrably did not change.

### 1.5 Prior art — what the incumbents do instead

PACTOR has run Memory-ARQ since P1, storing soft values and correlating later copies, and
**separates data from control precisely so a repeat can be bit-identical while the
acknowledgement stays current** (`prior_art_arq.md`). Mercury runs a separate control
channel for the same reason. Neither solves cross-summing by discarding memory on every
acknowledgement; both solve it **structurally**, by making the repeated object independent
of the changing one.

**So the baseline to copy is not a smarter clear. It is a repeat whose identity does not
depend on the acknowledgement at all** — and frame v4 moved us away from that by putting
per-frame, per-burst state inside the repeated codeword.

---

## 2. Solution, on paper

Three options, in increasing order of what they disturb.

* **A — key the accumulator by codeword identity, and clear on mismatch.** Content-address
  the memory: an accumulator survives a frontier move if what arrives in its slot is the same
  codeword, and is discarded the moment it is not. Cross-summing becomes **structurally
  impossible** rather than defended-against, which is strictly stronger than today's rule.
  The hard part is naming the identity: the receiver does not know what codeword it is
  looking at until it decodes, which is the thing that failed. Candidates are the decoded
  frame header's `(session_id, seq, rate_idx)` on any look that decodes far enough to read
  it, or a short hash the sender already puts on the wire — the latter is a **wire change**
  and would need its own gate.
* **B — narrow the clear to the slots the frontier actually invalidated.** Keep the
  signature trigger but evict only accumulators whose slot the advancing `ack_seq` covers,
  instead of `clear()`ing all of them. No wire change, no new identity concept, and it is a
  small edit. It does not make cross-summing impossible; it makes it *no more possible than
  today* while keeping the accumulators the frontier did not touch.
* **C — leave it.** Chase stays inert below the waterfall, and the 2760-bytes-against-zero at
  −6 dB stays unavailable.

**Recommendation: measure B first.** It is the only option whose safety argument is
"no weaker than today", it needs no wire change, and if it does not recover a large share of
the 26–90% then A's extra machinery is not worth designing.

### 2.1 Cost side

* **A CRC-guarded failure is not a silent one** — a bad combine fails the CRC and the frame
  retransmits, which is why this is throughput risk rather than corruption risk. But
  `docs/reference/prd_turn_protocol.md` M4 already recorded 15 genuine combines delivering
  **0 bytes** at −5 dB, so "it fails safe" is not the same as "it is free".
* **This is the third consecutive Chase diagnosis to overturn its predecessor** — the
  telemetry-bytes theory, then `burst_len`, now the clear. Treat any mechanism proposed here
  as a hypothesis until an arm confirms it, including this one.
* Option A's wire-borne identity would foreclose nothing, but it re-opens exactly the
  question v4 spent a wire break to settle.

### 2.2 What it forecloses

Nothing structural. Option B is reversible in one line.

---

## 3. Review, adversarially — the measurements that would prove this wrong

1. **Does narrowing the clear recover delivered bytes, on the flown path?** The D4 harness
   already has the arms: held-shape is the upper bound, forced-change is today. Add a third
   arm with the narrowed clear and measure **delivered bytes** at −5 and −6 dB@4k, paired on
   identical frames and seeds. **If narrowed lands on forced-change rather than on held, the
   clear was not the binding constraint either** and this closes like D4 did.
2. **Does it ever cross-sum?** Instrument for a combine that passes the combiner and fails
   the CRC, and compare the rate against today's. A narrowed clear that recovers throughput
   *and* raises CRC failures has moved the cost rather than removed it.
3. **At rung 0, not just rung 8.** The stackable fraction is **0–36% at rung 0** against
   32–49% at rung 8, so rung 0 is where the clear costs most and where a fix must show.
4. **Against the tap-lead work.** Both change how often a frame decodes on a fading path, and
   Chase's value depends on the failure *pattern*, not just the rate. Measure with the lead
   off, since that is the shipped default.

**If item 1 does not move delivered bytes, close this the way D4 was closed.**

---

## 4. The decision

**Go / no-go on measuring option B** — a narrowed eviction, receiver-side, behind the D4
harness's existing arms. Option A is not proposed for build; it is recorded so that a
positive result on B has somewhere to go.

Recorded rather than taken: `arq/link.py` is untouched.

## Sources

`docs/bench_results/d4_chase_burst_shape_2026-09-22.md` (§1.1–1.3),
`arq/link.py:885–900` (the clear and its `chase_evictions` counter),
`docs/reference/prd_turn_protocol.md` M4 (the two earlier Chase diagnoses, both overturned),
`docs/reference/prior_art_arq.md` (§1.5), `docs/reference/prd_pedestal_2026-09-21.md` §8 D4.
