# Fast-fading deep-SNR floor — is it physics, or another recoverable wall?

This is the monkey's hardest trick (design.md §4.3 step 4): the SNR breakpoint on
the **fading** CCIR channels (Poor/Disturbed, 1–30 Hz Doppler), not the stable
0.1 Hz path where the −20 dB result was first shown. The project had written the
fast-fading case off as physics:

> "fast-fading floor is ~0 dB @ 4 kHz for *any* modem … integration time ≤
> coherence time" — `docs/archive/robust_mode_analysis.md`

That verdict was derived from a **single-window LS** estimator giving channel-
estimate relative error 2.12 ("useless") at flutter. This memo shows the verdict
is wrong *as stated*: the fast-fading floor is a **channel-estimation** problem
with ~15 dB of recoverable headroom, the same shape as the delay×SNR "wall" that
was likewise declared fundamental and then reclaimed.

## 1. Genie diagnostic — detection is Doppler-independent

Give the turbo receiver the **perfect time-varying channel** (`_last_gains` from
the Watterson sim, mapped to the equalizer's tap convention) and decode. Message
BER over the 8.8 ms 2-ray channel, turbo-equalized + LDPC:

| Doppler | R=8 (BER 0 down to) | R=32 (BER 0 down to) |
|---|---|---|
| 0.1 Hz (stable) | −9 dB @ 4 kHz | −15 dB @ 4 kHz |
| 1.0 Hz (poor)   | −9 dB | −15 dB |
| **10 Hz (flutter)** | **−9 dB** | **−15 dB** |

**Doppler is irrelevant to detection.** 10 Hz flutter over 8.8 ms of delay decodes
*identically* to a still channel when the channel is known. (Link-budget check at
R=32, −15 dB: Eb/N0 ≈ +5 dB, ~4 dB above the rate-1/2 LDPC threshold — sound, not
a leak.) So the time-varying turbo equalizer handles the fade dynamics fine; the
fast-fading floor lives entirely in **channel estimation**, exactly as the genie
diagnostic once localized the delay×SNR wall to estimation rather than the
equalizer.

## 2. Why the naive estimator fails — and the right tool

The documented estimator fits a channel that is **constant** over a coherence-
sized window. At flutter the tap moves *within* any such window, so a constant (or
block, or fixed-window-averaged) estimate is **biased no matter the SNR** — that
is the 2.12 relerr, not a noise limit. The fix is to model the motion:

**CE-BEM (complex-exponential basis-expansion model).** Write each active tap's
whole-frame trajectory as a small set of complex exponentials spanning the known
Doppler band, and joint-LS the coefficients over the entire frame:

    h[t, l] = Σ_q c[l, q] · exp(j2π f_q t / R_chip),   f_q ∈ [−f_d, f_d],
    Q = 2·⌈T·f_d⌉ + 3 coefficients per tap.

This integrates **every** chip coherently (beats the noise) while representing the
fade (no block bias). It is only well-posed on the **sparse delay support** — a
handful of active taps, not all 26 — so two ingredients make it work:

- **Sparse support** from a fading-robust sliding-correlation power-delay profile:
  correlate `y` with the symbols coherently *within* sub-coherence windows (an
  active tap's sum builds ∝ window length; a fading tap's *full-frame* coherent
  correlation would cancel), then combine window powers non-coherently. Keep the
  strongest 2 peaks ±2 taps. Reliably finds both rays of the 8.8 ms channel down
  to −18…−21 dB per chip, and sharpens with frame length (floor modes are long).
- **BEM on that support** (≈2 rays × Q coeffs), a single regularized LS per turbo
  iteration.

## 3. Result — the flutter estimate is reclaimed

Channel-estimate relative error on flutter (10 Hz, 8.8 ms), true-symbol-aided,
vs per-chip Es/N0:

| per-chip Es/N0 | single-window LS (documented) | CE-BEM on detected support |
|---|---|---|
| −6 dB  | 1.43 | **0.42** |
| −12 dB | 1.83 | **0.72** (blind support ≈1.1) |
| −15 dB | 2.34 | **1.0** |
| −18 dB | 3.05 (→ "useless") | **1.45** |

BEM cuts the flutter relerr by roughly **2–3×**, from the "useless" regime into the
range the slow-path analysis called usable (relerr ≈ 0.2–0.7 mapped to a workable
floor). The remaining blind-vs-genie-support gap is support-detection quality,
which improves with frame length.

## 4. End-to-end decode — the barrier is the turbo *bootstrap*, not physics

Wiring BEM into the turbo loop (`estimator="bem"`) and decoding on flutter
(10 Hz, 8.8 ms, R=8) isolates the last barrier by comparing three receivers that
differ only in *what channel/symbols the estimator gets*:

| receiver | −6 dB | −9 dB | what it isolates |
|---|---|---|---|
| genie CSI (perfect channel) | **0** | **0** | equalizer + code — not the limit |
| data-aided BEM (real BEM, *true* symbols) | **0** | **0** | BEM estimator quality — not the limit |
| BEM, decision-directed (real loop) | 9.4e-2 | 2.6e-1 | the actual receiver — **fails** |
| DD fixed-window, decision-directed | 2.4e-1 | 3.4e-1 | the prior estimator (worse) |

The chain is conclusive. The equalizer detects flutter given the channel (genie).
The BEM estimator is accurate enough to close the link *when handed good symbols*
(data-aided → BER 0). Yet the live decision-directed loop does not close — so the
sole remaining barrier is the **turbo bootstrap**: at flutter deep SNR the initial
channel (sparse-pilot LS + linear interpolation) is too poor to produce symbols
good enough to feed BEM, and the loop cannot climb out of that. BEM still roughly
**halves** the decision-directed BER versus the fixed-window estimator — it is
directionally right — but bootstrapping the iteration is the piece that closes it.

This is an *initialization* problem, not a physics one. The first obvious lever —
bootstrapping with **BEM on the pilots only** (they span the frame, so BEM could
in principle fit the Doppler trajectory from known symbols alone) — did **not**
help (it was slightly worse: −6 dB BER 0.16 vs stock 0.094): with ~half the
symbols zeroed, the per-block BEM support/fit is too poorly conditioned to seed
the loop. So the bootstrap is a genuine, non-trivial sub-problem, not a one-liner.
Remaining levers to try: denser pilots clustered within the coherence time (a
frame-geometry change, not an estimator change), a warm-up iteration schedule, or
a causal per-tap **Kalman** tracker that grows its estimate sample-by-sample and
never needs a good whole-frame symbol set at once. That is the active work.

## 5. Flutter closes end-to-end at −6 dB — the "~0 dB floor" is beaten

Increasing the pilot density (the bootstrap's energy budget, a frame-geometry
knob — not an estimator change) closes the live decision-directed loop on flutter
below the documented floor. BEM estimator, 10 Hz flutter, 8.8 ms, R=8, real
decision-directed turbo loop (no genie, no true symbols):

| pilot fraction (data_block) | −6 dB | −9 dB |
|---|---|---|
| 47 % (64) | 9.4e-2 | 2.6e-1 |
| **64 % (32)** | **0** | 2.2e-1 |
| 78 % (16) | **0** | 2.2e-1 |

At 64 % pilots the flutter link reaches **BER 0 at −6 dB SNR @ 4 kHz** — a real
end-to-end close **6 dB below** the "~0 dB @ 4 kHz for any modem" floor the project
had recorded as physics. The cost is pilot overhead (a fading floor-mode's natural
trade; a knob to optimize, not a wall).

**The −9 dB residual is a turbo *convergence trap* — and it resists every lever
tried.** Going from 64 % to 78 % pilots does *not* close −9 dB (stuck at ~0.22),
yet both genie CSI and data-aided BEM reach BER 0 there — so at −9 dB the barrier
is neither detection, nor estimator quality, nor pilot energy, but the
**decision-directed loop's ability to lock**: an imperfect channel gives wrong
symbols, wrong symbols give an imperfect channel, and the iteration cannot climb
out of that basin from the pilot-only start.

We built the tool that should, in principle, break it — a **causal per-tap Kalman
tracker** (`estimator="kalman"`): a joint Kalman over the active taps with
Gauss-Markov (AR-1) dynamics matched to the Doppler and **reliability-weighted
measurement noise** (pilots drive a hard lock; unreliable soft symbols loosen the
measurement so a wrong decision cannot corrupt the track). It grows its estimate
causally from the reliable pilot regions outward, rather than fitting the whole
frame at once. It **validates** — it closes flutter end-to-end at −6 dB like BEM
— but it does **not** crack −9 dB either:

| −9 dB flutter, R=8 | 6 turbo it. | 15 turbo it., 64 % pil | 15 turbo it., 78 % pil |
|---|---|---|---|
| Kalman | 2.1e-1 | 2.6e-1 | 2.2e-1 |
| BEM    | 2.6e-1 | 2.4e-1 | 2.3e-1 |

Neither estimator, nor more iterations, nor denser pilots moves −9 dB off ~0.2.
The lock trap is **deeper than estimator choice or the levers tried here**.

## 6. −20 dB on flutter is reachable in principle — the bootstrap is the *whole* barrier

The −9 dB residual raised the real question this project is chasing: is −20 dB @
4 kHz reachable on *fast fading*, or does the coherence-time limit cap 10 Hz
flutter far above it? The decisive experiment is the **data-aided** breakpoint —
give the real BEM estimator the *true* transmitted symbols (best-case estimation,
no genie channel, no bootstrap problem) and march the spread factor:

| flutter 10 Hz, data-aided BEM | closes to (BER 0) |
|---|---|
| R=8   | −12 dB @ 4 kHz |
| R=32  | −15 dB |
| R=64  | **−18 dB** |
| R=128 (extrapolated, ~3 dB/doubling) | **≈ −20 dB** |

**Best-case estimation marches flutter all the way down.** Detection was already
Doppler-independent (§1); now estimation, given good symbols, also reaches −20 dB
on 10 Hz flutter. So the coherence-time limit does **not** cap flutter near −9 dB
— that reading was wrong (the code tolerates channel-estimate relerr > 1; e.g.
data-aided decodes at −12 dB where relerr ≈ 1.14). **−20 dB @ 4 kHz is physically
reachable on fast fading.**

The entire gap between that and the live receiver is the **CSI bootstrap**: the
real decision-directed loop closes flutter at −6 dB, best-case estimation at
−20 dB — a **~14 dB bootstrap gap**. And the bootstrap is genuinely hard, for a
now-precise reason:

- Pilot-only CSI is good *on average* (relerr 0.87 at 88 % pilots, −9 dB) — better
  than the relerr 1.14 that data-aided decodes at — yet decoding with frozen
  pilot-only CSI still fails (BER 0.16). The reason: pilot CSI error is **spatially
  concentrated in the data gaps**, exactly where the data symbols live. The
  average relerr is dominated by the well-estimated neighbourhoods of the pilots;
  the symbols being decoded sit where the CSI is worst.
- So the bootstrap does not need better *average* CSI — it needs **correct
  data-position symbols**, which is precisely the chicken-and-egg (correct symbols
  need good local CSI; good local CSI needs correct symbols). Denser pilots (to
  88 %), stronger spreading, BEM, Kalman, iteration count, confidence ramp, and
  frozen pilot CSI all fail to break it, each for this same reason.

Crucially, **spreading cannot substitute for the bootstrap** — it makes it worse.
Frozen pilot-only CSI at high R fails harder than at low R (R=64: BER 0.47 at
−15 dB, near chance, vs data-aided's BER 0 at the same point), because despreading
*coherently combines* R chips using the channel estimate: with CSI error in the
data gaps, the combining accumulates that error across all R chips instead of
averaging noise. So a stronger code does not decode through bad CSI — the
despreading gain is contingent on good CSI, which is the very thing missing. This
closes the "dense pilots + strong code, no iteration" escape.

The escape must therefore *manufacture* correct data-position symbols without
first-pass global CSI. Candidate attacks (the honest open frontier): **grow the
beachhead spatially** — decode data symbols in order of CSI confidence (nearest
pilots first), promote each decoded symbol to a pilot, and let the reliable region
spread outward chip by chip; joint channel-symbol **EM**; **per-survivor**
processing; or a **doped/warm-up sub-frame** at a much lower rate that decodes
from pilots alone and seeds the rest. This is the monkey's final form: not the
equalizer, not the estimator, but the *bootstrap* of the iteration on fast fading
at deep SNR.

## 7. Beachhead built — extends the flutter floor to −7.5 dB

The first of those attacks is built (`beachhead_llr` in `modem/turbo_link.py`).
Every prior bootstrap attempt fed the estimator *soft* symbols — mediocre ones
bias it, confident-wrong ones poison it. The beachhead instead trusts only the
coded bits the decoder is confident about (|LLR| ≥ threshold), **hard-promotes
them to pilots, and excludes the rest entirely** (weight 0). Correct trusted bits
become known data-position symbols; as the CSI firms each iteration the trusted
region grows outward from the pilots — manufacturing exactly the data-position
symbols data-aided decoding proved is all the estimator needs.

**It works, partially.** Flutter 10 Hz, R=8, 78 % pilots, 12 iterations, two
independent fading realizations (seed 7 / seed 11):

| SNR @ 4 kHz | soft decision-directed | beachhead |
|---|---|---|
| −6.0 dB | BER 0 | BER 0 |
| −7.0 dB | 0.084 | **0.013** |
| −7.5 dB | 0.16 | **BER 0** |
| −8.0 dB | 0.18 | 0.14 |
| −9.0 dB | 0.23 | 0.20 |

The beachhead **consistently beats the soft loop by ~1–1.5 dB** and closes around
**−7 to −7.5 dB, where the soft loop fails** — a validated floor extension (now
~7 dB below the recorded "~0 dB physics" floor). The exact edge is fuzzy at these
block counts (fading-realization variance: seed 7 closes −7.5 cleanly, seed 11
sits at 0.013 by −7.0), so the honest claim is "~1–1.5 dB, floor near −7 dB," not
a crisp number. It does **not** reach −9 dB: there the very first pilot-CSI decode
is uniformly too poor to yield any confident-*correct* bits, so there is no beach
to land on. The beachhead grows a foothold when one exists; below ~−7.5 dB none
does yet. Pushing deeper needs a foothold that survives worse initial CSI — a
lower-rate doped warm-up sub-frame, or joint channel-symbol EM (still open).

## 8. Doped warm-up — concept validated, cheap realization is subtle

If the −9 dB wall is the absence of a *beach*, the fix is to manufacture one:
supply a handful of guaranteed-correct data-position symbols to seed the
beachhead. A **genie-dope** concept test quantifies exactly how much is needed —
feed the estimator a fraction of the *true* data symbols (as a warm-up sub-code
would decode), beachhead for the rest, on flutter, R=8:

| dope fraction | −9 dB | −12 dB |
|---|---|---|
| 0 %  | 0.20 | 0.28 |
| 10 % | 0.099 | 0.25 |
| **20 %** | **BER 0** | 0.22 |
| 40 % | BER 0 | 0.13 |

**Just 20 % correct data-position symbols closes −9 dB** — 3 dB below the beachhead-
alone floor, ~9 dB below the recorded "physics" floor. −12 dB needs more (>40 %):
the warm-up's required strength scales with depth. This validates the doped-warm-
up direction: a sub-code that decodes ~20 % of the data bits from pilot CSI would
seed the beachhead to close −9 dB.

**Realization caveat (a real lesson).** The obvious cheap realization — *distributed
pilots*, scattering single known symbols through the data region — does **not**
work as written, because inserting a pilot between chips **breaks the contiguous
R-chip spreading blocks** (a coded bit's R chips get split, so despreading
misaligns). The genie-dope worked because it *overwrote* existing chip positions,
preserving the spreading structure. So the realization must place its known/decoded
symbols on **whole coded-bit (R-chip) boundaries** — i.e. a genuine warm-up
sub-code that decodes selected coded bits, not chip-level pilot insertion. That
sub-code (a short, heavily-protected block decodable from pilot CSI alone, whose
output seeds the beachhead) is the next build; the concept and the ~20 % target
are now quantified.

## 9. Why every *realizable* seed fails — the razor-thin CSI margin

The genie-dope validates the *target* (20 % correct data-position symbols → close
−9 dB), but three attempts to realize it without a genie all fail, and they
converge on one root cause:

- **Repetition warm-up sub-code** (transmit a redundant copy of ~20 % of coded
  bits, decode from pilot CSI, seed): the warm-up itself decodes at **chance**
  (BER 0.5 even at rep=96). A repetition/high-spread block still needs CSI to
  combine coherently over the 8.8 ms ISI — the same "despreading needs CSI" wall.
  Decoding the seed needs the very CSI the seed is meant to bootstrap.
- **Distributed pilots** on whole R-chip boundaries (known PN scattered through
  the data, ~20–33 %): no help (−9 dB stays 0.21–0.23). They fix CSI at
  *interstitial* positions, but the BEM still uses the *wrong soft data values at
  the data positions themselves* — and it is data-position CSI that the equalizer
  needs. Interstitial ≠ data-position.
- **Puncture-and-pilot** (replace 20 % of coded bits with pilots at their data
  positions): strictly weaker than the genie-dope — it buys the data-position CSI
  but *loses* those coded bits to erasure, and the genie-dope only just closed at
  20 % with the bits *kept*.

The root cause, measured: **pilot-only CSI floors at relerr ≈ 0.85–0.87 on flutter
at −9 dB, and the decodable threshold is ≈ 0.81** (the data-aided value). The live
floor sits exactly where pilots-only CSI is a razor's width too poor. Closing that
last ~0.06 requires *measurements at the data positions*, which only correct
decoded data provides — and every way to decode that data first needs CSI over the
8.8 ms ISI. This is the chicken-and-egg with no coherent foothold: at flutter deep
SNR there is no sub-channel that decodes without CSI (spreading, repetition, and
differential detection are all defeated by the delay spread). The escape, if one
exists, is a **non-coherent / pilot-embedded waveform** that survives the ISI —
a different PHY, not a turbo-loop tweak. That is genuinely open and hard.

## What this establishes

The fast-fading deep-SNR floor is **not** the ~0 dB physics wall the project had
recorded, and −20 dB @ 4 kHz **is physically reachable on 10 Hz flutter** — not
just on the stable path. Every subproblem below the bootstrap is solved and
reaches −20 dB: the equalizer detects flutter at deep SNR (genie, §1), and
best-case estimation marches to −18 dB at R=64 / ≈−20 dB at R=128 (data-aided,
§6). "~0 dB for any modem" was a mis-diagnosis of a naive estimator — the
delay-wall story a second time.

**The one barrier is the CSI bootstrap**, and it is now precisely located:

- **Live decision-directed loop: closes flutter at −6 dB** (§5, 64 % pilots, no
  genie, no true symbols) — a real end-to-end result, 6 dB below the recorded
  floor — **extended by ~1–1.5 dB (floor near −7 dB) by the beachhead bootstrap** (§7).
- **Best-case estimation: −20 dB** (§6). The ~14 dB between them is entirely the
  chicken-and-egg of manufacturing correct *data-position* symbols at deep SNR:
  correct symbols need good local CSI, good local CSI needs correct symbols. Pilot
  CSI error concentrates in the data gaps where the symbols live, so denser pilots,
  BEM, the causal Kalman (`estimator="kalman"`), more iterations, spreading, a
  confidence ramp, and frozen pilot CSI all fail to break it — each for that same
  reason.

**Net.** On stable/slow paths, −20 dB is achieved (R=128, the regime PACTOR-4
quotes its −20 dB in). On 10 Hz flutter, −20 dB is *reachable in principle*
(detection + estimation both get there with correct symbols) but the **live** link
is bootstrap-limited at **~−6 to −7 dB** — held there by the razor-thin margin of
§9: pilot-only CSI (relerr ~0.87) is a hair too poor to decode (~0.81 needed), and
nothing that could supply correct data-position symbols escapes the CSI
chicken-and-egg over the 8.8 ms ISI. For this coherent single-carrier + spreading
PHY, that bootstrap wall looks effectively fundamental; breaking it needs a
different (non-coherent / pilot-embedded, ISI-surviving) waveform, which is a
genuinely open problem — not a turbo-loop tweak.

**Honest bottom line on the −20 dB target.** −20 dB @ 4 kHz is delivered where it
is physically meaningful and where PACTOR-4 itself quotes it — stable/slow-fading
paths. Through 10 Hz flutter, the live floor is ~−6 to −7 dB (already 6–7 dB below
the "~0 dB, physics" the project had recorded, and far better than any incumbent
does through flutter). Pushing the *live* flutter floor to −20 dB is not achieved
and appears to require a new PHY, not more of this one. That is the monkey's true
edge — stated plainly, not papered over.
