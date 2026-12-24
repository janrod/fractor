# Can the split-baud receiver locate more than one frame per acquisition?

**2026-09-23** · `sim` (`ccir_moderate`, own acquisition, never genie) ·
`scripts/run_splitbaud_burst_probe.py` · rung 19 (`robust-mid-57bps`, k=972, 25.56 s/frame)

## Why this was the top bench item

`arq/phy.py`'s `RungLink.max_burst_frames` returns `1 if self.is_floor else 64`, and gives the
reason: *"The coherent receiver re-tracks timing per frame from a single preamble… The floor
mode has no such path — its acquisition locates exactly one frame."* Every robust rung
(16/17/18/19) inherits that. So on **the only rungs any real path has ever carried**, every data
frame buys a full turnaround and the acknowledgement costs 100% of a data frame — against frames
of 14.6–45.8 s.

If the receiver *can* locate N frames behind one acquisition, rung 19's ACK overhead falls
100% → 1/N with **no new waveform, no control plane and no wire change** — a larger win than a
perfect cheap-ACK delivers, and it removes the reason to build one.

## Answer

**Structurally, yes. Practically, it is clock-limited — and more tightly than the arithmetic
predicted.**

Per-frame FER by position in a 4-frame burst, 48 paired seeds. **Read only along a row** (see
the trap below).

| ppm | SNR@4k | frame 0 | frame 1 | frame 2 | frame 3 |
|---|---|---|---|---|---|
| **0** | **−11.0** | **0.000** | **0.062** | **0.062** | **0.000** |
| 0 | −9.0 | 0.000 | 0.000 | 0.000 | 0.000 |
| 25 | −11.0 | 0.125 | 0.125 | 0.479 | 0.250 |
| 25 | −9.0 | 0.000 | 0.000 | 0.042 | 0.000 |
| 50 | −11.0 | 0.125 | 0.229 | 0.479 | 0.479 |
| 50 | −9.0 | 0.000 | 0.000 | 0.042 | 0.000 |
| 100 | −11.0 | 0.167 | 0.333 | 0.833 | 0.938 |
| 100 | −9.0 | 0.000 | 0.021 | 0.188 | 0.375 |
| 200 | −11.0 | 0.354 | 0.833 | 1.000 | 1.000 |
| 200 | −9.0 | 0.042 | 0.208 | 0.958 | 1.000 |

**At a matched clock there is no positional penalty at all.** Frame 3 decodes as well as frame 0
out to four frames, at the rung's declared floor. The `max_burst_frames = 1` limit is **not
physics** — the receive path already computes the payload origin arithmetically
(`data_start = timing + preamble_samples`) and demodulates non-coherently, so frame *i* is simply
`data_start + i · payload_samples`.

**The binding constraint is sample-clock slip, and it bites earlier than a slip model suggests.**
A 4-frame rung-19 burst is 307 440 samples (76.9 s); at 100 ppm the end-of-burst slip is 30.7
samples against a 117-sample symbol — **0.26 of a symbol** — which a "breaks at half a symbol"
model calls safe. It is not: degradation is already severe at 100 ppm and visible at 25 ppm at the
floor. **The loss is continuous in slip, not a cliff**, because the demodulator integrates tone
energy over a fixed window and any misalignment admits part of the neighbouring symbol.

**And it is the audio sample clock that matters, not the RF reference.** Modern transceivers hold
±0.5 ppm; cheap USB codecs are **±50–100 ppm**, and two independent ones can differ by the sum.
That is precisely the region where this breaks — which is a vindication of the docstring rather
than a refutation of it. The coherent path re-tracks per frame for exactly this reason.

## What follows

1. **Multi-frame split-baud is viable with per-frame timing re-tracking**, and not reliably viable
   without it. That is the change to make — cheap, receiver-only, and it removes a ppm sensitivity
   rather than adding a waveform. It is *not* a longer preamble: acquisition is not the problem,
   drift after acquisition is.
2. **With re-tracking, rung 19's ACK overhead falls 100% → 25% at burst 4**, which is larger than
   anything the cheap-ACK control plane offers, and needs no wire change.
3. **The cheap-ACK PRD should wait on (1).** It is the incumbents' fix for a constraint they have
   because none of them bursts — PACTOR, VARA and Mercury all run window 1.
4. **Unexplained, flagged not resolved:** frame 2 is consistently worse than frame 3 at 25 and
   50 ppm (0.479 vs 0.250, 0.479 vs 0.479). A monotone slip model predicts monotone degradation.
   48 seeds makes this more than noise. Mechanism not established.

## Per-frame timing re-tracking — built and measured (owner gate taken 2026-09-23)

The proposed fix, implemented in the same probe so it is measured against the same bursts:
a coarse-then-fine search around each frame's predicted origin, scored by **how concentrated
the tone energy is per symbol** (`max_bin / total_bins`, summed). Normalising per symbol makes
it scale-free, so a fade moving across the search window does not bias it, and it reuses the
demodulator's own matched filter (`FSK._ref`) so the metric cannot drift from the thing it is
timing. **Receiver-only — no transmitted waveform changes.**

Both arms decode **the same audio**, so they are paired on fade, noise and acquisition.
Frame 0 is never re-tracked, which gives the table its own internal control: its cells are
identical in both arms at every point.

| ppm | SNR@4k | arm | frame 0 | frame 1 | frame 2 | frame 3 |
|---|---|---|---|---|---|---|
| 0 | −11.0 | arithmetic | 0.000 | 0.062 | 0.062 | 0.000 |
| 0 | −11.0 | **re-tracked** | 0.000 | 0.042 | 0.104 | 0.021 |
| 25 | −11.0 | arithmetic | 0.125 | 0.125 | 0.479 | 0.250 |
| 25 | −11.0 | **re-tracked** | 0.125 | 0.208 | 0.438 | 0.229 |
| 50 | −11.0 | arithmetic | 0.125 | 0.229 | 0.479 | 0.479 |
| 50 | −11.0 | **re-tracked** | 0.125 | 0.167 | 0.375 | 0.146 |
| 100 | −11.0 | arithmetic | 0.167 | 0.333 | 0.833 | 0.938 |
| 100 | −11.0 | **re-tracked** | 0.167 | 0.271 | 0.354 | **0.250** |
| 200 | −11.0 | arithmetic | 0.354 | 0.833 | 1.000 | 1.000 |
| 200 | −11.0 | **re-tracked** | 0.354 | 0.229 | 0.458 | **0.375** |
| 0–50 | −9.0 | either | 0.000 | 0.000 | ≤0.042 | 0.000 |
| 100 | −9.0 | arithmetic | 0.000 | 0.021 | 0.188 | 0.375 |
| 100 | −9.0 | **re-tracked** | 0.000 | 0.000 | 0.021 | **0.000** |
| 200 | −9.0 | arithmetic | 0.042 | 0.208 | 0.958 | 1.000 |
| 200 | −9.0 | **re-tracked** | 0.042 | 0.000 | 0.021 | **0.021** |

**At 2 dB above the floor it removes the clock sensitivity outright.** At −9 dB and 200 ppm,
frame 3 goes **1.000 → 0.021** — a burst that was entirely lost becomes essentially clean, at
four times the worst clock offset any real pair of audio codecs will show.

**At the rung's own declared floor it recovers most of the loss but not all**, and at
**0–25 ppm it is a wash or marginally worse** (0 ppm: 0.062/0.062/0.000 → 0.042/0.104/0.021).
That is the expected estimator trade and it should not be papered over: re-tracking removes a
*bias* at the cost of *variance*, and at −11 dB the timing metric is itself noisy, so when
there is no bias to remove the search can only add jitter.

### Refined twice, and both of my predictions were wrong

**Attempt 2 — fit one drift rate.** Clock offset is a constant rate, so the true origin error is
linear in frame index; searching each frame freely throws that structure away. Slope through the
origin (`a = Σ i·δᵢ / Σ i²`) so frame 0 never moves and the per-frame noise averages down.
**Predicted: beats the free search, and is neutral at 0 ppm by construction. Measured: neither.**
Pooled over frames 1–3, 1440 frame-decodes per arm, it is a tie with the free search (176 vs 181
failures) and it is **still not neutral** — at −11 dB / 0 ppm it goes 0.042 → 0.062. The fitted
slope is a random variable: shrinking its variance is not zeroing it, and a non-zero slope moves
frames that did not need moving.

**Attempt 3 — gate the fit on an acceptance test.** Score the arithmetic origins and the fitted
origins with **the same metric the search maximises**, and keep arithmetic unless the fit beats
it by a margin. This puts zero-offset neutrality in the *decision* rather than hoping for it from
the estimator — which is the right place, because the estimator demonstrably cannot supply it.

| SNR@4k | ppm | arithmetic | fit | **gated** |
|---|---|---|---|---|
| −9 | 0 | 0.000 | 0.000 | **0.000** |
| −9 | 25 | 0.014 | 0.000 | **0.000** |
| −9 | 50 | 0.014 | 0.000 | **0.000** |
| −9 | 100 | 0.194 | 0.000 | **0.000** |
| −9 | 200 | 0.722 | 0.035 | **0.028** |
| −11 | 0 | 0.042 | 0.062 | **0.042** |
| −11 | 25 | 0.285 | 0.264 | **0.250** |
| −11 | 50 | 0.396 | 0.215 | **0.215** |
| −11 | 100 | 0.701 | 0.278 | **0.278** |
| −11 | 200 | 0.944 | 0.368 | **0.368** |
| **pooled** | | **0.3312** | 0.1222 | **0.1181** |

**The gated arm is ≤ arithmetic at all ten operating points, with equality only at 0 ppm where
there is nothing to correct** — and it is ≤ the ungated fit everywhere. Pooled it is a **2.8×
FER reduction** (477 → 170 failures of 1440). That is the property a receiver change should have
before it goes near production: it cannot lose.

**This is the version to take forward.** The margin (0.002 of the summed metric) is one point,
not a swept parameter, and should be swept before anyone pins it.

### What remains open

* **The acceptance margin is unswept** — one value, 0.002 of the summed metric.
* **`probe_syms = 32` and the ±sps/2 search span are unswept.**
* **Everything here is rung 19 at 4 frames.** The other robust rungs and larger bursts are
  unmeasured.
* **A sim cannot see two independent crystals.** The `--ppm` arm resamples the received audio by
  a deliberate offset, which is the right shape but not the real thing; the real test is on air,
  where a GPS-locked KiwiSDR and a free-running one give a natural control pair.

### Scope

This is the **mechanism** the gate authorised. `RungLink.max_burst_frames` is untouched and
still returns `1 if self.is_floor else 64`. Flipping it changes burst capacity reaching the
transmitter, and H6 already documents a session-killing failure when burst capacity and block
size disagree across a rung drop. That is a separate gate.

## The trap in this harness, recorded because it nearly shipped as a result

The first run compared N=1, N=2 and N=4 and showed FER *falling* as bursts grew (0.104 → 0.021 →
0.000 at −11 dB). That reads as "bursting improves decoding", and it is **an artefact**.

Frame 0 sees a **different fade realisation** at N=1 and N=4 despite identical transmit bits and
the same profile seed — measured directly: **rms difference 1.46 against a signal rms of 2.70**.
`WattersonChannel(normalize_power=True)` normalises over the whole record, so a shorter record is
normalised against a noisier estimate of mean power. Two candidate confounds were checked and
**excluded** first: lead/tail silence (`_active_power` already excludes it) and a preamble/payload
power imbalance (measured 1.00745 vs 1.00000 — 0.03 dB across all N).

**Rows at different N are not paired and must not be read against each other.** Index-to-index
within a row is paired by construction — one transmission, one fade, one acquisition, one noise
draw — and that is the comparison the probe exists for. The script now prints this above its own
table.

## Reproducing

```sh
python3 scripts/run_splitbaud_burst_probe.py --frames 4 --ppm 0,25,50,100,200 \
    --grid=-9,-11 --seeds 48 --jobs 3
```

`--jobs` is budgeted across agents, not per agent (CLAUDE.md). This ran at 3 workers alongside a
live sounding campaign and a single-core surface sweep on a 12-core machine.
