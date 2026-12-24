# Does an unmodelled error floor make the outer loop give away rate?

**Answer: no.** The controller stays within **0.97–1.01× of an oracle** on the same path, at
every SNR and every floor level tested. The hypothesis raised in
`real_noise_2026-09-19.md` is refuted.

The experiment did surface something else, which is the reason this document is longer than
one line.

**Evidence class:** `sim`. A controller experiment on a synthetic error floor whose *level*
came from a measurement (`real_noise_2026-09-19.md`: rung 8 fails 7.5% of frames where AWGN
fails 1.0%). Harness `scripts/run_olla_error_floor.py`.

## The hypothesis, and why it was worth testing

`RateController.observe` is the outer loop built for surface mispredicts. Its documented
behaviour **above** the waterfall is asymmetric: a delivered frame **rests** — the correction is
applied only where it is identifiable, i.e. where the surface's FER curve still has slope —
while a failure **always backs off**. So on a path where the surface predicts a clean rung and
reality delivers 7.5% failures, nothing pushes the offset back up except the leak. Its
closed-form fixed point is

    offset* = −q · olla_step_db / olla_leak = −125·q dB

which at the shipped `step = 0.5 dB`, `leak = 0.004` and the measured `q = 0.075` is −9.4 dB,
past the ±10 dB clamp. That looked like a rate give-away waiting to happen.

**The closed form is wrong, and the reason it is wrong is the point.** As the offset falls, the
corrected operating point slides back *down* onto the waterfall, where successes become
identifiable again and push up. The loop is self-limiting. Only a closed-loop measurement
settles where it rests.

## The answer: the controller does not give away rate

Path FER = the shipped surface's prediction **plus** a floor, capped at 1 — which is what the
real-noise bench measured, a waterfall that barely moves with a floor above it. 4000 frames,
5 seeds, `good` channel, statistics over the settled second half.

The comparison that matters is against an **oracle on the same floored path** — the best
expected goodput any rung could deliver. Comparing a floored path against an unfloored one
mostly measures the floor's own failures, which no controller can recover.

| SNR@4k | floor | modal rung | goodput | **vs oracle** |
|---|---|---|---|---|
| 14 dB | 0.075 | `16qam-3703` | 3026 | **0.98×** |
| 18 dB | 0.075 | `16qam-r34-5554` | 4265 | **0.99×** |
| 22 dB | 0.075 | `16qam-r34-5554` | 4683 | **0.99×** |
| 26 dB | 0.075 | `16qam-r34-5554` | 4702 | **0.99×** |
| 30 dB | 0.075 | `16qam-r34-5554` | 4702 | **0.99×** |

Across the whole matrix — 5 SNRs × 6 floor levels — the controller sits at **0.97–1.01×** the
oracle. Where the floor is large enough that a lower rung genuinely wins (14 dB, floor ≥ 0.02),
it moves there; at 0.05 and 0.075 that drop is *correct*, and the oracle picks the same rung.

The raw goodput does fall to 0.86–0.92× the no-floor case. That loss is the channel's, not the
controller's.

## What the experiment found instead: the offset does not rest at zero

`observe`'s docstring states the loop "rests at zero above the waterfall". **It does not**, and
this is visible in the control row, with **no floor at all** — a path that matches the shipped
surface exactly:

| SNR@4k | settled offset, floor = 0 | with floor = 0.075 |
|---|---|---|
| 14 dB | −0.48 dB | −2.23 dB |
| 18 dB | −0.46 dB | −1.63 dB |
| 22 dB | −0.68 dB | −3.58 dB |
| 26 dB | −3.45 dB | −6.51 dB |
| 30 dB | **−6.63 dB** | **−9.09 dB** |

The cause is in the surface, not in the loop. The top rung's measured FER **clamps at 0.0703
and never reaches zero**:

| SNR@4k | 14 | 18 | 22 | 26 | 30 | 40 | 60 |
|---|---|---|---|---|---|---|---|
| `turbo-good-16qam-r34-5554bps` FER | 0.369 | 0.152 | 0.074 | 0.070 | 0.070 | 0.070 | 0.070 |

Above ~22 dB the curve is flat, so `identifiable` is false by construction: successes rest,
and the surface's own 7% of failures back off. The loop is doing exactly what it was written to
do; the *claim* about where it comes to rest is what does not hold.

## The latent part: the offset can pin at the clamp and stop recovering

Settle at 30 dB with the floor, dip to 10 dB, restore 30 dB, and count frames until the offset
recovers half its depth:

| floor | settled | after the dip | frames to half-recover |
|---|---|---|---|
| 0.000 | −6.23 dB | **+0.35 dB** | 1 |
| 0.010 | −6.54 dB | −1.62 dB | 1 |
| 0.020 | −6.88 dB | −5.43 dB | 1 |
| 0.050 | −7.87 dB | −7.71 dB | 1 |
| **0.075** | −8.66 dB | −9.72 dB | **not within 4000** |
| 0.100 | −8.90 dB | −9.72 dB | **not within 4000** |

With no floor the dip *heals* the offset: at 10 dB the point is back on the waterfall, where
successes are identifiable and push up. At and above the measured 0.075 floor it instead pins
near the −10 dB clamp and stays there. The measured real-noise figure sits exactly on that
boundary.

**No operational cost was measured for this.** At 30 dB even −9.7 dB of correction leaves
20.3 dB, still comfortably the top rung, and goodput stays at 0.99× oracle. What is lost is the
loop's remaining *range*: a safety net already pinned at its clamp has no further room to back
off, so any additional conservatism must come from the reported SNR alone.

## What must not be concluded

- **Nothing here licenses changing `olla_step_db`, `olla_leak`, the clamp, or the surface.**
  Those are shipped design, and moving them is an owner gate (CLAUDE.md design discipline).
  This is a finding.
- The floor is **synthetic** at a measured *level*. It was applied uniformly across rungs, while
  the real-noise bench measured only two; whether the floor is rung-dependent is untested and
  would change the oracle comparison.
- One channel class (`good`), one Doppler (0.1 Hz), one ladder. The FER-clamp behaviour is a
  property of the shipped surface and would differ on a resurveyed one.
- The transient test dips and restores instantaneously. Real paths do not, and the passive
  campaign measured them as **stationary over minutes, moving tens of times over the hour**
  (`sounding_campaign_2026-09-18.md`) — so how often a real path visits the waterfall, and
  therefore heals the offset, is an open question this does not answer.
