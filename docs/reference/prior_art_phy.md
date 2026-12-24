# Prior art — the PHY: how other systems buy depth, diversity and coding gain

Fractor has a link-layer survey ([`prior_art_arq.md`](prior_art_arq.md)) and, until now, no
equivalent for the waveform. On 2026-09-22 three rung families were designed and killed in the
−6…−11 dB@4k band from first principles and two partial vendor specs
([`sync_loss_under_fading_2026-09-22.md`](../bench_results/sync_loss_under_fading_2026-09-22.md),
[`differential_midladder_2026-09-22.md`](../bench_results/differential_midladder_2026-09-22.md),
[`prd_midladder_split_acq_2026-09-22.md`](prd_midladder_split_acq_2026-09-22.md) §2.1). FT8, FST4,
Q65, MIL-STD-188-110C, STANAG 4415 and Mercury all publish answers for exactly that regime, and
SCS publishes a 42-page PACTOR-4 protocol description that this repo had never read. This is the
survey that should have run first.

**Scope: levers, not systems.** Organised by what you can *do* to a waveform, so a reader with a
problem finds the answer. A system-by-system tour is deliberately absent. A technique earns a
section only if it can be stated as *X buys Y dB at operating point Z, and here is what it costs.*

**These are other people's numbers.** [`docs/RESULTS.md`](../RESULTS.md) remains the only home for
Fractor's. Where a Fractor figure appears here it is for comparison, links to the bench note that
owns it, and is never restated as new. **Rung numbers in this file are v4** (written before the 2026-10-21
renumbering; [map](v5_rung_map.md)).

---

## 0. How to read every number in this document

### 0.1 Source class

| Tag | Means |
|---|---|
| `their-spec` | The vendor's or the standard's own published figure. |
| `open-source` | Read out of published source, an open standard, or the protocol authors' own paper. |
| `third-party-measured` | Someone other than the vendor or author measured it. |
| `inferred` | Derived here by arithmetic. **The arithmetic is always shown.** |
| `theory` | Closed-form, computed here, reproducible from the formula given. |

### 0.2 Reference bandwidth — the trap this project has already fallen into

Every SNR figure below is converted to **SNR@4k** (`design.md` §7 Phase 0.3):

```
SNR@4k = SNR@B + 10·log10(B / 4000)
```

because a wider reference band admits more noise, so the same signal shows a *lower* SNR in it.

| Their reference | Used by | Stated where | Add to get SNR@4k |
|---|---|---|---|
| **2500 Hz** | every WSJT-X mode | WSJT-X User Guide §17.2.10, verbatim: *"S/N Threshold is the signal-to-noise ratio (in a 2500 Hz reference bandwidth) above which the probability of decoding is 50% or higher"* | **−2.04 dB** |
| **3000 Hz** | MIL-STD-188-110 (all versions), STANAG 4285/4415/4539 | MIL-STD-188-110B Table XX **Note 2**, verbatim: *"Both signal and noise powers are measured in a 3-kHz bandwidth."* | **−1.25 dB** |
| **3000 Hz** | ARDOP, codec2/FreeDV, Mercury, the Winlink/IONOS studies | ARDOP `SoundInput.c`: `// 10Log 3000/10 = 24.77`; codec2 `ch.c`: `snr3k = CNo - 10*log10(3000)` | **−1.25 dB** |
| **4000 Hz** | **VARA and PACTOR-4** (*"S/N 16 dB @ 4kHz"*, *"−20 dB @ 4 kHz"*) | vendor pages | **0.00 dB** |
| 4000 Hz | Fractor | — | 0.00 dB |

**Fractor's SNR@4k convention matches the two proprietary incumbents exactly and is 1.25 dB away
from the entire open-source world.** Any table mixing them must say so.

**A second, independent convention finding that bears on the compliance workstream.** ARDOP's
specification, §2.2 of both published revisions, defines its bandwidths *"as measured at the −26 dB
points of the transmitted spectrum"*, and its revision history records the change from −30 dB to
−26 dB on 18 Nov 2014. `open-source`. So **−26 dB is not a Fractor-only reading of §97.3(a)(8);
an amateur protocol adopted it deliberately a decade ago.** For contrast: SCS states PACTOR-4's
2400 Hz at −25 dB in its engineering document and at −40 dB in its product manual (the two cannot
both be true of one RRC spectrum), and **VARA states a reference convention nowhere, ever**.

### 0.3 The two further conversions, applied explicitly and never silently

* **Criterion.** WSJT-X quotes **50% decode probability**; MIL-STD/STANAG quote **BER ≤ 1e-5**
  (sometimes 1e-3); Mercury quotes **90% delivery**; Fractor quotes **FER ≤ 0.10**. On FT8's
  measured curves (QEX Jul/Aug 2020 Fig. 7) the 0.25→0.75 span is ~2 dB, so a 50%-decode
  threshold is **optimistic by ~1–2 dB** against a Fractor floor.
* **Channel.** Where a fading figure exists it is used and its parameters are quoted, so they can
  be matched against `channel_sim.profiles`. Where only AWGN exists, that is stated.

### 0.4 The comparison that needs no conversion: Eb/N0 and fraction of Shannon

```
Eb/N0      = SNR@4k(linear) · 4000 / R_info          [dB]
C(4 kHz)   = 4000 · log2(1 + SNR@4k(linear))         [bits/s]
```

At these depths the finite-bandwidth bound is within a few percent of the infinite-bandwidth one
(`C∞ = S/(N0·ln2)`): 4.9% at −10 dB@4k, 0.5% at −20 dB. "Fraction of Shannon" is therefore a
power-limited statement, not an artefact of the 4 kHz choice. `theory`, computed:

| SNR@4k | −6 | −10 | −11 | −17 | −19 | −20 | −23 | −30 | −45 |
|---|---|---|---|---|---|---|---|---|---|
| C (bps) | 1293 | 550 | 441 | 114 | 72.2 | 57.4 | 28.6 | 5.77 | 0.173 |

**This table is also a falsifier.** Any claimed operating point above ~50% of C is a claim that a
real code is within a fraction of a dB of Shannon; above 100% it is arithmetically impossible.
§12.1 uses it on a number this project has benchmarked against since day one.

---

## 1. The yardstick: where everybody actually sits

Every SNR@4k, Eb/N0 and %C column is `inferred` here by the §0.2/§0.4 arithmetic, applied
identically to everyone.

### 1.1 Narrowband non-coherent M-FSK with a modern short block code

`open-source` — WSJT-X User Guide v2.6.1 §17.2.10 Table 7; Franke/Somerville/Taylor, QEX Jul/Aug
2020. Criterion 50% decode.

| waveform | info bits | Tx s | R (bps) | thr @2500 | **thr @4k** | **Eb/N0** | **% of C** | channel |
|---|---|---|---|---|---|---|---|---|
| FT4 | 77 | 5.04 | 17.19 | −17.5 | −19.54 | **4.13** | 26.9% | AWGN |
| FT8 | 77 | 12.6 | 6.09 | −21 | −23.04 | **5.33** | 21.3% | AWGN |
| FST4-15 | 77 | 9.6 | 8.02 | −20.7 | −22.74 | **4.24** | 26.2% | AWGN |
| FST4-30 | 77 | 22.4 | 3.44 | −24.2 | −26.24 | **4.42** | 25.1% | AWGN |
| **FST4-60** | 77 | **51.8** | **1.49** | −28.1 | **−30.14** | **4.16** | 26.6% | AWGN |
| FST4-120 | 77 | 109.3 | 0.70 | −31.3 | −33.34 | 4.20 | 26.4% | AWGN |
| FST4-300 | 77 | 286.7 | 0.269 | −35.3 | −37.34 | 4.39 | 25.2% | AWGN |
| FST4-900 | 77 | 887.5 | 0.087 | −40.2 | −42.24 | 4.40 | 25.2% | AWGN |
| FST4-1800 | 77 | 1792 | 0.043 | −43.2 | −45.24 | 4.45 | 24.9% | AWGN |
| Q65-60A | 77 | 51.0 | 1.51 | −27.6 | −29.64 | 4.60 | 25.2% | AWGN |
| JT9A | 72 | 49.0 | 1.47 | −26 | −28.04 | 5.96 | 18.1% | AWGN |
| JT65A | 72 | 46.8 | 1.54 | −25 | −27.04 | 6.90 | 15.0% | AWGN |
| WSPR | 50 | 110.6 | 0.452 | −31 | −33.04 | 6.43 | 15.8% | AWGN |
| FST4W-1800 | 50 | 1792 | 0.0279 | −44.8 | −46.84 | 4.72 | 23.4% | AWGN |
| — *fading rows* — | | | | | | | | |
| **FT8** | 77 | 12.6 | 6.09 | −18.8 | −20.84 | **7.33** | 12.9% | **0.5 Hz / 1.0 ms** |
| FT8 | 77 | 12.6 | 6.09 | −18.6 | −20.64 | 7.53 | 12.3% | 1.0 Hz / 2.0 ms |
| FT8 | 77 | 12.6 | 6.09 | −8.6 | −10.64 | 17.53 | 1.3% | 10 Hz / 3.0 ms |
| FT4 | 77 | 5.04 | 17.19 | −15.8 | −17.84 | 5.83 | 18.3% | 0.5 Hz / 1.0 ms |
| FT4 | 77 | 5.04 | 17.19 | −12.2 | −14.24 | 9.43 | 8.1% | 10 Hz / 3.0 ms |

### 1.2 Wideband coherent single-carrier serial tone, 2400 Bd, 3 kHz

`their-spec` — MIL-STD-188-110C w/Ch.1 Appendix D Table D-LII (the 3 kHz waveform ladder;
criterion BER ≤ 1e-5, Long interleaver, 20-superframe preamble; "Poor" = ITU-R F.1487 mid-latitude
disturbed, 2 paths, 2 ms, 1 Hz). STANAG rows are vendor (RapidM RM6) bench measurements against
the same requirement structure — **the STANAGs themselves are NATO-restricted and were not
obtained.**

| waveform | modulation / code | R (bps) | thr @3k | **thr @4k** | **Eb/N0** | channel |
|---|---|---|---|---|---|---|
| **110C App-D WF0** | **4-ary Walsh, 32 sym/bit, r1/2** | **75** | −6 | **−7.25** | **10.02** | AWGN |
| 110C App-D WF0 | as above | 75 | −1 | **−2.25** | 15.02 | Poor 2 ms / 1 Hz |
| 110C App-D WF1 | BPSK r1/8 | 150 | −3 / +3 | −4.25 / +1.75 | 10.01 / 16.01 | AWGN / Poor |
| 110C App-D WF2 | BPSK r1/4 | 300 | 0 / +5 | −1.25 / +3.75 | 10.00 / 15.00 | AWGN / Poor |
| 110C App-D WF3 | BPSK r1/3 | 600 | +3 / +7 | +1.75 / +5.75 | 9.99 / 13.99 | AWGN / Poor |
| 110C App-D WF4 | BPSK r2/3 | 1200 | +5 / +10 | +3.75 / +8.75 | 8.98 / 13.98 | AWGN / Poor |
| 110C App-D WF7 | 8-PSK r3/4 | 4800 | +13 | +11.75 | 10.96 | AWGN |
| 110C App-D WF10 | 64-QAM r3/4 | 9600 | +21 | +19.75 | 15.95 | AWGN |
| 110B main body | 4-ary Walsh 75N | 75 | +2 | +0.75 | 18.02 | Fade 5 ms / 5 Hz |
| **STANAG 4415** (spec) | same Walsh waveform | 75 | −9 | **−10.25** | **7.02** | AWGN, **BER 1e-3** |
| STANAG 4415 (RapidM) | same | 75 | −11.6 | **−12.85** | **4.42** | AWGN, BER 1e-3 |
| STANAG 4415 (RapidM) | same | 75 | −4.0 | −5.25 | 12.02 | 10 ms / 1 Hz, BER 1e-4 |
| STANAG 4285 (RapidM) | BPSK r1/16 | 75 | −4.8 | −6.05 | 11.22 | 5 ms / 5 Hz, BER 1e-5 |
| STANAG 4285 (RapidM) | BPSK r1/8 | 150 | −2.2 | −3.45 | 10.81 | 5 ms / 5 Hz |

### 1.3 The amateur OFDM family, and PACTOR-4's published rate table

Mercury rows are `their-spec` bench measurements from an open-source project, MPP = 1 Hz / 2 ms
unless AWGN is stated. The delivery criterion is **90%** for the fringe modes and **each mode's own
stated point** for the two added in 2026 — read the last column, it is not uniform. PACTOR-4 rows
are **rates only** — see §12.1 for why no SNR can be attached to them.

**Refreshed 2026-09-23 against `Rhizomatica/mercury@mercuryv2`.** The ladder has grown two rungs at
the top since this table was written (`docs/MODES.md`), and their own bench validates itself the way
this repo requires: it reproduces upstream DATAC13 exactly (90/100 at −4 dB) and DATAC4 within
0.5 dB before any new row is trusted.

| waveform | geometry | R (bps) | thr @3k | **thr @4k** | **Eb/N0** | channel / criterion |
|---|---|---|---|---|---|---|
| Mercury DATAC16 | 3 car, 200 Hz, LDPC r0.2 | 42 | −9.3 | −10.55 | 9.24 | AWGN 90% |
| **Mercury DATAC15** | **3 car, 200 Hz, LDPC (768,256) r1/3** | **68** | **−9.5** | **−10.75** | **6.95** | **AWGN 90%** |
| Mercury DATAC15 | as above | 68 | −4.0 | −5.25 | 12.45 | MPP, 81% |
| Mercury DATAC15 | as above | 68 | −1.0 | −2.25 | 15.45 | MPP, 87% |
| Mercury DATAC4 | 4 car, 250 Hz | 87 | −7.5 | −8.75 | 7.88 | AWGN 90% |
| Mercury DATAC3 | 9 car, 500 Hz | 321 | 0.0 | −1.25 | 9.71 | MPP, 74% |
| Mercury DATAC1 | 27 car, 1700 Hz | 980 | +5.0 | +3.75 | 9.86 | MPP, 92% |
| **Mercury DATAC17** | **QPSK, 2100 Hz, LDPC (15936,9456) r0.6** | **1410** | **+8.0** | **+6.75** | **11.28** | **MPP, 89%** |
| Mercury DATAC17 | as above | 1410 | +5.0 | +3.75 | 8.28 | AWGN, 100% |
| **Mercury QAM16C2** | **16-QAM, 2100 Hz, LDPC (16200,9720) r0.6** | **3100** | **+15.7** | **+14.45** | **15.56** | **MPP, 94%** |
| Mercury QAM16C2 | as above | 3100 | +8.7 | +7.45 | 8.56 | AWGN, 100% |
| PACTOR-4 SL1 | 2-tone chirp DBPSK 66.66 Bd, K=9 r1/2 | **46.93** | — | *see §12.1* | — | — |
| PACTOR-4 SL2 | DQPSK, **spread ×16**, turbo r1/2 | **85.33** | — | *see §12.1* | — | — |
| PACTOR-4 SL3 | DQPSK, spread ×16, turbo r5/6 | 147.2 | — | — | — | — |
| PACTOR-4 SL4 | DQPSK, spread ×8, turbo r5/6 | 300.8 | — | — | — | — |
| PACTOR-4 SL10 | 32-QAM, turbo r5/6 | 5512.5 | — | ~+17 (AWGN, their-spec) | — | delivered |
| ARDOP 4FSK.200.50S | 1 car, 200 Hz, RS(20,16) | 80 coded / **41 delivered** | — | **none published** | — | — |

*Corrected 2026-10-16 (BACKLOG D-mer):* Mercury's `docs/MODES.md` gives DATAC1 as 92/100 at +5 dB on
MPP, so +3.75 dB@4k and 9.86 dB Eb/N0. This table had +4.0 / +2.75 / 8.86 since 2026-09-23; §15 had it
right. §1.5 and §1.6 now carry the corrected figure (21.2% of C, was 23.6%).

**ARDOP publishes no per-mode SNR threshold anywhere** — not in either specification revision, not
in the source, not in the host documentation. Its rate control runs on a 0–100 quality score, and
the only dB on its wire is a PING/PINGACK field in 3 kHz. It cannot be placed on this axis.

### 1.4 Fractor

From [`RESULTS.md`](../RESULTS.md) and
[`midladder_split_acq_2026-09-22.md`](../bench_results/midladder_split_acq_2026-09-22.md).
FER ≤ 0.10 on `ccir_moderate` (1 ms / 0.5 Hz) except where noted.

| rung | R (bps) | **thr @4k** | **Eb/N0** | **% of C** | note |
|---|---|---|---|---|---|
| 16 `robust-crawl-establish` | 15.38 | −11.0 | **13.15** | 3.5% | |
| 17 `robust-crawl-deep` | 5.13 | −17.0 | **11.92** | 4.5% | |
| 18 `robust-crawl-hold` | 2.56 | −20.0 | **11.94** | 4.5% | |
| **19 `robust-mid-57bps`** | **56.51** | **−11.0** | **7.50** | 13.9% | FER 0.076, 512 seeds, 1219 Hz |
| 8 `turbo-bpsk-803bps` | **669.4** | 0.0 | **7.76** | 19.0% | goodput crossover, **not a floor** |
| 4 `turbo-good-qpsk-1984bps` | **1653.1** | +3.0 | **6.84** | 31.1% | goodput crossover |
| 0 `turbo-good-16qam-r34-5554bps` | **4628.6** | +12.0 | **11.37** | 37.7% | goodput crossover |

**Corrected 2026-09-23 — this table quoted three rates that the ladder stopped carrying when the
symbol rate narrowed 2400 → 2000 Bd for §97.307 compliance.** `803`, `1984` and `5554` are the
2400 Bd figures still embedded in the rung *names* (`arq/rate_control.py` says so in its own
comment); the shipped `OperatingPoint` rates are 669.4, 1653.1 and 4628.6, exactly 1.2× lower.
CLAUDE.md P5 found eight such quotations in `STATUS.md` and `RESULTS.md` and fixed them; this was
the ninth. Eb/N0 and % of C are recomputed from the shipped rates at the same declared thresholds
(the thresholds are the ladder's own `min_snr_db` and did not move). The parked WS-P mid row is
replaced by **rung 19 as shipped** (`bf4f5a0`, re-pointed `df163f6` onto P8's `m32` winner): the
rate is unchanged at ~56.5 bps but the floor went −10.0 → −11.0 dB@4k, so its Eb/N0 improved
8.49 → 7.50 dB.

### 1.5 What falls out, and it is not what the brief assumed

**There are two efficiency regimes in the published corpus, 5–11 dB apart, and the split is
structural.**

| family | Eb/N0 band | why |
|---|---|---|
| narrowband M-ary FSK + modern short block code, clock-synchronised | **4.1–6.9 dB** | no equalizer, no phase tracking, no probes; symbol periods of 0.05–11 s make delay spread invisible, so nothing is spent on it |
| wideband coherent serial tone, 2400 Bd | **9.0–16.0 dB** | **33–50% of symbols are channel probes**, plus an equalizer, and 2400 Bd of throughput is what that buys |

The amateur OFDM family (Mercury) straddles: **7.0–9.2 dB on AWGN, 8.9–15.6 dB on MPP** — i.e. it
pays the *serial-tone* penalty once fading arrives, because pilots and short codewords are the
same currency. The two 2026 modes do not change that: DATAC17 and QAM16C2 land at 8.3 and 8.6 dB on
AWGN and at 11.3 and 15.6 dB on MPP, a 3–7 dB fading tax on the same waveform.

**Against that, Fractor's four positions:**

*Channel-matched 2026-09-23:* on `ccir_poor` (= MPP) rung 8 reads 7.41 dB and rung 19 7.13 dB, so
the points below survive the channel. They do not yet survive the shipped receiver: those figures are
with frame timing given (`../bench_results/poor_channel_ladder_2026-09-23.md`).

1. **Rung 8 at 7.76 dB Eb/N0 is better than every rung of the military serial-tone ladder** (best:
   WF4 at 8.98 dB on AWGN) and better than Mercury's best fading point (DATAC1 at 9.86 dB). The
   margin is **1.22 dB, not the 2.01 dB this file used to claim** — the narrowing to 2000 Bd cost
   0.79 dB of Eb/N0 at a fixed threshold. That is `design.md` §4.2's
   turbo-equalizer bet paying off; §10 has the independent published measurement of how much of it
   is the turbo loop. *Caveat, and it matters:* rung 8's 0.0 dB is a **goodput crossover, not an
   error-free floor** (`arq/rate_control.py` says so in its own comment), against BER 1e-5 and 90%
   delivery. Directional, not exact.
2. **Rung 19 at 7.50 dB sits between the two families** — better than every serial-tone and every
   Mercury fading point, ~3 dB short of the FSK family's AWGN band. It is also the only Fractor
   rung whose Eb/N0 improved after the narrowing, because the m=32 re-point bought 1.0 dB of floor
   at constant rate.
3. **The crawl rungs 16/17/18 at 11.9–13.2 dB pay the coherent family's Eb/N0 while flying the
   non-coherent family's waveform.** That is the anomaly, stated more sharply than "8 dB behind
   FST4": we have neither the serial-tone family's throughput nor the FSK family's efficiency.
4. **PACTOR-4's published −19/−20 dB@4k floor is not arithmetically reachable at its own published
   rates.** §12.1.

### 1.6 The Shannon-fraction cross-check — and it bears directly on G1

`inferred`. G1 asks every rung to reach **≥50% of Shannon in its own occupied bandwidth at its
declared floor**, and today no rung passes. That is usually read as a Fractor shortfall. Mercury is
the control that was never run: a funded, deployed, independently-benched HF modem whose figures are
published per mode with bandwidth, rate and delivery all stated — everything the fraction needs.

Arithmetic, shown as §0.1 requires. For each mode, `SNR_B = SNR@4k + 10·log10(4000/B)`, then
`C = B·log2(1 + 10^(SNR_B/10))`, then `R/C`. Fractor's rows reproduce its own generated shape table
(rung 0 at +14 dB@4k = 24.6%), so the two are computed the same way.

**On a fading channel, at each mode's own ≥89% delivery point:**

| | R (bps) | B (Hz) | thr @4k | **% of C** |
|---|---|---|---|---|
| Mercury DATAC17 | 1410 | 2100 | +6.75 | **20.2%** |
| Mercury DATAC1 | 980 | 1700 | +3.75 | **21.2%** |
| Mercury QAM16C2 | 3100 | 2100 | +14.45 | **25.6%** |
| Mercury DATAC3 | 321 | 500 | −1.25 | 22.9% (74%, below criterion) |
| **Fractor, coherent rungs at a consistent FER ≤ 0.10** | — | 2648 | — | **24.3–27.2%** |

**The two projects are at parity, and both sit at roughly half of G1's bar.** The 20–27% band is not
a Fractor defect — it is where a practical HF modem sits once it pays for pilots, a short codeword,
a cyclic prefix or an equalizer, and a framing overhead. Fractor's own decomposition
(`reference/why_we_sit_at_25_percent_of_shannon.md`) puts a fixed **code × pilots × framing = 0.579**
chain at every SNR; Mercury pays the same bill through different components and arrives at the same
number.

**The one place the bar is nearly reachable is AWGN, and Fractor has no AWGN column.**

| | thr @4k | delivery | **% of C** |
|---|---|---|---|
| Mercury QAM16C2, AWGN | +7.45 | 100/100 | **41.8%** |
| Mercury DATAC17, AWGN | +3.75 | 100/100 | 27.3% |
| Mercury DATAC15, AWGN | −10.75 | 90/100 | 23.9% |

QAM16C2 goes from 25.6% on MPP to **41.8% on AWGN at full delivery** — a 16-point swing on the same
waveform, bought entirely by removing the fade. So ≥50% is not absurd in principle; it is absurd
*on a fading channel*, which is the only channel Fractor's ladder declares floors on.

**DECIDED 2026-09-23 (owner): G1 is restated to ≥30% of Shannon on a fading channel.** The
reasoning below stands as the evidence; this is what it produced. The ladder declares its
floors on fading and the link only ever runs on fading, so an AWGN criterion would grade a
channel the system never experiences — and 30% is above every published mode of all four
systems surveyed, so it is a stretch rather than a rubber stamp. The AWGN figure stays useful
as a **diagnostic**, not as the bar.

**What this was worth to the plan.** G1 as written measured the channel more than the waveform.
Two restatements were defensible and one was not:

* *Defensible:* name the channel — "≥50% of Shannon **on AWGN**", which is a bar an incumbent
  nearly clears and which C2b's AWGN column would let Fractor measure for the first time.
* *Defensible:* keep the fading channel and set the bar where the measured state of the art
  actually is — **≥30%**, which would be a genuine improvement on every published mode above.
* *Not defensible:* leaving ≥50% on a fading channel and reporting "no rung passes" as a Fractor
  result. It is a property of HF, and this is the measurement that shows it.

**Owner gate**, per CLAUDE.md's G1 row, which already flags the criterion as possibly needing
restating. This section supplies the evidence, not the decision.

---

## 2. Lever — M-ary orthogonal signalling, in frequency *or* in code

**Who uses it.** Everyone deep, in one of two ways. Nobody deep runs binary.

*In frequency:* FT8 8-GFSK, JT9A 9-FSK, JT65A and Q65 65-FSK, FST4/FT4 4-GFSK. `open-source`.

*In code:* **MIL-STD-188-110 at 75 bps and STANAG 4415 do the same thing with Walsh functions.**
`their-spec`, 110B §5.3.2.3.7.1.1 + Table XIV. Each *dibit* of the rate-1/2 convolutional output
selects one of **four orthogonal length-4 Walsh sequences** over BPSK phases, repeated **8 times →
32 channel symbols**. That is 4-ary orthogonal signalling, identical in kind to 4-FSK, spent in
code space where it costs **no extra bandwidth**. Spreading gain is 16 per coded bit = **12.04 dB**
(`inferred`), and the mode carries **no channel probes at all** — sync comes from an exceptional
Walsh set at each interleaver boundary, which is why 110B notes the receiver can synchronise
*"without a preamble"*. PACTOR-4's SL2–SL4 are the third variant: DQPSK at **spreading factor 16
and 8** with a **RAKE receiver and maximum-ratio combining** (`their-spec`, SCS datasheet).

**What the order is worth.** `theory`, computed from the exact union expansion
`P_M = Σ_{n=1}^{M−1} (−1)^{n+1} C(M−1,n)/(n+1) · exp(−n/(n+1)·Es/N0)`, `P_b = M/(2(M−1))·P_M`,
solved for `P_b = 10⁻⁵` on AWGN. The M=2 row is the textbook non-coherent BFSK value and is the
check on the computation:

| M | 2 | 4 | 8 | 16 | 32 | 64 |
|---|---|---|---|---|---|---|
| Eb/N0 at P_b = 1e−5 | 13.35 | 10.61 | 9.09 | 8.08 | 7.33 | 6.75 |
| gain over M/2 | — | **2.75** | **1.51** | **1.02** | **0.75** | **0.58** |

**Do we have the parts? We shipped them.** `NoncoherentFSK` has always been M-ary;
`SplitBaudConfig.payload_m` decouples the payload's order from the preamble's and is now `enabled`
in `scripts/tests/reachability.py`, carried by rung 19 at **m = 32**. The mid-ladder bench measured
**m=2 → m=4 worth 4 dB of floor at a fixed 56.0 bps on `ccir_moderate`, and m=4 → m=8 roughly
another 1 dB** ([bench note](../bench_results/midladder_split_acq_2026-09-22.md)), against theory's
2.75 and 1.51 dB uncoded on AWGN.

**The rest of the ladder was then swept, and about half of theory is there** (P8): m8 → m16 **0.37**,
m16 → m32 **0.54**, m32 → m64 **0.14**, against theory's 1.02 / 0.75 / 0.58 — **1.05 dB delivered
against 2.35 dB predicted**, with m = 32 holding 87% of the total. Two claims in the paragraph this
replaces were wrong. The "2.34 dB still on the table" is **not** on the table on a fading channel.
And **Nyquist was never the cap**: the family's −26 dB width was symbol-clock splatter, not comb —
a continuous-phase comb took the m=32 rung from 1943 Hz to 1343 Hz (1219 Hz as finally measured on
the shipped rung) with no FER cost, so `fs = 4000` was never the constraint the bench note assumed.

**Independently confirmed, and this is the part worth keeping.** Mercury ported its v1 32-MFSK to C
in 2026 and measured uncoded BER against modulation order on both channels (`open-source`,
`docs/MFSK-PORT.md`, Nc=50, 20 k symbols):

| Eb/N0 | M=2 | M=4 | M=8 | M=16 | M=32 |
|---|---|---|---|---|---|
| AWGN, 6 dB | 0.068 | 0.016 | 0.0039 | 0.0013 | 0.0002 |
| **Rayleigh, 12 dB** | **0.054** | **0.034** | **0.032** | **0.027** | **0.025** |

Their reading at ~1% BER: *"AWGN: M=32 needs ~4 dB vs M=2's ~10 dB → ~6 dB power-efficiency gain.
Rayleigh: the gain compresses to ~1.5–2 dB — under fast fading the fade (not the modulation order)
dominates, and non-coherent detection of a faded symbol suffers regardless of M."*

**So two independent codebases, different waveforms, different simulators, same finding: the M-ary
order gain is a fading casualty.** Fractor measured 1.05 dB where AWGN theory says 2.35; Mercury
measured 1.5–2 dB where their AWGN measurement says 6. P8's "about half of theory is there" is no
longer a single-source result, and the cost of chasing the remaining order is now bounded from two
directions.

**One Fractor finding has no Mercury counterpart: the order lever inverts as the rate falls** (P10).
At 13.96 bps m=64 is the best arm; at 6.78 bps the optimum is m8–16; at 4.13 bps **binary wins and
m ≥ 8 fails outright**. Mercury swept order at one rate, so this interaction is invisible to their
table — and it is the reason rungs 17/18 correctly run short binary symbols with repetition rather
than the high order that wins one decade above them. Mechanism still unestablished in both projects.

**A note on the failed differential family.** `differential_midladder_2026-09-22.md` built DS-spread
differential PSK — PACTOR-4's SL2–4 structure — and it *"failed its kill gate by ~10 dB and never
beat the coherent family at equal rate."* PACTOR-4 pairs that waveform with **a RAKE receiver with
maximum-ratio combining**, which resolves and recombines the spread echoes. That is not what was
built. The family was not tested as the incumbent flies it.

**Cost.** In frequency: comb width grows linearly in M (§7, §8 pay that bill); O(M) matched filters
per symbol; at M ≥ 16 the `soft="full"` log-sum-exp BICM metric is required rather than max-log
(`modem/fsk_floor.py` already says so). In code: airtime instead of bandwidth — 32 channel symbols
per dibit is why MIL-STD's version delivers 75 bps out of 2400 Bd.

---

## 3. Lever — buy depth with airtime, at constant Eb/N0

**Who uses it.** FST4 (seven sequence lengths, 9.6 s to 1792 s), Q65 (five), JT9/JT65 (one each).
The FST4 ladder is one waveform, one code, one sync fraction; **only the keying rate changes.**

**What it is worth.** Read the FST4 block of §1.1 down: every row is 4.16–4.45 dB Eb/N0 and
24.9–26.6% of Shannon across a **23 dB span of threshold**. This answers the brief's question 3:

> **Nobody gets rate below −20 dB@4k. They get depth, at a fixed ~25% of Shannon, by making the
> frame longer.** There is no third option in the published corpus.

**The comparison that matters, and it is uncomfortable.** Fractor's cap for the crawl family is
`MAX_ROBUST_FRAME_AIRTIME_S = 64.0 s`. Inside that budget:

| | airtime | rate | threshold | criterion / channel |
|---|---|---|---|---|
| Fractor rung 18 | 45.8 s | 2.56 bps | −20.0 dB@4k | FER ≤ 0.10, `ccir_moderate` |
| **FST4-60** | **51.8 s** | **1.49 bps** | **−30.1 dB@4k** | 50% decode, AWGN |

`inferred`. Concede ~1–2 dB for criterion and, say, 2.2 dB for AWGN-vs-fading (FT8's measured cost
from AWGN to 0.5 Hz/1.0 ms; FST4's is not published and §7's stability caveat suggests it is
worse) and the gap is still **~6 dB inside the same key-down budget, at 58% of the rate.**
**The 64 s cap is not what limits Fractor's depth.**

**Do we have the parts? Partly, and the missing piece is specific.** We have `NoncoherentFSK`,
`Interleaver`, `ConvCode` and a QC-LDPC constructor at arbitrary rate. What we do not have is what
FST4 flies: **a short, low-rate, purpose-designed LDPC** — (240,101) at r 0.42, (240,74) at r 0.31.
Our LDPC inventory is 802.11n at n = 1944 plus a clean-sheet high-*rate* QC construction built for
the speed ceiling. Nothing short and low-rate. *(For reference, codec2 ships twelve purpose-built
codes from (112,56) to (16200,9720), all by one author, none from a standard — so this is a normal
thing for an HF project to build rather than borrow.)*

**Cost.** Airtime, charged twice: as occupancy, and as exposure to the channel moving underneath
the frame (`rung_ceiling_moves_within_the_hour`: 5–7 dB/hour per path). FST4 also pays with an
external clock and a brutal frequency-stability requirement; see §7 and §11.

---

## 4. Lever — a priori (known-bit) decoding

**Who uses it.** FT4, FT8, FST4, Q65, JT65 — WSJT-X calls it "AP decoding" and documents it as a
first-class decoder mode. JT65's "Deep Search", a list decode against a callsign database, is the
same idea and its authors price it at **~4 dB**. `open-source`.

**What it is worth** (QEX Jul/Aug 2020 Table 6; BP+OSD with block detection in every row; dB@2500,
50% decode):

| channel (spread / delay) | FT4 no AP | FT4 max AP | **FT4 gain** | FT8 no AP | FT8 max AP | **FT8 gain** |
|---|---|---|---|---|---|---|
| AWGN | −17.5 | −19.5 | **2.0** | −20.8 | −22.7 | **1.9** |
| mid-lat quiet (0.1 Hz / 0.5 ms) | −17.4 | −19.4 | 2.0 | −20.0 | −22.4 | 2.4 |
| **mid-lat moderate (0.5 Hz / 1.0 ms)** | −15.8 | −18.6 | **2.8** | −18.8 | −22.1 | **3.3** |
| mid-lat disturbed (1.0 Hz / 2.0 ms) | −15.2 | −18.4 | 3.2 | −18.6 | −22.1 | 3.5 |
| high-lat moderate (10 Hz / 3.0 ms) | −12.2 | −17.4 | **5.2** | −8.6 | −18.9 | **10.3** |

**The gain grows with channel disturbance** — 1.9 dB on AWGN, 3.3 dB on the channel whose
parameters are `ccir_moderate`'s, 10.3 dB where FT8 would otherwise fail outright. Q65's published
AP gains are 1.5–3.6 dB; FST4-60's is quoted at up to 4.7 dB against JT9.

**The mechanism is stated numerically by the authors**: at maximum AP the decoder knows about
**62 of 77 message bits** and *"the decoder's task can be reduced to determining the remaining 15
bits."* So FT8's 1.9 dB on AWGN is what a **known fraction of 0.81** actually returns — against a
naive energy bound of `10·log10(1/(1−f))` = 7.2 dB. **Use the measured 2–3.5 dB, not the bound.**
The gap is the false-decode budget: the AP decoder must hypothesise and check, and the authors are
explicit that the cost is *"a somewhat higher rate of false decodes."*

**Do we have the parts? No — and this is the largest unexploited lever in the survey.** A search of
the tree for ordered statistics, list decoding or known-bit constraints finds nothing (the
"a priori" hits in `modem/` are the turbo equalizer's extrinsic feedback, a different mechanism).
Fractor's structural position is unusual:

* A crawl DATA frame is **k = 96 bits**, of which `HEADER_BITS = 72` and CRC-16 is another 16 —
  **88 of 96 bits are framing** (`arq/frame.py`). One payload byte survives.
* The Chase re-measurement of 2026-09-21 found `snr_q`, `doppler_q`, `ack_seq`, `seq`,
  `session_id` and `rate_idx` **never moved once** across 12 seeds × FER 0.05–0.40.
* `version` is constant (4); `rate_idx` is receiver-commanded; `burst_len` is announced; `length`
  is fixed per rung for a full frame.

Unlike FT8's callsign hypotheses, **most of those bits are known exactly rather than guessed, so
they cost no false-decode budget at all.** Receiver-only: no wire change, no waveform change, no
gate on the format.

**Cost.** For genuinely known bits, none. For hypothesised ones, the false-decode rate: CRC-16
gives 2⁻¹⁶ per hypothesis, so the count tried is a budget to size. Plus a layering change — the
link layer must hand the PHY its expectations, which today it does not.

---

## 5. Lever — repeat combining (Chase / HARQ), done with a control

**Who uses it.** Mercury, in production and measured against a no-combining control; ARDOP does a
simpler per-carrier version (each carrier carries its own CRC, and the receiving station keeps any
carrier that CRCs clean across retransmissions — selective repeat at the carrier level).

**What it is worth.** `their-spec` from an open-source project, bit-identical repeats, same
codeword:

| channel / mode | SNR@3k | **SNR@4k** | single shot | **with HARQ** |
|---|---|---|---|---|
| AWGN DATAC1 | +0.2 | −1.05 | 1/200 (0.5%) | **100/200 (50%)** |
| AWGN DATAC3 | −4.8 | −6.05 | 6/143 (4%) | **72/143 (50%)** |
| AWGN DATAC3 | −5.8 | −7.05 | 0/130 (0%) | **61/130 (47%)** |
| MPP DATAC1 | ~+1 | ~−0.25 | 16/154 (10%) | **69/154 (45%)** |

Their summary: *"~3 dB AWGN coding gain and a 4–5× delivery gain at the fading cliff."* That
0/130 → 61/130 row is the same shape as Fractor's own control (`RESULTS.md`: 0 of 24 single looks
at −5 and −6 dB@4k, 5/6 with two looks).

**The part Fractor needs is their safety construction, and they state it.** HARQ is enabled for
**data modes only, never the control plane**, and *"every ARQ mode is `burst_frames == 1`… the
within-burst pollution hazard cannot occur until multi-frame bursts are switched on — at which
point the combiner must additionally gate to the first frame after each acquisition."*

**Do we have the parts? Yes — and the blocker this section used to name has since been measured and
closed.** `fec.harq.ChaseCombiner` is `required` in the reachability register and fed on the
deployed path; `IRReceiver` is `parked`. This paragraph previously blamed the per-frame announced
**`burst_len`** inside the repeated codeword, and D4 in `prd_pedestal_2026-09-21.md` proposed moving
it. **D4 is closed: of 2161 repeats, 0 were blocked by `burst_len` alone with a live accumulator in
the right slot** ([bench note](../bench_results/d4_chase_burst_shape_2026-09-22.md)). The residual
blocker is one layer up — `AdaptiveLink.transmit`'s **acknowledgement-state clear**, which discards
**26–90% of repeats that were already bit-identical**, because one event (the receiver got something
new) has two consequences (the outgoing `(ack_seq, seq)` changes *and* every accumulator is flushed).
`prd_chase_ack_clear_2026-09-22.md`.

**And Mercury's construction is the answer to exactly that, stated in their own words.** Their data
retransmits are byte-identical because the sender replays `tx_window[].buf` verbatim — *"retransmits
are bit-identical (`tx_window[].buf`, same seq) so no wire-format change is needed"* — and the reason
they can do that is structural: **acknowledgement state does not live in the data frame at all.** It
rides the separate DATAC16 control mode, which is also the one mode they never enable HARQ on. Their
fade-cliff work then needed one control-plane field (`ARQ_FLAG_CTRL_ACKSEQ`, the peer's
`rx_expected` on the MODE_ACK) and put it on the *control* frame, not the data frame.

So the split control plane that `prior_art_arq.md` §"a separate, smaller control format" recommends
for airtime turns out to be the enabler for Chase as well: **one design decision buys both.** That
is the strongest argument yet for the cheap-ACK waveform, which is currently built, tested and
unwired.

**Cost.** Codeword identity across repeats — which, if the control plane is split, costs no wire
change at all — and, once multi-frame bursts run on a crawl rung (the WS-P bench recommends
`max_burst_frames = 2`), the first-frame-after-acquisition gate Mercury describes.

---

## 6. Lever — post-BP ordered-statistics decoding, and soft decision at all

**Who uses it.** FT4, FT8, FST4 and every WSJT-X LDPC mode: belief propagation first, OSD when BP
fails. `open-source`.

| | AWGN | mid-lat disturbed (1 Hz / 2 ms) | high-lat moderate (10 Hz) |
|---|---|---|---|
| FT8: BP → BP+OSD | −20.3 → −20.8 = **0.5 dB** | −17.0 → −18.6 = **1.6 dB** | fails → −8.6 |
| FT4: BP → BP+OSD | −16.9 → −17.5 = **0.6 dB** | −14.0 → −15.2 = **1.2 dB** | −10.5 → −12.2 = **1.7 dB** |

**The gain grows with disturbance** — largest exactly where BP's independence assumptions break.
The same pattern appears in the JT65 lineage: Franke and Taylor measured **soft-decision algebraic
decoding at ~2 dB over hard-decision Berlekamp-Massey**, and their stochastic list decoder at a
further 0.2–0.5 dB.

**The counter-example is instructive.** ARDOP's demodulator is **hard-decision** — there are no
LLRs anywhere in its receive path, only a 0–100 constellation-quality score — which is why it flies
Reed-Solomon rather than an LDPC, and is a plausible part of why its own author's measured
multipath-poor curve **flattens at ~100 bps from +5 dB@3k upward, a 10.9× gap to its AWGN curve at
+15 dB**. Differential PSK plus a hard-decision block code has no answer to fading at any SNR.

**Do we have the parts? No.** `fec/bp_decoder.py` is BP only. OSD applies to the **LDPC** rungs
(the coherent turbo family and floor rungs 9–15), not to the convolutional crawl family, where soft
Viterbi is already maximum-likelihood.

**Cost.** Receiver-only, no wire change, no gate. Compute: OSD-*w* is `O(Σ_{i≤w} C(k,i))`
re-encodings; at k = 972 that is not free, and the order *w* is the knob.

---

## 7. Lever — multi-symbol block detection, continuous phase, and the tone-spacing rule

These three are one design decision in the corpus, so they are one section.

### 7.1 Block (partially coherent) detection

FT4, FT8, FST4 and Q65 accumulate coherently over N = 1, 2, 3 (or 4) consecutive symbols and
combine the magnitudes. `open-source`, QEX 2020 Table 5:

| | AWGN | mid-lat disturbed (1 Hz / 2 ms) | high-lat moderate (10 Hz / 3 ms) |
|---|---|---|---|
| FT8: N=1 → N=1,2,3 | −19.6 → −20.3 = **0.7 dB** | −16.5 → −17.0 = **0.5 dB** | n/a |
| FT4: N=1 → N=1,2,4 | −15.3 → −16.9 = **1.6 dB** | −12.7 → −14.0 = **1.3 dB** | **0.1 dB** |

FST4-60 is credited with 1.7 dB over JT9 *"largely because it uses multi-symbol block detection."*
**The condition that kills it is stated in the source**: at 10 Hz spread the gain collapses to
0.1 dB *"because coherence time on this rapidly fading channel is comparable to or smaller than the
durations of the multi-symbol blocks."*

**Measured here 2026-10-12 (`sim`): block detection does not port to our wide combs; decision-directed
coherent detection does.** Phase restart alone does not foreclose block detection: on a flat
channel it gains. On a 1–2 ms two-path channel, though, the 0.7–1.1 kHz combs of rungs 19–21 give
each tone its own channel phase, so the block sum loses. The baseline that fits is coded M-ary
orthogonal modulation decoded iteratively:
1. demodulate non-coherently and decode;
2. estimate the fading channel from the decisions;
3. re-demodulate coherently and decode again.

That loop is the "De-modulation of MOK" patent family, US6977974 and US7200191
([1](https://patents.google.com/patent/US6977974), [2](https://patents.google.com/patent/US7200191)).
Valenti and Cheng's full and partial CSI metrics for non-coherent orthogonal modulation are the
academic form ([UPF letter](https://www.upf.edu/documents/221459052/223029041/letter_ncfsk.pdf)).
These are search results, `not read in full`.

Fractor's improvement is to model the channel across the tone set as a few delay taps fitted over
a sliding window. The same idea is the coherent family's long-delay DD fit. It moves the floors 0.8–2.7 dB on rungs 16/19/20/21
([record](../bench_results/genie_phase_robust_2026-10-12.md)).

### 7.2 Continuous phase and Gaussian smoothing — a bandwidth lever we are paying for

WSJT-X User Guide §17.1, verbatim: *"Generated waveforms for all of the WSJT-X modes have
continuous phase and constant envelope."* FT8 uses GFSK at BT = 2, FT4 at BT = 1, and the ISI is
deliberate: *"This intersymbol interference (ISI) is introduced deliberately for the purpose of
shaping the emitted spectrum."*

`inferred`, arithmetic on published repo figures:

* The WS-P payload comb is 8 tones at 120 Hz spacing, so it **spans 7 × 120 = 840 Hz**.
* Its measured occupied width is **1943.4 Hz at −26 dB**
  ([bench note](../bench_results/midladder_split_acq_2026-09-22.md)).
* Therefore **1103 Hz — 57% of the emission, 9.2 tone spacings — is keying skirt**, not signal.

Hard-keyed FSK has sinc-shaped sidelobes falling as 1/f²; Gaussian smoothing removes them. For
scale, FST4-15's four tones at 16.67 Hz spacing span 50.0 Hz and the User Guide lists its bandwidth
as 66.7 Hz — about one tone spacing of skirt against our 9.2. *(The WSJT-X bandwidth column's
convention is unstated, so that ratio is indicative, not a −26 dB comparison. The 1103 Hz figure is
ours and is a −26 dB measurement.)*

**A compounding overspend: modulation index.** `inferred`:

| | tone spacing | baud | h = spacing/baud |
|---|---|---|---|
| WS-P payload (m=8) | 120 Hz | 57.14 | **2.10** |
| shipped L192 preamble (m=2) | 120 Hz | 23.81 | **5.04** |
| FT8 / FT4 / FST4 / JT9A / Q65-A | = keying rate | | **1.00** |

Non-coherent orthogonality requires `spacing ≥ 1/T`, i.e. h ≥ 1 — which `modem/fsk_floor.py`
already states. **At h = 1 the 8-tone comb would span 400 Hz, not 840.**

**Do we have the parts? No.** `NoncoherentFSK.modulate` builds each symbol from a tone table
indexed from `t = 0…sps−1`, so **the carrier phase restarts every symbol**. That costs the
bandwidth above *and* forecloses §7.1's block detection, which needs a phase reference across the
block.

### 7.3 The tone-spacing rule, and what narrowing costs

**The governing rule, stated by the FT8 authors:** *"The size of a channel's frequency spread
relative to the tone spacing of the mode is the most important factor determining the extent of
performance degradation."* And in the same paper: the ITU channels *"have differential path delays
that are small compared to FT4 and FT8 symbol durations, so this parameter has little effect on
performance."*

The evidence is a cliff, not a slope. FT8 (6.25 Hz spacing) loses 12.2 dB and **fails entirely
without OSD** at 10 Hz spread; FT4 (20.83 Hz) loses 5.3 dB and beats FT8 there by 3.6 dB despite
being 3 dB worse everywhere else. Q65's counter-design claim: *"Decoding is effective for signals
with Doppler spread up to ten times the tone spacing, and even beyond."* FST4's caveat is the
tightest in the corpus: *"oscillator drifts and path-induced Doppler shifts must be less than the
tone spacing, over the full sequence length"*, and *"Sensitivity is best when Doppler spread is no
more than 1/8 of the tone spacing."*

**Applied to us:** at h = 1 our spacing would be 57 Hz against measured path spreads of 0.1–2 Hz
and a worst case near 30 Hz. The 1/8 rule gives 7.1 Hz of headroom — which covers the measured band
but **not `ccir_flutter`**. So narrowing to h = 1 is a slow-regime-only change; **shaping alone is
regime-independent** and should be separated from it.

**Cost of the shaping change.** It changes the transmitted waveform: a wire change and an **owner
gate**, not a defect fix. CPFSK has memory, so a square-law per-symbol detector loses a little
unless it accounts for it. Against that: PAPR stays ~3 dB, the FCC −26 dB margin grows, and §8's
hopping unblocks.

---

## 8. Lever — frequency diversity without OFDM

### 8.1 The exact result — on a two-tap channel, correlation is periodic

`channel_sim`'s CCIR profiles are two equal-power taps separated by Δ. The normalised correlation
between the power gains at two frequencies separated by `df` is `cos²(π·df·Δ)` — the taps' common
phase cancels and only `df·Δ` survives. `theory`, computed:

| `df` (Hz) | Δ = 0.5 ms (`good`) | Δ = 1 ms (`moderate`) | Δ = 2 ms (`poor`) |
|---|---|---|---|
| 120 (our tone spacing) | 0.965 | **0.864** | 0.531 |
| 250 | 0.854 | 0.500 | **0.000** |
| 500 | 0.500 | **0.000** | 1.000 |
| **840 (our comb span)** | 0.062 | **0.768** | 0.287 |
| 1000 | **0.000** | **1.000** | 1.000 |

Two rules, the second not obvious:

1. **Full decorrelation is at `df = 1/(2Δ)`** — 1000 / 500 / 250 Hz for good / moderate / poor.
2. **Correlation returns to 1 at `df = 1/Δ`.** A hop spacing that is a multiple of `1/Δ` buys
   **zero** diversity. Our comb spans 840 Hz, and on `ccir_moderate` (1/Δ = 1000 Hz) that sits at
   **0.768 correlation** — the far ends of the comb nearly as correlated as adjacent tones. The
   brief's reading is right for `moderate` and `poor`; on `good` the comb ends are genuinely
   independent (0.062). **No single spacing decorrelates all three profiles**, which is the
   argument for a randomised hop set rather than a fixed offset.

### 8.2 What is deployed, and the ceiling on what it can buy

* **Fractor already has the mechanism and it is parked.** `FloorLinkConfig.n_hops`; the register's
  reason is a spectrum argument, not a physics one (`modem/fsk_floor.py`): *"there is no spectrum to
  spend on hop bands… hopping is now blocked on the SAME decision as everything else here: narrow
  the waveform first."* §7.2 unblocks it.
* **The gain is capped by branch count, and our own harness says so.** It reports hopping roughly
  halving the outage on a very slow two-tap channel, *"the residual is the flat-fade event (both
  taps down at once) — a 2-tap channel has only ~2 frequency-diversity branches."* Any larger claim
  on a `channel_sim` profile is measuring the simulator.
* **The one measured amateur figure, and its price.** FreeDV 700C duplicates seven baseband
  carriers at a higher frequency and combines before demodulation. Rowe's rationale: *"when one
  tone is notched out another is enhanced (an anti-fade)."* **He never publishes a standalone
  diversity-gain dB** — his *"about 4 dB in front of FreeDV 1600"* is coherent-pilot *plus*
  diversity. What is unambiguous is the **cost: a 2× bandwidth expansion**, 700 bps of payload in
  1500 Hz.
* **PACTOR-3 does it by hopping tones between ARQ cycles** across its 18-tone 120 Hz grid
  (`their-spec`, ITU-R M.1798-2 Annex 3) — frequency diversity at the *cycle* level rather than the
  symbol level.
* **The military answer is not frequency diversity at all.** MIL-STD-188-110 and STANAG 4415 buy
  depth with time-domain Walsh orthogonality plus a 4.8 s interleaver, and 110B Table XX grants
  frequency-hopping operation a **+2 dB allowance** on required SNR — in that corpus hopping
  *costs* 2 dB.
* **Inherent spreading as a substitute.** JT65's A/B/C submodes at 1×/2×/4× tone spacing all
  threshold at −25 dB@2500 — widening costs nothing there.

**Cost.** Bandwidth (blocked until §7.2); a band plan and channel-agility story the project has not
written; and acquisition — a hopping preamble is a different detection problem from the L192 tone
pattern that carries this project's only `real-HF` evidence.

---

## 9. Lever — PAPR as link budget, where Fractor is already ahead

> **Flagged 2026-09-23, not resolved: this table mixes two different quantities, and the Fractor
> rows may be the wrong one.** A4's power-starvation corollary was retracted the same day for
> exactly this fault — **sample PAPR read as envelope PAPR** — and *"sample PAPR is ~3 dB for any
> sinusoid regardless of its envelope."* Every non-Fractor row here is its author's **envelope**
> figure; the Fractor rows at **2.98 / 3.02 dB** sit suspiciously on the sinusoid constant. For a
> constant-envelope FSK waveform the true answer really is near 0–3 dB, so the conclusion may well
> survive — but it has not been *measured* as an envelope peak-to-average, and the derived
> "average power vs PACTOR-4" column inherits the doubt. Re-measure `|envelope|²` peak-to-mean on
> the emitted audio before this section is quoted competitively again. The measured radiated
> powers that retired the corollary (rungs 0/4/8 at 57.3/57.2/48.4 W against rung 16's 48.6 W) are
> the evidence that the *conclusion* about the coherent rungs was wrong regardless.

**Who treats it as a first-class lever.** Everyone, and Rowe quantifies it.

`their-spec` / `open-source`, all measured or specified by their authors:

| waveform | PAPR | average power vs PACTOR-4 |
|---|---|---|
| **PACTOR-4** | *"Always < 4 dB"* | — |
| **Fractor WS-P m=8 FSK** | **2.98 dB** | **+1.0 dB** |
| Fractor rung-16 FSK | 3.02 dB | +1.0 dB |
| ARDOP 4FSK | 3.5 dB | +0.5 dB |
| SSB with a good speech compressor | 6–8 dB | −2 to −4 dB |
| VARA ACK (2 parallel FSK) | 6 dB | −2.0 dB |
| VARA DATA (all 11 levels) | 9 dB | −5.0 dB |
| ARDOP 16QAM.2000.100 | 10.9 dB | −6.9 dB |
| FreeDV 700D with real speech, unclipped | 10.5–11 dB | −6.5 to −7 dB |

Rowe measured what clipping is worth at the far end: *"There is about **4dB improvement** across a
range of operating points"*, and for 700E with compression *"around **6dB** from FreeDV 1.4.3"*,
getting *"40W RMS out of my 75W PEP transmitter."* VARA states the constant-PAPR property is
deliberate — *"very important in Gateways stations to avoid power variations between levels"* —
and that at 100 W PEP it runs **25 W RMS on DATA and 50 W RMS on the ACK burst.**

**This is a lever we have already pulled by construction.** A constant-envelope FSK waveform starts
1 dB ahead of PACTOR-4 and 5–7 dB ahead of every OFDM incumbent in *average radiated power for the
same transmitter* — which is a direct addition to link budget that no SNR curve shows. The coherent
family is where the bill comes due, and `decision_occupied_bandwidth_2026-09-21.md` already made
the connected argument in the other direction (*"lower β raises PAPR which raises IMD which widens
the transmitted emission"*).

**Cost.** None for the FSK family. For the coherent family it constrains β and the constellation,
which is `plan_par_and_compliance.md`'s territory, not this document's.

---

## 10. Lever — turbo equalization: the published validation of this project's core bet

`design.md` §4.2 bets the project on soft turbo equalization over a conventional MMSE-DFE, saying
of the literature only that it is *"called out repeatedly as 'very complicated.'"* There is a
number, and it is on the *same waveform family* as §1.2's tables.

**Otnes & Tüchler, "Evaluation of turbo equalization for the high-rate HF waveforms of STANAG
4539"** (IET HF Radio Systems 2003 / IEEE 1350429): turbo equalization on the **9600 bps 64-QAM**
waveform *"outperforms a conventional single-pass receiver using DFE by **6–7 dB** in required SNR
at BER 1e-4."* A companion paper reports ~3 dB more at BER 1e-5 for 64-QAM from iterating through
the decoder and ~3 dB from enhanced channel estimation. `third-party-measured`; **read from the
abstracts only — the paper bodies are paywalled, so treat the exact figures as indicative and the
sign and order of magnitude as solid.**

**And the incumbent made our anti-OFDM argument in public.** SCS, in the PACTOR-4 protocol
description: *"In contrast to OFDM methods, selective fading does not produce an irreducible noise
floor — which is why a high-rate channel coding with relatively little overhead can be used."*
`design.md` §4.1 cites that rationale; this is the primary source for it.

**What it means for §1.5.** Rung 8 at 7.76 dB Eb/N0 against MIL-STD App D's best rung at 8.98 dB,
and rung 0 at 11.37 dB against WF10's 15.95 dB (recomputed at the shipped 2000 Bd; this paragraph
carried the 2400 Bd figures 6.97/10.57 until 2026-09-26), are in the direction and roughly the magnitude this
published measurement predicts. **Fractor's coherent family leading the military serial-tone ladder
in Eb/N0 is the expected result of flying turbo equalization against their DFE**, not a measurement
error. Do not over-read it: our figures are goodput crossovers, not BER 1e-5 floors, and RapidM's
bench measurements of real 4539 hardware run 1.5–4.5 dB better than the standard's *requirement*.

**A related reframing of the `--taps` question.** PACTOR-4's famous 8.8 ms delay-spread figure
appears **nowhere in SCS's 42-page protocol description** — only on a marketing page, with no test
condition, channel model or criterion. `inferred`: 8.8 ms × 1800 Bd = **15.84 ≈ 16 symbol
periods**, and the waveform's training sequence is **32 symbols = exactly 2 × 16**, the minimum to
estimate a 16-tap channel unambiguously. **8.8 ms is almost certainly the equalizer's 16-symbol
memory expressed in milliseconds, not a measured performance limit** — the same class of statement
as Fractor's `--taps 12`. Worth knowing before treating it as a bar to clear.

**Where the equalizer's window sits — reference-tap placement (added 2026-09-27).** A
probe-trained serial-tone receiver (MIL-STD-188-110, STANAG 4285) does not anchor its
equalizer on the acquisition's timing estimate and assume the channel is causal from there.
It estimates the channel over a window wider than the equalizer's span from the known
probe/preamble symbols, then places the equalizer's reference tap so the span holds the
channel's energy, pre-cursor included — the textbook "reference tap in the middle of the
feedforward filter" rule of a DFE, which is what makes the receiver indifferent to whether
acquisition landed on the first or the strongest arrival. `inferred` from the standards'
structure (fixed probe blocks + adaptive equalizer) rather than read from a receiver design,
since the receiver side is not specified in either standard. Fractor shipped the
non-standard structure — a strictly causal fit anchored on the correlation argmax
(`prd_tap_alignment_2026-09-22.md` §1.5) — and paid a 22–43% fading error floor for it. The
other published shape is the list decoder's: FT8/WSJT-X decode every sync candidate and keep
the CRC-valid one, i.e. several alignment hypotheses per frame at several times the CPU.
Both are copied, default off, in `QAMTurboConfig.tap_lead_max` (energy-capture placement
off the preamble) and `tap_lead_fallback` (two-hypothesis decode), measured in
`docs/bench_results/adaptive_alignment_2026-09-27.md`.

---

## 11. Lever — acquisition at depth, and the sync budget

**Our acquisition overhead is already the incumbents' number.** WSJT-X publishes a "Sync Energy"
column — the fraction of transmitted energy in synchronisation symbols (`open-source`, Table 7):

| FST4 (all) | FT8 | FT4 | Q65 | JT9A | JT4A | JT65A | WSPR |
|---|---|---|---|---|---|---|---|
| 0.25 | 0.27 | 0.15 | 0.26 | 0.19 | 0.50 | 0.50 | 0.50 |

Fractor's WS-P rung keys an 8.06 s preamble before a 17.15 s payload — **31.6% of the key-down**,
at constant envelope. Top of the modern band, well below the older modes' 0.50. VARA's preamble is
**521 ms of every 5225 ms DATA frame = 10.0%** (`inferred` from the spec's own 196 × 24 ms symbol
accounting). **Acquisition overhead is not where the missing dB are**, agreeing with
`pedestal_audit.py`'s independent finding.

**The military family charges more and scales it with SNR** (`their-spec`, 110C Tables D-XI/XII):
probe overhead is **50% at the two deepest coded rungs (48 + 48), 25% mid-ladder (96 + 32), 11% at
the top (256 + 32)** — and **0% at the Walsh 75 bps rung**. Spending *more* of the frame on the
receiver's problem as SNR falls is a ladder design Fractor does not have.

**Two structural patterns worth copying.**

* **Sync spread through the frame, not front-loaded.** FT8 places three 7×7 Costas arrays at
  beginning, middle and end (21 of 79 symbols); FST4 interleaves five 8-symbol groups through 160;
  STANAG 4285 re-sends its 80-symbol sync **every 106.67 ms frame**; MIL-STD Appendix C inserts a
  31-symbol mini-probe every frame and 103 contiguous known symbols every 8.64 s *"for late
  acquisition, Doppler shift removal, and sync adjustment."* That is what lets FT8 *"skip the missed
  part of the transmission"* for a caller up to 5 s late (8 s with AP) — a property a front-loaded
  preamble structurally cannot have.
* **Preamble length tracks interleaver length.** MIL-STD pairs a 0.6 s preamble with a 0.6 s
  interleaver and 4.8 s with 4.8 s; Appendix D's −6 dB WF0 figure is explicitly conditioned on a
  **20-superframe (4.8 s) preamble**. The SNR and the acquisition cost are always quoted together.

**How to measure it, from the only project that did.** MIL-STD-188-110B §C.6.2, 110C §C.6.2 and
§D.6.3, and 110D §D.6.3 all say verbatim: **"Acquisition performance. Not yet standardized."**
There is no published acquisition SNR threshold anywhere in the MIL-STD corpus, and Rowe publishes
no acquisition-probability curve either. Mercury does, and the instrument is the right one
(`their-spec`, DATAC16 on AWGN, SNR@3k):

| SNR@3k | **@4k** | acquired | delivered | **decode given sync** |
|---|---|---|---|---|
| −9 | −10.25 | 99/100 | 98/100 | 99% |
| −10 | −11.25 | 84/100 | 78/100 | 93% |
| −11 | −12.25 | 52/100 | 48/100 | 92% |
| −12 | −13.25 | 26/100 | 19/100 | 73% |
| −13 | −14.25 | 7/100 | 2/100 | **29%** |

Their methodological note is one this repo has learned twice: a link-budget calculation *"'proves' a
7 dB acquisition deficit until CP, pilots, channel estimation and short-code loss are subtracted,
leaving ~1 dB… The budget cannot answer this question; the split above can."* They also record
**int16 clipping at fringe SNR** silently delivering −7.1 dB when −9.0 was asked for.

**And they then used that instrument to pick a waveform, which is the part to copy.** Mercury's
coherent OFDM preamble collapses at about **−7 dB SNR3k (−8.25 @4k)** and that wall, not the code,
is what caps DATAC15. Their answer was to port a modulation that **brings its own non-coherent
acquisition** — v1's 32-MFSK with a per-symbol energy matched filter combined non-coherently across
the preamble. Measured end-to-end through the same `ch` pipeline (`open-source`,
`docs/MFSK-PORT.md`, 32-MFSK + rate-1/16 LDPC, 15 frames/point):

| channel | SNR@3k | **@4k** | delivered | DATAC15 for reference |
|---|---|---|---|---|
| AWGN | −12.8 | **−14.05** | 11/15 (73%) | — |
| MPP | −8.8 | −10.05 | 8/15 (53%) | 47/100 |
| MPP | −10.8 | −12.05 | 7/15 (47%) | 22/100 |
| MPP | −12.8 | **−14.05** | 5/15 (33%) | ~0 |

*"Key result: `delivered == acquired` at every point — once a frame acquires, the rate-1/16 code
always decodes it. So the coded mode is acquisition-limited, not decode-limited."*

**Two things follow for Fractor, and they point opposite ways.** First, this is independent
confirmation of P11 from the other side: at the fringe the preamble is the whole problem, and the
right response is to size acquisition against the payload rather than to strengthen the code.
Second, **it is a warning about where P11's saving comes from.** Mercury is ~6 dB deeper than its own
coherent wall purely by making acquisition non-coherent, and is still acquisition-limited there.
Fractor's crawl rungs already acquire non-coherently, which is why L192 at 24 baud holds to −20 dB —
so the 1.31×/1.84× on offer from a per-rung `preamble_len` is airtime the deep rungs genuinely need
and the shallow ones genuinely do not, exactly as P11 measured (L48 a wash at −2 and −11 dB,
collapsing at −17 and −20). The rule P11 arrived at — *size the preamble to the rung's own declared
floor, not to the family's deepest* — is what Mercury's table would predict.

Fractor's own answer is better characterised than the standards': preamble detection **1.000 at
every swept SNR, three dB below the payload's floor**, and P11 has since bracketed the short
preamble's own acquisition limit at **−13…−15 dB@4k**. §12.1 shows why that distinction matters
when reading a vendor's headline.

**The structural advantage we do not have.** Every WSJT-X mode takes *time* synchronisation from an
external clock (±1 s) and spends its sync energy only on refinement; FST4-1800's caveat is drift
below **0.089 Hz over 1792 s**. Fractor acquires blind, in a listen window, with no shared epoch.
**This is a lever, not just a disadvantage:** `prd_scheduled_listen.md` exists, and a slotted turn
protocol with a shared epoch converts a blind timing search into a bounded one. It is also the
precondition for §3's depth ladder — FST4-60's numbers assume the receiver knows when the frame
starts.

---

## 12. Where Fractor is already competitive — and where it is not

### 12.1 PACTOR-4's published −20 dB@4k floor cannot be true at its own published rates

`design.md` §4.1 and CLAUDE.md both name PACTOR-4's **−20 dB @ 4 kHz** as the floor to beat. SCS
publishes, in a 42-page protocol description this repo had not read, the rate of every speed level.
Put the two together against §0.4's capacity table:

| claim | SL | net rate | C(4 kHz) at that SNR | **rate as % of Shannon** | implied Eb/N0 |
|---|---|---|---|---|---|
| *"down to an SNR of −20 dB @ 4 kHz"* | SL1 | 46.93 bps | 57.42 bps | **81.7%** | **−0.69 dB** |
| same | SL2 | 85.33 bps | 57.42 bps | **148.6%** | −3.29 dB |
| *"Minimum SNR: −19 dB"* (manual, **no reference stated**) | SL1 | 46.93 bps | 72.20 bps | **65.0%** | +0.31 dB |

**148.6% of Shannon is not a marginal claim; it is arithmetically impossible.** And SL1's 81.7% at
an implied Eb/N0 of −0.69 dB is below the Shannon limit for any binary code, let alone the K=9
rate-1/2 convolutional code SCS states SL1 actually uses. `inferred`, and the arithmetic is above.

**What SL1 would really need.** At a realistic soft-Viterbi K=9 r1/2 operating point:

| Eb/N0 | +0 dB | +3 dB | +4.5 dB | +6 dB |
|---|---|---|---|---|
| implied SNR@4k at 46.93 bps | −19.3 | −16.3 | **−14.8** | −13.3 |

So **PACTOR-4's traffic-passing AWGN floor is realistically −13 to −15 dB@4k, not −20.**

**The only self-consistent reading of the vendor's number is that it is a sync/hold figure, not a
data-passing one** — and SCS supports that reading itself, claiming separately a *"new FSK sync
algorithm… with excellent sensitivity (−18 dB)"*. That is exactly the distinction Fractor draws
between **preamble detection at −17 dB** and **payload floor at −20/−11 dB**: two numbers, and the
marketing quotes the easier one.

**Consequences, and they are not small.**

* **Fractor's rung 18 — 2.56 bps at −20.0 dB@4k, 4.5% of Shannon — is an entirely credible
  operating point, and PACTOR-4's headline floor is not.** Against P4's realistic floor, rung 18 is
  **5–7 dB deeper**, and rung 17 (5.13 bps at −17 dB, 4.5% of C) sits at or below it too.
* Do **not** silently restate "−20 dB" as the bar. Where `design.md` §4.1 and `RESULTS.md` use it,
  it should carry a note that the figure is a vendor claim inconsistent with the vendor's own rate
  table, and that the traffic-passing comparison is against ~−14 dB@4k.
* This is the same class of error as the −26 dB / 99%-power confusion: **a published number with an
  unstated criterion, used as a bar for two years.**

### 12.2 Competitive: the WS-P mid-ladder rung against FT8, on the same channel

The cleanest comparison available, because the channel model is *identical*. QEX 2020 Table 6's
"mid-latitude moderate" is **0.5 Hz frequency spread, 1.0 ms differential path delay** — the ITU-R
F.1487 parameters `channel_sim.profiles` realises as `ccir_moderate`. (Caveats, once: both are
Gaussian-Doppler two-path Watterson models, and this project has since measured the Gaussian
spectrum to be wrong on real paths at no measurable cost, `measured_vs_gaussian_2026-09-19.md`; the
ITU "frequency spread" convention is 2σ, as is `channel_sim`'s.)

| | rate | Eb/N0 at threshold | criterion |
|---|---|---|---|
| FT8, mid-latitude moderate | 6.09 bps | **7.33 dB** | 50% decode |
| **Fractor rung 19, `ccir_moderate`** | **56.51 bps** | **7.50 dB** | **FER 0.076 = 92% decode** |

**0.17 dB apart in Eb/N0, at 9.3× the information rate and the stricter criterion.** Correcting
FT8's 50% figure toward 90% would likely put Fractor ahead outright. *Updated 2026-09-23:* this
read 1.16 dB against the parked WS-P rung; the m=32 re-point that shipped as rung 19 took 1.0 dB
off it at the same rate.

### 12.3 Competitive: against the military ladder and Mercury in the same band

| | rate | threshold | channel | criterion |
|---|---|---|---|---|
| MIL-STD-188-110C App-D **WF0** | 75 bps | −2.25 dB@4k | Poor, 2 ms / 1 Hz | BER 1e-5 |
| STANAG 4415 (RapidM measured) | 75 bps | −5.25 dB@4k | 10 ms / 1 Hz | BER 1e-4 |
| STANAG 4285 (RapidM measured) | 75 bps | −6.05 dB@4k | 5 ms / 5 Hz | BER 1e-5 |
| **Mercury DATAC15** | 68 bps | **−2.25 dB@4k** | MPP 2 ms / 1 Hz | **87% delivery** |
| Mercury 32-MFSK (prototype, **not merged**) | — | −12.05 dB@4k | MPP 2 ms / 1 Hz | 47% delivery |
| **Fractor rung 19 (shipped)** | **56.51 bps** | **−11.0 dB@4k** | `ccir_moderate` 1 ms / 0.5 Hz | **FER 0.076** |
| PACTOR-4 SL1 / SL2 | 46.93 / 85.33 bps | realistically ~−14 (SL1, AWGN) | — | §12.1 |

**Read this carefully, because the channels are not equivalent and the difference is the point.**
Every non-Fractor fading row is on a channel with 2–10 ms of delay spread against a 1800–2400 Bd
serial-tone waveform (5–24 symbols of ISI) or a 45.5 Bd OFDM waveform with a 6 ms cyclic prefix.
Fractor's rung 19 is a 57.14 Bd tone waveform whose symbol is **17.5 ms**, so `ccir_poor`'s 2 ms
is **0.114 of a symbol** and even PACTOR-4's claimed 8.8 ms is **0.50** — delay spread should be
nearly invisible to it, exactly as it is to FT8.

**So the honest claim is: at ~57–87 bps on a fading HF path, Fractor's mid-ladder rung reaches
5–9 dB deeper than the published military and open-source waveforms at comparable rate — and the
reason is structural (narrowband FSK does not pay for delay spread), not superior engineering.**
**It is also untested**: the bench swept `ccir_moderate` only, and delay-spread immunity is a
hypothesis with an obvious measurement (§13 item 3). On AWGN the comparison is not available at
all — Mercury's DATAC15 reaches 6.95 dB Eb/N0 there, against our 7.50 on fading, and we have
published no AWGN figure for rung 19.

**Mercury's own deep experiment is the one row here that is not a published product, and it is the
closest thing to a like-for-like control this comparison has.** Their 32-MFSK prototype reaches
−12.05 dB@4k on a *harsher* channel (MPP, 2 ms / 1 Hz) than rung 19's −11.0 on `ccir_moderate` —
but at **47% delivery against FER 0.076**, and uncoded-plus-r1/16 rather than a shipped mode. Read
straight, it says two independent projects converged on the same answer for this band (non-coherent
M-ary FSK carrying its own acquisition), arrived within about a dB of each other, and that neither
has yet taken the band with a *merged* mode at a *production* criterion — Fractor has, Mercury has
not. **The comparison that would settle it does not exist in either project: nobody has run this
waveform class on `ccir_poor` at a 90% criterion.** That is §13 item 3, and it is now worth more
than it was, because there is a second party to compare against.

### 12.4 Not competitive: the shipped crawl rungs

Rungs 16/17/18 run at **11.9–13.2 dB Eb/N0** — the *serial-tone* family's efficiency band, on an
FSK waveform that should be in the 4–7 dB band and pays none of the serial-tone family's
delay-spread costs. Concede 1–2 dB for criterion and 2.2 dB for AWGN-vs-fading and **4–5 dB is
still unaccounted for**, on the only rungs the 2026-09-21 ionospheric contact proved close on a
real path. §2 says where at least 3.4–4.7 dB of it is: the WS-P rung got exactly that much from the
M-ary order change, and the crawl rungs still fly m = 2.

### 12.5 Not competitive: the depth ladder below −20 dB

§3's table. FST4-60 reaches −30.1 dB@4k in 51.8 s; rung 18 reaches −20.0 dB@4k in 45.8 s. After
conceding 4 dB for criterion and channel, ~6 dB remains, inside the same airtime cap.

### 12.6 Unsound in both directions: VARA

`incumbent_curves.md` is unambiguous, and the re-read confirms it: VARA's specification publishes
eleven net rates and **no SNRs whatsoever**, and it states a bandwidth-measurement convention
nowhere. VARA's 260 bps at −10.9 dB@4k is not a measurement anybody published.

Two further corrections to premises that have circulated in this repo:

* **VARA's FEC is turbo, not LDPC** (spec, verbatim: *"Turbo codification is used for the Forward
  Error Correction with different redundancy levels to give 11 speed Levels"*). So is PACTOR-4's:
  SCS describes *"two equal recursive, systematic component-encoders (k = 4) with the generator
  polynomials (15, 13)₈… identical to the (13, 15)₈ encoder used in the 3GPP WCDMA (UMTS)"* — a
  parallel-concatenated turbo code, which SCS never calls one. **The LDPC-based amateur modem is
  Mercury/FreeDV, not VARA.**
* **The deep VARA figures in circulation (18 bps at −21 dB, 41 at −18, 88 at −14) are a
  *broadcast* waveform, not the ARQ ladder** (VarAC adaptive broadcast, reference bandwidth not
  stated). **No vendor claim exists for the minimum SNR at which VARA HF ARQ passes traffic.**

The defensible VARA anchor remains `third-party-measured`: **180–600 bps real-world delivered**.

### 12.7 One thing worth knowing about the only third-party comparison that exists

The Winlink/N5TW IONOS simulator study is the only published head-to-head of VARA, PACTOR-3/4 and
ARDOP. It exists in **three mutually contradictory revisions**: Take One (May 2020) had VARA
beating PACTOR-4 across the board; Take Three (Nov 2020) says *"PACTOR 4 dominates over the
realistic SNR range."* The Take Three preface names the cause — SCS supplied *"helpful insights
isolating additional areas where our simulator needed work"*, after which *"the results for PACTOR 4
improved significantly relative to other modes."* **A vendor's intervention moved a third-party
result by roughly 12 dB.** Cite Take Three, cite it by date, and note that Takes Two and Three
dropped the **MPM (0.5 Hz / 1 ms) channel** — the one `ccir_moderate` corresponds to.

---

## 13. Ranked shortlist — what to measure next, and what would prove each wrong

Ordered by expected dB per unit of work, cheapest evidence first. Every item names the measurement
that kills it. **None of these is a gate request**; items 1, 2, 3 and 5 are instruments, sweeps or
receiver-side work and are explicitly not design-gated, while 4, 6 and 7 change the transmitted
waveform or add a rung and are.

| # | experiment | expected | class | falsifier |
|---|---|---|---|---|
| **1** ✅ | **MEASURED 2026-09-23 — and the falsifier fired on the rung that matters.** The bits really are known, but on rung 8 the gain is **0.02 dB**: the header is 72 bits of a 972-bit block and sits in a contiguous prefix, the least useful place. **Placement dominates count** — the same 729 bits are 0.55 dB contiguous against **1.96 dB spread**. So the 2–3.5 dB is real but needs the information bits permuted before the encoder, which is a **wire change**, not the receiver-only work this row promised. Where it pays free today: the short-block crawl family, **0.83 dB on rung 16** (k=96, header is 75% of the block). The FT8 comparison was apples-to-oranges — their a-priori bits are spread by construction. `known_bits_2026-09-23.md` **A priori decoding of the known header bits.** Clamp the LLRs of `version`, `session_id`, `rate_idx`, `burst_len`, `length` and the slowly-varying `snr_q`/`doppler_q` in an established session, then decode. Sweep the known fraction 0 → 0.75 at rung 16 and at the WS-P rung on `ccir_moderate`. | **2–3.5 dB** by FT4/FT8's measured AP gain on comparable channels — and most of our known bits are *exact*, not hypothesised, so they cost no false-decode budget. | receiver-only, no wire change | A paired run at ≥128 seeds showing **< 1 dB** of floor movement at a known fraction of 0.6. |
| **2** ✅ | **DONE — m = 32 shipped as rung 19 (`df163f6`).** Measured m8→m16 **0.37 dB**, m16→m32 **0.54**, m32→m64 **0.14** — **1.05 dB against the 1.8 dB this row predicted**, so the falsifier's "fading loss, not non-coherent loss, is binding" reading is the correct one. m = 32 holds 87% of the total at the deployed `fs = 4000`; **`fs = 8000` was never required**, because Nyquist was not the cap (see item 4). Independently corroborated by Mercury's own 32-MFSK port: ~6 dB on AWGN compressing to 1.5–2 dB on Rayleigh. **Raise `payload_m` to 16 and 32 at `fs = 8000`.** The bench note names this as the bound it did not test; the SSB chain already runs 8 kHz. | **1.0 dB** (m8→m16), **1.8 dB** cumulative (m8→m32) by §2's exact table; the repo's own m2→m4 and m4→m8 measurements bracket the theory. | sweep only; `payload_m` is built and `parked` | The floor moving **< 0.5 dB** from m=8 to m=16 at fixed info rate on `ccir_moderate` — which would mean fading loss, not non-coherent loss, is binding. |
| **3** | **Sweep the WS-P rung across `good` / `poor` / `flutter`, and add an AWGN arm.** The bench swept `ccir_moderate` only, and §12.3's whole argument rests on delay spread being invisible at 17.5 ms symbols. The AWGN arm is what makes Mercury's and STANAG 4415's numbers comparable at all. | Floor within **~1 dB** across `good`/`moderate`/`poor`; a real penalty only at `flutter`. AWGN should land near Mercury DATAC15's 6.95 dB Eb/N0 if the waveform is efficient. | sweep only, no source change | Any profile whose floor is **> 2 dB** worse than `ccir_moderate`'s. That falsifies the delay-spread-immunity claim and §12.3 must be retracted. |
| **4** ✅ | **DONE and shipped inside rung 19.** The gate was taken: a continuous-phase comb on the 1/T grid with `f0` snapped to whole cycles/symbol took the family from **1943 Hz to 1343 Hz** at no FER cost, and the shipped rung measures **1219.0 Hz** at −26 dB (8 payload seeds × 20 frames, nperseg 8192 — not one burst, per this row's own instruction). The prediction of "toward ~1000 Hz" is met within 22%. **The row's premise was wrong in an instructive way:** the width was **symbol-clock splatter, not the comb**, so the lever was the phase discontinuity rather than the tone spacing. **Continuous-phase + Gaussian shaping of the FSK comb.** Separately, and only as a slow-regime option, h = 2.10 → 1.00. Measure the −26 dB width over ≥40 000 symbols — never one burst — and the floor, paired. | **−26 dB width from 1943 Hz toward ~1000 Hz** with shaping alone (§7.2); SNR-neutral at worst, and it is the precondition for §8 and for §7.1's block detection. | **owner gate — changes the transmitted waveform** | Width not falling below ~1400 Hz, **or** any floor regression > 0.3 dB from CPFSK memory against the square-law detector. For the h = 1 variant, any regression on `ccir_flutter` — FST4's 1/8-of-spacing rule predicts one. |
| **5** | **OSD after BP on the LDPC rungs.** Order-1 and order-2, paired against BP alone, on `ccir_moderate` at rung 8 and rung 0. | **0.5 dB AWGN, 1.2–1.7 dB on a disturbed channel** by FT4/FT8's measured numbers. | receiver-only, no wire change | **< 0.3 dB** at order 2, or a per-frame decode cost the Rust port cannot bound. Note [`shipped_rung_genie_ladder_2026-09-22.md`](../bench_results/shipped_rung_genie_ladder_2026-09-22.md) already attributes those rungs' residual FER floor to a two-symbol timing defect, so this is a second-order test, not the fix. |
| **6** | **A depth rung on the FST4 pattern: short low-rate LDPC, M-ary, one long frame inside the 64 s cap.** Target FST4-60's shape — ~50 s, ~1.5 bps — against rung 18's 45.8 s / 2.56 bps / −20 dB@4k. | §3 says **~6 dB** is available inside the existing airtime budget after conceding 4 dB of criterion and channel. | owner gate — new rung, new code family | Failing to reach **−24 dB@4k at FER ≤ 0.10 on `ccir_moderate`** at ≥128 seeds. That bar deliberately concedes the full 6 dB claim and still asks for 4. |
| **7** | **Frequency hopping designed against `1/(2Δ)`.** Only after (4) frees the spectrum. Hop set spanning ≥ 1000 Hz at *odd* multiples of 1/(2Δ), never multiples of 1/Δ. | Bounded by branch count: a two-tap profile has **~2 branches**, so expect outage roughly halved, not eliminated — and expect `sim` to *understate* the real-path gain, since real HF has more than two taps. | owner gate | FER at fixed SNR not improving by ≥ 25% at 8 hops — **or**, the stronger control, the gain failing to vanish when hop spacing is deliberately set to a multiple of `1/Δ`. That control proves the mechanism is frequency diversity and nothing else. |

**Three things deliberately not on this list.**

*Re-testing the differential DS-spread family with a RAKE receiver* (§2). **This entry was
wrong and is corrected 2026-09-23.** PACTOR-4 flies SL2–4 as DS-spread DQPSK with a RAKE and
maximum-ratio combining, and so do we: `modem/differential_link.py` ships `rake_fingers=4`
with threshold selection and finger combining, and `run_differential_rungs.py` never overrides
it, so the 2026-09-22 gate ran **with** a 4-finger RAKE. Measured, it was worth several dB
(4 fingers against 1, paired 29/0 at −2 dB). The family was **not** killed against a receiver
the incumbent does not use.

What is true is narrower and different: **4 fingers is mis-tuned.** `ccir_moderate` is a
two-path profile and `rake_threshold = 0.12` admits any finger above 12% of the strongest, so
4 pulls two noise-only fingers into the sum. **2 fingers beats 4 with zero paired losses at
any SNR** and moves the floor −2 → −4 dB. It does not reopen the gate — that gate is
Eb/N0 ≤ 1.42 dB and the shortfall merely goes 11.67 → 9.67 dB, consistent with §12's own
prediction that spreading conserves Eb/N0. Leg A only; the passband leg is untested.
`../bench_results/differential_rake_2026-09-23.md`

*The K=32 r=1/2 convolutional code* that WSPR, JT4 and JT9 fly would answer CLAUDE.md's "deeper
than −30 dB" open question with **published generator polynomials** — `0xf2d05351` and `0xe4613c47`
(WSJT-X User Guide §17.2.4, verbatim) — removing the generator-search blocker entirely. Off the
list because sequential decoding's cost is heavy-tailed, a Phase-3 hazard, and items 1–6 are
cheaper per dB. Reopen it if the project wants a rung below −25 dB@4k.

*Consolidating the ladder onto one punctured mother code* (§9.2 of the coding discussion) is the
military family's answer to having fourteen rungs, and we have `ConvCode` + `Puncturer` already.
Off the list because it is a refactor of shipped, measured rungs with no dB attached — but it is
the right shape for any **new** rung family, and item 6 should be built that way rather than as a
fourth unrelated code.

---

## 14. Coding, for reference — what the deep-SNR corpus actually flies

Not a lever in its own right (nothing here converts to "X dB at operating point Z" on its own), but
the design space is bounded by other people's choices and those bounds are worth having in one
place.

**The amateur weak-signal family: short, low-rate, purpose-built block codes.** `open-source`,
WSJT-X §17.2 Table 7 — FT4/FT8 LDPC(174,91) r0.523; FST4 LDPC(240,101) r0.421; FST4W LDPC(240,74)
r0.308; MSK144 LDPC(128,90); JT4/JT9/WSPR convolutional **K=32 r1/2** with sequential decoding;
JT65 Reed-Solomon(63,12) over GF(64) at r0.19; Q65 Q-ary repeat-accumulate (63,13) at r0.21.
Mercury/codec2 ship twelve purpose-built LDPCs from (112,56) to (16200,9720). VARA and PACTOR-4
both fly **turbo** codes (§12.6).

**The military family: one mother code, punctured across the whole ladder.** A direct text search
of MIL-STD-188-110B, 110C w/Ch.1 and 110D (2017, 270 pp) finds **zero occurrences of "LDPC" and
zero of "turbo"**. `their-spec`, verified. The entire 14-rung WBHF ladder of §1.2 is built from
**one rate-1/2 K=7 convolutional mother code (K=9 optional, signalled in the preamble waveform ID),
punctured and repeated across 9/10, 8/9, 5/6, 4/5, 3/4, 2/3, 9/16, 1/2, 2/5, 1/3, 2/7, 1/4, 1/6,
1/8, 1/12 and 1/16.** Its rung spacing on AWGN is **~3 dB per doubling of rate** from 75 to
1200 bps, achieved entirely by moving the puncture point.

**Three observations that bear on Fractor's choices.**

1. **Every deep code in this survey is a short block** — 128 to 240 coded bits in the amateur
   family, one interleaver block in the military one. Fractor's crawl rungs at k = 96 are in
   family; the **WS-P mid rung at k = 972 is not**, and the bench measured that longer block winning
   by 0.047 FER at −10 dB@4k for 10.3 s more airtime, attributing it to spanning ≈8.6 fade periods
   instead of 3.4. **Rowe measured the same effect and then reversed it**, which is the useful part:
   long interleaving over short codes is worth *"an additional **3dB** gain"* on HF multipath, and
   he removed it from 700E anyway — *"One is delay, the other is when they fail you lose a big chunk
   of data."* A long interleaver converts a fade into whole-codeword loss. **Both halves are
   citable, and our k=972 result is on the side he walked away from.**
2. **Rate.** Fractor's crawl family is r = 1/3 (`k9_r13`, K = 9, d_free 18); FST4W is 0.308 and
   FST4 0.421. Below r ≈ 1/3 **nobody in any family keeps spending on the code**: the amateur
   family switches to M-ary order and airtime, the military family to Walsh spreading (r1/16
   equivalent at 75 bps), VARA to pure redundancy under an uncoded BPSK anchor (`inferred` from its
   own rate table: levels 5→1 imply 0.50, 0.25, 0.12, 0.059, 0.028). That is a constraint on the
   design space, measured by other people.
3. **Pilot/training overhead is the fading knob, and everyone pays it.** FreeDV 700D 12.5% → 700E
   25% buys 1 Hz → 4 Hz Doppler tolerance at a stated cost of **3 dB** on the AWGN threshold
   (−2 → +1 dB SNR min). VARA pays 2.0% (PSK) / 12.0% (QAM); PACTOR-4 pays 13.4% (a 32-symbol
   training sequence every 239, i.e. a fresh channel estimate every 132.8 ms); codec2's data modes
   pay 20%; MIL-STD pays 11–50% (§11). A single-carrier equalizer trades the same currency against
   the same inequality: **training interval versus fade rate.**

---

## 15. The ladder against Mercury and the incumbents (2026-10-09)

Rung numbers in this section are v4 ([map](v5_rung_map.md)). The measured session-level comparison on the
incumbents' own grid is [`incumbent_parity_2026-11-14.md`](../bench_results/incumbent_parity_2026-11-14.md).

A source read of Mercury (`Rhizomatica/mercury@mercuryv2` 5d619f5, GPL-3: a design reference, no
code copied), ARDOP (`pflarue/ardop@e27af04`), SCS's PACTOR-4 protocol PDF and §1.2's MIL-STD
tables, against the shipped ladder. It is the research section of
[`prd_engineered_ladder_2026-10-09.md`](prd_engineered_ladder_2026-10-09.md); the frame-level half
is in [`prior_art_arq.md`](prior_art_arq.md#frame-parameters-against-mercury-2026-10-09).

**Conversions and criteria.** Mercury / codec2, ARDOP and MIL-STD quote SNR in 3 kHz:
dB@4k = dB@3k − 1.25. VARA and PACTOR-4 quote 4 kHz. Mercury's thresholds are delivery out of 100
frames on "MPP" (2 ms / 1 Hz, = `ccir_poor`) or AWGN; MIL-STD's are BER 1e-5 on AWGN and "Poor"
(2 ms / 1 Hz); Fractor's are FER ≤ 0.10 on `ccir_moderate` (1 ms / 0.5 Hz, milder) through the
station chain (G1 table, 2026-10-07, before the CFO-wrap fix). Read every comparison with its row.

| system / mode | waveform | BW Hz | rate bps | threshold dB@4k (criterion, channel) | source | nearest Fractor rung (FER ≤ 0.10, moderate) |
|---|---|---|---|---|---|---|
| Mercury QAM16C2 | OFDM 33 × 62.5 Hz, 16-QAM, LDPC (16200,9720) r0.6, CP 4 ms | 2100 | 3100 | +14.45 (94%, MPP); +7.45 (100%, AWGN) | `modem/freedv/ofdm_mode.c:104-134`, `docs/MODES.md:28` | 2: 3086 @ +12.0 |
| Mercury DATAC17 | 33 carriers, QPSK, (15936,9456) r0.59, CP 6 ms | 2100 | 1410 | +6.75 (89%, MPP); +3.75 (100%, AWGN) | `ofdm_mode.c:135-169` | 4: 1653 @ +4.9; 7: 1269 @ +4.7 |
| Mercury DATAC1 | 27 carriers, QPSK, (8192,4096) r1/2 | 1700 | 980 | +3.75 (92%, MPP) | `ofdm_mode.c:212-235` | 8: 669 @ +1.3 |
| Mercury DATAC3 | 9 carriers, QPSK, (2048,1024) r1/2 | 500 | 321 | −1.25 (74%, MPP; never 90%) | `ofdm_mode.c:236-261` | 22: 344 @ −3.0 |
| Mercury DATAC4 | 4 carriers, QPSK, (1472,448) r0.30 | 250 | 87 | −5.25 (90%, MPP); −8.75 (90%, AWGN) | `ofdm_mode.c:262-288` | 21: 99 @ −7.2 |
| Mercury DATAC15 (floor, start mode) | 3 carriers, QPSK, (768,256) r1/3 | 200 | 68 | −5.25 (81%, MPP); −10.75 (90%, AWGN) | `ofdm_mode.c:316-345` | 19: 56.5 @ −11.2 |
| Mercury DATAC16 (control) | 3 carriers, (640,128) r0.2 | 200 | 42 | −10.55 (90%, AWGN); 78% at −5.25 MPP | `ofdm_mode.c:346` | 16 (control role) |
| Mercury MFSK (carousel floor) | 32-FSK, 25 Bd, 31.25 Hz, LDPC (1600,800) r1/2, 13.5 s, pre- + postamble | 1000 | ≈ 58 | −12.45 (50%, AWGN); fading figures conflict (`MFSK-PORT.md:167-172` vs `300-306`) | `modem/modem_mfsk.c:30-36,189` | 19 (32-FSK, 1219 Hz, 25.6 s) |
| VARA HF L1…L11 | OFDM 52 carriers, 42 Bd, CP 2.6 ms, turbo | 2400 | 60 … 7536 | none published | spec rev 2.0.0 | — |
| PACTOR-4 SL1…SL10 | chirp DBPSK; spread DQPSK; 1800 Bd BPSK…32-QAM, turbo | 2400 | 46.9 … 5512 | SL10 +17 (AWGN); SL1 traffic ≈ −13…−15 (§12.1); switch thresholds unpublished | SCS PDF Table 2.1 | 18/17 below SL1 |
| ARDOP | 4FSK.200.50S … 16QAM.2000.100 (8 carriers, RS) | 200–2000 | — | none published (0–100 quality score) | `test/python/ardop_parameters.py:61-82` | — |
| MIL-STD-188-110C App D WF0…WF10 | 2400 Bd serial tone, one punctured K=7 code | 3000 | 75 … 9600 | Poor: −2.25 (75), +3.75 (300), +8.75 (1200) | §1.2 | 19 / 22 / 7 |

**By region** (inference; Fractor's channel is milder):

* **1600–4600 bps — level per bit, behind on ceiling.** Rung 2 vs QAM16C2 15.1 vs 15.6 dB Eb/N0;
  rung 7 vs DATAC17 11.0 vs 11.3. VARA L11 (7536) and PACTOR-4 SL10 (5512) are faster; Fractor has
  no 32/64-QAM rung. Risk: the 6-tap equalizer spans ≈ 2.5 ms, QAM16C2's CP 4 ms.
* **300–1300 bps — level to ahead.** Rung 8 ≈ DATAC1 (9.8 vs 9.9 dB); rung 22 2–3 dB ahead of
  DATAC3 on a stricter criterion; 4–7 dB ahead of 110C WF2–WF4.
* **50–200 bps — 2–6 dB ahead of Mercury's OFDM** (21 vs DATAC4, 19 vs DATAC15); level with
  Mercury's MFSK, which converged on nearly rung 19's design. Rung 20 is dominated by rung 22.
* **Below 20 bps — alone.** Mercury stops near 58 bps. Rung 17 is the weak step (5.3% of Shannon
  against rung 18's 10.7%).

**What the incumbents do that Fractor does not** (ranked; each is a PRD step):

1. **Training sized to the channel memory.** PACTOR-4: 32 known symbols (2 × CAZAC-16) per 207,
   13.4% overhead, 16 taps ≈ 8.9 ms; MIL-STD 31-symbol probes; Mercury a 6 ms CP (4 ms on
   QAM16C2). Fractor: 6 taps ≈ 2.5 ms on 20-symbol (dense, 29%) or 12-symbol (lean, 11%) runs; a 12-tap
   receiver (the `--taps 12` opt-in; the station default is 6 since the 2026-09-27 gate) needs runs
   of 2L − 1 = 23 (`modem/turbo_qam.py:360`), so it skips every pilot run and estimates from the
   preamble alone (measured: `ladder_floors_2026-10-09.md`). Longer training alone did not lift
   the delay floor in sim (`prd_delay_spread_gate_2026-10-09.md` §6).
2. **No incumbent gates mode choice on Doppler or delay spread.** Mercury selects on reported SNR
   + OLLA + backlog (`datalink_arq/arq_fsm.c:598-671`; no "doppler" in `datalink_arq/`).
3. **Long codewords at the top:** 8192–16200 bits (Mercury), up to 20700 (PACTOR-4) against
   Fractor's 972 / 1458; Fractor measured a 4× codeword at +1.40 / +1.46 dB (rungs 4 / 0, G1).
4. **Coarse steps with hysteresis:** Mercury 7 levels 4–6 dB apart, +5 dB and 2 clean ACKs to step
   up (`arq_protocol.h:368,392`); Fractor `up_hysteresis_db = 1.0`.
5. **A postamble** (codec2 / Mercury acquire from either end; ≈ 2 dB on MFSK, `MFSK-PORT.md:150-162`).

**Parity re-check, 2026-10-10 night** (the owner's standing ask; numbers `passband-sim`, nothing on
air yet):

* **Delay spread (gap 1):** closed for rungs 2–8, 22, 23 (rungs 2 and 5 joined 2026-10-11). A decision-directed fit over
  lags −10…11 holds them at FER ≤ 0.03 from +20 dB@4k on two equal paths 2.8 / 4.2 ms apart, ≈ 6 ms
  of span, between Mercury's 4–6 ms cyclic prefix and PACTOR-4's ≈ 9 ms
  ([`req_long_delay_2026-10-10.md`](../bench_results/req_long_delay_2026-10-10.md)). Still behind on
  rung 0 (structural: its r3/4 code fails with a genie channel) and at 6 ms.
* **Long codewords (gap 3):** rung 23 is rung 4 with a 7776-bit codeword (k = 3888), level with
  Mercury DATAC1's 8192: 1747 bps from +3.7 dB on `moderate` against DATAC17's 1410 bps at +6.75 dB
  (MPP, 89%). That is the 300–1300 / 1600 bps region moving from level to ahead
  ([`rung23_lift4x_2026-10-10.md`](../bench_results/rung23_lift4x_2026-10-10.md)). Rung 24 does the
  same for rung 5 (2678 bps from +9.6 dB `moderate`, was 2298 from +11.6;
  [`rung24_lift4x_2026-10-11.md`](../bench_results/rung24_lift4x_2026-10-11.md)).
* **The top (behind on ceiling):** unchanged on the ladder; rung 0's 4628.6 bps is still 0.84× SL10's
  5512 net and 0.61× VARA L11's 7536. Re-checked 2026-10-14 (T-qam): a 4× 64-QAM r2/3 rung carries
  6750 bps (1.22× SL10, 0.90× L11) from +23.75 dB@4k on `good` through the chain, against SL10's +17 dB on
  AWGN, but failed its session-level landing falsifier near its floor and was not appended
  ([`top_rung_2026-10-14.md`](../bench_results/top_rung_2026-10-14.md), `passband-sim` / `sim`).

**Not verified:** VARA, ARDOP and PACTOR-4 publish no per-mode thresholds; STANAG 4539 itself
(restricted) and 110C App C were not read; PACTOR-4's equalizer span is inferred from its training
length; Mercury's thresholds are all bench simulations.

## 16. SNR estimation: where the receiver finds its noise (2026-11-23)

The question the frame-driven receiver raised: a coherent window reports no SNR when fewer than 151 ms of noise
precede the preamble (`modem/snr.py` `min_report_gap_samples`), and faster replies leave less
([`frame_driven_steps7_9_2026-11-23.md`](../bench_results/frame_driven_steps7_9_2026-11-23.md)). How do others find
the noise?

* **Mercury** (OFDM, its vendored codec2 `modem/freedv/ofdm.c`, read 2026-11-23 on branch `mercuryv2`): blind and
  in-burst. `ofdm_esno_est_calc` takes the mean |s|² of the packet's received symbols as signal and the spread of the
  outer symbols' minor axis as noise, one value a packet with no smoothing in the data modes, converted to a 3 kHz
  SNR. No silence gap and no pilots enter it (pilots track phase and frequency only); a decision-directed variant
  (`ofdm_esno_est_dd`) exists in the file, unused on that path. Its rung thresholds (`ARQ_SNR_MIN_*`) are fitted to the
  estimator's own readings (90% of frames decode on white noise, plus ~1.5 dB, `docs/MODES.md`), so its bias is
  absorbed by calibration, and after the start the link adapts on measured goodput, not SNR.
* **MIL-STD-188-110 serial tone** interleaves known channel-probe symbols with data to keep the equalizer on track;
  the probes are what a residual-based estimate would use. The standard's estimator was not found in what was read.
* **The literature** separates data-aided estimators (known symbols: training, or decided symbols once a CRC holds)
  from blind ones; data-aided is unbiased at low SNR where blind moment estimators are not (Wiesel et al. 2006 on
  flat fading, stating the frequency-selective extension is direct; preamble-based OFDM estimators under frequency
  selectivity). On an ISI channel the residual must be taken against the channel the receiver fitted, or the
  estimate reads post-equalizer SINR rather than channel SNR.
* **Fractor already does the data-aided form on its robust rungs:** `fsk_inburst_snr4k` measures N0 in the tone
  dimensions a CRC-valid frame's symbols do not occupy, needs no gap, and `AdaptiveLink._window_snr` prefers it; the
  coherent family carries no in-burst value, so it alone depends on the gap.

**What follows:** every system read measures inside the burst; none relies on a silence the protocol does not
guarantee. The baseline to copy is an in-burst estimate; the improvement on Mercury's is a data-aided one (the CRC-valid
frame re-encoded, the receiver's own channel fit), unbiased where a blind moment estimator is not ([PRD](prd_coherent_inburst_snr_2026-11-23.md)). **Not verified:**
VARA, PACTOR-4 and ARDOP do not publish their estimators; 188-110C's text was not read.

## 17. Drive setup: what an operator does before the fast modes (2026-12-11)

The question the calibrated default raised ([PRD](prd_calibrated_default_2026-12-11.md) §2): what do the incumbents
ask of an operator before their fastest modes? Is it a tune or calibration step, a drive or ALC rule, a mode withheld
without it, or a name for an uncalibrated station? Searched 2026-12-11. The VARA and ARDOP answers are operator and
Winlink community guidance, not vendor specifications (`community`); SCS's are from its controller manuals (`vendor`).

* **VARA HF:** a SoundCard settings screen with a test key-down and a level slider. Its on-screen guidance is about
  one third of full-scale ALC. Operators report that the high PSK rates want little or no ALC, and that VARA FM's
  Auto Tune can ask for more audio when the drive is already too high. No mode is withheld on any setting.
* **ARDOP (Winlink Express):** a Transmit Level Test in the TNC setup and a drive-level setting in the TNC. Winlink's
  IC-7300/7610 setup notes lower the rig's USB modulation level until the ALC shows nothing (11% on one IC-7610).
* **PACTOR (SCS PTC controllers):** the output amplitude is set separately for the FSK modes (PACTOR-I, AMTOR, RTTY)
  and the PSK modes (PACTOR-II/III), because one shared setting "has not proven practical". The PSK level is set
  first, then the rig's mic gain is left alone and the FSK level is adjusted by command only. The PACTOR-4 (P4dragon)
  procedure was not found in what was read.
* **Mercury, NinoTNC:** Mercury's documentation was not found. The NinoTNC's HF guide keys a short test at a few
  watts into a dummy load and turns the drive down to the ALC zero point.

**What follows:** every system read sets the drive once, by hand, in setup, against the rig's ALC meter, and none
ramps at runtime. None withholds a mode or names an uncalibrated station. The baseline to copy is a one-time
setup step against the ALC, which the console's Calibrate button already is. SCS's two output levels are the
precedent for a drive per waveform family. The improvement is that the station reads the ALC over CAT itself, stores
both picks per band from one ramp, and withholds the rung whose drive it has not measured. **Not verified:**
VARA's and PACTOR-4's own manuals, Mercury's code.

## Sources

**Amateur weak-signal** (`open-source`, protocol authors or their documentation):
WSJT-X User Guide v2.6.1/2.7.0 §17 (Tables 7–9)
<https://wsjt.sourceforge.io/wsjtx-doc/wsjtx-main-2.6.1.pdf> ·
Franke, Somerville & Taylor, "The FT4 and FT8 Communication Protocols", QEX Jul/Aug 2020
<https://wsjt.sourceforge.io/FT4_FT8_QEX.pdf> ·
"Quick-Start Guide to FST4 and FST4W" <https://wsjt.sourceforge.io/FST4_Quick_Start.pdf> ·
"Quick-Start Guide to Q65" <https://wsjt.sourceforge.io/Q65_Quick_Start.pdf> ·
Taylor, "The JT65 Communications Protocol", QEX Sep/Oct 2005; Franke & Taylor, QEX May/Jun 2016.

**Military / NATO:** MIL-STD-188-110B (Table XIX, Table XX + Note 2, Table XIV) ·
MIL-STD-188-110C w/Ch.1 (**Appendix D Table D-LII**, Appendix C, §C.6.2/§D.6.3)
<https://everyspec.com/MIL-STD/MIL-STD-0100-0299/MIL-STD-188_110C_37889/> ·
MIL-STD-188-110D (Dec 2017). **STANAG 4285/4415/4539 are NATO-restricted and were not obtained**;
every STANAG figure here is vendor (RapidM RM6, <https://www.rapidm.com/standard-hf-waveform-performances/>)
or third-party (n2ckh MIL-STD/STANAG Data Modem Primer v1.09; an METU MSc thesis on 4285). ·
Otnes & Tüchler on turbo equalization of STANAG 4539 (IEEE 1350429, 5235557) —
`third-party-measured`, **abstracts only, paywalled**.

**Open-source amateur modems:** ARDOP Specification v1.0.2 and v0.3.1, and `pflarue/ardop` source
<https://github.com/pflarue/ardop> · ARDOP TAPR DCC 2015 paper (the author's own
throughput-vs-SNR chart, x-axis in 3 kHz) · Mercury <https://github.com/Rhizomatica/mercury>
(branch `mercuryv2`, re-read 2026-09-23: `docs/MODES.md`, `docs/HARQ-FINDINGS.md`,
`docs/MFSK-PORT.md`, `docs/FADE-CLIFF-DECISION.md`, `utils/acquire_vs_decode`; **GPL-3.0-or-later,
so this is a design reference and never a code source** — PolyForm Noncommercial and GPL-3 are
incompatible in both directions) ·
codec2 / FreeDV `README_freedv.md`, `README_data.md`, `src/ldpc_codes.c`, `src/ofdm_mode.c`,
`src/ch.c` <https://github.com/drowe67/codec2> · Rowe's design posts at rowetel.com (700C
diversity, short LDPC codes, 700D, 700E and compression, PAPR, HF Data Modes Part 3).

**Vendor:** SCS, "The PACTOR-4 Protocol — A Technical Description" (2011, 42 pp; speed-level table,
puncturing matrices, encoder polynomials, training sequences)
<https://www.scs-pactor.com/assets/downloads/PACTOR-4%20Protocol.pdf> · SCS P4dragon DR-7x00
manual §3.3 · VARA HF Modem Specification rev 2.0.0 · ITU-R M.1798-2 Annex 3 (PACTOR-III's
per-level SNR, and SCS's own constant-peak-power caveat). `incumbent_curves.md` owns the VARA and
PACTOR-4 figures that predate this document.

**Third-party measured:** Whiteside (N5TW) / ARSFI, "A Winlink Digital Mode Performance Comparison
Based on the IONOS HF/VHF Channel Simulator", **Take Three, 2 Nov 2020** — read §12.7 before citing
it.

**Computed here** (`theory`, reproducible from the formulas given): non-coherent orthogonal M-FSK
required Eb/N0 (§2), two-tap frequency correlation (§8.1), Shannon capacity in 4 kHz (§0.4), the
PACTOR-4 reconciliation (§12.1), and every SNR@4k / Eb/N0 / %-of-Shannon conversion in §1.

**SNR estimation (§16):** Mercury, Rhizomatica, branch `mercuryv2`, `modem/freedv/ofdm.c` (`ofdm_esno_est_calc`,
`ofdm_snr_from_esno`) and `docs/MODES.md` <https://github.com/Rhizomatica/mercury> (`open-source`) ·
wavecom, "MIL-STD-188-110A" decoder notes (serial tone, known channel-probe symbols)
<https://www.wavecom.ch/content/ext/DecoderOnlineHelp/worddocuments/mil188110a.htm> ·
Wiesel, Goldberg & Messer-Yaron, "SNR estimation in time-varying fading channels", IEEE Trans. Commun. 2006
<https://www.cs.huji.ac.il/~amiw/wiesel_tc_may2006.pdf> · Zivkovic & Mathar, preamble-based SNR estimation for
OFDM in frequency-selective channels.

**Drive setup (§17):** VARA SoundCard settings as described by operators: Digirig forum, "Adjusting ALC on Vara HF and
Winlink" <https://forum.digirig.net/t/adjusting-alc-on-vara-hf-and-winlink/463>, "VARA FM: Auto Tune needs more audio"
<https://forum.digirig.net/t/vara-fm-auto-tune-needs-more-audio-drive-level-0db/951> (`community`) · Winlink, "IC-7300 /
7610 set up" <https://www.winlink.org/sites/default/files/RMSE_FORMS/ic-7300_7610_set-up.ver1_.0.pdf> · K0PIR, "Winlink
Express ARDOP" <https://k0pir.us/?p=7435> (`community`) · SCS PTC installation manual, output amplitude for FSK and PSK
<https://manualshive.com/en/manual/scs/pactor/1219873?page=48>, SCS PTC-IIpro manual 4.0
<https://www.p4dragon.com/download/SCS_Manual_PTC-IIpro_4.0.pdf> (`vendor`) · OARC wiki, NinoTNC on HF
<https://wiki.oarc.uk/packet:ninotnc-on-hf> (`community`).

**Still open in this survey.** RADE (arXiv 2505.06671) is a **neural voice system with no bitstream
and no FEC** — it cannot carry a data payload and earns no lever section, though its PAPR-as-a-
training-constraint result (<1 dB) is worth revisiting if §9 is ever pushed further. Military
frequency-hopping waveforms, and the question of what a RAKE receiver is worth on our own
DS-spread family, are not covered. Extend this document rather than replacing it.
