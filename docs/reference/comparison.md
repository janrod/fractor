# Fractor vs the HF data landscape

> **Partly superseded 2026-09-23.** For a feature-by-feature matrix against PACTOR, VARA and
> Mercury — PHY, ladder, bandwidth and compliance, ARQ, acknowledgement cost, rate adaptation,
> error recovery, evidence base and test infrastructure — see
> [`protocol_comparison.md`](protocol_comparison.md). This file remains the *positioning* piece
> and the only one covering the wider landscape (RTTY, ARDOP, Winlink).
>
> **One claim below is now false and is corrected here rather than in place**, because the
> sentence recurs: *"not over real HF"*. Since 2026-09-21 Fractor frames have crossed the
> ionosphere and been recovered bit-exact — the crawl rungs to **8828 km**, and since
> 2026-09-23 the **coherent** rungs 7 and 8 at 2900 km. What is still bench-only is the
> **link**: no two-way ARQ session has run on a real path.

A positioning of Fractor against what's actually in use, with the maturity caveats
front and centre. Most of Fractor's performance figures are **simulation + hardware benches** (a
two-station sound-card bench and a 915 MHz HackRF RF bench, see `bench_results/`); the waveform
floors are now also `real-HF`. Canonical numbers live in `RESULTS.md`; this file is positioning, and it carries
external claims about other modes, each cited.

## Reading the numbers — the two traps

Two things make almost every published HF-modem speed number misleading, and both bit this
project's own comparison until a 2026-08-27 literature probe corrected it:

1. **Compressed vs uncompressed.** VARA and PACTOR quote headline rates *with* built-in source
   compression on compressible text. Fractor's raw figures are uncompressed. Comparing our
   uncompressed raw to their compressed peak is apples-to-oranges and overstated the gap.
2. **Bench-peak vs real-world.** Headline rates need an excellent, near-AWGN channel at high
   SNR. On real ionospheric paths every mode collapses by an order of magnitude.

## The landscape

| Mode | Era | Uncompressed raw peak | BW | Architecture | Open? | Runs on |
|---|---|---|---|---|---|---|
| RTTY | 1930s | ~45 bps | narrow | FSK, no FEC | ✅ | sound card |
| PACTOR 1 / 2 / 3 | 1991–2002 | 0.2 / 0.8 / 2.7 kbps | ≤2.4 kHz | P3 = 18-tone multicarrier | ❌ | SCS HW (~$1.5k) |
| **PACTOR-4** | 2010 | **7.5 kbps coded** (5512 net @ +17 dB AWGN) | 2.4 kHz | **single-carrier + adaptive eq** | ❌ | SCS HW (~$1.5k) |
| **VARA HF** | 2018 | **~5629 bps** (net, uncompr. @ ~14.5 dB) | 2.3 kHz | OFDM, 52 carriers × 42 baud | ❌ (fee) | sound card |
| STANAG 4539 / 110C | 2000s | 9.6 kbps coded (12.8 k uncoded) | 3 kHz | **single-carrier serial-tone** | (mil) | mil modem |
| **Fractor** | now | **6480 raw** (16-QAM r7/8, good ch.) | 3.1 kHz | **single-carrier turbo-eq** | ✅ | Pi + $3 card¹ |

¹ *The $3 codec caps at ~16-QAM (dense higher-order rungs fail on cheap USB codecs — phase
noise / EVM). Uncompressed figures throughout; sources in "Citations" below.*

**VARA's headline is ~7050 bps (2300 Hz) / 8489 bps (2750 Hz "tactical"), but those are *with
compression*; its uncompressed net peak is ~5629 bps and needs ~14.5–16 dB SNR in a 4 kHz
reference — a benign, high-SNR bench.** The one credible on-air measurement set shows VARA
delivering **180–600 bps** in real use. PACTOR-4's 5512 bps net is likewise a +17 dB AWGN,
compression-off figure. Read every peak in the table as a best-case ceiling.

## The target, corrected (2026-08-27)

Fractor's design goal is stated as "match or beat PACTOR-4." A literature probe settled who the
right yardstick is and whether the architecture is sound:

- **The right target is PACTOR-4 / STANAG 4539, not VARA — and both are single-carrier.**
  PACTOR-4 *dropped* PACTOR-3's 18-tone multicarrier for a single-carrier, 1800-baud,
  adaptively-equalized waveform (BPSK→32-QAM). STANAG 4539 / MIL-STD-188-110C are single-carrier
  serial-tone at **2400 baud with up to 64-QAM**, and 110C Appendix D scales single-carrier to
  **120 kbps**. **Fractor's single-carrier + turbo-equalization design is a near-exact copy of
  the highest-rate military HF standard — the proven baseline, not a contrarian anti-OFDM bet.**
- **STANAG 4539 receivers use the same turbo-equalization loop Fractor built** (soft
  equalizer ⟷ SISO decoder), measured at **6–7 dB over a plain DFE, +3 dB more from iterating**,
  specifically at 64-QAM / 2400 baud. That is the exact gain Fractor is chasing, on the exact
  waveform.
- **OFDM's edge is condition-dependent and modest on HF.** Independent testing and the HF
  literature agree: OFDM (VARA) wins quiet/high-SNR channels via adaptive per-subcarrier
  bit-loading; single-carrier (PACTOR-4) wins disturbed/deep-SNR/fast-fading channels and is
  more power-efficient (no OFDM PAPR back-off, no Doppler-ICI floor). Fractor's stated design
  point — deep-SNR, fast-fading, power-limited — is where single-carrier wins.
- **Nobody is near the ceiling.** Shannon for a 3 kHz channel at +20 dB is ~20 kbps; VARA
  (~3.7 raw b/s/Hz) and Fractor (~2.0) are both far below it. The gap is *fading*, not spectral
  efficiency — real HF links live at ~3–20 dB SNR, and practical adaptive modulation is
  inherently 7–10 dB back from capacity. Peak rate is not where the contest is decided.

**Net:** on uncompressed raw rate Fractor (6480) already sits between VARA's uncompressed peak
(~5629) and PACTOR-4's coded raw (7500), on the proven architecture. The real, worth-having
gap is **robustness on dispersive channels at realistic SNR** — which is also the project's own
open make-or-break question (Monkey #2). Retire "1.7× behind VARA"; it compared our
uncompressed raw to VARA's compressed marketing peak.

## Where Fractor lands

- **Ahead of the classics** (RTTY, AMTOR, PACTOR 1–3): faster and far more sensitive, open, on
  a Pi.
- **In the PACTOR-4 / STANAG-4539 class on raw rate and architecture**, on commodity hardware
  instead of a $1,500 modem — but they are fielded, interoperable, decade-hardened products and
  Fractor is a validated research prototype. Neither side's *fading-path delivered* throughput
  is published in a comparable form; that head-to-head over Watterson playback is what matters,
  not any peak in the table.
- **The distinctive claim — the *span*.** FT8/JT65/WSPR are very sensitive but carry only fixed
  tiny beacon messages; PACTOR-4/VARA are fast but bottom out around −14…−16 dB@4k for real traffic (P4's published −20 is a sync/hold figure — `design.md` §4.1 banner). **Fractor rate-adapts
  across the whole range in one protocol** — from non-coherent-FSK floor depth (−26 dB
  selectable, −30 dB demonstrated) up to PACTOR-4-class coherent QAM. One adaptive stack from
  weak-signal-beacon depth to high-speed data is the real novelty, and unlike the speed claims
  it is not in dispute. **This, not peak speed, is where Fractor is unmatched.** This is a
  **PHY** span; the **deployable** does not reach it today — the floor rungs are excluded from
  live sessions by airtime, so the live floor sits far higher, and `RESULTS.md`'s vs-PACTOR-4
  table carries that deployable caveat with its numbers (do not read the PHY span as an on-air
  one; [`adversarial_review_2026-08-29.md`](adversarial_review_2026-08-29.md) Tier 1).

## The honest reality check

- **Sim + bench — not RF.** No ionosphere, real multipath/QSB, or QRM/QRN. That's exactly where
  PACTOR-4 and VARA have a decade of hardening.
- **Not fielded, not interoperable, no ecosystem.** VARA/PACTOR are *systems*, not just modems.
- **Our headline SNR is optimistic.** The good-channel figures are taken at +26 dB SNR@4k; real
  HF working links sit at ~3–20 dB (30 dB is "excellent"). Judge new work at realistic SNR on
  `moderate`/`poor`, where single-carrier and the equalizer matter most.
- **Raw is not delivered.** Delivered goodput — the number a user feels — depends on channel and
  turn protocol; see `RESULTS.md`. No comparable delivered figure is published for PACTOR-4 or
  VARA.
- **Maturity gap is years.** A validated bench is the *start* of the road the incumbents
  finished long ago.

## Bottom line

Fractor's architecture is the proven, state-of-the-art single-carrier + turbo-equalization
approach that STANAG 4539 and MIL-STD-188-110C use, and on uncompressed raw rate it is already
in the PACTOR-4 / VARA class. The contest is not peak speed — everyone is far from Shannon and
VARA's headline is compressed best-case — but **robustness on real dispersive HF paths**, which
is unproven for Fractor and is where the remaining work (a fractionally-spaced equalizer, and
the real-ionosphere field test) is aimed. What is not in dispute: Fractor **uniquely spans from
weak-signal-beacon sensitivity to high-speed data in one open, cheap-hardware, adaptive
protocol**, and it has answered the hard engineering question — *does the clean-sheet PHY
survive real, independently-clocked hardware and a full protocol exchange?* — with a clear
**yes, bit-exact**. RF is where the rest of the story gets written.

## Citations (external claims, 2026-08-27 probe)

- VARA HF PHY + rates: [official spec rev 2.0.0](https://sbcara.org/wp-content/uploads/2025/08/VARA-Specification.pdf),
  [dev page](https://rosmodem.wordpress.com/2017/09/03/vara-hf-modem/),
  [sigidwiki](https://www.sigidwiki.com/wiki/VARA_HF); real-world on-air 180–600 bps:
  [N1CLC field tests](https://www.n1clc.com/2022/06/winlink-email-using-vara-hf.html).
- PACTOR-4 PHY + rates: [SCS P4 manual](http://www.pactor.com/Pactor4.pdf),
  [Wikipedia PACTOR](https://en.wikipedia.org/wiki/PACTOR).
- STANAG 4539 / MIL-STD-188-110C single-carrier + turbo-eq gains:
  [RapidM 4539](https://www.rapidm.com/standard/stanag-4539/),
  [RapidM 110C](https://www.rapidm.com/standard/mil-std-188-110c/),
  [turbo-eq of 4539 waveforms (IEEE)](https://ieeexplore.ieee.org/document/1350429).
- Single-carrier vs OFDM on HF (condition-dependent):
  [OFDM vs SC over wideband HF](https://www.researchgate.net/publication/350788857),
  [DSSS vs OFDM long-haul HF](https://agupubs.onlinelibrary.wiley.com/doi/full/10.1002/2013rs005203).
- Independent mode comparison (IONOS/Watterson sim):
  [Winlink comparison](https://winlink.org/sites/default/files/downloads/a_winlink_digital_mode_performance_comparison_based_on_the_ionis_sim_hf_vhf_channel_simulator_-_november_2_2020_0.pdf).
- Fading capacity / adaptive-modulation gap:
  [Goldsmith & Varaiya](https://web.stanford.edu/class/ee359/pdfs/fading_capacity.pdf).
- Channel-model definitions (mid-latitude good/moderate/poor; 8.8 ms is *not* an F.1487 value):
  [ITU-R F.1487](https://www.itu.int/dms_pubrec/itu-r/rec/f/R-REC-F.1487-0-200005-I!!PDF-E.pdf).
</content>
</invoke>
