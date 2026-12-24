# P9 at constant airtime: order × block × code inside the 64 s cap, like-for-like against rung 18

**Evidence class:** `passband-sim` · `ccir_moderate` + 8 Hz dial offset (the crawl surface's own
channel), own acquisition, never genie timing · bisection to 0.5 dB at 64 seeds per evaluated
point, decision points confirmed at 128 paired seeds
**Harness:** `scripts/run_p9_constant_airtime.py` · raw: `results/p9_constant_airtime/*.json`
**Ladder change proposed:** none. Anything here that beats a shipped rung is a candidate for an
owner gate, with its evidence, and nothing more.

## The question

WS-P P9's own next step, verbatim: *"order vs rate at CONSTANT airtime, ≥64 seeds with bisection
not a first-failure walk, then the like-for-like question against rung 18."* Restated as three
measurable questions:

1. At **rung 18's own block (96 bits) and airtime (45.80 s)**, does any (FSK order, repetition,
   base code) beat its shipped m=2 R3 k9_r13 geometry? That is the like-for-like question: same
   payload bytes per keyed second, deeper floor or not.
2. **Inside the 64 s cap**, what is the deepest FER ≤ 0.10 floor a block reaches, and at what
   payload rate — with the block size (77 / 96 / 100 / 192 / 972 bits) as the governing axis
   P9 identified?
3. Does the (240,100) QC-LDPC — FST4's block and rate, the code P9 once said was missing — move
   the floor when it replaces the k9_r13 convolutional payload behind the same preamble?

## What P9's own row says not to repeat, and how this harness avoids it

Three of P9's measurements were discarded (`prd_p9_airtime_for_depth.md`):

| discarded | why it was wrong | here |
|---|---|---|
| swept `rung_config(19)` at `message_len=96` | rung 19 flies k=972; the baseline could not reach FER ≤ 0.10 anywhere | every arm names its block; the run is **gated on reproducing both rung 19's −11.0 and rung 18's −20.0 crossings** before any other number is read |
| halved `payload_baud` with `payload_tone_spacing` fixed | each arm was a different comb, not a slower clock | every arm keys its tones at **exactly 1/T** (`spacing = fs/sps`), phase-continuous |
| order at fixed baud: m=32/8/2 ran 41.6/66.9/196 s | an airtime comparison, not an order one | every arm in a family keys **the same payload airtime**, so at a fixed block the energy per information bit is identical across arms at every SNR |

The last point is what makes the grid interpretable: within a family, Eb/N0 at a given SNR@4k is
the same number for every arm, so an arm-to-arm floor difference is purely how well the waveform
spends that energy. The threshold method is bisection on SNR to 0.5 dB with a contiguous-pass rule
(a lucky deep point below a failing one is never a floor), 64 seeds at every evaluated point, and
P(acquire) — preamble timing within a quarter preamble symbol of the truth — reported beside
P(decode) at every point (T7's split), so an acquisition-limited floor is visible as such.

## Falsifiers, written before the sweep ran

* **F0 (gate).** `cal-r19` must cross FER 0.10 within 0.75 dB of the published −11.1 dB and
  `cal-r18` within 0.75 dB of the published −20.3 dB. Otherwise nothing below means anything.
* **F1 (order at rung 18's own airtime).** If no `r18air` arm is deeper than `cal-r18` by ≥ 0.5 dB
  with McNemar p < 0.05 at 128 paired seeds, rung 18's m=2 R3 geometry is already at this family's
  optimum at −20 dB and the order lever is dead there — P10's "binary wins at 4 bps" generalises.
* **F2 (the cap).** If no arm with k ≥ 96 reaches FER ≤ 0.10 at ≤ −21.0 dB@4k inside 64 s — a full
  dB deeper than rung 18, less than the 1.67 dB its extra energy predicts at constant efficiency —
  the cap buys no depth beyond rung 18 and the like-for-like verdict is: rung 18 stands.
* **F3 (block size).** `cap77` carries 0.96 dB more energy per bit than `cap96`. If its best arm is
  not deeper than `cap96`'s best by more than that, a short block buys nothing beyond energy per
  bit, and FST4's 77 bits is not what buys its 23 dB span.
* **F4 (the code).** If the (240,100) LDPC arms are not within 1 dB of the k9_r13 arms at the same
  (m, R, airtime), the base code is not what separates this family from FST4's ~4.2 dB Eb/N0.
* **F5 (acquisition ceiling).** If P(acquire) at the deepest floors falls below 0.9 while
  P(decode | acquire) stays above 0.9, the floor is the preamble's, and the `L384` arm must
  recover it; if it does not, the preamble bounds depth inside the cap.

## The arms

Held on every arm: the shipped L192 m=2 preamble at pre-baud 4000/168 (bit-identical to rungs
16–21's, the only component with `real-HF` evidence; the two `L384` arms say so in their key),
`ccir_moderate` with the surface's 8 Hz dial offset, 1.0 s lead / 0.5 s tail noise, `fs = 4000`.

| family | k | payload s | key-down s | payload bytes (v4 header) | grid |
|---|---|---|---|---|---|
| `cal` | 972 / 96 | shipped | 25.56 / 45.80 | 110 / 1 | rungs 19 and 18 from `rung_config`, byte for byte |
| `r18air` | 96 | 37.44 | 45.80 | 1 | m ∈ {2,4,8,16,32} × R, k9_r13; plus k7_r14 at three shapes |
| `cap96` | 96 | 55.0 | 63.3 | 1 | m ∈ {2,4,8,16,32} × R, k9_r13; k7_r14 ×2; L384 ×2 |
| `cap77` | 77 | 55.0 | 63.3 | **0** | four shapes |
| `cap192` | 192 | 55.0 | 63.3 | 13 | five shapes |
| `cap972` | 972 | 55.0 | 63.3 | 110 | m32 R1 (rung 19's geometry slowed 3.2×), m16, m8 |
| `ldpc` | 100 | 37.44 and 55.0 | 45.80 / 63.3 | 1 | (240,100) QC-LDPC, sum-product BP, three + five shapes |

Every payload comb is exactly orthogonal on the 1/T grid, inside Nyquist, and phase-continuous;
every key-down is inside `MAX_ROBUST_FRAME_AIRTIME_S = 64.0` (asserted in
`scripts/tests/test_p9_constant_airtime.py`, printed by `--leg geometry`). Payload bytes follow
`arq.frame.Frame.max_payload_bytes(k) = (k − 88) // 8`: a 77-bit block carries **nothing** under
the shipped header, so `cap77` answers "how deep" and not "how much".

## Sanity and calibration

All 54 arms decode a known-good input at +10 dB@4k: **FER 0.000, P(acquire) 1.00** on every one
(8 seeds each). F0, 64 seeds per point:

| arm | −10.5 / −19.5 | −11.0 / −20.0 | −11.5 / −20.5 | −12.0 / −21.0 | crossing | published |
|---|---|---|---|---|---|---|
| `cal-r19` (rung 19) | 0.000 | 0.062 | 0.125 | 0.250 | **−11.3** | −11.1 |
| `cal-r18` (rung 18) | 0.031 | 0.047 | 0.109 | 0.203 | **−20.43** | −20.3 |

**F0 held.** Both shipped rungs reproduce their published crossings within a quarter of a dB.

## Headline

**Rung 18 is beaten like-for-like, and the lever is the preamble, not the payload.** At rung 18's
own 96-bit block and 45.80 s key-down — one payload byte per keyed 45.8 s, exactly its rate —
`pre-r18air-L384-m8-R2` (an L384 preamble paid for out of the payload, m=8 R2 at 141 ms symbols)
holds **FER 0.062 at −22.5 dB@4k over 128 seeds** where rung 18 reads 0.750; paired McNemar
**88:0, p < 1e-20**. Its FER ≤ 0.10 floor is **−22.5 dB against rung 18's −20.0** (crossing
−22.70 against −20.34: 2.4 dB), at 8.37 dB Eb/N0 against 11.93. Inside the 64 s cap the deepest
floor is **−23.5 dB** (64 seeds; −23.0 confirmed at 128) on a 96-bit block with an L384 preamble
(`pre-cap96-L384-m8-R4`, 0.126 payload bps per key-down) — and a 77-bit block reaches exactly the
same depth carrying nothing.

Why the preamble: on every L192 arm at both airtimes, **1 − P(acquire) is the FER.** At −22 dB
the shipped L192 preamble acquires 0.81 of the time and every m ≥ 4 payload decodes 1.00 of the
time it is acquired (`p_decode_given_acq`, 64 seeds, 20 arms). The 64 s cap's extra 1.67 dB of
energy per bit bought the `cap96` family 0.0–0.2 dB over `r18air` because none of it reaches the
acquirer. Doubling the preamble moves P(acquire) at −22 dB from 0.81 to 1.00 and at −23 from 0.69
to 0.95, and that is the whole gain.

## Falsifier verdicts

| | verdict | evidence |
|---|---|---|
| F0 gate | **held** | rung 19 crossing −11.3 (published −11.1), rung 18 −20.43 (−20.3), 64 seeds |
| F1 order at rung 18's airtime | **did not fire, narrowly** | m=4 arms are 0.6–0.8 dB deeper than the shipped m=2 R3 (`r18air-m4-R3` FER 0.094 vs 0.227 at −21, 17:0, p < 0.001, 128 seeds) — but every L192 arm is then acquisition-capped at −21.0, so the payload gain is invisible beyond it |
| F2 the cap | **did not fire** | k=96 reaches −22.5 (128 seeds) and −23.5 (64) inside 64 s with L384; at L192 the best is exactly −21.0 (`cap96-m4-R2`, 0.094 at 128), i.e. the airtime bought nothing on the shipped preamble |
| F3 block size | **fired** | `cap77-L384-m4-R4` vs `cap96-L384-m4-R4`, matched shape: crossings −23.74 vs −22.88, **0.86 dB for the 0.96 dB of energy per bit** the shorter block carries (paired 13:4, p = 0.049 at −23; 5:2, p = 0.45 at −22.5). A short block buys its Eb and nothing more; FST4's 77 bits is not a mechanism |
| F4 the code | **fired** | (240,100) QC-LDPC vs k9_r13 at the same (m4, R4, L384, 63.3 s): FER 0.047 vs 0.047 at −22.5 (5:5, p = 1.0), 0.102 vs 0.117 at −23 (10:8, p = 0.82); at rung 18's airtime `ldpc-r18air-m4-R3` −20.89 vs conv −21.07. The base code is not what separates this family from FST4 |
| F5 acquisition ceiling | **fired, and then closed by L384** | L192: P(acq) 0.93/0.88/0.81/0.69 at −20.5/−21/−22/−23 (`cal-r18`, 128 seeds) with P(decode \| acq) = 1.00 on every m ≥ 4 arm to −22. L384: 1.00/1.00/0.98/0.95. L576 buys nothing more at m4-R4 (−22.77 vs −22.88, 6:4 / 10:15, p = 0.75 / 0.42) because at 39 s of payload the payload is the limit again (P(decode \| acq) 0.90 at −23) |

## What the grid says about shape, at fixed energy

Within a family every arm has the same Eb/N0 at every SNR, so these are pure waveform effects.

* **Binary loses.** At L384 / 45.8 s, `m2-R3` reaches −19.5 against `m4-R3`'s −21.5 (FER 0.289
  vs 0.008 at −20.5, 37:1, p = 3e-10). With the acquisition ceiling removed the shipped binary
  payload is the worst arm in the family, and P(decode | acq) is what falls (0.88 at −20.0). P10's
  "binary wins at 4 bps" does not survive an equal-airtime, acquisition-unlimited comparison at
  this rate; its binary winner was 78 ms symbols against 233 ms ones, an interaction with symbol
  length, not with order.
* **Slowing the clock beats repeating.** `L384-m4-R1` (188 ms symbols) vs `L384-m4-R3` (63 ms):
  FER 0.031 vs 0.203 at −22.0, 23:1, p = 3e-6. Same block, code, order, airtime, energy. P9's
  mechanism, measured at 972 bits on 2026-09-26, holds at 96.
* **But not without limit.** m=4 at 240 ms symbols (`r18air-m4-R1`) is no better than at 80 ms
  once acquisition caps both; `m8-R2` at 141 ms is the best confirmed shape at 45.8 s and `m8-R4`
  at 113 ms the best at 63.3 s (vs m4-R4 at 75 ms, 13:4, p = 0.049 at −23). The optimum sits
  around **m = 4–8 at 110–190 ms symbols**; m = 16/32 and R ≥ 8 (short symbols) lose 0.3–1 dB, and
  `m32-R16` at 37 ms is the worst non-binary arm. Mechanism not established here either.
* **k7_r14 is not better than k9_r13** at any shape (−19.6…−20.8 vs −20.4…−21.2 at 45.8 s).
* **The 1/T comb costs nothing at m=2**: `r18air-m2-R3` (spacing 25 Hz, phase-continuous) is
  indistinguishable from the shipped 120 Hz rung 18 at all six confirm points (p = 0.27–1.0).

## Block size: the deepest floor inside 64 s, and what it carries

| block | best arm (63.3 s key-down) | floor | crossing | Eb/N0 | payload B / frame | payload bps / key-down |
|---|---|---|---|---|---|---|
| 77 | `pre-cap77-L384-m4-R4` | −23.5 (64) / −23.0 (128) | −23.74 | 10.37 | **0** | 0 |
| 96 | `pre-cap96-L384-m8-R4` | **−23.5** (64) / −23.0 (128) | −23.70 | 9.41 | 1 | 0.126 |
| 100 (LDPC) | `pre-ldpc-cap-L384-m4-R4` | −22.5 (128) | −22.99 | 10.23 | 1 | 0.126 |
| 192 | `pre-cap192-L384-m4-R2` | −21.0 (128) | −21.14 | 8.89 | 13 | 1.64 |
| 972 | `cap972-m32-R1` | −16.5 (64) | −16.55 | 7.05 | 110 | 13.9 |
| *rung 18, shipped* | `cal-r18`, 45.8 s | −20.0 | −20.34 | 11.93 | 1 | 0.175 |
| *rung 19, shipped* | `cal-r19`, 25.6 s | −11.0 | −11.30 | 7.50 | 110 | 34.4 |

Two things this table says. **Depth is bought with energy per bit and the efficiency falls as the
block shrinks**: from 972 to 77 bits the floor moves 7.2 dB for 11.0 dB of Eb, and Eb/N0 at the
floor climbs 7.05 → 8.89 → 9.41 → 10.37. The short block is the *less* efficient one, which is the
ordinary coding-length penalty; P9's "block size is the governing variable" is true only in the
sense that a smaller block has more energy per bit inside a fixed key-down. **And the k=972 arm is
the P9 mechanism continued past the cap**: rung 19's own m32 R1 geometry slowed 3.2× goes from
−11.3 to −16.55 for 5.05 dB of energy — efficiency held to 0.2 dB — and carries 110 bytes at
−16.5 dB in 63 s, which no shipped rung does (rung 17 carries one byte there).

Against FST4-60 (77 bits, 51.8 s, −30.1 dB@4k at 50% decode on AWGN): the 77-bit arm here is
−23.7 dB at FER ≤ 0.10 on `ccir_moderate` with an 8 Hz offset and own acquisition, 6.4 dB short.
`prior_art_phy.md` §3 concedes ~2 dB for criterion and channel; the remaining ~4 dB is the Eb/N0
gap (10.4 against ~4.2) and F3/F4 say neither the block nor the code is where it lives.

## The like-for-like candidate, stated with its costs

**`pre-r18air-L384-m8-R2`**: k=96, k9_r13, m=8, R=2, 7.09 baud (141 ms symbols, spacing 1/T,
phase-continuous), L384 preamble, 45.76 s key-down — rung 18's block, airtime and payload bytes.
Floor **−22.5 dB@4k**, FER 0.062 at 128 seeds (0.156 at −23.0), P(acq) 0.98, Eb/N0 8.37 dB,
−26 dB width 643 Hz. `pre-r18air-L384-m4-R1` is within noise of it (0.102 vs 0.062 at −22.5,
9:4, p = 0.27) and `pre-r18air-L288-m4-R3` reaches −22.0 with the shorter preamble.

**This is a candidate, not a ladder change**, and the cost side is real:

1. **It changes the acquisition preamble.** L192 m=2 at 23.8 baud is the one component with
   `real-HF` evidence (63 sessions, 9212 km); every rung-18 decode on air is L192. An L384 pattern
   is `make_preamble_pattern(2, 384, seed)`; whether its first 192 symbols are the L192 pattern is
   not asserted here, and the acquirer's behaviour on a real receiver's AGC at −22 dB is unmeasured.
2. **Receive CPU**: the acquirer's correlation is over twice the symbols per window, on every
   window that decodes nothing.
3. **Bandwidth**: 643 Hz at −26 dB against rung 18's 287. The number is the preamble's own
   splatter (its 120 Hz comb at 23.8 baud is phase-discontinuous, −26 dB edges 167–810 Hz) and
   it sets the whole-burst width whenever the payload's per-tone PSD stops dominating the peak —
   so every L384 arm, and most slow M-ary L192 arms, read 619–643 Hz. Legal everywhere (≤ 2800),
   but the preamble is now the width-setting term, and P8's continuous-phase fix does not apply
   to it without touching the validated comb.
4. **Every number is `passband-sim` on one channel** (`ccir_moderate`, 1 ms / 0.5 Hz, 8 Hz
   offset). No `good`/`poor`/flutter column, no real path.
5. Payload-bit pricing does not change the verdict: both carry one byte per 45.8 s; on the
   shape table rung 18's 0.32% of Shannon on payload becomes 0.55% (see % C payload below).

What it does not do: carry more. Inside the cap, more payload per frame costs depth at the
ordinary Eb rate — 13 bytes at −21.0, 110 at −16.5.

## Every arm

Floors are the deepest contiguous FER ≤ 0.10 point on a 0.5 dB grid; `(n)` is the seed count at
that point (128 where the confirm leg re-measured it, else 64). Crossing is interpolated between
the floor and the next failing point. Eb/N0 is on the payload info rate (preamble excluded, the
repo's convention). `bw26` is the whole key-down over 20 frames at nperseg 8192, the
`BW_SPLIT_BAUD_HZ` convention (reproduces rung 18 = 287.1, rung 19 = 1219.7). `% C` is the
rate over Shannon capacity in `bw26` at the floor, on block bits and on payload bits
(`payload_bit_pricing_2026-09-27.md`).

| arm | k | code | m | R | T_sym ms | key-down s | block bps | payload B | payload bps | floor dB | FER@floor (n) | P(acq) | crossing | Eb/N0 dB | bw26 Hz | %C block | %C payload |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| cal-r19 | 972 | k9_r13 | 32 | 1 | 29.2 | 25.56 | 38.024 | 110 | 34.425 | -11.0 | 0.062 (64) | 1.00 | -11.30 | 7.50 | 1220 | 9.33 | 8.45 |
| cal-r18 | 96 | k9_r13 | 2 | 3 | 40.0 | 45.8 | 2.096 | 1 | 0.175 | -20.0 | 0.047 (64) | 0.97 | -20.34 | 11.93 | 287 | 3.88 | 0.32 |
| r18air-m2-R1 | 96 | k9_r13 | 2 | 1 | 120.0 | 45.8 | 2.096 | 1 | 0.175 | -20.5 | 0.047 (64) | 0.97 | -20.78 | 11.43 | 286 | 4.32 | 0.36 |
| r18air-m2-R3 | 96 | k9_r13 | 2 | 3 | 40.0 | 45.8 | 2.096 | 1 | 0.175 | -20.0 | 0.031 (64) | 0.98 | -20.44 | 11.93 | 286 | 3.88 | 0.32 |
| r18air-m2-R6 | 96 | k9_r13 | 2 | 6 | 20.0 | 45.8 | 2.096 | 1 | 0.175 | -19.5 | 0.047 (64) | 0.98 | -19.93 | 12.43 | 286 | 3.49 | 0.29 |
| r18air-m4-R1 | 96 | k9_r13 | 4 | 1 | 240.0 | 45.8 | 2.096 | 1 | 0.175 | -21.0 | 0.094 (64) | 0.91 | -21.10 | 10.93 | 405 | 4.75 | 0.40 |
| r18air-m4-R3 | 96 | k9_r13 | 4 | 3 | 80.0 | 45.8 | 2.096 | 1 | 0.175 | -21.0 | 0.094 (128) | 0.91 | -21.07 | 10.93 | 500 | 4.72 | 0.39 |
| r18air-m4-R6 | 96 | k9_r13 | 4 | 6 | 40.0 | 45.8 | 2.096 | 1 | 0.175 | -21.0 | 0.094 (64) | 0.91 | -21.04 | 10.93 | 500 | 4.72 | 0.39 |
| r18air-m8-R2 | 96 | k9_r13 | 8 | 2 | 180.0 | 45.8 | 2.096 | 1 | 0.175 | -20.5 | 0.070 (128) | 0.93 | -20.88 | 11.43 | 643 | 4.19 | 0.35 |
| r18air-m8-R4 | 96 | k9_r13 | 8 | 4 | 90.0 | 45.8 | 2.096 | 1 | 0.175 | -21.0 | 0.094 (64) | 0.91 | -21.03 | 10.93 | 643 | 4.68 | 0.39 |
| r18air-m8-R8 | 96 | k9_r13 | 8 | 8 | 45.0 | 45.8 | 2.096 | 1 | 0.175 | -20.5 | 0.047 (64) | 0.95 | -20.78 | 11.43 | 572 | 4.20 | 0.35 |
| r18air-m16-R2 | 96 | k9_r13 | 16 | 2 | 240.0 | 45.8 | 2.096 | 1 | 0.175 | -20.5 | 0.047 (64) | 0.95 | -20.74 | 11.43 | 643 | 4.19 | 0.35 |
| r18air-m16-R4 | 96 | k9_r13 | 16 | 4 | 120.0 | 45.8 | 2.096 | 1 | 0.175 | -20.5 | 0.078 (64) | 0.92 | -20.73 | 11.43 | 619 | 4.19 | 0.35 |
| r18air-m16-R8 | 96 | k9_r13 | 16 | 8 | 60.0 | 45.8 | 2.096 | 1 | 0.175 | -21.0 | 0.094 (64) | 0.92 | -21.02 | 10.93 | 619 | 4.69 | 0.39 |
| r18air-m32-R4 | 96 | k9_r13 | 32 | 4 | 149.8 | 45.8 | 2.096 | 1 | 0.175 | -20.5 | 0.086 (128) | 0.91 | -20.68 | 11.43 | 619 | 4.19 | 0.35 |
| r18air-m32-R8 | 96 | k9_r13 | 32 | 8 | 74.8 | 45.74 | 2.099 | 1 | 0.175 | -20.5 | 0.094 (64) | 0.91 | -20.70 | 11.42 | 643 | 4.19 | 0.35 |
| r18air-m32-R16 | 96 | k9_r13 | 32 | 16 | 37.2 | 45.58 | 2.106 | 1 | 0.176 | -20.0 | 0.094 (64) | 0.94 | -20.03 | 11.90 | 1007 | 3.72 | 0.31 |
| r18air-r14-m2-R3 | 96 | k7_r14 | 2 | 3 | 30.5 | 45.7 | 2.101 | 1 | 0.175 | -19.5 | 0.094 (64) | 0.92 | -19.60 | 12.42 | 286 | 3.49 | 0.29 |
| r18air-r14-m4-R3 | 96 | k7_r14 | 4 | 3 | 61.0 | 45.7 | 2.101 | 1 | 0.175 | -20.5 | 0.094 (64) | 0.91 | -20.60 | 11.42 | 453 | 4.24 | 0.35 |
| r18air-r14-m8-R4 | 96 | k7_r14 | 8 | 4 | 68.8 | 45.76 | 2.098 | 1 | 0.175 | -20.5 | 0.062 (64) | 0.94 | -20.74 | 11.43 | 619 | 4.19 | 0.35 |
| cap96-m2-R2 | 96 | k9_r13 | 2 | 2 | 88.0 | 63.28 | 1.517 | 1 | 0.126 | -21.0 | 0.078 (64) | 0.92 | -21.12 | 12.59 | 238 | 3.53 | 0.29 |
| cap96-m2-R4 | 96 | k9_r13 | 2 | 4 | 44.0 | 63.28 | 1.517 | 1 | 0.126 | -21.0 | 0.078 (64) | 0.92 | -21.12 | 12.59 | 238 | 3.53 | 0.29 |
| cap96-m4-R2 | 96 | k9_r13 | 4 | 2 | 176.2 | 63.35 | 1.515 | 1 | 0.126 | -21.0 | 0.094 (128) | 0.91 | -21.04 | 12.60 | 381 | 3.44 | 0.29 |
| cap96-m4-R4 | 96 | k9_r13 | 4 | 4 | 88.0 | 63.28 | 1.517 | 1 | 0.126 | -21.0 | 0.078 (64) | 0.92 | -21.18 | 12.59 | 381 | 3.45 | 0.29 |
| cap96-m8-R4 | 96 | k9_r13 | 8 | 4 | 132.0 | 63.28 | 1.517 | 1 | 0.126 | -20.5 | 0.078 (64) | 0.92 | -20.73 | 13.09 | 643 | 3.03 | 0.25 |
| cap96-m8-R8 | 96 | k9_r13 | 8 | 8 | 66.0 | 63.28 | 1.517 | 1 | 0.126 | -21.0 | 0.094 (64) | 0.91 | -21.03 | 12.59 | 619 | 3.39 | 0.28 |
| cap96-m16-R4 | 96 | k9_r13 | 16 | 4 | 176.2 | 63.35 | 1.515 | 1 | 0.126 | -20.0 | 0.078 (64) | 0.92 | -20.23 | 13.60 | 643 | 2.71 | 0.23 |
| cap96-m16-R8 | 96 | k9_r13 | 16 | 8 | 88.0 | 63.28 | 1.517 | 1 | 0.126 | -20.5 | 0.094 (64) | 0.91 | -20.60 | 13.09 | 524 | 3.05 | 0.25 |
| cap96-m32-R8 | 96 | k9_r13 | 32 | 8 | 110.0 | 63.36 | 1.515 | 1 | 0.126 | -20.5 | 0.078 (64) | 0.92 | -20.85 | 13.10 | 619 | 3.03 | 0.25 |
| cap96-m32-R16 | 96 | k9_r13 | 32 | 16 | 55.0 | 63.31 | 1.516 | 1 | 0.126 | -21.0 | 0.094 (64) | 0.91 | -21.05 | 12.60 | 738 | 3.38 | 0.28 |
| cap96-r14-m2-R4 | 96 | k7_r14 | 2 | 4 | 33.5 | 63.04 | 1.523 | 1 | 0.127 | -20.0 | 0.094 (64) | 0.92 | -20.10 | 13.58 | 238 | 2.85 | 0.24 |
| cap96-r14-m4-R4 | 96 | k7_r14 | 4 | 4 | 67.2 | 63.24 | 1.518 | 1 | 0.127 | -20.5 | 0.062 (64) | 0.94 | -20.80 | 13.09 | 405 | 3.08 | 0.26 |
| cap96-L384-m2-R4 | 96 | k9_r13 | 2 | 4 | 37.5 | 63.23 | 1.518 | 1 | 0.127 | -21.5 | 0.078 (128) | 1.00 | -21.58 | 11.40 | 310 | 3.88 | 0.32 |
| cap96-L384-m4-R4 | 96 | k9_r13 | 4 | 4 | 75.0 | 63.23 | 1.518 | 1 | 0.127 | -22.5 | 0.047 (128) | 0.96 | -22.88 | 10.40 | 619 | 4.76 | 0.40 |
| cap77-m2-R4 | 77 | k9_r13 | 2 | 4 | 53.8 | 63.19 | 1.219 | 0 | 0.0 | -20.5 | 0.078 (64) | 0.92 | -20.85 | 14.05 | 238 | 2.54 | 0.00 |
| cap77-m4-R4 | 77 | k9_r13 | 4 | 4 | 107.8 | 63.32 | 1.216 | 0 | 0.0 | -21.0 | 0.078 (64) | 0.92 | -21.14 | 13.56 | 381 | 2.76 | 0.00 |
| cap77-m8-R8 | 77 | k9_r13 | 8 | 8 | 80.8 | 63.27 | 1.217 | 0 | 0.0 | -20.5 | 0.078 (64) | 0.92 | -20.85 | 14.05 | 524 | 2.45 | 0.00 |
| cap77-m16-R8 | 77 | k9_r13 | 16 | 8 | 107.8 | 63.32 | 1.216 | 0 | 0.0 | -20.5 | 0.094 (64) | 0.91 | -20.57 | 14.06 | 524 | 2.44 | 0.00 |
| cap192-m2-R2 | 192 | k9_r13 | 2 | 2 | 45.8 | 63.26 | 3.035 | 13 | 1.644 | -19.5 | 0.031 (64) | 0.97 | -19.94 | 11.08 | 238 | 5.12 | 2.77 |
| cap192-m4-R2 | 192 | k9_r13 | 4 | 2 | 91.5 | 63.26 | 3.035 | 13 | 1.644 | -20.5 | 0.062 (64) | 0.94 | -20.90 | 10.08 | 381 | 6.17 | 3.34 |
| cap192-m8-R4 | 192 | k9_r13 | 8 | 4 | 68.8 | 63.36 | 3.03 | 13 | 1.641 | -20.5 | 0.094 (64) | 0.91 | -20.60 | 10.09 | 619 | 6.06 | 3.28 |
| cap192-m16-R4 | 192 | k9_r13 | 16 | 4 | 91.5 | 63.26 | 3.035 | 13 | 1.644 | -21.0 | 0.094 (64) | 0.91 | -21.03 | 9.58 | 524 | 6.82 | 3.69 |
| cap192-m32-R8 | 192 | k9_r13 | 32 | 8 | 57.2 | 63.32 | 3.032 | 13 | 1.642 | -20.5 | 0.062 (64) | 0.94 | -20.80 | 10.09 | 715 | 6.04 | 3.27 |
| cap972-m32-R1 | 972 | k9_r13 | 32 | 1 | 93.5 | 63.34 | 15.345 | 110 | 13.893 | -16.5 | 0.094 (64) | 1.00 | -16.55 | 7.05 | 619 | 12.72 | 11.51 |
| cap972-m16-R1 | 972 | k9_r13 | 16 | 1 | 74.8 | 63.31 | 15.354 | 110 | 13.901 | -16.0 | 0.062 (64) | 1.00 | -16.24 | 7.54 | 548 | 11.54 | 10.44 |
| cap972-m8-R1 | 972 | k9_r13 | 8 | 1 | 56.0 | 63.24 | 15.369 | 110 | 13.914 | -15.5 | 0.062 (64) | 1.00 | -15.63 | 8.04 | 500 | 10.48 | 9.49 |
| ldpc-r18air-m2-R3 | 100 | ldpc240_100 | 2 | 3 | 52.0 | 45.8 | 2.183 | 1 | 0.175 | -19.5 | 0.031 (64) | 0.98 | -19.94 | 12.25 | 286 | 3.63 | 0.29 |
| ldpc-r18air-m4-R3 | 100 | ldpc240_100 | 4 | 3 | 104.0 | 45.8 | 2.183 | 1 | 0.175 | -20.5 | 0.039 (128) | 0.97 | -20.89 | 11.25 | 429 | 4.42 | 0.35 |
| ldpc-r18air-m8-R4 | 100 | ldpc240_100 | 8 | 4 | 117.0 | 45.8 | 2.183 | 1 | 0.175 | -20.5 | 0.062 (64) | 0.94 | -20.90 | 11.25 | 643 | 4.36 | 0.35 |
| ldpc-cap-m2-R4 | 100 | ldpc240_100 | 2 | 4 | 57.2 | 63.32 | 1.579 | 1 | 0.126 | -21.0 | 0.094 (64) | 0.92 | -21.03 | 12.42 | 238 | 3.67 | 0.29 |
| ldpc-cap-m4-R4 | 100 | ldpc240_100 | 4 | 4 | 114.5 | 63.32 | 1.579 | 1 | 0.126 | -21.0 | 0.062 (64) | 0.94 | -21.17 | 12.42 | 381 | 3.59 | 0.29 |
| ldpc-cap-m8-R4 | 100 | ldpc240_100 | 8 | 4 | 171.8 | 63.32 | 1.579 | 1 | 0.126 | -21.0 | 0.094 (64) | 0.91 | -21.07 | 12.42 | 619 | 3.53 | 0.28 |
| ldpc-cap-m8-R8 | 100 | ldpc240_100 | 8 | 8 | 85.8 | 63.24 | 1.581 | 1 | 0.126 | -20.5 | 0.078 (64) | 0.92 | -20.68 | 12.91 | 643 | 3.16 | 0.25 |
| ldpc-cap-m16-R8 | 100 | ldpc240_100 | 16 | 8 | 114.5 | 63.32 | 1.579 | 1 | 0.126 | -20.0 | 0.094 (64) | 0.91 | -20.20 | 13.42 | 524 | 2.84 | 0.23 |
| pre-r18air-L384-m2-R3 | 96 | k9_r13 | 2 | 3 | 31.2 | 45.68 | 2.102 | 1 | 0.175 | -19.5 | 0.078 (64) | 1.00 | -19.73 | 11.36 | 405 | 3.42 | 0.29 |
| pre-r18air-L384-m4-R3 | 96 | k9_r13 | 4 | 3 | 62.8 | 45.8 | 2.096 | 1 | 0.175 | -21.5 | 0.062 (128) | 1.00 | -21.63 | 9.38 | 643 | 5.24 | 0.44 |
| pre-r18air-L384-m4-R1 | 96 | k9_r13 | 4 | 1 | 188.2 | 45.8 | 2.096 | 1 | 0.175 | -22.0 | 0.031 (128) | 1.00 | -22.49 | 8.88 | 643 | 5.87 | 0.49 |
| pre-r18air-L384-m8-R2 | 96 | k9_r13 | 8 | 2 | 141.0 | 45.76 | 2.098 | 1 | 0.175 | -22.5 | 0.062 (128) | 0.98 | -22.70 | 8.37 | 643 | 6.58 | 0.55 |
| pre-r18air-L288-m4-R3 | 96 | k9_r13 | 4 | 3 | 71.2 | 45.74 | 2.099 | 1 | 0.175 | -22.0 | 0.086 (128) | 0.93 | -22.06 | 9.43 | 643 | 5.88 | 0.49 |
| pre-cap96-L576-m4-R4 | 96 | k9_r13 | 4 | 4 | 62.2 | 63.34 | 1.516 | 1 | 0.126 | -22.5 | 0.031 (128) | 0.99 | -22.77 | 9.59 | 643 | 4.75 | 0.40 |
| pre-cap96-L576-m2-R4 | 96 | k9_r13 | 2 | 4 | 31.0 | 63.18 | 1.519 | 1 | 0.127 | -20.5 | 0.086 (128) | 1.00 | -20.63 | 11.57 | 429 | 3.08 | 0.26 |
| pre-cap96-L384-m8-R4 | 96 | k9_r13 | 8 | 4 | 112.8 | 63.33 | 1.516 | 1 | 0.126 | -23.5 | 0.062 (64) | 0.94 | -23.70 | 9.41 | 643 | 5.96 | 0.50 |
| pre-cap77-L384-m4-R4 | 77 | k9_r13 | 4 | 4 | 92.0 | 63.35 | 1.216 | 0 | 0.0 | -23.5 | 0.031 (64) | 0.95 | -23.74 | 10.37 | 619 | 4.78 | 0.00 |
| pre-cap192-L384-m4-R2 | 192 | k9_r13 | 4 | 2 | 78.0 | 63.23 | 3.037 | 13 | 1.645 | -21.0 | 0.055 (128) | 1.00 | -21.14 | 8.89 | 619 | 6.79 | 3.68 |
| pre-ldpc-cap-L384-m4-R4 | 100 | ldpc240_100 | 4 | 4 | 97.8 | 63.35 | 1.579 | 1 | 0.126 | -22.5 | 0.047 (128) | 0.97 | -22.99 | 10.23 | 643 | 4.95 | 0.40 |

## What this does NOT establish

* **No ladder change.** Appending or re-pointing rung 18 is an owner gate; this doc gives the
  candidate and its evidence and stops there.
* **The mechanism behind the shape optimum** (m = 4–8 at 110–190 ms) is not established, and it
  is the same open question P10 left.
* **Nothing on air**, and no AGC. The acquisition ceiling was measured on a simulated channel
  with a fixed 8 Hz offset; the preamble's real-path margin is the term the bench cannot supply
  (P11's own caveat).
* **64-seed floors are 64-seed floors.** At FER 0.10 a 64-seed point passes 55% of the time when
  the true FER is exactly 0.10; the decision points were re-measured at 128, the rest were not.

## Reproduce

```
python scripts/run_p9_constant_airtime.py --leg geometry
python scripts/run_p9_constant_airtime.py --leg sanity    --seeds 8  --jobs 3
python scripts/run_p9_constant_airtime.py --leg calibrate --seeds 64 --jobs 3      # F0
python scripts/run_p9_constant_airtime.py --leg bisect --seeds 64 --jobs 3 --tag all \
    --family cal --family r18air --family cap96 --family cap77 --family cap192 \
    --family cap972 --family ldpc
python scripts/run_p9_constant_airtime.py --leg bisect --seeds 64 --jobs 3 --tag pre --family pre
python scripts/run_p9_constant_airtime.py --leg confirm --seeds 128 --jobs 3 --ref cal-r18 \
    --snrs -20.5 -21 -21.5 -22 -22.5 -23 --arm cal-r18 --arm r18air-m2-R3 --arm r18air-m4-R3 \
    --arm r18air-m8-R2 --arm r18air-m32-R4 --arm ldpc-r18air-m4-R3 --arm cap96-m4-R2 \
    --arm cap96-L384-m4-R4 --arm cap96-L384-m2-R4 --family pre \
    --out results/p9_constant_airtime/confirm_deep.json
python scripts/run_p9_constant_airtime.py --leg bandwidth --out results/p9_constant_airtime/bandwidth.json
python scripts/run_p9_constant_airtime.py --leg report
```

The whole run is ~26 000 trials at ~0.3 s of process time each: 19 min for the main bisection at
3 workers on a 12-core Mac under load ~12, ~1 h in total. Guards on the arm table and the
threshold logic: `scripts/tests/test_p9_constant_airtime.py`.
