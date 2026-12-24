# PRD — A6: acknowledgement state out of the data codeword

**Status: Closed — stopped at Step 0 (2026-10-06).** Chase improved session progress on 2 of 48 paired seeds (AWGN and `moderate`), below the kill line set below; no wire change. Evidence: [`chase_live_ab_2026-10-06.md`](../bench_results/chase_live_ab_2026-10-06.md). Was: **Gated GO (owner, 2026-10-06), Step 0 first.** The build is a wire change (frame v5), so
it proceeds only if Step 0's oracle measurement shows the change can pay. The existing
[`prd_byte_position_arq_v5.md`](prd_byte_position_arq_v5.md) is a different, ungated proposal; if
both are ever built, one becomes v6. Parent: [`link_layer_divergence_audit_2026-10-06.md`](link_layer_divergence_audit_2026-10-06.md) item A6.

## Problem

Every DATA frame carries live acknowledgement and report state: `ack_seq` (and the SACK bitmap
on non-DATA frames), `snr_q`, `doppler_q`, `end_of_turn`, `more_queued`, `burst_len`
([`../PROTOCOL.md`](../PROTOCOL.md) §5.1). A retransmission of the same chunk is therefore a
different codeword whenever any of that changed, and Chase combining, which sums the channel
LLRs of identical codewords, cannot add the two. Chase is built and fed on the deployed path, and
has delivered **0 bytes** in a live session at −5 dB@4k (15 genuine combines)
([`../bench_results/d4_chase_burst_shape_2026-09-22.md`](../bench_results/d4_chase_burst_shape_2026-09-22.md)).

## What the incumbents do

* **Mercury** never puts acknowledgement state in a data frame. It rides a separate control frame
  (DATAC16), so retransmissions replay `tx_window[].buf` byte-identical and Chase takes 0/130 to
  61/130 frames at −5.8 dB@3k ([`prior_art_arq.md`](prior_art_arq.md), "A third payoff").
* **PACTOR** separates data packets from its control signals; Memory-ARQ sums identical packets.
* **LTE** (not an HF incumbent, but the clearest statement of the principle) codes control
  (PDCCH) separately from data (PDSCH) and HARQ-combines the data only.

## What this repo already measured — and why Step 0 comes first

* Repeats are **already largely bit-identical**: 89–94% at rung 8 and 34–84% at rung 0
  (12 seeds × FER 0.05–0.40); the identity fields never moved once
  ([`../bench_results/d4_chase_burst_shape_2026-09-22.md`](../bench_results/d4_chase_burst_shape_2026-09-22.md)).
* **Eviction policy is not the binding constraint** (H3b closed negative: ~25 more combines and
  zero more delivered bytes; [`../bench_results/chase_ack_clear_2026-09-23.md`](../bench_results/chase_ack_clear_2026-09-23.md)).
* Four consecutive Chase diagnoses have overturned their predecessors.

So the premise of A6 — that codeword identity is what stops Chase delivering — is a hypothesis.
Building a wire change on it before measuring it would repeat that pattern.

## Step 0 — the oracle (laptop, ungated instrument)

In `passband-sim`, give the receiver a genie that makes every retransmission of a chunk
bit-identical to its first transmission (volatile header fields frozen at first send), keep
everything else shipped, and measure delivered bytes and session completion against the shipped
receiver: rung 8 and rung 4, `moderate` and `flutter`, −6…0 dB@4k, ≥ 24 paired seeds.

**Kill line, written before the run:** if the oracle's delivered bytes are within 10% of shipped
at every point, or its session completion gains fewer than 3 seeds in 24 anywhere, codeword
identity is not the blocker; A6 stops, and the result goes to `LESSONS.md` "Dead ends".

## Solution, if Step 0 clears the kill line

Copy Mercury's split. Frame v5:

* **DATA frames carry only codeword-stable fields**: version, type, `seq`, `rate_idx`,
  `session_id`, `more_fragments`, `compressed`, `stream_complete`, length, payload, CRC.
* **Each burst ends with one control frame (the trailer)** carrying `ack_seq` + SACK, `snr_q`,
  `doppler_q`, `end_of_turn`, `more_queued` and the burst's frame count. It is the handoff, so
  the A1/A3 announced-end path moves to it.
* **The announced burst length survives a lost trailer** only if DATA frames still say where the
  burst ends. Keep a *stable* slot index and count in DATA by replaying whole bursts verbatim
  (Mercury's window replay) where a burst is resent unchanged, and accept that a reshaped burst is
  a new codeword. Step 0's oracle measures exactly the verbatim case, so this is priced, not
  assumed.

**Cost.** One trailer frame per burst: on rung 8 a 1.99 s key-down against a 12.6 s 8-frame
burst (+16%), +8% at 16 frames; less on faster rungs. A wire break: v4 and v5 stations do not
interoperate, and the 63-session real-HF corpus stays decodable only by the v4 parser, which must
be kept. **Fold-in candidates**, each its own decision: P7's permuted known bits (the next 0.5 dB
of known-bit decoding needs a wire change too), and longer coherent codewords (BACKLOG N4).

## Checks for the build (after Step 0)

C1 protosim standing matrix: no session completes less often, 0 integrity failures. C2 paired
`passband-sim` at −6…0 dB: delivered bytes within the oracle's measured gain. C3 the trailer's
loss leaves the A1/A3 reply path working (the announced end is still known). C4 a bench session
v5 ↔ v5 delivers CRC-verified.
