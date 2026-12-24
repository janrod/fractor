# G1 lever (c), Step 0: what detection and coding can buy the robust rungs — a mutual-information bound

**Evidence class:** `sim` (Monte Carlo mutual information, 200 000–400 000 symbols per point,
common random numbers across Es/N0) on top of the crawl surface's floors (`sim`, own acquisition).
**Instrument:** `scripts/run_g1_mfsk_bound.py` (new), guarded by `scripts/tests/test_g1_instruments.py`.
Part of BACKLOG N4; the plan is [`prd_g1_path_2026-10-07.md`](../reference/prd_g1_path_2026-10-07.md).
The floors are from [`g1_scoring_one_criterion_2026-10-07.md`](g1_scoring_one_criterion_2026-10-07.md).

## The question, and what is already measured

BACKLOG's lever (c) is FST4's recipe for the robust rungs: a stronger short code and multi-symbol
non-coherent detection. **The code half already has its answer.** P9's F4 fired on 2026-09-28: the
(240,100) QC-LDPC matched k9_r13 at equal airtime and shape, FER 0.047 against 0.047 at −22.5 dB@4k
(5:5, p = 1.0), and "the base code is not what separates this family from FST4"
([`p9_constant_airtime_2026-09-28.md`](p9_constant_airtime_2026-09-28.md)). That was at k ≈ 100.
At k = 972 (rungs 19/20/21) a long LDPC was never tried.

So this note does not build a detector. It asks how many dB the channel the payload presents could
yield **at most**, so the lever can be priced before anything is built.

## Method

Each rung carries `r_s = info_bps / payload_baud` information bits per FSK symbol. A
capacity-achieving code over the symbol-detection channel needs I(X;Y) ≥ `r_s` per symbol, and that
fixes the minimum Es/N0, hence SNR@4k. The bound is computed for:

* **non-coherent** symbol-by-symbol detection, the shipped detector (posterior from |y_m|);
* **coherent** detection with the phase, and on Rayleigh the complex gain, known. Block detection
  approaches this as its block grows;
* on **AWGN** and on **flat Rayleigh independent per symbol**. That is ideal interleaving, which is
  optimistic for `moderate`'s 0.5 Hz, so the Rayleigh bounds understate what fading costs.

**Self-test:** coherent orthogonal BFSK on AWGN reaches I = 0.5 bit at Es/N0 +0.22 dB, against the
closed form +0.19 (BPSK's −2.82 dB plus 3.01 dB for orthogonal spacing). Every I lies in
[0, log2 M], and non-coherent never needs less than coherent.

**Calibration against the incumbent.** FST4 is 4-GFSK with 77 information bits on 120 data symbols.
Its measured 4.16 dB Eb/N0 (50% decode, AWGN, whole transmission) is **2.91 dB on data-symbol
energy alone**. The same bound puts symbol-wise non-coherent at 4.38 dB and coherent at 0.45 dB.
**FST4 sits 1.47 dB below the non-coherent bound and recovers 37% of the coherent vs non-coherent
gap.** Only multi-symbol detection can beat a symbol-wise bound, so that 37% is the measured worth of
a best-in-class block detector plus short LDPC. It is used below as the "FST4-grade" yardstick.

## Result

All SNRs are dB@4k. `moderate` and `static` floors are FER ≤ 0.10, own acquisition.

| rung | M | baud | r_s bit/sym | static floor | moderate floor | nc AWGN | coh AWGN | nc Rayleigh | coh Rayleigh | coh−nc gap (Rayleigh) dB | code+rx room on static dB | fading tax dB | % C at nc-Rayleigh bound (info / key-down) | FST4-grade floor (hypothesis) | % C there (info / key-down) | drop needed for 30% dB |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 20 | 8 | 200.0 | 0.992 | −7.1 | −3.3 | −9.9 | −13.4 | −8.7 | −12.6 | 3.9 | 2.8 | 3.9 | 29.6% / 10.9% | −9.7 | 35.9% / 13.3% | 5.5 |
| 21 | 8 | 100.0 | 0.992 | −10.0 | −7.2 | −13.0 | −16.4 | −11.7 | −15.6 | 3.9 | 2.9 | 2.8 | 29.4% / 15.8% | −12.7 | 35.7% / 19.2% | 4.6 |
| 19 | 32 | 34.19 | 1.653 | −13.6 | −11.2 | −16.7 | −19.6 | −15.6 | −18.9 | 3.3 | 3.1 | 2.4 | 36.9% / 24.8% | −16.3 | 43.5% / 29.3% | 3.5 |
| 16 | 2 | 50.0 | 0.308 | −15.2 | −11.9 | −17.2 | −21.7 | −16.0 | −20.8 | 4.8 | 2.0 | 3.4 | 11.5% / 8.4% | −17.3 | 15.2% / 11.1% | 8.5 |
| 17 | 2 | 50.0 | 0.103 | −18.7 | −17.5 | −20.6 | −27.2 | −20.2 | −26.9 | 6.7 | 1.8 | 1.2 | 9.6% / 6.6% | −22.2 | 15.0% / 10.4% | 7.7 |
| 18 | 8 | 7.09 | 0.461 | −23.9 | −22.7 | −26.8 | −31.6 | −26.3 | −31.3 | 5.0 | 3.0 | 1.2 | 24.6% / 15.8% | −27.7 | 33.6% / 21.6% | 4.5 |

The **FST4-grade floor** is the non-coherent Rayleigh bound, less 37% of the coherent vs
non-coherent gap, plus 0.5 dB for FER 0.10 against FST4's 50% decode. It is a **hypothesis** for
fading: FST4 publishes no fading figure, and its own caveat is that long symbols degrade under
Doppler (`prior_art_phy.md` §7.3).

## What it says

* **Rungs 16 and 17 cannot reach either target with any decoder.** With a perfect code they cap at
  10–12% of Shannon, and at 15% with FST4-grade block detection. They fly binary FSK at 0.10–0.31
  bit/symbol, where non-coherent detection pays a 4.8–6.7 dB squaring loss. Reaching 25% or 30%
  takes a new geometry: more bits per symbol, a slower clock instead of repetition. P9 measured
  that direction on rung 18 ("slowing the clock beats repeating", "binary loses").
* **Rungs 18, 19, 20 and 21 reach 30% on `info_bps` only at FST4 grade.** Rung 19 needs 3.5 dB of
  its 5.1 dB distance to FST4 grade; rung 20 needs 5.5 of 6.4; rung 21 needs 4.6 of 5.5; rung 18
  needs 4.5 of 5.0. That is most of the way to parity with the best weak-signal mode in the corpus,
  on a fading channel where FST4 itself is unmeasured.
* **On the key-down basis no robust rung reaches 30% at FST4 grade.** That basis charges the
  preamble, as FST4's own figure does. Rung 19 caps at 29.3%, rung 18 at 21.6%, rung 20 at 13.3%.
  For the mid rungs the preamble is the binding term, and P11 (L48 on rungs 20/21, staged for the
  sky A/B) is the lever.
* **Block detection is worth up to 1.2–2.5 dB** (37% of a 3.3–6.7 dB gap) if FST4's AWGN behaviour
  transfers to fading. That is a hypothesis. It is the largest detector-side term on rungs 16–18
  and about a third of the need on 19–21.
* **The code room is 1.8–3.1 dB on a static channel**, from today's floor to the symbol-wise
  non-coherent bound. P9's F4 showed the short LDPC buys none of it at k ≈ 100. Whether a long
  rate-1/3 LDPC buys some at k = 972 is open, with ~1–1.5 dB the usual K=9-convolutional vs
  long-LDPC gap at FER 0.1 (literature, not measured here).

## Limits

* A bound, not a receiver. The coherent-Rayleigh bound assumes perfect CSI, which no block detector
  on 0.5 Hz fading reaches; the 37% calibration is AWGN-only.
* Flat Rayleigh per symbol ignores rung 20's frequency selectivity across a 1400 Hz comb, measured
  at 2.0 dB (`deep_mary_rungs_2026-09-22.md`).
* `r_s` is from `info_bps`, which includes the 88 header/CRC bits as information. On the
  control-frame rungs 16–18 the header is the message, so that is the right count there.
