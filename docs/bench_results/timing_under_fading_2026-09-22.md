# The timing error is the second tap, not jitter — and the 56% mostly does not matter

**Evidence class:** `passband-sim`. Nothing here has been on the air.
**Date:** 2026-09-22. **Harness:** `scripts/run_timing_under_fading.py`.
**Data:** `results/timing_under_fading_{dist,tol,mech,lead,rung}_r8.json` (gitignored, as
this repo does for results).

## Verdict, in three lines

**The error is bimodal, and its dominant mode is exactly `ccir_moderate`'s second tap.**
At +0 dB@4k, R=8, 20 of 32 frames land at a median of **2.000 chips** late — 1 ms at
2000 chips/s, the profile's own echo — and the receiver is simply anchoring on whichever
of two equal-power Rayleigh taps is instantaneously stronger. A second, far mode
(hundreds to thousands of chips) is a different failure and belongs to the CFO estimate.

**The decoder tolerates −3…+1 chips at full delivery**, on both channels, and the window
is asymmetric because `TurboLink`'s channel estimate is strictly causal. So the +2-chip
mode sits **one chip outside** the plateau on its late side.

**Therefore the 56% mostly does not matter.** Genie timing is worth **0 frames in 32** at
0 and −2 dB@4k on `ccir_moderate`, where 60%+ of frames are counted "wrong", and
**+3…+5 frames in 32** from −4 dB down — **+0.82 dB of floor** (−6.53 → −7.35 dB@4k,
R=8, `ota_m` 64, `fine_cfo` on, 0.55 criterion). The sync-loss ladder's "~2 dB" was
measured with the residual-CFO stage switched off; with it on, timing alone is 0.8 dB.

## Sanity, read first

All five arms decode **32/32 at +20 dB@4k on AWGN with a timing error of exactly zero
chips**. The hand-built `shipped` arm reproduces the literal `OTALink.receive` decision
on **12/12** frames checked at `ccir_moderate` 0 and −4 dB and AWGN −6 dB, with the frame
start identical on every one; and the per-frame frame starts are **identical to
`run_sync_loss_ladder`'s** on 6/6 shared seeds, which is what licenses reading these rows
against that harness's published table.

## Method

`run_midladder_rungs`' geometry, imported not restated: **R=8 spread BPSK** (frame
T = 8.06 s), 2000 chips/s, `ota_m=64`, `n_taps=6`, **32 frames per point**, paired on
identical `(message, fade, noise)` seeds across every arm. Dial offset 0 Hz.

The decode arms run at **`fine_cfo=True`** — `OTALinkConfig`'s own default and
[`cfo_wrap_falsified_2026-09-22.md`](cfo_wrap_falsified_2026-09-22.md)'s recommendation —
so the timing term is read *on top of* the CFO fix rather than underneath it. The
**timing measurements are unaffected by that switch**: `_fine_timing` runs inside
`_complete_acquire`, before `_refine_cfo`, and the residual stage preserves
`info.frame_start`.

Floors are the ladder's own criterion (lowest SNR@4k whose delivery, and every point
above it, is ≥ 0.55), interpolated between 2 dB grid points — resolution, not accuracy:
at 32 frames the binomial standard error on 0.55 is ±0.088, so read floor *differences*
as ±1 dB and read the ordering.

## The distribution — bimodal, and the modes have different causes

Frames binned by `frame_start − emitter's own start`, in chips. `near` is |e| ≤ 0.5;
`+tap` is +0.5…+3 (the width a 1 ms echo can move the correlation peak by); `far` is
|e| > 3, which no channel geometry at this delay spread explains.

| chan | SNR@4k | near | +tap | −tap | far | median \|e\| | p90 \|e\| |
|---|---|---|---|---|---|---|---|
| awgn | 0 | 31 | 0 | 0 | 1 | 0.000 | 0.04 |
| awgn | −4 | 28 | 0 | 1 | 3 | 0.042 | 0.58 |
| awgn | −8 | 23 | 0 | 0 | 9 | 0.083 | 657.8 |
| awgn | −10 | 21 | 0 | 0 | 11 | 0.083 | 782.7 |
| `moderate` | 0 | 10 | **20** | 0 | 2 | **2.000** | 2.04 |
| `moderate` | −2 | 15 | **15** | 0 | 2 | 1.875 | 2.08 |
| `moderate` | −4 | 13 | **15** | 0 | 4 | 1.958 | 47.4 |
| `moderate` | −6 | 16 | 8 | 0 | 8 | 1.104 | 665.2 |
| `moderate` | −8 | 8 | 8 | 0 | 16 | 36.3 | 2112 |
| `moderate` | −10 | 7 | 2 | 0 | 23 | 690.8 | 6830 |

There is **no jitter mode**: the near bin is tight (p90 = 0.04–0.58 chips on AWGN down to
−4 dB) and the errors are whole-tap or whole-frame. The `+tap` bin is **one-sided** —
`−tap` is 0 or 1 everywhere — because both of `ccir_moderate`'s taps are at non-negative
delay and the correlation peak can only move *later*.

`timing_err_nonzero_frac` on this seed set is 0.69 at +0 dB against the published 0.56;
both are 32-frame draws of the same distribution (±0.088), and the instrument reproduces
the sibling harness frame-for-frame on shared seeds. Across three seed bases the same
point measures 0.53–0.69. **Read the bins, not the fraction.**

## The tolerance — a plateau from −3 to +1 chips, asymmetric by construction

Genie timing displaced by a known offset, true carrier offset, everything else the
shipped receiver, 32 frames/point:

| offset (chips) | awgn @0 | awgn @−6 | `moderate` @0 | `moderate` @−6 |
|---|---|---|---|---|
| −6.0 | 12/32 | 10/32 | 2/32 | 1/32 |
| −4.0 | 31/32 | 29/32 | 26/32 | 21/32 |
| **−3.0** | 31/32 | 31/32 | 30/32 | 32/32 |
| −2.0 … −0.25 | **32/32** | **32/32** | **32/32** | 31–32/32 |
| **0.0** | **32/32** | **32/32** | **32/32** | **32/32** |
| +0.25 … +0.5 | **32/32** | **32/32** | **32/32** | **32/32** |
| +1.0 | 32/32 | 32/32 | 31/32 | 27/32 |
| +1.5 | 29/32 | 24/32 | 28/32 | 24/32 |
| **+2.0** | 21/32 | **11/32** | 31/32 | **23/32** |
| +3.0 | 0/32 | 0/32 | 28/32 | 17/32 |
| +4.0 | 0/32 | 0/32 | 2/32 | 1/32 |

**The asymmetry is the whole result, and its cause is in the code.**
`TurboLink._dd_channel` fits `A = stack([xbar[rows − l] for l in range(L)])` — taps
`0…n_taps−1`, strictly causal. An anchor placed **early** makes the whole channel look
like one with extra leading zeros, which a 6-tap causal estimate represents exactly; that
is why −3 costs nothing and why the early edge breaks at −6 (lag 6 falls outside a 6-tap
window) and at −4 on `moderate` (lag 4 plus a 2-chip echo is lag 6). An anchor placed
**late** needs a negative lag, which the estimate cannot hold at all: the first path
becomes interference.

So the receiver is systematically biased into the **one direction its own estimator
cannot represent**, and `ccir_moderate`'s +2 chips is exactly the first offset where that
begins to cost. At +0 dB it costs 1 frame in 32; at −6 dB it costs 9.

`moderate` tolerating +2 and +3 *better* than AWGN is the same mechanism read the other
way: with a real path at +2 chips, an anchor at +2 still has a tap at lag 0 and loses only
the first ray, while on AWGN the single path goes wholly negative.

## Coarse versus fine, and where the far mode comes from

| chan | SNR@4k | coarse \|e\| med | coarse p90 | coarse far | fine far | fine given true coarse | fine given **true CFO** |
|---|---|---|---|---|---|---|---|
| awgn | 0 | 1.02 | 5.2 | 8 | 1 | 1 | **0** |
| awgn | −4 | 2.79 | 11.0 | 15 | 3 | 0 | **0** |
| awgn | −8 | 12.4 | 33.4 | 25 | 9 | 5 | **0** |
| awgn | −10 | 27.3 | 103.2 | 26 | 11 | 7 | **0** |
| `moderate` | 0 | 3.19 | 13.5 | 16 | 2 | 1 | **0** |
| `moderate` | −4 | 4.06 | 25.3 | 18 | 4 | 2 | 1 |
| `moderate` | −8 | 23.1 | 2640 | 28 | 16 | 14 | 5 |
| `moderate` | −10 | 43.4 | 6964 | 28 | 23 | 22 | 6 |

Three things fall out.

**Coarse acquisition is wrong far more often than the frame start is** — 8–26 frames of
32 land more than 3 chips out on AWGN while only 1–11 frames end up there. That is the
Schmidl–Cox timing plateau doing exactly what it is documented to do
(`prd_turn_protocol.md` M3b): it is flat over the repeated-preamble length, so its argmax
wanders, and the fine PN correlation resolves inside it. The true start stayed inside
`_fine_timing`'s search window on 31/32 AWGN frames at 0 dB and 30/32 on `moderate`.

**The far mode is the CFO estimate, not timing.** Handing the receiver the true carrier
offset removes the far bin **completely on AWGN at every SNR from 0 to −10 dB** and takes
`moderate` from 23 to 6 at −10. A 125 Hz-class CFO error destroys the coherent PN
correlation that fine timing is, so a wrong start is a *symptom* there. Handing it the
true coarse timing instead barely helps (11 → 7 at AWGN −10), which is the same statement
from the other side.

**That is why the terms are super-additive.** At AWGN −10 dB: shipped 19/32, genie timing
alone 21, true CFO alone 21, **both 32**. Fixing either alone leaves the other holding
the frame.

## The channel state at the preamble — yes, it is a fade

Median dB relative to the frame's own mean keyed power, over the acquisition preamble
(`acq`) and the turbo PN preamble fine timing correlates against (`pn`); `swing` is
max−min over eight sub-windows of the acquisition preamble, i.e. how much the channel
*moved* across it.

| chan | SNR@4k | near: n / acq / pn / swing / cfar | far: n / acq / pn / swing / cfar |
|---|---|---|---|
| `moderate` | 0 | 30 / −1.2 / −1.7 / 2.9 / 420 | 2 / **−7.0** / **−6.7** / 3.7 / 78 |
| `moderate` | −2 | 30 / −1.0 / −0.1 / 2.6 / 309 | 2 / **−9.0** / **−9.2** / 5.5 / 53 |
| `moderate` | −4 | 28 / +1.1 / +1.0 / 2.1 / 245 | 4 / **−4.5** / **−5.1** / 5.8 / 34 |
| `flat_0.5hz` | 0 | 27 / −2.0 / −1.9 / 4.4 / 394 | 5 / −3.5 / **−13.0** / **9.4** / 202 |
| `flat_1.0hz` | 0 | 29 / −0.7 / −0.7 / 4.9 / 523 | 3 / −3.2 / **−11.6** / **11.8** / 198 |

Far frames sit **5.6–7.9 dB deeper** across the preamble than near frames on `moderate`
at 0…−4 dB, and up to **11–13 dB deeper** across the PN preamble on a flat fading
channel, with 2–3× the intra-preamble swing and a CFAR ratio 2–5× lower. The suspect was
right: a deep fade across the preamble is what produces the far mode. It fades *both*
stages at once, which is why the CFO estimate and the frame start fail on the same
frames.

## Which channel property makes which mode

Flat Rayleigh is time-varying and not selective; a static two-tap channel is selective
and not moving. 32 frames, −4 dB@4k unless stated, same seeds.

| channel | near | +tap | −tap | far | fine far given true CFO |
|---|---|---|---|---|---|
| `awgn` @0 | 31 | 0 | 0 | 1 | 0 |
| `flat_0.5hz` @0 | 27 | **0** | 0 | 5 | 2 |
| `flat_1.0hz` @0 | 29 | **0** | 0 | 3 | 1 |
| `static_1ms` @0 (2 chips) | 17 | **13** | 0 | 2 | 0 |
| `static_2ms` @0 (4 chips) | 17 | 0 | 0 | **15** | **15** |
| `moderate` @0 | 10 | **20** | 0 | 2 | 0 |

Clean separation. **Delay spread owns the tap mode** — `static_1ms` produces it at *zero*
Doppler, and `static_2ms` produces the same thing at 4 chips (which lands in the `far`
bin, and is confirmed structural by surviving the true-CFO arm unchanged, 15 → 15).
**Doppler owns the far mode** — the flat channels produce far frames and **no** tap mode
at all, and theirs are the deep-fade frames tabulated above.

## The fix: measured, and rejected on the shipped ladder

The mechanism names a fix. If a late anchor is the one direction the causal estimate
cannot hold, pull the anchor early — the baseline every RAKE/DFE receiver copies
(anchor on the first significant path, not the strongest) and the reason MIL-STD-188-110
and STANAG receivers allocate pre-cursor span. Two forms were priced through the
**shipped acquisition**, paired on the same audio: a fixed lead of 1–3 chips, and a
first-arrival rule taking the earliest correlation within α of the peak (α = 1.0 returns
`_fine_timing`'s own index exactly, asserted in `selftest`).

At R=8 the fixed 2-chip lead works, and it works for the predicted reason:

| chan | SNR@4k | shipped | lead 2 | paired win / lose |
|---|---|---|---|---|
| `moderate` | 0 | 28/32 | 28/32 | 0 / 0 |
| `moderate` | −4 | 20/32 | 24/32 | **4 / 0** |
| `moderate` | −6 | 20/32 | 23/32 | **3 / 0** |
| `moderate` | −8 | 11/32 | 13/32 | 3 / 1 |
| `moderate` | −10 | 5/32 | 7/32 | 2 / 0 |

Floor −6.53 → **−7.08 dB@4k (+0.55 dB)**, which is **67% of the 0.82 dB** genie timing
offers. The first-arrival variants buy nothing at any α tried (0.5/0.7/0.85: −6.68,
−6.62, −6.48 against −6.53).

**Then it fails the shipped ladder.** Rungs 0, 4 and 8 through `arq.phy.RungLink`, AWGN
and `ccir_moderate`, dial 0 and +37 Hz, 32 frames at each rung's declared floor +4/0/−2 dB
— 36 operating points, 1152 paired frames:

| rung | awgn: net (win/lose) | `moderate`: net (win/lose) |
|---|---|---|
| 0 (16-QAM r3/4) | **−89** (0 / 89) — 32/32 → 5/32 at +10 dB, dial 0 | −2 (41 / 43) |
| 4 (QPSK) | −14 (0 / 14) | **+14** (32 / 18) |
| 8 (BPSK) | −32 (0 / 32) | **+12** (38 / 26) |

**2 of 36 operating points identical; 111 frames won, 222 lost, net −111.** On AWGN the
lead is pure cost — there is no second path to recover and it spends 2 of 6 estimator
taps — and rung 0 has the least margin to spend. The gain on `ccir_moderate` at R=8 is a
gain *at a delay spread the receiver does not know*, which is the overfitting failure mode
this project has a standing rule about. **A fixed lead is not shippable and is not
proposed.**

What the measurement does say, for an owner to weigh later: the defect is the **tap
alignment of the channel estimate**, not the timing stage. Fitting lags `−P…L−1−P`
instead of `0…L−1` makes the plateau symmetric and adapts on its own, because the LS fit
puts energy where the energy is; it costs a little estimation noise on a clean single-path
channel, which is exactly the cost the rung table above measures for the crude version.
That touches `TurboLink` and therefore every rung, so it is a design gate
(Research → Solution → Review → Gate → Code), not a defect fix, and nothing here merges
it.

## What follows

1. **Stop counting `timing_err_nonzero_frac`.** It is dominated by a benign,
   channel-determined anchor choice and does not track delivery: 60%+ of frames are
   "wrong" at 0 dB@4k on `ccir_moderate` while genie timing is worth zero frames there.
   Count the bins, or count the frames the anchor costs.
2. **Timing alone is worth +0.82 dB, not ~2 dB** at R=8 / `ota_m` 64 / `fine_cfo` on.
   The sync-loss ladder's 2 dB was measured on top of a disabled residual-CFO stage.
   [`sync_loss_under_fading_2026-09-22.md`](sync_loss_under_fading_2026-09-22.md) §"Timing
   is a separate failure" should be read with that operating point attached.
3. **The remaining `moderate` gap is joint, not two independent terms.** Genie timing
   +0.82 dB and true CFO +0.32 dB, but both together reach past the bottom of the grid
   (≥ +3.5 dB): the same deep preamble fade breaks both stages on the same frames. A fix
   to either alone should be expected to under-deliver against its genie arm.
4. **The far mode is a preamble-fade problem, and it is acquisition's.** 5.6–7.9 dB
   deeper across the preamble on `moderate`; up to 13 dB on a flat path. Whatever is done
   about it belongs in `estimate_cfo_timing` / `_resolve_cfo_wrap`, not in fine timing.

## Threats to validity

* 32 frames/point. Floor *differences* are ±1 dB; the paired win/lose columns and the
  bin counts are stronger than the floor subtractions, and the rung verdict (−111 over
  1152 paired frames, 34 of 36 points moved) is stronger still.
* One spread factor (R=8, T = 8.06 s) and one chip rate (2000) for every leg but `rung`.
  The tap mode's position is `delay_spread × chip_rate`; a different geometry puts it
  somewhere else, and `static_2ms` shows what that looks like.
* Dial offset 0 Hz in `dist`/`tol`/`mech`/`lead`; the `rung` leg carries 0 and +37 Hz.
* The tolerance leg imposes an offset on the *emitter's* start, so it prices an anchor
  error against a known channel. A real receiver's anchor error is correlated with the
  channel that caused it; the `lead` leg is the version that is not.
* `n_taps = 6` throughout — the ladder's shipped span. The tolerance plateau's width is a
  function of it, so a station flying `--taps 12` has a wider one, unmeasured here.
* The AWGN column of the `dist` floors bottoms out: every arm reaches the −10 dB grid
  edge, so only the delivery counts are readable there, not a floor.
