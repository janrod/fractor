# The crawl family's efficiency gap is the binary payload — 2.7× at rung 17's floor

**Evidence class:** `passband-sim` · `ccir_moderate`, own acquisition, paired seeds
**Harness:** `scripts/run_deep_mary_rungs.py` · raw: `results/deep_mary_screen.json`,
`results/deep_mary_confirm.json`

## The question

Rung 19 was built by raising the split-baud payload's FSK **order** and nothing else
(`run_mary_order_sweep.py`, WS-P P8). Re-pointed to `payload_m=32` on 2026-09-22 it moved
from 8.49 to **7.50 dB Eb/N0** at its declared floor — which is the *coherent* family's
efficiency class, not the crawl family's:

| rung | rate | floor | Eb/N0 |
|---|---|---|---|
| 16 `robust-crawl-establish` | 15.38 bps | −11 dB | **13.15 dB** |
| 17 `robust-crawl-deep` | 5.13 bps | −17 dB | **11.92 dB** |
| 18 `robust-crawl-hold` | 2.56 bps | −20 dB | **11.94 dB** |
| 19 `robust-mid-57bps` (m=32) | 56.51 bps | −11 dB | **7.50 dB** |
| 8 `turbo-bpsk-803bps` | 669.40 bps | 0 dB | 7.76 dB |
| FST4 (published, P9) | — | — | ~4.2 dB |

WS-P **P10** names the crawl rungs' 11.9–13.2 dB as "the crawl family's real problem": they
pay the coherent serial-tone family's efficiency while flying a non-coherent waveform. Rung
19 has left that class. **Is the difference the order, and does it work at depth too?**

## The prediction, made before measuring

At a fixed floor, Eb/N0 headroom converts directly into rate. If a deep rung reached rung
19's 7.50 dB:

    rung 17:  5.13 bps -> 14.19 bps  (2.8x)  at −17 dB@4k
    rung 18:  2.56 bps ->  7.11 bps  (2.8x)  at −20 dB@4k

The same arithmetic applied to rung 16 predicts **56.50 bps**; rung 19 measures **56.51**.
One confirmation is not a law, which is why this was measured rather than asserted — but it
is why the prediction was worth the machine time.

## Method

**Rate and key-down are held; only the order varies.** Every arm carries `message_len` 486 at
13.7–14.0 bps in ~43.2 s, so an arm-to-arm floor difference is an order difference. The baud
falls as the order rises to hold the rate, which is what makes the high orders possible at
all: **m=64 and above fit inside fs=4000 here and did not in P8**, where a 57-baud payload
put 64 tones past Nyquist. Nyquist was never an order limit — it is a *baud* limit, and a
deep rung is slow.

Every payload comb is exactly orthogonal (max off-diagonal 0.00e+00, tones on the 1/T grid).

**Sanity before any other number** (CLAUDE.md): all eight arms at +10 dB@4k, 24 seeds,
**FER 0.000 on every one**. A harness that has not decoded a known-good input has printed
FER 1.000 across a whole sweep twice in this repo.

## Result — screen, 32 paired seeds

| arm | m | bps | floor | Eb/N0 |
|---|---|---|---|---|
| m2 | 2 | 13.66 | −12.0 | 12.66 |
| m4 | 4 | 13.66 | −16.0 | 8.66 |
| m8 | 8 | 13.66 | −17.0 | 7.66 |
| m16 | 16 | 13.96 | −17.0 | 7.57 |
| m32 | 32 | 13.96 | −16.0 | 8.57 |
| m64 | 64 | 13.96 | −17.0 | 7.57 |
| m128 | 128 | 13.96 | −17.0 | 7.57 |
| m256 | 256 | 13.96 | −16.0 | 8.57 |

The non-monotonic m32/m256 rows are 32-seed resolution (the gate is FER ≤ 0.10 and 32 seeds
resolve 0.031), so the top arms were re-run.

## Result — confirm, 128 paired seeds

| arm | m | bps | floor | Eb/N0 |
|---|---|---|---|---|
| m2 | 2 | 13.66 | **none in −15…−19** | — |
| m8 | 8 | 13.66 | −16.0 | 8.66 |
| **m16** | 16 | **13.96** | **−17.0** | **7.57** |
| m32 | 32 | 13.96 | −17.0 | 7.57 |
| m64 | 64 | 13.96 | −17.0 | 7.57 |

**A 13.96 bps rung reaches −17.0 dB@4k — rung 17's own floor at 2.7× its rate.** Predicted
14.19 bps; measured 13.96.

## What it says

1. **P10's anomaly is the binary payload, and M-ary removes it.** m=2 at this rate does not
   reach −15 dB; m≥16 reaches −17.0. That is **≥5 dB** of the crawl family's 4.4 dB Eb/N0
   deficit against rung 19, recovered by the order alone at identical rate, airtime, code and
   block.
2. **At this rate the family has one efficiency, once it is M-ary.** m16/m32/m64 all land
   at 7.57 dB Eb/N0, and rung 19 sits at 7.50 — across a 4× rate range and 6 dB of depth.
   **This does not extend downward — see the −20 dB attempt below, which is why the claim
   is scoped to the rates measured rather than to the family.**
3. **The saturation point moves with depth.** The mid-ladder wanted m=32 (m8→m32 was worth
   ~0.9 dB there); at the deep end m=16 is already at the plateau and m=8 is 1 dB short.
4. **~3.4 dB still separates this family from FST4's ~4.2 dB Eb/N0.** Not closed, but the
   gap is now a third of what P10 recorded.

## The −20 dB attempt, and where the prediction breaks

The same construction one rate down, `message_len` 243 at ~6.78 bps in ~44.2 s
(`--family 20`), targeting rung 18's −20 dB. Sanity clean: FER 0.000 on all five arms at
+10 dB@4k. 128 paired seeds:

| arm | m | bps | floor | Eb/N0 |
|---|---|---|---|---|
| d20-m2 | 2 | 6.79 | none in −17…−22 | — |
| **d20-m8** | 8 | 6.78 | **−18.0** | **9.71** |
| d20-m16 | 16 | 6.78 | −18.0 | 9.71 |
| d20-m32 | 32 | 6.78 | −17.0 | 10.71 |
| d20-m64 | 64 | 6.78 | **none in −17…−22** | — |

**The prediction fails here, and that is the finding.** It called for 7.11 bps at −20 dB;
the measurement gives 6.78 bps at −18, at **9.71 dB Eb/N0 against the 7.57 the −17 family
reached**. Efficiency is not constant down the ladder — it degrades as the rate falls, and
past m=16 it degrades with *order* too, m=64 failing outright where m=8 clears.

### The mechanism — hypothesised, then falsified

**What was written here first was wrong and is retracted.** The original text asserted that
the long symbols decorrelate within themselves: holding the rate while raising the order
forces the baud down, and a 286 ms symbol on a channel with a ~0.8 s coherence time would
have the channel move inside the symbol that non-coherent detection integrates across. It is
a tidy story, it was stated as the mechanism, and the falsifier kills it.

**Falsifier 1 — hold the waveform, vary the Doppler.** If it is coherence time, the same arm
on a slower channel must recover. `ccir_moderate`'s 1 ms delay profile, −17 dB@4k, 48 seeds,
only the Doppler spread moving (fraction decoded bit-exact):

| arm | rate | symbol T | 0.05 Hz | 0.10 Hz | 0.25 Hz | 0.50 Hz |
|---|---|---|---|---|---|---|
| d20-m64 | 6.78 bps | 286 ms | 0.833 | 0.729 | 0.812 | 0.792 |
| d20-m16 | 6.78 bps | 190 ms | 0.896 | 0.812 | 0.917 | 0.938 |
| d20b-m2 | *4.13 bps* | 78 ms | 0.958 | 0.938 | 0.979 | 1.000 |

**Flat across Doppler.** A ten-fold slower channel — coherence time ~8 s against a 286 ms
symbol — does not recover m=64. Each row holds one arm fixed and moves only the Doppler, so
**the coherence-time falsification stands.**

**Read DOWN this table with care (corrected 2026-09-23).** The first two rows are the same
rate and are a fair order comparison. The third is **4.13 bps against the others' 6.78**, so
at a fixed SNR it carries more Eb/N0 — its higher score is partly just a lower rate, and it
must not be read as "shorter symbols are better".

**Falsifier 2 — hold the Doppler, vary the delay spread.** The other thing the order changes
is how wide the comb is (m=64 spans 220 Hz, m=8 spans 49 Hz) against a coherence bandwidth of
roughly 160 Hz at 1 ms. Doppler held at 0.5 Hz, 48 seeds:

| arm | comb span | 0.0 ms | 0.5 ms | 1.0 ms | 2.0 ms |
|---|---|---|---|---|---|
| d20-m64 | 220 Hz | 0.896 | 0.875 | 0.792 | 0.792 |
| d20-m32 | 130 Hz | 0.917 | 0.917 | 0.917 | 0.896 |
| d20-m16 | 79 Hz | 0.979 | 1.000 | 0.938 | 0.938 |
| d20-m8 | 49 Hz | 0.979 | 0.979 | 0.958 | 0.979 |

Frequency selectivity is **part** of it — the widest comb loses 0.10 going from a flat channel
to 1 ms, and the narrow ones lose nothing. But at **0.0 ms, with no selectivity at all**,
m=64 is still 0.896 against m=8's 0.979 (all at 6.78 bps, a fair comparison).

**Falsifier 3 — is it fading at all? Separate AWGN from flat Rayleigh (2026-09-23).**
Non-coherent M-FSK theory says higher order must WIN at fixed Eb/N0 on AWGN, so the arms
were run on three channels at held rate, 128 paired seeds. At **13.96 bps**:

| channel | arm | −16 dB | −18 dB |
|---|---|---|---|
| AWGN | m8 / m16 / m64 | 0.000 / 0.000 / 0.000 | 0.000 / 0.000 / 0.000 |
| flat (0 ms, 0.5 Hz) | m8 | 0.008 | 0.289 |
| | m16 | 0.008 | 0.117 |
| | **m64** | 0.000 | **0.070** |
| moderate (1 ms) | m8 | 0.000 | 0.328 |
| | m16 | 0.008 | 0.133 |
| | **m64** | 0.000 | **0.047** |

**At 13.96 bps the order penalty does not exist — m=64 is the BEST arm, by 7× on FER.**
AWGN is error-free for every arm well past the fading floors, so nothing is saturating.

So the penalty is **not a property of order**; it is a property of **order at low rate**. The
optimum order falls as the rate falls — m≥16 at 13.96 bps, m8–16 at 6.78, m2 at 4.13 — and
since rate and order together fix the baud, what actually varies is the symbol period. It is
not a clean threshold in T either (238 ms clears at 6.78 bps while 233 ms fails at 4.13), but
those two are at different rates and so at different Eb/N0, which is exactly the confound
corrected above.

**Where that leaves it.** Coherence time is falsified. Frequency selectivity is a real but
partial term, confined to the widest combs. The remaining effect is a reproducible
**order × rate interaction** with no mechanism established, and it is a measurement, not a
law. What it is *not* is "higher order is worse" — at the rates the mid-ladder actually
flies, higher order is better.

### The −20 dB point, measured — and the order lever inverts

Extrapolating the measured 9.71 dB put a −20 dB arm near 4.3 bps. Measured (`--family 20b`,
`message_len` 192, 4.13 bps in 54.9 s, sanity clean, 128 paired seeds):

| arm | m | baud | symbol T | floor | Eb/N0 |
|---|---|---|---|---|---|
| **d20b-m2** | 2 | 12.90 | 78 ms | **−19.0** | **10.86** |
| d20b-m4 | 4 | 6.45 | 155 ms | −18.0 | 11.86 |
| d20b-m8 | 8 | 4.30 | 233 ms | none in −18…−23 | — |
| d20b-m16 | 16 | 3.23 | 310 ms | none in −18…−23 | — |

**At this rate the order lever runs backwards: BINARY is the best arm and m≥8 fails
outright** — the exact reverse of the −17 family, where m=2 could not reach −15 and m≥16
reached −17.0. The crossover is somewhere between 6.8 and 4.1 bps.

**This substantially narrows the claim this document opened with.** Rung 18 reaches −20 dB at
2.56 bps with a binary payload at 25 baud (40 ms symbols) and repetition; nothing measured
here beats it. Rung 17 at −17 dB is beaten, by 2.7×. So:

* **rung 16's rate is where the 5 dB actually sits**, and rung 19 already takes it;
* **rungs 17 and 18 are much closer to right than "11.9–13.2 dB Eb/N0" makes them look** —
  at their rates, short binary symbols with repetition is what wins, which is what they do.

P10's framing — that the crawl family pays the coherent family's efficiency for no reason —
holds at rung 16's rate and does **not** hold at rungs 17/18's.

This also bounds P9 (airtime-for-depth): trading rate for depth does not hold Eb/N0 constant
on a fading channel, so the ~6 dB that argument claims inside the 64 s cap needs re-pricing
against a coherence-time limit rather than an airtime one.

## What this does NOT establish

* **Rung 18 is not beaten.** The 4.3 bps arm reaches −19.0 dB, one dB short, and rung 18
  already delivers 2.56 bps at −20. The ~7.1 bps prediction is falsified, not confirmed.
* **The base order penalty on a flat fading channel has no mechanism yet.** Two hypotheses
  were tested and only one partly survived (see above).
* **No ladder change is proposed here.** This is a measurement. Appending a rung is an owner
  gate, needs its own airtime/selection review (43.2 s against the 64 s robust cap), and
  rung 17 carries **real-path evidence this candidate does not** — it decoded 1.8 dB below
  its nominal floor at 8294 km on 2026-09-21.
* `passband-sim` on `ccir_moderate` only. No AWGN column, no `good`/`poor`, no real path.
* The floors are read at the FER ≤ 0.10 gate on a 1 dB SNR grid, so they are quantised to
  1 dB and a "−17.0" is "clears the gate at −17, not at −18".
