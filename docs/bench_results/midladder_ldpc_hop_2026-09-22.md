# Two levers on the mid-ladder rung — an LDPC payload and frequency diversity. Both are worth nothing

> **Salvaged 2026-10-04 from branch `ws-p/midladder-ldpc-hop` (`b6fde0f`), doc only.** The branch's
> code conflicts with today's `modem/split_baud.py` and was not merged; the branch stays in git.
> Every number below was measured on rung 19's **pre-re-point** geometry (before the m=32 P8
> re-point, `df163f6`). The two negatives (LDPC payload, frequency diversity) stand as recorded.
> The one positive, **K=13 r1/2 at +0.28 dB and about half the bandwidth**, would need
> re-measuring on the shipped rungs 19/20/21 before it means anything for the ladder.

**Evidence class:** `passband-sim` (real generated audio, `channel_sim` Watterson
`ccir_moderate`, **own acquisition — never genie**, deployed robust `fs = 4000`).
**Date:** 2026-09-22. **Harness:** `scripts/run_midladder_ldpc_hop.py` (legs `sanity` /
`sweep` / `paired` / `nvscale` / `bandwidth` / `keydown`); raw rows in
`results/midladder_ldpc_hop_*.json`.
**Baseline and control:** the rung that passed its kill gate the same day —
`docs/bench_results/midladder_split_acq_2026-09-22.md`, **56.68 bps at a −10.0 dB@4k
floor, FER 0.070 at 128 seeds, 25.514 s key-down, 38.10 delivered bps/key-down.**
Every arm below is paired against it, seed for seed.

## The verdict, first line

| lever | worth in dB | worth in bps | verdict |
|---|---|---|---|
| **A — 802.11n rate-1/2 LDPC instead of `k9_r13`**, at equal rate | **−0.03** | **0** | null (paired net −8 of 40 discordant, p = 0.27) |
| A — the same LDPC at equal **baud** | **≥ 2.2 worse** (crossing above −8, the shallowest SNR swept) | +29.0 raw (56.68 → 85.71 bps) | **misses the gate at every SNR in band** (net −228 of 232, p = 8e-66) |
| **B — frequency hopping** on the payload (m=8, 2 bands, 760 Hz) | **+0.00** | **0** | exact null: 18 won, 18 lost, p = 1.00 |
| **B — a wider payload comb** (220 Hz spacing, tones over 1540 Hz) | **+0.02** | **0** | null (net +5 of 41, p = 0.53) |

**Neither lever gets materially closer to 260 bps at −10.9 dB.** The best confirmed
in-band arm is still ≈57 bps and VARA's level 3 stays **4.6×** ahead. This is a clean
negative on both, and it is the fourth and fifth thing to die in this band.

**What did move is a third lever neither brief named: constraint length.** `k13_r12`
(K=13, rate 1/2) at baud 37.736, same order, same block, same rate to within 1.4% and the
same key-down to within 0.9%, is **+0.28 dB** (FER 0.0469 vs 0.0703 at −10 dB@4k, 128
seeds) and **+19 of 65 discordant pairs, p = 0.025** — the only arm here that beats the
baseline significantly. `k15_r12` adds nothing over it (+16 of 66, p = 0.064) at 2.8× the
decode cost.

And the rate-1/2 arms at baud 37.736 — LDPC and both convolutional ones alike — occupy
**half the baseline's bandwidth at the same information rate**: a converged **1309–1350 Hz**
at −26 dB against a baseline that does not converge at all (see "Bandwidth", which also
flags a published figure).

## Sanity first — and it caught something

`--leg sanity`, every arm at +10 dB@4k on `ccir_moderate`. Round 1: **13/13 error-free at
32 seeds**, detection 1.000. Round 2 at 16 seeds: **one failure**, `F2-ldpc-R1-sp240` at
FER 0.375, which is a defect and not a result — diagnosed below and excluded, along with
its `conv` twin, from every number above. No other arm has ever been anything but
error-free on the known-good input, and detection is **1.000 at every swept SNR for every
arm** including the −12 dB rows.

## Lever A — the LDPC is worth nothing as deployed, and ~0.34 dB at best

`fec.ldpc.LDPCCode.from_802_11n("1/2")` is n=1944, k=972, and the rung's `message_len` is
already 972, so the block length needed nothing. Only rate 1/2 is tabulated, so the arms
reach lower rates with `repeat` — R2 is an effective 1/4, R3 an effective 1/6, which is the
rate a VARA level-3 decomposition implies (52 carriers × 41.67 Bd, 2% pilots → 0.136 bits
per carrier-symbol).

**The equal-rate family holds everything else fixed.** Same k = 972 bits, same ≈17.1 s
payload, same ≈25.5 s key-down, info rate within 1.4% — only the code moves.
`scripts/tests/test_run_midladder_ldpc_hop.py` asserts that against the built links rather
than against the intent, because the FSK modem quantises baud to whole samples/symbol.

### The 128-seed confirmation (`ccir_moderate`, own acquisition, paired seeds)

FER at each SNR@4k; `x0.10` is the FER = 0.10 crossing interpolated in log10(FER) between
bracketing grid points, never extrapolated.

| arm | code | baud | info bps | −8 | −9 | **−10** | −11 | −12 | x0.10 | vs A0 |
|---|---|---|---|---|---|---|---|---|---|---|
| **A0 baseline** | `k9_r13` r1/3 | 57.14 | 56.68 | 0.000 | 0.016 | **0.0703** | 0.313 | 0.750 | −10.24 | — |
| A1 LDPC | 802.11n r1/2 | 37.74 | 56.60 | 0.008 | 0.023 | **0.0703** | 0.367 | 0.836 | −10.21 | **−0.03** |
| A5 conv | `k9_r12` r1/2 | 37.74 | 56.14 | 0.008 | 0.016 | 0.164 | 0.367 | 0.805 | −9.79 | −0.45 |
| **A6 conv** | `k13_r12` r1/2 | 37.74 | 55.91 | 0.000 | 0.000 | **0.0469** | 0.203 | 0.617 | −10.52 | **+0.28** |
| A7 conv | `k15_r12` r1/2 | 37.74 | 55.80 | 0.000 | 0.000 | 0.0312 | 0.242 | 0.586 | −10.57 | +0.33 |
| B1 LDPC, equal **baud** | 802.11n r1/2 | 57.14 | **85.71** | 0.148 | 0.453 | 0.758 | 0.969 | 1.000 | none in grid | ≥ 2.2 worse |

The baseline row reproduces the published 0.070 at −10 dB exactly, on an independent
harness. That is the strongest statement available that these numbers are comparable.

### The paired test, pooled over −9/−10/−11 (384 paired frames per arm)

Exact two-sided binomial on the discordant pairs — the marginals at 128 seeds cannot
separate a 0.03 FER difference, and the discordances can.

| arm | won | lost | net | discordant | p |
|---|---|---|---|---|---|
| A1 LDPC | 16 | 24 | **−8** | 40 | 0.27 |
| A5 conv `k9_r12` | 32 | 51 | −19 | 83 | 0.048 |
| **A6 conv `k13_r12`** | 42 | 23 | **+19** | 65 | **0.025** |
| A7 conv `k15_r12` | 41 | 25 | +16 | 66 | 0.064 |
| B1 LDPC equal-baud | 2 | 230 | −228 | 232 | 8e-66 |

**Why the literature's 2–3 dB does not appear here, in two parts.** First, the incumbent in
this comparison is not a weak code: the LDPC *does* beat `k9_r12` at the same rate and baud
by 0.42 dB, which is the textbook direction — but the shipped payload is `k9_r13`, rate 1/3
with d_free 18, and it is already 0.45 dB better than `k9_r12`. The LDPC wins its
like-for-like and still only draws level with what is flying. Second, the channel is not
the LDPC's regime: a 17.2 s block at 0.5 Hz spans ~8.6 fade periods behind a whole-burst
interleaver, and the per-bit LLRs come from a non-coherent square-law detector, not a
coherent one.

### The adversarial check, and it changes the ceiling rather than the verdict

`--leg nvscale`. The link measures its own noise variance from the lead-silence gap.
**Soft Viterbi is scale-invariant, so no error in that estimate can reach a `k9_r13`
frame — belief propagation is not.** A biased variance would handicap the LDPC arm and read
as a code result, so it is priced before any Lever-A conclusion: a deliberate multiplier on
the link's own measurement, 128 seeds, four SNRs.

| arm | decoder | nv ×1 | nv ×2 | nv ×3 |
|---|---|---|---|---|
| A0 `k9_r13` | soft Viterbi | −10.24 | −10.19 | −10.13 |
| A6 `k13_r12` | soft Viterbi | −10.52 | −10.53 | −10.52 |
| **A1 LDPC** | **BP (sum-product)** | **−10.21** | **−10.58** | −10.55 |

(x0.10 crossing, dB@4k.) The two Viterbi arms are flat across a 3× swing, as scale
invariance predicts; the LDPC arm moves **+0.37 dB**. So Lever A's null is a *deployed-chain*
null, not a coding-theory one: the gap estimator sits about one doubling away from BP's
optimum. **Even with that corrected the LDPC reaches −10.58 against `k13_r12`'s −10.52** —
0.06 dB, for a new noise-variance calibration the crawl family has never needed. That is the
decision-grade form of the negative.

At 96 seeds the same sweep also shows BP falling apart at ×0.25 (FER 0.50 at −10 dB) while
the conv arm does not move at all (0.0833 at ×0.25, ×0.5, ×1 and ×2) — the asymmetry is
large, one-sided, and entirely the decoder's.

### Equal baud: +51% rate, and it misses the gate everywhere

At the baseline's 57.143 Bd the rate-1/2 LDPC carries **85.71 bps** in an 11.34 s payload,
so its key-down falls to 19.70 s and it delivers **49.33 bps per key-down, 1.29× the
baseline's 38.10**. It also runs **FER 0.148 at −8 dB and 0.758 at −10**, so there is no SNR
in this band where it holds FER ≤ 0.10. It is the rung-8 trade the PRD rejected on
engineering grounds, offered again by a different code, and it is rejected again for the
same reason: both incumbents reduce rate to hold reliability.

## Lever B — frequency diversity, measured, and it is a null

Eight tones at 120 Hz span 840 Hz against a coherence bandwidth of ~1000 Hz on
`ccir_moderate`, so they do fade together — the premise is correct. The conclusion does not
follow, and the reason is in the numbers already on the page: **the block already has the
diversity.** 17.2 s at 0.5 Hz is ~8.6 fade periods behind a whole-burst interleaver, so the
code is not diversity-starved, and adding frequency diversity to a channel that is already
ergodic over the block buys nothing. `scripts/run_freq_hop_diversity.py` measured hopping's
gain at **0.02 Hz**, where the burst is far *shorter* than the coherence time — the
non-ergodic case, which is not this one.

| arm | what changed | −9 | **−10** | −11 | x0.10 | vs A0 | paired net (p) |
|---|---|---|---|---|---|---|---|
| A0 baseline | — | 0.016 | **0.0703** | 0.313 | −10.24 | — | — |
| C1 | 2 hop bands, 760 Hz step, m=8 | 0.016 | **0.0703** | 0.313 | −10.24 | **+0.00** | **+0 of 36 (1.00)** |
| C7 | 2 hop bands, 620 Hz step, m=8 | 0.016 | 0.0859 | 0.242 | −10.15 | −0.09 | +7 of 33 (0.30) |
| D2 | comb 120 → 220 Hz, m=8 | 0.016 | **0.0703** | 0.273 | −10.26 | +0.02 | +5 of 41 (0.53) |
| F1 | LDPC **and** comb 220 Hz | 0.016 | 0.117 | 0.367 | −9.92 | −0.32 | −13 of 43 (0.066) |
| C2 | m=4, no hop (C6's control) | 0.125 | 0.391 | 0.727 | −8.89 | −1.35 | −108 of 132 (1e-23) |
| C6 | m=4, 3 hop bands, 550 Hz | 0.078 | 0.320 | 0.719 | −9.17 | −1.07 | −92 of 122 (3e-18) |

C1 is an **exact** null — the same FER at all three SNRs, 18 discordant pairs won and 18
lost. The wider comb's 32-seed screen said **+0.84 dB** and the 128-seed confirmation says
**+0.02**; that is the second time this family's screening order has inverted, and it is why
a 32-seed row is never reported as a result here.

**More hop bands are only reachable by dropping the modulation order, and the order costs
more than the hopping returns.** Nyquist at `fs = 4000` leaves room for two m=8 bands or
four m=4 bands. C2 → C6 measures hopping's own gain cleanly, at a fixed order: **+0.28 dB**
(−8.89 → −9.17). Dropping m=8 → m=4 to get there costs **1.35 dB**. Net −1.07, and the pair
loses to the baseline at p ≈ 1e-18.

Stacking is not additive either: F1 (LDPC + wide comb) is −0.32 dB where its two halves were
−0.03 and +0.02 — consistent with both being noise around zero.

## The wall that bounds Lever B, found by the sanity leg

`F2-ldpc-R1-sp240` — an LDPC payload on a 240 Hz comb, top tone 1980 Hz — fails **6/16 at
+10 dB@4k**, with **1–2 residual bit errors out of 972** and BP reporting non-convergence,
unchanged at 200 iterations. That is not a channel wipeout; it is a handful of confidently
wrong LLRs.

The payload demodulates **real passband audio** (`SplitBaudLink.receive` de-rotates the
analytic signal and takes its real part), so correlating a real tone at *f* against
exp(−j2π*ft*) leaves a term at 2*f*, which in a band sampled at `fs` beats at |`fs` − 2*f*|.
That term averages away over a symbol only if it completes enough cycles in one:
**cycles = 2·(`fs`/2 − f_top)/baud**. It does not average away for a tone parked at the band
edge, and the residue is the same bias on the same tone for the whole burst — no interleaver
spreads it.

Swept at +10 dB@4k on `ccir_moderate`, 16 seeds, m=8 payload, spacings 120…240:

| spacing | top tone | cycles/symbol (LDPC, baud 37.74) | LDPC FER | conv FER (baud 57.14) |
|---|---|---|---|---|
| 220 | 1840 | 8.48 | 0/16 | 0/16 |
| 230 | 1910 | 4.77 | 0/16 | 0/16 |
| 235 | 1945 | 2.92 | 0/16 | 0/16 |
| **240** | **1980** | **1.06** | **6/16** | 0/16 |

The falsifier was run and did not fire: **the same arm with the identical tone comb at
`fs = 8000` is error-free** on `ccir_moderate`, `ccir_good` and `flutter_10hz` (0/12 each),
while at `fs = 4000` it fails 6/12, 2/12 and 8/12. It is the image, not the comb geometry.

So the payload comb at the deployed `fs = 4000` is capped near **235 Hz spacing** by the
self-image, **not by Nyquist at 2000 Hz** — and the rate-1/3 Viterbi arm survives even at
0.70 cycles where BP does not, which is the same robustness asymmetry the `nvscale` leg
measured. `IMAGE_BEAT_CYCLES_MIN = 2.0` in the harness records the threshold between the
measured pass and the measured failure, `geometry()` reports the margin per arm, and both
240 Hz arms are excluded from every result above.

## Bandwidth — and a flag on a figure published the same day

`--leg bandwidth`, ≥40 000 payload symbols of continuous modulation, never one keyed burst.
Jurisdiction stated: the USA measures the **−26 dB** width (47 CFR §97.3(a)(8)) and §97.307
caps data at **2800 Hz** on 160–10 m; Japan measures **99% power**, limit 3000 Hz.

**The −26 dB figure for this family cannot be measured at the deployed `fs = 4000`.** M-FSK
here keys tones with a hard phase discontinuity every symbol, so the emission has skirts far
outside the tone comb; at `fs = 4000` the representable band is 0–2000 Hz and the baseline's
−26 dB contour **runs into the band edge** (56.6…2000.0 Hz). What comes back is `fs`/2 minus
a bit — a property of the analysis band, not of the waveform. The harness now measures at
several analysis rates and flags `bw26_is_band_limited`.

| arm | −26 dB @4000 | band-limited? | @16000 | @32000 | 99% @4000 | PAPR |
|---|---|---|---|---|---|---|
| **A0 baseline** | 1943.4 | **yes** | 2857.4 | 2714.8 | 1314.7 | 2.98 |
| **A1 LDPC r1/2 b37.7** | 1585.0 | no | **1347.7** | **1304.7** | **978.6** | 2.99 |
| **A6 conv `k13_r12` b37.7** | 1547.4 | no | **1347.7** | **1308.6** | **977.8** | 2.99 |
| A7 conv `k15_r12` b37.7 | 1547.4 | no | 1349.6 | 1308.6 | 977.5 | 2.99 |
| D2 comb 220 Hz | 1886.2 | no | 3087.9 | 2878.9 | 1674.8 | 2.98 |
| C1 hop ×2 (760 Hz) | 1943.4 | yes | 4423.8 | 3539.1 | 1703.9 | 2.98 |
| C3 hop ×4, m=4 (420 Hz) | 1915.0 | yes | 7994.1 | 7230.5 | 1717.7 | 2.98 |

Two things follow, and the first is a correction.

**`midladder_split_acq_2026-09-22.md`'s "1943 Hz at −26 dB: legal in the USA with 857 Hz of
margin" is not supported by its own measurement.** That figure is band-limited — its contour
touches Nyquist exactly — and measured in a band wide enough to contain the emission the
same waveform reads **2715–2857 Hz**, straddling the 2800 Hz limit. Nor does it converge
(2914–3886 Hz across `fs` 4000…32000 at constant 0.49 Hz resolution), so no −26 dB number
can be stated for the m=8 payload at baud 57.14 from generated audio at all. This does not
say the rung is illegal — a real chain resamples to 48 kHz through an interpolation filter
and then a PA, and CLAUDE.md's **G2 is explicit that nothing has been measured through a
PA**. It says the margin claim has no measurement behind it. Flagged, not silently edited:
the shipped note is owner-gated.

**Hopping is not bandwidth-free, and the numbers are the ones `fsk_floor`'s park note
predicted.** Two bands resolve to 3316–4424 Hz and four to 7231–7994 Hz — roughly ×`n_hops`.
So Lever B costs spectrum in exact proportion to the diversity it is supposed to buy, and
buys none of it here.

**The one place a lever did pay is the spectrum, not the SNR.** At equal information rate a
rate-1/2 code runs a lower baud, which narrows each tone line and lifts the PSD peak, and the
three baud-37.7 arms converge to **1305–1350 Hz at −26 dB and 978 Hz at 99% power** —
**half the baseline's width for the same 56 bps**, comfortably inside every jurisdiction, and
with PAPR unchanged at 2.99 dB so no extra transmitter backoff. Against G1 that moves % of
Shannon in the arm's *own* occupied bandwidth from 11.1% to 12.3% at the declared floor —
real, and nowhere near the 50% G1 asks for.

## Airtime and delivered bits per key-down

`--leg keydown`; cap `MAX_ROBUST_FRAME_AIRTIME_S` = 64.0 s. Every arm is inside it.

| arm | info bps | preamble s | payload s | key-down s | delivered bps | × baseline |
|---|---|---|---|---|---|---|
| A0 baseline | 56.68 | 8.06 | 17.15 | 25.51 | **38.10** | 1.00 |
| A1 LDPC equal-rate | 56.60 | 8.06 | 17.17 | 25.54 | 38.06 | 1.00 |
| A6 conv `k13_r12` | 55.91 | 8.06 | 17.38 | 25.75 | 37.75 | 0.99 |
| A7 conv `k15_r12` | 55.80 | 8.06 | 17.43 | 25.80 | 37.67 | 0.99 |
| B1 LDPC equal-baud | 85.71 | 8.06 | 11.34 | 19.70 | **49.33** | **1.29** |

The preamble is 32% of the baseline's key-down and 41% of B1's, so a faster payload does
amortise it better — B1 is the only arm that moves delivered rate at all, by +29%, and it is
the arm that cannot hold FER ≤ 0.10 anywhere in the band. **Rate and delivered rate rank
differently and neither is the constraint here; reliability is.**

## What bounded the result

* **One channel.** `ccir_moderate` only. `good` (0.1 Hz, where a 17 s block spans only ~1.7
  fade periods) is exactly where hopping's premise would be strongest and is **unswept** —
  the honest statement of Lever B's negative is "null on `ccir_moderate`", not "null".
* **One block length.** k = 972 throughout, because that is the LDPC's dimension and the
  rung's existing `message_len`. A shorter block changes the fade-diversity arithmetic that
  drives the whole Lever-B result.
* **One LDPC.** Only rate 1/2 is tabulated in `fec.ldpc`, so "lower rate" here is
  repetition, which is the weakest way to spend bandwidth (`conv_floor_link`'s own
  docstring) and measured as such: R2 −0.15 dB, R3 −0.46 dB against the baseline at 32
  seeds. A genuine low-rate LDPC or a turbo code — what VARA's level 3 actually implies — is
  **not** what was tested and is not ruled out by this.
* **`fs = 4000`.** The self-image caps the comb at ~235 Hz spacing and Nyquist caps the
  order at m = 8. Both lift at `fs = 8000`, which the SSB chain already runs.
* **The −26 dB widths do not converge** for the baud-57.14 arms, so the compliance question
  for that geometry is open, not answered either way.
* **Nothing here is on the ladder.** `DEFAULT_LADDER` is untouched; `payload_fec`,
  `payload_tone_spacing` and `payload_n_hops` are registered **parked** in
  `scripts/tests/reachability.py` with banners in their own modules.

## The acquisition is bit-identical — asserted, not claimed

Every knob added for this work is **payload-only**. The preamble is built in
`SplitBaudLink.__init__` from `cfg.m` and `cfg.tone_spacing`, never hops, and cannot be
reached by `payload_fec`, `payload_ldpc_rate`, `payload_tone_spacing`, `payload_n_hops`,
`payload_hop_step` or `payload_hop_seed`. `modem/tests/test_split_baud.py` holds both halves:

* all three shipped crawl rungs 16/17/18 emit a **byte-for-byte identical burst** at both
  `fs` = 2000 and 4000 with the new fields at their defaults, and the pre-existing
  `payload_m` assertions still pass unchanged;
* at every new setting — LDPC payload, 220 Hz comb, two hop bands, and all four at once —
  the preamble's order, hop count, spacing, effective baud, sample count, pattern, tone
  table and drift-free timing grid are unchanged, and the lead + preamble prefix of the
  emitted audio is `array_equal` to the baseline's.

**So the L192 `m=2` preamble that carried 12 frames bit-exact to 8294 km on 2026-09-21 is
untouched by everything in this note.**

## Reproducing

```
python scripts/run_midladder_ldpc_hop.py --leg sanity   --seeds 32 --jobs 4
python scripts/run_midladder_ldpc_hop.py --leg sweep    --seeds 128 --jobs 4 --snrs -8 -9 -10 -11 -12
python scripts/run_midladder_ldpc_hop.py --leg paired   --seeds 128 --jobs 4 --snrs -9 -10 -11
python scripts/run_midladder_ldpc_hop.py --leg nvscale  --seeds 128 --jobs 4 --snrs -9 -10 -11 -12 \
       --nv-scales 1.0 2.0 3.0 --family A1-ldpc-r12-R1 --family A6-conv-k13r12-b37
python scripts/run_midladder_ldpc_hop.py --leg bandwidth
python scripts/run_midladder_ldpc_hop.py --leg keydown
```

`--family` takes a family name (`equal-rate`, `equal-baud`, `hopping`, `wide-comb`,
`combined`, `stacked`) or a single arm name; the baseline is always included first, because
every leg is a paired comparison against it.

## What this suggests next, and none of it is gated here

1. **`k13_r12` at baud 37.736 is the only measured improvement on the mid-ladder rung** —
   +0.28 dB at the same rate and key-down, **half the occupied bandwidth**, scale-invariant,
   and needing no new estimator. It is a candidate for the ladder-append gate the shipped
   note already defers to, not a decision to take here. Note it contradicts nothing:
   `conv_floor_link`'s docstring has said since it was written that "the gain comes from
   constraint length, not code rate", and `test_split_baud.py::test_the_robust_rungs_pin_k9_r13`
   is the tripwire that a rung moving off `k9_r13` must trip on purpose.
2. **Hopping's premise should be tested where it applies** — `ccir_good` at 0.1 Hz, or a
   shorter block — before it is written off generally rather than on `ccir_moderate`.
3. **The −26 dB compliance of the whole split-baud family is open**, and measuring the
   emission **through the PA** (WS-A/A1) is the only thing that closes it.
4. **BP's LLR scale** costs the LDPC arm 0.37 dB against the link's own gap estimate. If a
   rate-1/2 LDPC is ever wanted on this family, that calibration is the prerequisite — and
   even then it buys 0.06 dB over `k13_r12`.
