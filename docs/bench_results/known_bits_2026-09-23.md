# Known-bit decoding is worth 0.02 dB on the mid rung — the 2–3.5 dB needs a wire change

**Evidence class:** `passband-sim` · `ccir_moderate`, 128 seeds, k9_r13 convolutional payload
**Harness:** `scripts/run_known_bits.py --leg sweep` on the **unmerged** branch
`ws-p/p7-known-bits` · raw: `results/p7_sweep.json` in that worktree

## What the tracker claimed

WS-P **P7** has stood as *"the biggest unclaimed lever. **2–3.5 dB, receiver-only, no wire
change.** FT8 measures 3.3 dB on the ITU channel whose parameters are exactly
`ccir_moderate`… our position is structurally better than FT8's, because `snr_q`/`doppler_q`/
`ack_seq`/`seq`/`session_id`/`rate_idx` were measured to never move once, so ours are known
exactly."*

The bits really are known. The claim that follows from it is wrong.

## Result — SNR at FER 0.10, and the gain over the no-knowledge control

Sanity first: all 17 arms error-free at high SNR on both rungs.

**Mid-ladder rung, k = 972** (control 10% point −10.19 dB@4k):

| arm | known bits | of block | 10% point | **gain** |
|---|---|---|---|---|
| `static` (17 b) | 17 | 2% | −10.19 | **0.00 dB** |
| `session` (41 b) | 41 | 4% | −10.19 | **0.00 dB** |
| **`header` (72 b — the realistic claim)** | 72 | 7% | −10.21 | **0.02 dB** |
| `head0.5` (contiguous) | 486 | 50% | −10.44 | 0.25 dB |
| `head0.75` (contiguous) | 729 | 75% | −10.74 | 0.55 dB |
| `spread0.5` (same count, spread) | 486 | 50% | −11.66 | **1.47 dB** |
| `spread0.75` (same count, spread) | 729 | 75% | −12.15 | **1.96 dB** |
| `perm_header` (72 b, spread) | 72 | 7% | −10.52 | **0.33 dB** |

**Shipped crawl rung 16, k = 96** (control −12.48 dB@4k) — where the same 72 header bits are
**75% of the block** rather than 7%:

| arm | known bits | of block | 10% point | **gain** |
|---|---|---|---|---|
| `header` | 72 | 75% | −13.32 | **0.83 dB** |
| `spread0.5` | 48 | 50% | −14.47 | 1.99 dB |
| `spread0.75` | 72 | 75% | −15.48 | **3.00 dB** |
| `perm_header` (same 72 bits, permuted) | 72 | 75% | −15.48 | **3.00 dB** |

## What it says

**1. On the rung that carries traffic, known-bit decoding is worth nothing.** 0.02 dB at
k=972. The header is a fixed 72 bits and the block is 972, so the knowledge is 7% of the
codeword — and it sits in a contiguous prefix, which is the least useful place to put it.

**2. Placement dominates count, and it is not close.** The same 729 bits are worth 0.55 dB
contiguous and 1.96 dB spread — **3.6×**. At 72 bits on rung 16, permuting turns 0.83 dB into
3.00 dB. A Viterbi decoder gains where a constraint prunes a surviving path; a known prefix
mostly re-confirms a path the code has already resolved, then leaves the rest of the trellis
untouched.

**3. So the 2–3.5 dB is real but it is NOT receiver-only.** Reaching it means permuting the
information bits before the encoder so the known ones land spread through the codeword —
a **wire change**, and an owner gate. The tracker's "no wire change" was the load-bearing
half of the claim and it does not survive.

**4. The FT8 comparison was apples to oranges.** FT8's a-priori bits are spread across its
codeword by construction; ours sit in a header prefix. "Our position is structurally better
than FT8's" compared *how well the bits are known* and skipped *where they sit*, which is the
term that actually matters.

**5. The one place it pays today is the short-block crawl family** — 0.83 dB on rung 16,
free, receiver-only, because at k=96 the header is most of the block. That is a real if
modest gain on rungs that already have real-path evidence.

## What this does NOT establish

* No false-decode risk measured here. The `risk` and `risk_deep` legs exist in the harness
  and were not run; claiming a known-bit constraint is safe needs them, because clamping a
  bit the transmitter did not actually send is how a-priori decoding fails.
* `ccir_moderate` only, one code (`k9_r13`), two block sizes.
* The permuted arms are a **counterfactual**, not an implementation: they measure what a
  permutation would be worth, not a permutation this repo has.
* The harness and mechanism live on `ws-p/p7-known-bits`, which is **not merged** — it
  predates rung 19 and the fine-CFO stage and conflicts substantially on `modem/split_baud.py`.
