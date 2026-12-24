# Where the mid-ladder family's 8 dB go — and it is not the fade

**Evidence class:** `passband-sim`. Nothing here has been on the air.
**Date:** 2026-09-22. **Harness:** `scripts/run_sync_loss_ladder.py`.
**Data:** `results/sync_loss_ladder_r8.json` (gitignored, as this repo does for results).

## Why this was run

Two independent rung families were built for the −11…−1 dB@4k mid-ladder hole and both
died at the same wall, roughly 24 hours apart:

* **Coherent DS-spread BPSK** (`scripts/run_midladder_rungs.py`) — R=8 declares **−11 dB
  on AWGN** and **−4 dB on `ccir_moderate`**.
* **Differential DS-spread** (`scripts/run_differential_rungs.py`,
  [`differential_midladder_2026-09-22.md`](differential_midladder_2026-09-22.md)) — built
  specifically to remove the coherent channel estimate, on the hypothesis that the estimate
  was the fading loss. It lost the same way, and never beat the coherent family at equal rate.

So the hypothesis was falsified and the mechanism was still unlocated. **Two rung families
had been built against a constraint nobody had characterised.** This is the characterisation,
and it is the reason for the standing rule that now precedes it: no build against an
unlocated mechanism.

## Method

A ladder of genie receivers, each handed one more thing than the last, all on the **same
frames and seeds** so the arms are paired. The same decomposition located the AWGN loss in
September (a Schmidl–Cox alias step, fixed in `a49e119` for about +5 dB); it had never been
run on a fading channel.

Operating point throughout: **R=8 spread BPSK** (frame T = 8.06 s), 2000 chips/s, `ota_m=64`,
`fine_cfo=False`, **32 frames per point**, floors on a **2 dB grid** at the ladder's own
criterion — the lowest SNR@4k whose delivery, and every point above it, is ≥ 0.55.

**Sanity, read first:** all seven arms decode **32/32 at +20 dB@4k on AWGN**.

## Result — all 8 dB are recoverable, none is outage

| hand the receiver… | awgn | `ccir_moderate` | worth on moderate |
|---|---|---|---|
| nothing (the shipped receiver) | −6 | −4 | — |
| + exact noise variance | −6 | −2 | ~0 |
| + timing tracker off | −6 | −2 | 0 |
| **+ the true frame start** | −8 | −6 | **~2 dB** |
| **+ the true carrier offset** | −12 | −10 | **~4 dB** |
| **+ the true channel taps** | −12 | −12 | **~2 dB** |
| no passband chain at all (chip rate) | −12 | −12 | **0** |

**`genie_channel` and `chip_rate` land identically at −12 dB.** Once the receiver knows
timing, carrier and channel, the entire 48 kHz passband chain costs **zero** on a fading
path. There is **no irreducible Rayleigh-outage term** in this range: the fade is not the
limit, and the 8 dB between the shipped receiver and the genie is receiver work.

Each term carries ±2 dB from the grid and 32 frames/point. The −4 → −2 step on the
noise-variance arm is threshold quantisation (18/32 = 0.563 against 17/32 = 0.531 across a
0.55 criterion), not an effect.

## The mechanism, named

### The CFO tolerance is a cliff, and fading does not move it

Residual carrier offset imposed deliberately, genie timing, −4 dB@4k, 32 frames:

| imposed residual | 0.0 | 0.1 | 0.2 | 0.5 | 0.75 | 1.0 | **1.5** | 2.0 |
|---|---|---|---|---|---|---|---|---|
| awgn | 32/32 | 32/32 | 32/32 | 32/32 | 32/32 | 32/32 | **0/32** | 0/32 |
| `ccir_moderate` | 32/32 | 32/32 | 32/32 | 32/32 | 32/32 | 32/32 | **0/32** | 0/32 |

The receiver absorbs up to **1.0 Hz** and dies at 1.5 Hz — about 12 cycles across an 8.06 s
frame — and **the cliff is in the same place on both channels**. Fading does not make the
receiver more sensitive to CFO.

### The estimator's error is bimodal: it is right, or it is off by exactly one alias step

Schmidl–Cox estimate error against truth, by channel and depth:

| | median \|err\| | p90 | wrap fraction |
|---|---|---|---|
| awgn, −4 dB | 0.36 Hz | 0.8 Hz | 0.00 |
| awgn, −6 dB | 0.72 Hz | **124.8 Hz** | 0.19 |
| moderate, −4 dB | 0.65 Hz | **57.1 Hz** | 0.12 |
| moderate, −6 dB | 0.93 Hz | **124.0 Hz** | 0.22 |
| moderate, −8 dB | 2.25 Hz | 125.7 Hz | 0.31 |
| moderate, −10 dB | 2.01 Hz | 125.3 Hz | 0.34 |

The median stays far inside the 1.0 Hz tolerance everywhere the family operates. The p90
jumps to **~125 Hz, which is `fs/ls` = 2000/16 exactly** — one alias step. So these are not
noisy estimates degrading gracefully; they are **whole-frame losses from a wrapped estimate**,
at a rate that roughly **doubles under fading** in the −4…−8 dB band (0.12 against 0.00 at
−4 dB, 0.31 against 0.12 at −8 dB).

> **Corrected 2026-09-22 — the second sentence below is wrong.** The 4 dB is real and it
> is in this stage, but it is an **estimator-precision** term, not a wrap-resolution one.
> A genie arm handed the correct wrap branch on every frame, paired on identical audio,
> delivers **exactly what the shipped receiver delivers** at 11 of 12 operating points
> (0…−10 dB@4k on `awgn` and `ccir_moderate`, 32 frames each): +0.0 dB of floor on both
> channels. The ~125 Hz errors tabulated above are **post-resolver** — a raw Schmidl–Cox
> reading is bounded to ±62.5 Hz by `angle`, so only `_resolve_cfo_wrap` can add a whole
> alias step — and they land on frames whose preamble is already buried, which do not
> decode either way. Read against the **branch-corrected** residual instead, the estimate
> is 0.50 Hz median / 1.58 Hz p90 at −4 dB on `ccir_moderate`, with **22% of frames past
> the 1.0 Hz tolerance cliff** this page measures. That is the mechanism.
> [`cfo_wrap_falsified_2026-09-22.md`](cfo_wrap_falsified_2026-09-22.md).

**This is the 4 dB, and it is a wrap-resolution defect, not an estimator-precision one.**
Note what that rules out: `cfo_wrap_candidates` at 0, 1, 2 and 4 gives *identical* results
(`run_midladder_rungs.py` module docstring), so the resolver that exists does not discriminate
between candidates. Note also what it explains — enabling the `a49e119` fine-CFO stage is
worth about +5 dB on AWGN and **measurably zero on `ccir_moderate`**: a stage that refines a
*wrapped* estimate refines the wrong number.

### Timing is a separate failure, endemic on a fading path at every SNR

`timing_err_nonzero_frac`, the fraction of frames whose recovered start is not the true one:

| SNR@4k | +0 | −2 | −4 | −6 | −8 | −10 |
|---|---|---|---|---|---|---|
| awgn | 0.00 | 0.00 | 0.03 | 0.19 | 0.28 | 0.38 |
| `ccir_moderate` | **0.56** | 0.59 | 0.59 | 0.72 | 0.75 | 0.84 |

On AWGN, timing only breaks near the floor. On a fading path **more than half of all frames
have a wrong start even at +0 dB**, where delivery is 30/32 — so most of these are small
errors the equalizer absorbs, and the ~2 dB they cost appears only once the margin is gone.
This is a different defect from the CFO wrap and wants its own fix.

## What follows

1. **Do not build a third rung family.** The coherent DS-spread family measured in
   `run_midladder_rungs.py` is not the problem; its receiver is losing 8 dB it need not.
   Recovering CFO and timing (~6 of the 8) would move that family's `ccir_moderate` floor
   from −4 dB to roughly −10, which fills the mid-ladder hole with rungs that are already
   built and already measured.
2. ~~**The first fix is wrap resolution, worth ~4 dB.**~~ **Falsified 2026-09-22** — a
   perfect wrap resolver is worth **+0.0 dB** on both channels
   ([`cfo_wrap_falsified_2026-09-22.md`](cfo_wrap_falsified_2026-09-22.md)). The 4 dB is
   in the same stage but is estimator **precision**, and most of it is already reachable:
   the coherence-bounded fine-CFO stage `a49e119` shipped is **switched off in this
   family's harness** (`run_midladder_rungs.FINE_CFO`, set before that commit landed),
   and turning it back on is worth **+4.1 dB on AWGN and +1.1 dB on `ccir_moderate`** at
   R=8 / `ota_m` 64 / the 0.55 criterion.
3. **The second is timing under fading, worth ~2 dB**, and it is independent.
4. **Channel estimation is worth only ~2 dB** — the smallest of the three terms, and the one
   the differential family spent its entire 3 dB non-coherent penalty to avoid. That trade
   was never going to pay, and this table is why.


## The split leg: the loss is flat in Doppler and in delay spread

Re-run after the first attempt was lost. Recoverable loss = passband floor − `genie_channel`
floor, interpolated, 32 frames/point, R=8:

| channel | recoverable |
|---|---|
| 0.5 ms / 0.5 Hz | +7.5 dB |
| 1 ms / **0.1 Hz** | +7.9 dB |
| 1 ms / 0.2 Hz | +8.8 dB |
| 1 ms / 0.5 Hz | +8.5 dB |
| 1 ms / **1.0 Hz** | +7.8 dB |
| 2 ms / 0.5 Hz | +8.3 dB |

**Flat across a 10× range of Doppler and a 4× range of delay spread**, and `genie_channel`
and `chip_rate` land together near −12 dB on every point — so the "no irreducible outage"
result holds across the whole parameter space, not only at `ccir_moderate`.

**This weakens the coherence-time explanation.** The wrap discriminant integrates coherently
over 0.580 s at this geometry, which is 14% of a coherence time at 0.1 Hz and 137% at 1 Hz.
If coherent integration across a *moving* channel were the mechanism, 1 Hz should be far
worse than 0.1 Hz. It is not: 7.8 against 7.9 dB. At 0.1 Hz the channel is essentially static
across the window and ~8 dB is still lost.

The alternative that fits every number here: **the discriminant correlates against the
transmitted preamble, not the channel-distorted one.** 0.5–2 ms at 2000 chips/s is 1–4 chips,
so multipath splits the PN autocorrelation peak across taps and the peak drops. That is
present at any Doppler including zero, roughly flat once the delay spread exceeds one chip,
absent on AWGN, and exactly what `genie_channel` restores — frequency selectivity rather than
time variation. Two arms separate them cleanly: **flat Rayleigh at 0.5/1 Hz** (time-varying,
not selective) and **static two-tap at zero Doppler** (selective, not moving).

Both hypotheses are live. Neither has been tested. **Nothing should be built on either until
one is.**

## Threats to validity

* 32 frames/point on a 2 dB grid: term sizes are ±2 dB and the ordering is firmer than the
  magnitudes.
* One spread factor (R=8, T = 8.06 s). Frame length interacts with fade rate and has not
  been swept; the Doppler/delay split above is at R=8 only.
* `ccir_moderate` only (1 ms, 0.5 Hz) for the fading arm.
* Genie arms bound what is *available*, not what a real estimator can reach. The 4 dB is an
  upper bound on the wrap fix, not a promise.
