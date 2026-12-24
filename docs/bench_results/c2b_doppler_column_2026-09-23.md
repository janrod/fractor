# C2b — are rungs 5/6/7 dead? **No — at 2 ms they are the only rungs that work.**

**2026-09-23** · `sim` on the **measured** fading corpus (not Watterson) ·
`scripts/run_measured_surface.py` · 9 coherent rungs × 7 SNR × 8 stored processes ×
300 blocks, paired seeding (every rung at an operating point sees identical noise)

## The question

The shipped FER surface is measured on `ccir_good` (0.1 Hz) and `ccir_moderate` (0.5 Hz).
On `ccir_moderate`, rungs **1, 5, 6 and 7 are never selected at any SNR** — the ladder
audit's dominated-rung finding, reproduced from the other direction.

That did **not** make them dead, because 5/6/7 are the **un-Doppler-gated counterparts** of
2/3/4. Rungs 0–4 carry `max_doppler_hz = GOOD_DOPPLER_HZ = 0.15` and a lean 11.1% pilot
density; rungs 5–8 carry no gate and pay **29.4%**. The dense-pilot family exists precisely
for the channel the profile never sweeps. So the honest status was *"unproven, not dead"*,
and this is the column that decides it.

## Read this section first

**This repo already answered the question on 2026-09-19**
([`measured_surface_2026-09-19.md`](measured_surface_2026-09-19.md)), and I ran the sweep
before reading it. The prior note's conclusion is *"both, and which one decides it is exactly
what passive sounding structurally cannot reach"* — below ~0.5 ms of delay spread the lean
rungs win by up to 2×; at 2 ms they **collapse to FER 0.89–0.97** while `safe-16qam-r12` is
untouched at 0.015. The crossover is between 0.5 and 1.0 ms.

It also warns, in a section titled *"The one-tap result was an artifact, and nearly shipped as
a finding"*, that a single measured tap **flatters the lean framing geometry** because a flat
channel has nothing to equalise.

**The one-tap table below is that artefact, reproduced at eight processes instead of one.**
It is kept because breadth is worth something and because deleting it would hide the lesson,
not because it is a finding. The 2 ms arm is the answer.

**Method lesson, and it cost a 45-minute sweep:** CLAUDE.md's Research step says to ask what
the repo already knows *before* opening the target file. I opened the harness first. The
harness's own docstring even cites the campaign the prior note is built on.

## One-tap column — the artefact, at breadth. All 56 points go to the lean family.

Eight stored processes spanning **0.72–2.05 Hz** — the region where `_channel_for` returns
`None` and the controller abandons the goodput criterion. Winner and its margin over the
off-surface ceiling (`safe-16qam-r12`, i.e. rung 5) at each SNR@4k:

| process | fd (Hz) | +2 | +6 | +10 | +14 | +18 | +22 | +26 |
|---|---|---|---|---|---|---|---|---|
| fairbanks_bpm10_0 | 2.05 | L:qpsk **2.64×** | L:16qam-r12 1.55 | L:16qam-r12 1.41 | L:16qam-r34 1.64 | 1.93 | 1.99 | 2.00 |
| philippines_bpm10_4 | 0.97 | L:8psk 1.80 | L:16qam-r12 1.36 | L:16qam-r34 1.46 | 1.73 | 1.87 | 1.99 | 1.99 |
| philippines_bpm10_5 | 0.96 | L:qpsk 2.09 | L:16qam-r12 1.37 | L:16qam-r34 1.42 | 1.67 | 1.82 | 1.91 | 1.98 |
| philippines_bpm5_1 | 1.32 | L:qpsk **3.28×** | L:8psk 1.48 | L:16qam-r12 1.27 | 1.48 | 1.70 | 1.90 | 1.97 |
| philippines_bpm5_2 | 1.09 | L:8psk 1.71 | L:8psk 1.27 | L:16qam-r35 1.36 | 1.62 | 1.86 | 1.95 | 1.99 |
| philippines_bpm5_3 | 0.99 | L:qpsk 2.14 | L:8psk 1.44 | L:16qam-r12 1.30 | 1.59 | 1.79 | 1.90 | 1.98 |
| tokyo_bpm10_6 | 0.86 | L:qpsk 2.00 | L:16qam-r12 1.39 | L:16qam-r34 1.31 | 1.64 | 1.83 | 1.95 | 1.99 |
| tokyo_bpm5_7 | 0.72 | L:8psk 1.69 | L:16qam-r12 1.34 | L:16qam-r34 1.49 | 1.76 | 1.89 | 1.97 | 1.99 |

**Zero `safe-` wins anywhere.** The five distinct winners are all lean:
`lean-qpsk-r12`, `lean-8psk-r12`, `lean-16qam-r12`, `lean-16qam-r35`, `lean-16qam-r34`.
Margins run **1.27× to 3.28×**.

On a **one-tap** channel, therefore, rungs 5/6/7 look dominated everywhere. That reading is
what the 2026-09-19 note calls an artefact, and the 2 ms arm below is why.

### One framing that is simply wrong, recorded so it is not re-derived

It is tempting to read the margins above as *"the `max_doppler_hz = 0.15` gate is
miscalibrated and costs up to 2×"*. **It is not, and the prior note already checked:** under
the `goodput` criterion the measured curve **deliberately supersedes** that proxy gate — which
is why goodput beats error-free in the first place. *"The binding constraint is the surface's
coverage, not the gate."* What these margins price is the **0.5 Hz limit of the FER surface**,
above which `_channel_for` returns `None` and the controller falls back to the error-free rule
with `safe-16qam-r12` as its ceiling. Two different mechanisms; only the second is in play.

The measured channel-time distribution (median spread **0.239 Hz**, p90 1.145, max 2.428 —
[`measured_surface_2026-09-19.md`](measured_surface_2026-09-19.md), and median **0.433 Hz** at
night per [`sounding_diurnal_2026-09-19.md`](sounding_diurnal_2026-09-19.md)) says roughly a
third of observed channel time runs off the surface.

## Why this is NOT yet a recommendation to move the gate

Three reasons, and the first is a receipt this repo already holds.

1. **Winning the FER surface is not winning the station chain, and this exact class of
   change has failed that step before.** `arq/rate_control.py` records the wide high-rate
   coherent rungs appended at 19/20/21 and **reverted**: as priced by the surface the
   goodput controller over-reached into them and the session *regressed* — 6/6 seeds on
   rung 0 against 2/6 and 0/6 on the wide rungs, with 72–84-frame retransmit storms. A
   surface margin is a hypothesis about a session.
2. **These are raw FER and expected-goodput numbers.** They charge errors but not
   retransmission airtime, turnaround or the keying bracket. A rung that wins on
   `rate × (1 − FER)` at FER 0.4 is not a rung a session survives — CLAUDE.md's own metric
   rule.
3. **Every process here is logged `ONE TAP — no delay spread`.** The dense-pilot family's
   purpose is channel tracking, and these channels have Doppler without delay spread. The
   delay-spread arm is below.

## Delay-spread arm

**Three processes (0.97 / 1.32 / 2.05 Hz) paired with `tokyo_bpm5_7` as a second ray at
2.0 ms** — the `ccir_poor` / Mercury-MPP delay. 9 rungs, 7 SNR points, 300 blocks. FER, one
representative process (`philippines_bpm10_4`, 0.97 Hz); the other two differ by <0.05:

| rung | +2 | +6 | +10 | +14 | +18 | +22 |
|---|---|---|---|---|---|---|
| lean-qpsk-r12 | 0.867 | 0.753 | 0.660 | 0.637 | **0.630** | **0.630** |
| lean-8psk-r12 | 0.977 | 0.910 | 0.863 | 0.800 | 0.787 | 0.783 |
| lean-16qam-r12 | 0.993 | 0.973 | 0.903 | 0.867 | 0.850 | 0.843 |
| lean-16qam-r35 | 0.997 | 0.993 | 0.963 | 0.937 | 0.920 | 0.917 |
| lean-16qam-r34 | 1.000 | 0.997 | 0.993 | 0.987 | 0.977 | 0.957 |
| **safe-bpsk-r12** (r8) | **0.043** | **0.000** | 0.000 | 0.000 | 0.000 | 0.000 |
| **safe-qpsk-r12** (r7) | 0.363 | **0.050** | 0.010 | **0.000** | 0.000 | 0.000 |
| **safe-8psk-r12** (r6) | 0.790 | 0.317 | 0.083 | 0.013 | **0.000** | 0.000 |
| **safe-16qam-r12** (r5) | 0.940 | 0.630 | 0.217 | 0.040 | **0.000** | 0.000 |

**Every `lean` rung has an irreducible error floor and never recovers with SNR.** `lean-qpsk`
sits at **0.630 at +22 and +26 dB** — twenty dB of margin buys nothing. Every `safe` rung
reaches 0.000. The lean framing geometry trades equalizer capability for payload, and at 2 ms
there is nothing left to trade.

Best expected goodput, and the winners are not who the ceiling assumes:

| SNR@4k | winner | vs the off-surface ceiling (`safe-16qam-r12`) |
|---|---|---|
| +2 | **`safe-qpsk-r12`** — rung 7 | **7.69× / 5.86×** (two processes) |
| +6 | **`safe-8psk-r12`** — rung 6 | 1.84× / 1.46× |
| +10 | `safe-8psk` / `safe-16qam` | 1.01× / 1.00× |

### So: rungs 5/6/7 are not dead, and two of them are under-used

**At 2 ms they are the only rungs that work.** The one-tap table above is the artefact; this is
the answer, and it reproduces [`measured_surface_2026-09-19.md`](measured_surface_2026-09-19.md)
at eight rungs and three processes instead of three rungs and one.

**What is new here:** the prior note swept only `safe-16qam-r12`. Across the whole safe family,
**rungs 6 and 7 beat the current off-surface ceiling by 1.5–7.7× at ≤6 dB.** So the ceiling is
not merely conservative — at low SNR with delay spread it is **the wrong rung**, and the two
rungs that looked most dead on `ccir_moderate` are the ones that justify themselves hardest.

That is a candidate change to the off-surface fallback, **not a proposal**: it is a surface
result, and the wide-rung precedent in `arq/rate_control.py` is a surface result of this exact
class that went 0/6 through the station chain and was reverted. The station-chain arm comes
first.

## Reproducing

```sh
# one-tap column (this file's main table)
python3 scripts/run_measured_surface.py --blocks 300 --grid 2,6,10,14,18,22,26 \
  --rungs lean-16qam-r34,lean-16qam-r35,lean-16qam-r12,lean-8psk-r12,lean-qpsk-r12,\
safe-16qam-r12,safe-8psk-r12,safe-qpsk-r12,safe-bpsk-r12

# delay-spread arm
... --processes philippines_bpm10_4,philippines_bpm5_1,fairbanks_bpm10_0 \
    --partner tokyo_bpm5_7 --delay-ms 2.0
```

Single process, BLAS pinned — one core. Run alongside a live sounding campaign on a
12-core machine (CLAUDE.md: budget cores across agents, not per agent).
